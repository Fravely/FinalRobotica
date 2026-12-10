"""Cliente MQTT 3.1.1 mínimo, solo con la biblioteca estándar.

El robot no tiene internet, así que no se puede contar con paho-mqtt ni aiomqtt. Esto
cubre lo que usa el carrito: QoS 0 y 1, retenidos, Last Will, usuario y clave,
reconexión automática y cola de mensajes QoS 1 mientras no hay red.

Vigilancia del enlace (sección 2 del reto): se manda PINGREQ cada `intervalo_ping`
segundos. Si no llega nada del broker durante `timeout_enlace` (1,5 s), el enlace se da
por perdido, se cierra el socket y se reintenta. `enlace` dice si hoy hay broker.
"""
from __future__ import annotations

import json
import select
import socket
import struct
import threading
import time
from collections import deque

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 12, 13, 14


def _largo(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _cadena(s) -> bytes:
    b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    return struct.pack("!H", len(b)) + b


def paquete(tipo: int, flags: int, cuerpo: bytes) -> bytes:
    return bytes([(tipo << 4) | flags]) + _largo(len(cuerpo)) + cuerpo


def leer_paquetes(buf: bytearray):
    """Saca de `buf` los paquetes completos: [(tipo, flags, cuerpo)]."""
    out = []
    while len(buf) >= 2:
        mult, valor, i = 1, 0, 1
        while True:
            if i >= len(buf):
                return out
            b = buf[i]
            valor += (b & 0x7F) * mult
            mult *= 128
            i += 1
            if not b & 0x80:
                break
            if i > 4:
                raise ValueError("largo MQTT inválido")
        if len(buf) < i + valor:
            return out
        out.append((buf[0] >> 4, buf[0] & 0x0F, bytes(buf[i:i + valor])))
        del buf[:i + valor]
    return out


def a_bytes(payload) -> bytes:
    if payload is None:
        return b""
    if isinstance(payload, (dict, list)):
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return bytes(payload)


class ClienteMQTT:
    def __init__(self, host: str, puerto: int = 1883, client_id: str = "capytown",
                 usuario: str | None = None, clave: str | None = None, keepalive: int = 5,
                 will: tuple | None = None, al_mensaje=None, al_conectar=None,
                 timeout_enlace: float = 1.5, intervalo_ping: float = 0.5,
                 cola_max: int = 500, registro=None, log=None):
        self.host, self.puerto = host, int(puerto)
        self.client_id = client_id
        self.usuario, self.clave = usuario, clave
        self.keepalive = int(keepalive)
        self.will = will  # (topico, payload, qos, retain)
        self.al_mensaje = al_mensaje
        self.al_conectar = al_conectar
        self.timeout_enlace = float(timeout_enlace)
        self.intervalo_ping = float(intervalo_ping)
        self.registro = registro  # f(direccion, topico, qos, retain, payload_bytes)
        self.log = log or (lambda *a: None)
        self._subs: list[tuple[str, int]] = []
        self._cola: deque = deque(maxlen=cola_max)
        self._inflight: dict[int, tuple] = {}
        self._pid = 0
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._hilo: threading.Thread | None = None
        self._corriendo = False
        self.conectado = False
        self._t_rx = 0.0
        self._t_ping = 0.0
        self._ping_pendiente = None
        self.latencia: float | None = None
        self.reconexiones = 0
        self.ultimo_error = ""

    # ------------------------------------------------------------------ API
    @property
    def enlace(self) -> bool:
        return self.conectado and (time.monotonic() - self._t_rx) <= self.timeout_enlace

    @property
    def edad_rx(self) -> float | None:
        """Segundos desde lo último que llegó del broker (latido del vigilante)."""
        return (time.monotonic() - self._t_rx) if self.conectado else None

    def suscribir(self, topico: str, qos: int = 1) -> None:
        self._subs.append((topico, min(int(qos), 1)))
        if self.conectado:
            self._enviar_suscripcion([(topico, min(int(qos), 1))])

    def publicar(self, topico: str, payload, qos: int = 0, retain: bool = False,
                 encolar: bool = True) -> bool:
        datos = a_bytes(payload)
        qos = min(int(qos), 1)
        if not self.conectado:
            if qos == 1 and encolar:
                self._cola.append((topico, datos, qos, retain))
            return False
        ok = self._publicar(topico, datos, qos, retain, dup=False)
        if not ok and qos == 1 and encolar:
            self._cola.append((topico, datos, qos, retain))
        return ok

    def iniciar(self) -> None:
        if self._hilo is not None:
            return
        self._corriendo = True
        self._hilo = threading.Thread(target=self._bucle, name="mqtt", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._corriendo = False
        if self.conectado:
            try:
                self._enviar(paquete(DISCONNECT, 0, b""))
            except OSError:
                pass
        self._cerrar()
        if self._hilo is not None:
            self._hilo.join(timeout=2.0)
            self._hilo = None

    # ------------------------------------------------------------------ interno
    def _siguiente_pid(self) -> int:
        self._pid = self._pid % 65535 + 1
        return self._pid

    def _enviar(self, datos: bytes) -> None:
        with self._lock:
            if self._sock is None:
                raise OSError("sin socket")
            self._sock.sendall(datos)

    def _publicar(self, topico: str, datos: bytes, qos: int, retain: bool, dup: bool,
                  pid: int | None = None) -> bool:
        cuerpo = _cadena(topico)
        if qos:
            pid = pid or self._siguiente_pid()
            cuerpo += struct.pack("!H", pid)
        cuerpo += datos
        flags = (0x08 if dup else 0) | (qos << 1) | (1 if retain else 0)
        try:
            self._enviar(paquete(PUBLISH, flags, cuerpo))
        except OSError as e:
            self.ultimo_error = str(e)
            self._cerrar()
            return False
        if qos:
            self._inflight[pid] = (topico, datos, qos, retain, time.monotonic())
        if self.registro and not dup:
            self.registro("pub", topico, qos, retain, datos)
        return True

    def _enviar_suscripcion(self, subs) -> None:
        cuerpo = struct.pack("!H", self._siguiente_pid())
        for t, q in subs:
            cuerpo += _cadena(t) + bytes([q])
        self._enviar(paquete(SUBSCRIBE, 0x02, cuerpo))

    def _conectar(self) -> bool:
        try:
            s = socket.create_connection((self.host, self.puerto), timeout=2.0)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError as e:
            self.ultimo_error = f"no conecta a {self.host}:{self.puerto}: {e}"
            return False
        flags = 0x02  # clean session
        cuerpo_pl = _cadena(self.client_id)
        if self.will:
            wt, wp, wq, wr = self.will
            flags |= 0x04 | (min(int(wq), 1) << 3) | (0x20 if wr else 0)
            cuerpo_pl += _cadena(wt) + _cadena(a_bytes(wp))
        if self.usuario:
            flags |= 0x80
            cuerpo_pl += _cadena(self.usuario)
            if self.clave:
                flags |= 0x40
                cuerpo_pl += _cadena(self.clave)
        cuerpo = _cadena("MQTT") + bytes([4, flags]) + struct.pack("!H", self.keepalive) + cuerpo_pl
        try:
            s.sendall(paquete(CONNECT, 0, cuerpo))
            s.settimeout(2.0)
            buf = bytearray()
            fin = time.monotonic() + 2.0
            while time.monotonic() < fin:
                trozo = s.recv(4096)
                if not trozo:
                    raise OSError("el broker cerró la conexión")
                buf += trozo
                pqs = leer_paquetes(buf)
                if pqs:
                    tipo, _, c = pqs[0]
                    if tipo != CONNACK or len(c) < 2:
                        raise OSError("respuesta inesperada al CONNECT")
                    if c[1] != 0:
                        codigos = {1: "protocolo", 2: "identificador", 3: "servidor no disponible",
                                   4: "usuario o clave", 5: "no autorizado"}
                        raise OSError(f"broker rechazó la conexión ({codigos.get(c[1], c[1])})")
                    s.setblocking(False)
                    with self._lock:
                        self._sock = s
                    self._rx = buf
                    for p in pqs[1:]:
                        self._procesar(*p)
                    return True
            raise OSError("sin CONNACK")
        except OSError as e:
            self.ultimo_error = str(e)
            try:
                s.close()
            except OSError:
                pass
            return False

    def _cerrar(self) -> None:
        with self._lock:
            s, self._sock = self._sock, None
        if s is not None:
            try:
                s.close()
            except OSError:
                pass
        if self.conectado:
            self.conectado = False
            self.log(f"MQTT: enlace perdido con {self.host}:{self.puerto}")

    def _bucle(self) -> None:
        espera = 0.5
        while self._corriendo:
            if not self.conectado:
                if self._conectar():
                    self.conectado = True
                    self.reconexiones += 1
                    ahora = time.monotonic()
                    self._t_rx = ahora
                    self._t_ping = 0.0
                    self._ping_pendiente = None
                    espera = 0.5
                    self.log(f"MQTT: conectado a {self.host}:{self.puerto} como {self.client_id}")
                    try:
                        if self._subs:
                            self._enviar_suscripcion(self._subs)
                        for pid, (t, d, q, r, _) in list(self._inflight.items()):
                            self._publicar(t, d, q, r, dup=True, pid=pid)
                        while self._cola and self.conectado:
                            t, d, q, r = self._cola.popleft()
                            self._publicar(t, d, q, r, dup=False)
                        if self.al_conectar:
                            self.al_conectar()
                    except OSError:
                        self._cerrar()
                else:
                    time.sleep(espera)
                    espera = min(2.0, espera * 1.5)
                continue
            try:
                s = self._sock
                if s is None:
                    raise OSError("sin socket")
                listos, _, _ = select.select([s], [], [], 0.05)
                if listos:
                    trozo = s.recv(65536)
                    if not trozo:
                        raise OSError("el broker cerró la conexión")
                    self._t_rx = time.monotonic()
                    self._rx += trozo
                    for p in leer_paquetes(self._rx):
                        self._procesar(*p)
                ahora = time.monotonic()
                if ahora - self._t_ping >= self.intervalo_ping:
                    self._t_ping = ahora
                    if self._ping_pendiente is None:
                        self._ping_pendiente = ahora
                    self._enviar(paquete(PINGREQ, 0, b""))
                for pid, (t, d, q, r, ts) in list(self._inflight.items()):
                    if ahora - ts > 2.0:
                        self._publicar(t, d, q, r, dup=True, pid=pid)
                if ahora - self._t_rx > self.timeout_enlace:
                    self.ultimo_error = f"sin noticias del broker por más de {self.timeout_enlace:g} s"
                    self._cerrar()
            except (OSError, ValueError) as e:
                self.ultimo_error = str(e)
                self._cerrar()

    def _procesar(self, tipo: int, flags: int, cuerpo: bytes) -> None:
        if tipo == PUBLISH:
            qos = (flags >> 1) & 0x03
            n = struct.unpack("!H", cuerpo[:2])[0]
            topico = cuerpo[2:2 + n].decode("utf-8", "replace")
            i = 2 + n
            if qos:
                pid = struct.unpack("!H", cuerpo[i:i + 2])[0]
                i += 2
                self._enviar(paquete(PUBACK, 0, struct.pack("!H", pid)))
            datos = cuerpo[i:]
            retain = bool(flags & 0x01)
            if self.registro:
                self.registro("sub", topico, qos, retain, datos)
            if self.al_mensaje:
                try:
                    self.al_mensaje(topico, datos, retain)
                except Exception as e:  # un error del que recibe no tumba la red
                    self.log(f"MQTT: error procesando {topico}: {e!r}")
        elif tipo == PUBACK:
            pid = struct.unpack("!H", cuerpo[:2])[0]
            self._inflight.pop(pid, None)
        elif tipo == PINGRESP:
            if self._ping_pendiente is not None:
                self.latencia = time.monotonic() - self._ping_pendiente
                self._ping_pendiente = None
