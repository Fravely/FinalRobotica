"""Registro de eventos: terminal, panel (últimos 120) y CSV de ciclos para evidencia."""

from __future__ import annotations

import collections
import csv
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

COLUMNAS_CICLO = ["fecha", "estacion", "color", "accion", "modo", "ok", "duracion_s",
                  "delta_x_mm", "delta_y_mm", "stock_estacion", "detalle"]


class Registro:
    def __init__(self, carpeta: Optional[Path] = None, imprimir: bool = True) -> None:
        self._eventos: "collections.deque[Dict[str, Any]]" = collections.deque(maxlen=120)
        self._lock = threading.Lock()
        self._n = 0
        self.imprimir = imprimir
        self.carpeta = Path(carpeta) if carpeta else None

    def _agregar(self, nivel: str, texto: str) -> None:
        with self._lock:
            self._n += 1
            self._eventos.append({"n": self._n, "t": time.time(), "nivel": nivel, "texto": texto})
        if self.imprimir:
            print("%s [%s] %s" % (time.strftime("%H:%M:%S"), nivel.upper(), texto), flush=True)

    def info(self, texto: str) -> None:
        self._agregar("info", texto)

    def aviso(self, texto: str) -> None:
        self._agregar("aviso", texto)

    def error(self, texto: str) -> None:
        self._agregar("error", texto)

    def eventos(self, desde: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            return [e for e in self._eventos if e["n"] > desde]

    def ciclo(self, fila: Dict[str, Any]) -> None:
        """Una fila por ciclo del brazo en registros/ciclos.csv."""
        if self.carpeta is None:
            return
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            ruta = self.carpeta / "ciclos.csv"
            nuevo = not ruta.exists()
            with self._lock, open(str(ruta), "a", newline="", encoding="utf-8") as archivo:
                escritor = csv.DictWriter(archivo, COLUMNAS_CICLO, extrasaction="ignore")
                if nuevo:
                    escritor.writeheader()
                escritor.writerow(dict({"fecha": time.strftime("%Y-%m-%d %H:%M:%S")}, **fila))
        except OSError as error:
            self.aviso("no se pudo escribir ciclos.csv: %s" % error)
