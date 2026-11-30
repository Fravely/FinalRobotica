"""Operaciones tomar, dejar y reposo, construidas sobre las órdenes básicas del brazo.

Viven dentro de app_equipo a propósito: el adaptador del brazo real es del curso, y la
corrección con la pose no debe perderse cuando reemplace al adaptador provisional.
"""

from __future__ import annotations

from typing import Tuple

from .config import Config
from .geometria_pit import corregir_coords
from .interfaz import AgarreFallido, BrazoJetCobot, Destino

Coords = Tuple[float, ...]


class FueraDeZona(Exception):
    pass


class Manipulador:
    def __init__(self, brazo: BrazoJetCobot, config: Config) -> None:
        self.brazo = brazo
        self.config = config
        self._abierta = False

    def iniciar(self) -> None:
        """Al empezar un cambio no se sabe cómo quedó la pinza."""
        self._abierta = False

    def resolver(self, nombre: str, pose=None) -> Coords:
        """Coordenadas de un punto; si se da `pose`, corregidas. Comprueba la zona segura."""
        coords = self.config.puntos[nombre]
        if pose is not None:
            coords = corregir_coords(coords, pose, self.config.marco)
        for punto in (coords, self._arriba(coords)):
            problema = self.config.zona.problema(punto)
            if problema:
                raise FueraDeZona("%s fuera de la zona segura: %s" % (nombre, problema))
        return coords

    def tomar(self, nombre: str, coords: Coords) -> None:
        self._abrir()  # se omite si acaba de dejar una pieza: ahorra tiempo
        self._ir(self._arriba(coords))
        self._acercar(coords)
        self._abierta = False
        if self.brazo.cerrar_pinza() is False:
            raise AgarreFallido("la pinza quedó vacía en %s" % nombre)
        self._acercar(self._arriba(coords))

    def dejar(self, coords: Coords) -> None:
        self._ir(self._arriba(coords))
        self._acercar(coords)
        self._abrir()
        self._acercar(self._arriba(coords))

    def reposo(self) -> None:
        self.brazo.mover(self.config.reposo, self.config.velocidad_viaje)

    def _abrir(self) -> None:
        if not self._abierta:
            self.brazo.abrir_pinza()
            self._abierta = True

    def _arriba(self, coords: Coords) -> Coords:
        x, y, z, rx, ry, rz = coords
        return (x, y, z + self.config.altura_aproximacion_mm, rx, ry, rz)

    def _ir(self, coords: Coords) -> None:
        self.brazo.mover(Destino("coords", coords), self.config.velocidad_viaje)

    def _acercar(self, coords: Coords) -> None:
        """Tramo vertical en línea recta."""
        self.brazo.mover(
            Destino("coords", coords), self.config.velocidad_aproximacion, lineal=True)
