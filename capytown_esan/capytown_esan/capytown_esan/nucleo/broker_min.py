"""Broker MQTT 3.1.1 mínimo para desarrollar sin Race Control (no reemplaza a Mosquitto).

Soporta QoS 0 y 1, retenidos, comodines + y #, Last Will y keepalive. No valida usuario
ni clave y no persiste nada. Sirve para ensayar en casa: el broker en la laptop o en el
mismo Pi, `estacion_simulada` como las 4 estaciones y Race Control, y el carrito.
"""
from __future__ import annotations

import asyncio
import struct
import threading
import time

from .mqtt_min import (CONNACK, CONNECT, DISCONNECT, PINGREQ, PINGRESP, PUBACK, PUBLISH,
                       SUBACK, SUBSCRIBE, _cadena, leer_paquetes, paquete)


def coincide(filtro: str, topico: str) -> bool:
    f, t = filtro.split("/"), topico.split("/")
    for i, parte in enumerate(f):
        if parte == "#":
            return True
        if i >= len(t):
            return False
        if parte != "+" and parte != t[i]:
            return False
    return len(f) == len(t)


class _Sesion:
    def __init__(self, broker, lector, escritor):
        self.b = broker
        self.r, self.w = lector, escritor
        self.id = None
        self.subs: list[tuple[str, int]] = []
        self.will = None
        self.keepalive = 0
        self.t_rx = time.monotonic()
        self.pid = 0
        self.limpia = False

    def enviar(self, datos: bytes) -> None:
        try:
            self.w.write(datos)
        except Exception:
            pass

    def entregar(self, topico: str, datos: bytes, qos: int, retain: bool) -> None:
        cuerpo = _cadena(topico)
        if qos:
            self.pid = self.pid % 65535 + 1
            cuerpo += struct.pack("!H", self.pid)
        self.enviar(paquete(PUBLISH, (qos << 1) | (1 if retain else 0), cuerpo + datos))

    async def atender(self) -> None:
        buf = bytearray()
        try:
            while True:
                lim = self.keepalive * 1.5 if self.keepalive else None
                try:
                    trozo = await asyncio.wait_for(self.r.read(65536), timeout=lim)
                except asyncio.TimeoutError:
                    break
                if not trozo:
                    break
                self.t_rx = time.monotonic()
                buf += trozo
                for tipo, flags, cuerpo in leer_paquetes(buf):
                    if not self._paquete(tipo, flags, cuerpo):
                        return
                await self.w.drain()
        except (ConnectionError, ValueError, OSError):
            pass
        finally:
            self.b._salio(self, limpia=self.limpia)
            try:
                self.w.close()
            except Exception:
                pass

    def _paquete(self, tipo, flags, cuerpo) -> bool:
        if tipo == CONNECT:
            i = 0
            n = struct.unpack("!H", cuerpo[i:i + 2])[0]
            i += 2 + n
            i += 1  # nivel
            cflags = cuerpo[i]
            i += 1
            self.keepalive = struct.unpack("!H", cuerpo[i:i + 2])[0]
            i += 2

            def leer():
                nonlocal i
                m = struct.unpack("!H", cuerpo[i:i + 2])[0]
                v = cuerpo[i + 2:i + 2 + m]
                i += 2 + m
                return v
            self.id = leer().decode("utf-8", "replace") or f"anon-{id(self)}"
            if cflags & 0x04:
                wt = leer().decode("utf-8", "replace")
                wp = leer()
                self.will = (wt, wp, (cflags >> 3) & 0x03, bool(cflags & 0x20))
            self.b._entro(self)
            self.enviar(paquete(CONNACK, 0, b"\x00\x00"))
        elif tipo == SUBSCRIBE:
            pid = cuerpo[:2]
            i, codigos, nuevos = 2, b"", []
            while i < len(cuerpo):
                m = struct.unpack("!H", cuerpo[i:i + 2])[0]
                f = cuerpo[i + 2:i + 2 + m].decode("utf-8", "replace")
                q = min(cuerpo[i + 2 + m], 1)
                i += 3 + m
                self.subs = [s for s in self.subs if s[0] != f] + [(f, q)]
                nuevos.append((f, q))
                codigos += bytes([q])
            self.enviar(paquete(SUBACK, 0, pid + codigos))
            for f, q in nuevos:
                for t, (d, rq) in list(self.b.retenidos.items()):
                    if coincide(f, t):
                        self.entregar(t, d, min(q, rq), True)
        elif tipo == PUBLISH:
            qos = (flags >> 1) & 0x03
            n = struct.unpack("!H", cuerpo[:2])[0]
            t = cuerpo[2:2 + n].decode("utf-8", "replace")
            i = 2 + n
            if qos:
                pid = cuerpo[i:i + 2]
                i += 2
                self.enviar(paquete(PUBACK, 0, pid))
            self.b.publicar(t, cuerpo[i:], min(qos, 1), bool(flags & 0x01))
        elif tipo == PINGREQ:
            self.enviar(paquete(PINGRESP, 0, b""))
        elif tipo == DISCONNECT:
            self.limpia = True
            return False
        return True


