"""Registro de intervenciones humanas (sección 6 del reto).

Cada acción se publica en granprix/eqNN/evento con su número de episodio. El contador del
tablero aplica la regla del reto: varias acciones en menos de 10 s sobre el mismo problema
cuentan como una. La teleoperación cuenta una vez por episodio, hasta soltar el control.
Antes de «Iniciar» nada cuenta.
"""
from __future__ import annotations

from dataclasses import dataclass

VENTANA_S = 10.0
SUBTIPOS = ("fisica", "web", "teleoperacion", "software")


@dataclass
class Accion:
    t: float              # monotónico
    pared: float          # epoch
    subtipo: str
    origen: str
    descripcion: str
    problema: str
    episodio: int
    nuevo: bool


class Intervenciones:
    def __init__(self):
        self.acciones: list[Accion] = []
        self.episodios = 0
        self._ultimo: dict[str, float] = {}

    def registrar(self, t: float, pared: float, subtipo: str, origen: str, descripcion: str,
                  problema: str | None = None) -> Accion:
        if subtipo not in SUBTIPOS:
            raise ValueError(f"subtipo de intervención desconocido: {subtipo}")
        clave = problema or subtipo
        previo = self._ultimo.get(clave)
        nuevo = previo is None or (t - previo) >= VENTANA_S
        if nuevo:
            self.episodios += 1
        ep = self.episodios if nuevo else self._episodio_de(clave)
        self._ultimo[clave] = t
        a = Accion(t, pared, subtipo, origen, descripcion, clave, ep, nuevo)
        self.acciones.append(a)
        return a

    def _episodio_de(self, clave: str) -> int:
        for a in reversed(self.acciones):
            if a.problema == clave:
                return a.episodio
        return self.episodios

    @property
    def total(self) -> int:
        return self.episodios
