"""Brazo falso para probar sin hardware (tarea M2).

Registra cada orden, puede simular fallas y lleva un mundo mínimo de piezas: al cerrar la
pinza sobre una pieza la toma, y al abrirla la deja donde está.
"""

from __future__ import annotations

import math
import threading
from typing import List, Optional, Sequence, Tuple

from .interfaz import BrazoCongelado, Destino, MovimientoFallido

TOLERANCIA_AGARRE_MM = 5.0


class BrazoSimulado:
    es_simulado = True

    def __init__(
        self,
        duracion_movimiento_s: float = 0.0,
        falla_en_movimiento: Optional[int] = None,
        agarres_vacios: Sequence[int] = (),
        mundo: bool = False,
    ) -> None:
        """falla_en_movimiento y agarres_vacios cuentan desde 1."""
        self.duracion = duracion_movimiento_s
        self.falla_en_movimiento = falla_en_movimiento
        self.agarres_vacios = set(agarres_vacios)
        self.usar_mundo = mundo
        self.registro: List[Tuple] = []
        self.piezas: List[Tuple[Tuple[float, ...], str]] = []  # (posición, pieza)
        self.en_pinza: Optional[str] = None
        self.posicion: Optional[Tuple[float, ...]] = None
        self.torque = True
        self._movimientos = 0
        self._cierres = 0
        self._congelado = threading.Event()

    # ------------------------------------------------------------ mundo de prueba
    def poner_pieza(self, coords: Sequence[float], pieza: str) -> None:
        self.piezas.append((tuple(coords[:3]), pieza))

    def pieza_en(self, coords: Sequence[float]) -> Optional[str]:
        for posicion, pieza in self.piezas:
            if math.dist(posicion, tuple(coords[:3])) <= TOLERANCIA_AGARRE_MM:
                return pieza
        return None

    # ------------------------------------------------------------ órdenes del equipo
    def mover(self, destino: Destino, velocidad: int, lineal: bool = False) -> None:
        self._exigir_libre()
        self._movimientos += 1
        self.registro.append(("mover", destino.tipo, destino.valores, velocidad, lineal))
        if self.duracion and self._congelado.wait(self.duracion):
            raise BrazoCongelado("movimiento interrumpido")
        if self._movimientos == self.falla_en_movimiento:
            raise MovimientoFallido("falla simulada en el movimiento %d" % self._movimientos)
        self.posicion = destino.valores[:3] if destino.tipo == "coords" else None

    def abrir_pinza(self) -> None:
        self._exigir_libre()
        self.registro.append(("abrir",))
        if self.en_pinza is not None and self.posicion is not None:
            self.piezas.append((self.posicion, self.en_pinza))
        self.en_pinza = None

    def cerrar_pinza(self) -> Optional[bool]:
        self._exigir_libre()
        self._cierres += 1
        self.registro.append(("cerrar",))
        if self._cierres in self.agarres_vacios:
            return False
        if not self.usar_mundo:
            return None
        for i, (posicion, pieza) in enumerate(self.piezas):
            if self.posicion and math.dist(posicion, self.posicion) <= TOLERANCIA_AGARRE_MM:
                self.en_pinza = pieza
                del self.piezas[i]
                return True
        return False

    # ------------------------------------------------------------ solo el supervisor
    def congelar(self) -> None:
        self._congelado.set()
        self.registro.append(("congelar",))

    def soltar_torque(self) -> None:
        self.torque = False
        self.registro.append(("soltar_torque",))

    def rearmar(self) -> None:
        self.torque = True
        self._congelado.clear()
        self.registro.append(("rearmar",))

    @property
    def congelado(self) -> bool:
        return self._congelado.is_set()

    def _exigir_libre(self) -> None:
        if self._congelado.is_set():
            raise BrazoCongelado("el brazo está congelado")
