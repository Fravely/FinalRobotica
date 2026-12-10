"""Stock de cubos por estación y fila de reposición, guardados en stock.json.

El almacén de cada estación es una fila de huecos: el cubo n va al hueco n (0, 1, 2...).
Por eso el stock de la estación también dice cuál es el siguiente hueco libre.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict

from .configuracion import cargar_json, guardar_json


class AlmacenLleno(Exception):
    pass


class SinReposicion(Exception):
    pass


class Stock:
    def __init__(self, ruta: Path, capacidad: int, cantidad_reposicion: int,
                 color_reposicion: str) -> None:
        self.ruta = Path(ruta)
        self.capacidad = int(capacidad)
        self.total_reposicion = int(cantidad_reposicion)
        self.color_reposicion = color_reposicion
        self._lock = threading.Lock()
        datos = cargar_json(self.ruta, {})
        self._estaciones = {str(e): int(datos.get("estaciones", {}).get(str(e), 0))
                            for e in (1, 2, 3, 4)}
        self._restantes = int(datos.get("reposicion_restantes", self.total_reposicion))
        self._restantes = max(0, min(self._restantes, self.total_reposicion))

    def _guardar(self) -> None:
        guardar_json(self.ruta, {"estaciones": self._estaciones,
                                 "reposicion_restantes": self._restantes})

    def contar(self, estacion: int) -> int:
        with self._lock:
            return self._estaciones[str(estacion)]

    def siguiente_hueco(self, estacion: int) -> int:
        with self._lock:
            n = self._estaciones[str(estacion)]
            if n >= self.capacidad:
                raise AlmacenLleno("almacén de la estación %d lleno (%d/%d): vacíelo y pulse "
                                   "'Vaciar almacén'" % (estacion, n, self.capacidad))
            return n

    def registrar_guardado(self, estacion: int) -> int:
        with self._lock:
            self._estaciones[str(estacion)] += 1
            self._guardar()
            return self._estaciones[str(estacion)]

    def siguiente_reposicion(self) -> int:
        """Índice del próximo cubo de la fila (0 = el primero). No lo descuenta."""
        with self._lock:
            if self._restantes <= 0:
                raise SinReposicion("no quedan cubos de reposición: reponga la fila y pulse "
                                    "'Reponer'")
            return self.total_reposicion - self._restantes

    def registrar_reposicion_usada(self) -> int:
        with self._lock:
            self._restantes = max(0, self._restantes - 1)
            self._guardar()
            return self._restantes

    def vaciar(self, estacion: int) -> None:
        with self._lock:
            self._estaciones[str(estacion)] = 0
            self._guardar()

    def reponer(self) -> None:
        with self._lock:
            self._restantes = self.total_reposicion
            self._guardar()

    def resumen(self) -> Dict[str, Any]:
        with self._lock:
            return {"estaciones": dict(self._estaciones), "capacidad": self.capacidad,
                    "reposicion_restantes": self._restantes,
                    "reposicion_total": self.total_reposicion,
                    "color_reposicion": self.color_reposicion}
