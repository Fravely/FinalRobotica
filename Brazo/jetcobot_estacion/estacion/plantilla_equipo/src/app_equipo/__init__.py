"""App del equipo para la estación del JetCobot: decide cómo hacer el cambio de pieza."""

from .estrategia import Estrategia
from .interfaz import PoseDock, ResultadoCambio

__all__ = ["Estrategia", "PoseDock", "ResultadoCambio"]