class Broker:
    def __init__(self, host: str = "0.0.0.0", puerto: int = 1883, log=None):
        self.host, self.puerto = host, puerto
        self.log = log or (lambda *a: None)
        self.sesiones: dict[str, _Sesion] = {}
        self.retenidos: dict[str, tuple[bytes, int]] = {}
        self._servidor = None
        self.loop = None
        self.mensajes = 0

    def _entro(self, s: _Sesion) -> None:
        viejo = self.sesiones.get(s.id)
        if viejo is not None and viejo is not s:
            viejo.will = None
            try:
                viejo.w.close()
            except Exception:
                pass
        self.sesiones[s.id] = s
        self.log(f"broker: entra {s.id}")

    def _salio(self, s: _Sesion, limpia: bool) -> None:
        if self.sesiones.get(s.id) is s:
            del self.sesiones[s.id]
            self.log(f"broker: sale {s.id}{'' if limpia else ' (sin DISCONNECT)'}")
        if not limpia and s.will:
            t, d, q, r = s.will
            self.publicar(t, d, min(q, 1), r)

    def publicar(self, topico: str, datos: bytes, qos: int, retain: bool) -> None:
        self.mensajes += 1
        if retain:
            if datos:
                self.retenidos[topico] = (datos, qos)
            else:
                self.retenidos.pop(topico, None)
        for s in list(self.sesiones.values()):
            for f, q in s.subs:
                if coincide(f, topico):
                    s.entregar(topico, datos, min(q, qos), False)
                    break

    async def _cliente(self, r, w):
        await _Sesion(self, r, w).atender()

    async def servir(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._servidor = await asyncio.start_server(self._cliente, self.host, self.puerto)
        self.log(f"broker MQTT de desarrollo en {self.host}:{self.puerto}")
        async with self._servidor:
            await self._servidor.serve_forever()


class BrokerEnHilo:
    """Para pruebas: arranca el broker en un hilo y espera a que escuche."""

    def __init__(self, host="127.0.0.1", puerto=0, log=None):
        self.broker = Broker(host, puerto, log)
        self._listo = threading.Event()
        self._hilo = threading.Thread(target=self._correr, daemon=True)

    def _correr(self):
        async def principal():
            self.broker.loop = asyncio.get_running_loop()
            srv = await asyncio.start_server(self.broker._cliente, self.broker.host, self.broker.puerto)
            self.broker._servidor = srv
            self.broker.puerto = srv.sockets[0].getsockname()[1]
            self._listo.set()
            async with srv:
                await srv.serve_forever()
        try:
            asyncio.run(principal())
        except BaseException:  # CancelledError al detener
            pass

    def iniciar(self) -> int:
        self._hilo.start()
        self._listo.wait(5)
        return self.broker.puerto

    def detener(self):
        b = self.broker
        if b.loop and b._servidor:
            def cerrar():
                b._servidor.close()
                for s in list(b.sesiones.values()):
                    s.will = None
                    try:
                        s.w.close()
                    except Exception:
                        pass
            try:
                b.loop.call_soon_threadsafe(cerrar)
            except RuntimeError:  # ya estaba detenido
                pass
