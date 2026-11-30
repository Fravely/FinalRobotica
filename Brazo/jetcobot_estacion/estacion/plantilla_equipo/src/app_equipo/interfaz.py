"""Interfaz PROVISIONAL entre la app del equipo y el curso.

`PoseDock`, `ResultadoCambio` y las operaciones del brazo (mover, abrir y cerrar la pinza,
soltar torque) salen de docs/arquitectura/02-jetcobot-estacion.md. Los nombres exactos y
`Destino` son una propuesta: cuando el curso publique la interfaz oficial, se cambia aquí y
en `movimientos.py`, que es el único módulo de la app que llama al brazo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

try:  # Python 3.8+
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


@dataclass(frozen=True)
class PoseDock:
    """Pose del carrito respecto a su pose ideal en el dock: metros, metros, grados."""

    dx: float
    dy: float
    dth: float


@dataclass(frozen=True)
class ResultadoCambio:
    ok: bool
    pieza_dejo: Optional[str]
    t_cambio: float
    error: Optional[str] = None


@dataclass(frozen=True)
class Destino:
    """A dónde mover el brazo.

    tipo "coords":  (x, y, z) en mm y (rx, ry, rz) en grados, en el marco de la base.
    tipo "angulos": los 6 ángulos articulares en grados.
    """

    tipo: str
    valores: Tuple[float, ...]

    def __post_init__(self) -> None:
        if self.tipo not in ("coords", "angulos"):
            raise ValueError("tipo de destino desconocido: %r" % self.tipo)
        if len(self.valores) != 6:
            raise ValueError("un destino necesita 6 valores")


class ErrorBrazo(Exception):
    """Falla del brazo durante un cambio. Se deja subir para que el supervisor lo congele."""


class MovimientoFallido(ErrorBrazo):
    pass


class AgarreFallido(ErrorBrazo):
    pass


class BrazoCongelado(ErrorBrazo):
    """El supervisor congeló el brazo: no se aceptan más órdenes."""


class BrazoJetCobot(Protocol):
    """Lo único que la app del equipo usa del brazo."""

    es_simulado: bool

    def mover(self, destino: Destino, velocidad: int, lineal: bool = False) -> None:
        """Mueve el brazo y vuelve solo cuando llegó."""

    def abrir_pinza(self) -> None: ...

    def cerrar_pinza(self) -> Optional[bool]:
        """True si agarró algo, False si quedó vacía, None si no se puede saber."""
