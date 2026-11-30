"""Adaptador PROVISIONAL del brazo real con pymycobot (tarea A4).

Se reemplaza por brazo_jetcobot.py cuando el curso lo entregue. Puerto, velocidad serie y
clase del robot están POR CONFIRMAR en la estación (ver diagnostico.py).
"""

from __future__ import annotations

import math
import threading
import time
from typing import Optional

import _rutas  # noqa: F401
from app_equipo.interfaz import BrazoCongelado, Destino, ErrorBrazo, MovimientoFallido

PUERTO = "/dev/ttyUSB0"
BAUDIOS = 1000000


def abrir_robot(puerto: str, baudios: int):
    try:
        from pymycobot import MyCobot280 as Robot
    except ImportError:
        try:
            from pymycobot.mycobot import MyCobot as Robot  # versiones antiguas
        except ImportError:
            raise SystemExit("Falta pymycobot: pip install pymycobot") from None
    return Robot(puerto, baudios)


def _seis_numeros(valor) -> bool:
    return (isinstance(valor, (list, tuple)) and len(valor) == 6
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in valor))


def _diferencia_angular(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


class BrazoPyMyCobot:
    es_simulado = False

    def __init__(
        self,
        puerto: str = PUERTO,
        baudios: int = BAUDIOS,
        robot=None,
        pinza_velocidad: int = 80,
        pinza_espera_s: float = 0.5,
        umbral_vacio: Optional[int] = None,
        tolerancia_mm: float = 5.0,
        tolerancia_deg: float = 5.0,
        tiempo_movimiento_s: float = 6.0,
    ) -> None:
        self.robot = robot if robot is not None else abrir_robot(puerto, baudios)
        self.pinza_velocidad = pinza_velocidad
        self.pinza_espera_s = pinza_espera_s
        self.umbral_vacio = umbral_vacio
        self.tolerancia_mm = tolerancia_mm
        self.tolerancia_deg = tolerancia_deg
        self.tiempo_movimiento_s = tiempo_movimiento_s
        self._congelado = threading.Event()
        self._serie = threading.Lock()  # un solo hilo usa el puerto a la vez

    # ------------------------------------------------------------ órdenes del equipo
    def mover(self, destino: Destino, velocidad: int, lineal: bool = False) -> None:
        valores = [float(v) for v in destino.valores]
        if destino.tipo == "angulos":
            self._ordenar("send_angles", valores, velocidad)
            lectura = "get_angles"
        else:
            self._ordenar("send_coords", valores, velocidad, 1 if lineal else 0)
            lectura = "get_coords"
        limite = time.monotonic() + self.tiempo_movimiento_s
        while True:
            self._exigir_libre()
            actual = self._leer(lectura)
            if self._llego(destino, actual) and self._leer("is_moving") != 1:
                return
            if time.monotonic() >= limite:
                raise MovimientoFallido(
                    "no llegó a %s en %.1f s (última lectura: %r). ¿Punto inalcanzable?"
                    % (valores, self.tiempo_movimiento_s, actual))
            self._congelado.wait(0.05)

    def abrir_pinza(self) -> None:
        self._pinza(0)

    def cerrar_pinza(self) -> Optional[bool]:
        self._pinza(1)
        if self.umbral_vacio is None:
            return None
        for _ in range(3):
            valor = self._leer("get_gripper_value")
            if isinstance(valor, int) and valor >= 0:
                return valor > self.umbral_vacio
            time.sleep(0.05)
        raise ErrorBrazo("no se pudo leer la pinza")

    # ------------------------------------------------------------ solo el supervisor
    def congelar(self) -> None:
        self._congelado.set()  # primero: ninguna orden nueva
        with self._serie:
            self.robot.stop()

    def soltar_torque(self) -> None:
        """OJO: el brazo deja de sostenerse; puede bajar por su peso."""
        with self._serie:
            self.robot.release_all_servos()

    def rearmar(self) -> None:
        with self._serie:
            self.robot.power_on()
        self._congelado.clear()

    def leer_estado(self) -> dict:
        """Solo lecturas: no mueve el brazo."""
        return {
            "encendido": self._leer("is_power_on"),
            "angulos": self._leer("get_angles"),
            "coordenadas": self._leer("get_coords"),
            "pinza": self._leer("get_gripper_value"),
        }

    # ------------------------------------------------------------ internos
    def _pinza(self, cerrar: int) -> None:
        self._ordenar("set_gripper_state", cerrar, self.pinza_velocidad)
        self._congelado.wait(self.pinza_espera_s)
        self._exigir_libre()

    def _llego(self, destino: Destino, actual) -> bool:
        if not _seis_numeros(actual):
            return False
        meta = destino.valores
        if destino.tipo == "angulos":
            return all(abs(a - m) <= self.tolerancia_deg for a, m in zip(actual, meta))
        return (math.dist(actual[:3], meta[:3]) <= self.tolerancia_mm
                and all(_diferencia_angular(a, m) <= self.tolerancia_deg
                        for a, m in zip(actual[3:], meta[3:])))

    def _exigir_libre(self) -> None:
        if self._congelado.is_set():
            raise BrazoCongelado("el brazo está congelado")

    def _ordenar(self, nombre: str, *args) -> None:
        with self._serie:
            self._exigir_libre()  # dentro del cerrojo: nada se envía después de stop()
            getattr(self.robot, nombre)(*args)

    def _leer(self, nombre: str):
        with self._serie:
            return getattr(self.robot, nombre)()
