"""Sustituto de prueba del supervisor del curso (tarea M1). No usa MQTT: recibe mensajes
ya decodificados y publica con la función que se le pase.

Estados: LIBRE, ESPERANDO, CAMBIANDO, LISTA (OFFLINE lo publica el Last Will).

Seguridad (docs/arquitectura/02-jetcobot-estacion.md):
  bandera roja ............ congela el brazo y suelta torque; pide rearme (el brazo pudo
                            bajar por su peso)
  sin broker más de 3 s ... congela el brazo
  tiempo máximo excedido .. congela y publica ok=false
  excepción de la app ..... congela y publica el error
Después de un cambio interrumpido hace falta el rearme del operador: no se sabe dónde
quedaron las piezas.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Optional, Tuple

import _rutas  # noqa: F401
from app_equipo.geometria_pit import pose_en_tolerancia
from app_equipo.interfaz import PoseDock

LIBRE, ESPERANDO, CAMBIANDO, LISTA = "LIBRE", "ESPERANDO", "CAMBIANDO", "LISTA"
VERSION = 1


class _Cambio:
    def __init__(self, equipo: int, ts: float, inicio: float) -> None:
        self.equipo, self.ts, self.inicio = equipo, ts, inicio
        self.listo = threading.Event()
        self.resultado: Any = None
        self.error: Optional[BaseException] = None
        self.hilo: Optional[threading.Thread] = None


class EstacionLogica:
    def __init__(
        self,
        estrategia,
        brazo,
        publicar: Callable[[str, dict, bool], None],
        turno: Optional[int] = None,
        tiempo_max_s: float = 13.0,  # el carrito falla a los 15 s
        t_lista_s: float = 5.0,
        sin_broker_max_s: float = 3.0,
        reloj: Callable[[], float] = time.time,
        monotono: Callable[[], float] = time.monotonic,
        avisar: Callable[[str], None] = print,
    ) -> None:
        self.estrategia, self.brazo = estrategia, brazo
        self._publicar = publicar
        self.turno = turno
        self.tiempo_max_s, self.t_lista_s = tiempo_max_s, t_lista_s
        self.sin_broker_max_s = sin_broker_max_s
        self._reloj, self._monotono, self._avisar = reloj, monotono, avisar
        self.bandera_roja = False
        self.requiere_rearme = False
        self.sin_broker = True  # hasta oír al broker por primera vez
        self._ultimo_contacto: Optional[float] = None
        self._ultimo_latido = -math.inf
        self._estado_publicado: Optional[str] = None
        self._cambio: Optional[_Cambio] = None
        self._hilo: Optional[threading.Thread] = None
        self._lista_hasta = -math.inf
        self._ultimo_ok: Optional[dict] = None
        self._por_reenviar: Optional[dict] = None
        self._respuestas: "OrderedDict[Tuple[int, float], dict]" = OrderedDict()
        self._cerrojo = threading.RLock()

    # ------------------------------------------------------------------ estado
    @property
    def estado(self) -> str:
        if self._cambio is not None:
            return CAMBIANDO
        if self.turno is None or self.bandera_roja or self.requiere_rearme or self.sin_broker:
            return LIBRE
        if self._monotono() < self._lista_hasta:
            return LISTA
        return ESPERANDO

    def _publicar_estado(self) -> None:
        estado = self.estado
        self._estado_publicado = estado
        self._ultimo_latido = self._monotono()
        self._publicar("estado", {"v": VERSION, "ts": self._reloj(), "estado": estado}, True)

    # ------------------------------------------------------------------ entradas
    def al_turno(self, mensaje: dict) -> None:
        equipo = mensaje.get("equipo")
        if equipo is not None and type(equipo) is not int:
            self._avisar("turno inválido descartado: %r" % mensaje)
            return
        with self._cerrojo:
            if equipo != self.turno:
                self.turno = equipo
                self._lista_hasta = -math.inf
                self._publicar_estado()

    def al_bandera(self, bandera: str) -> None:
        with self._cerrojo:
            if bandera == "roja" and not self.bandera_roja:
                self.bandera_roja = True
                self.requiere_rearme = True
                self._lista_hasta = -math.inf
                if self._cambio is not None:
                    self._interrumpir("bandera roja")
                else:
                    self._brazo_seguro("congelar")
                self._brazo_seguro("soltar_torque")
                self._publicar_estado()
            elif bandera == "verde" and self.bandera_roja:
                self.bandera_roja = False
                self._avisar("Bandera verde: revise el brazo y rearme.")
                self._publicar_estado()

    def al_estado_carrera(self, mensaje: dict) -> None:
        fase = mensaje.get("fase")
        if isinstance(fase, str):
            self.al_bandera("roja" if fase == "roja" else "verde")

    def al_solicitud(self, mensaje: dict) -> None:
        try:
            if mensaje.get("v", VERSION) != VERSION:
                raise ValueError("versión no soportada")
            equipo, ts = int(mensaje["equipo"]), float(mensaje["ts"])
            p = mensaje["pose"]
            pose = PoseDock(float(p["dx"]), float(p["dy"]), float(p["dth"]))
            pieza = mensaje.get("pieza_trae")
            if pieza is not None and not isinstance(pieza, str):
                raise ValueError("pieza_trae debe ser texto o nulo")
        except (KeyError, TypeError, ValueError) as error:
            self._avisar("solicitud inválida descartada: %r" % error)
            return
        with self._cerrojo:
            clave = (equipo, ts)
            if self._cambio is not None and self._cambio.equipo == equipo:
                self._publicar_estado()  # reenvío mientras se cambia: no es un rechazo
                return
            if clave in self._respuestas:  # duplicado de QoS 1
                self._publicar("resultado", self._respuestas[clave], False)
                return
            if (self.estado == LISTA and self._ultimo_ok is not None
                    and self._ultimo_ok["equipo"] == equipo):
                self._publicar("resultado", self._ultimo_ok, False)  # no repetir el cambio
                return
            motivo = self._motivo_rechazo(equipo, pose)
            if motivo:
                self._responder(clave, False, motivo=motivo)
                return
            self._iniciar(equipo, ts, pose, pieza)

    def _motivo_rechazo(self, equipo: int, pose: PoseDock) -> Optional[str]:
        if self.bandera_roja:
            return "bandera roja"
        if self.requiere_rearme:
            return "estación congelada: requiere rearme del operador"
        if self.turno is None:
            return "la estación no tiene turno asignado"
        if self.estado != ESPERANDO:
            return "la estación no está en ESPERANDO (%s)" % self.estado
        if equipo != self.turno:
            return "el equipo no tiene el turno"
        config = getattr(self.estrategia, "config", None)
        limites = (config.max_posicion_m, config.max_angulo_deg) if config else ()
        if not pose_en_tolerancia(pose, *limites):
            return "pose fuera de tolerancia"
        return None

    # ------------------------------------------------------------------ cambio
    def _iniciar(self, equipo: int, ts: float, pose: PoseDock, pieza: Optional[str]) -> None:
        cambio = _Cambio(equipo, ts, self._monotono())
        self._cambio = cambio
        self._publicar_estado()  # CAMBIANDO de inmediato

        def ejecutar() -> None:
            try:
                cambio.resultado = self.estrategia.cambiar(pose, pieza)
            except BaseException as error:  # el supervisor captura todo
                cambio.error = error
            finally:
                cambio.listo.set()

        cambio.hilo = threading.Thread(target=ejecutar, daemon=True)
        self._hilo = cambio.hilo
        cambio.hilo.start()

    def _terminar(self) -> None:
        cambio, self._cambio = self._cambio, None
        clave = (cambio.equipo, cambio.ts)
        try:
            if cambio.error is not None:
                raise cambio.error
            r = cambio.resultado
            ok, pieza, t, error = bool(r.ok), r.pieza_dejo, float(r.t_cambio), r.error
        except BaseException as fallo:
            self._fallar(cambio, "%s: %s" % (type(fallo).__name__, fallo))
            return
        if ok:
            self._lista_hasta = self._monotono() + self.t_lista_s
            self._ultimo_ok = self._responder(clave, True, pieza=pieza, t_cambio=t)
        else:  # contrato de la app: ok=false significa que no movió el brazo
            self._responder(clave, False, motivo=error or "cambio rechazado", t_cambio=t)

    def _interrumpir(self, motivo: str) -> None:
        cambio, self._cambio = self._cambio, None
        self._fallar(cambio, motivo)

    def _fallar(self, cambio: _Cambio, texto: str) -> None:
        self._brazo_seguro("congelar")
        self.requiere_rearme = True
        self._avisar("CAMBIO FALLIDO: %s. Revise la mesa, vacíe la pinza, deje el brazo "
                     "en un lugar despejado y rearme." % texto)
        mensaje = self._responder(
            (cambio.equipo, cambio.ts), False, motivo=texto, error=texto,
            t_cambio=self._monotono() - cambio.inicio)
        if self.sin_broker:  # se repite al volver el broker
            self._por_reenviar = mensaje

    def _responder(
        self, clave, ok: bool, pieza: Optional[str] = None, t_cambio: Optional[float] = None,
        motivo: Optional[str] = None, error: Optional[str] = None,
    ) -> dict:
        mensaje = {"v": VERSION, "ts": self._reloj(), "equipo": clave[0], "ok": ok,
                   "pieza_dejo": pieza,
                   "t_cambio": None if t_cambio is None else round(t_cambio, 3)}
        if motivo:
            mensaje["motivo"] = motivo
        if error:
            mensaje["error"] = error
        self._respuestas[clave] = mensaje
        while len(self._respuestas) > 200:
            self._respuestas.popitem(last=False)
        self._publicar("resultado", mensaje, False)
        if self._cambio is None:
            self._publicar_estado()
        return mensaje

    # ------------------------------------------------------------------ broker y tiempo
    def contacto_broker(self) -> None:
        """Llamar con cada mensaje recibido (incluido el eco del propio estado)."""
        with self._cerrojo:
            self._ultimo_contacto = self._monotono()
            if self.sin_broker:
                self.sin_broker = False
                self._rearmar_si_es_seguro()
                if self._por_reenviar is not None:
                    self._publicar("resultado", self._por_reenviar, False)
                    self._por_reenviar = None
                self._publicar_estado()

    def tick(self) -> None:
        """Llamar varias veces por segundo."""
        with self._cerrojo:
            ahora = self._monotono()
            if (not self.sin_broker and self._ultimo_contacto is not None
                    and ahora - self._ultimo_contacto > self.sin_broker_max_s):
                self.sin_broker = True
                self._avisar("Sin broker por más de %.0f s: brazo congelado."
                             % self.sin_broker_max_s)
                if self._cambio is not None:
                    self._interrumpir("sin broker")
                else:
                    self._brazo_seguro("congelar")
            if self._cambio is not None:
                if self._cambio.listo.is_set():
                    self._terminar()
                elif ahora - self._cambio.inicio > self.tiempo_max_s:
                    self._interrumpir("tiempo máximo de cambio excedido (%.1f s)"
                                      % self.tiempo_max_s)
            if self.estado != self._estado_publicado or ahora - self._ultimo_latido >= 1.0:
                self._publicar_estado()

    # ------------------------------------------------------------------ operador
    def rearmar(self) -> Tuple[bool, str]:
        with self._cerrojo:
            if self.bandera_roja:
                return False, "no se rearma con bandera roja"
            if self.sin_broker:
                return False, "no se rearma sin broker"
            if self._cambio is not None:
                return False, "hay un cambio en curso"
            if self._hilo is not None and self._hilo.is_alive():
                return False, "la app aún no terminó la orden anterior; reinicie el programa"
            if not self._brazo_seguro("rearmar"):
                return False, "el brazo no respondió al rearme"
            self.requiere_rearme = False
            self._publicar_estado()
            return True, "rearmado"

    def cerrar(self) -> None:
        with self._cerrojo:
            if self._cambio is not None:
                self._interrumpir("la estación se está cerrando")

    def _rearmar_si_es_seguro(self) -> None:
        if not (self.bandera_roja or self.sin_broker or self.requiere_rearme):
            if not self._brazo_seguro("rearmar"):
                self.requiere_rearme = True

    def _brazo_seguro(self, orden: str) -> bool:
        try:
            getattr(self.brazo, orden)()
            return True
        except Exception as error:  # el programa debe seguir avisando
            self._avisar("¡ATENCIÓN! el brazo falló al %s: %r. Corte la alimentación."
                         % (orden, error))
            return False
