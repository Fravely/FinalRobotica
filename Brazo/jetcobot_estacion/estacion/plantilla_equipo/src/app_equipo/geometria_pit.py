"""Corrección geométrica de los puntos del carrito con la pose (dx, dy, dth).

Marco del dock (convención asumida, CONFIRMAR con el docente):
    origen   punto de referencia del carrito cuando está en su pose ideal (dx = dy = dth = 0)
    x        hacia el tag; y hacia la izquierda; dth positivo en sentido antihorario

Como el origen es el punto de referencia del carrito, girar `dth` alrededor del origen es
girar el carrito sobre sí mismo. Si el curso define el origen en otro lugar, hay que restar
ese punto antes de girar. El punto de referencia debe ser el mismo que usa el carrito para
medir dx y dy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence, Tuple

EPS = 1e-9


@dataclass(frozen=True)
class MarcoDock:
    """Dónde queda el marco del dock visto desde la base del brazo."""

    origen_x_mm: float
    origen_y_mm: float
    rumbo_deg: float  # ángulo del eje x del dock medido en la base del brazo
    signo_giro: int = 1  # -1 si al probar, la pinza gira al revés que el carrito


def corregir(x: float, y: float, pose) -> Tuple[float, float]:
    """Punto nominal del carrito (marco del dock, m) -> punto real según la pose."""
    a = math.radians(pose.dth)
    return (
        pose.dx + x * math.cos(a) - y * math.sin(a),
        pose.dy + x * math.sin(a) + y * math.cos(a),
    )


def base_a_dock(x_mm: float, y_mm: float, marco: MarcoDock) -> Tuple[float, float]:
    """Punto en la base del brazo (mm) -> marco del dock (m)."""
    a = math.radians(marco.rumbo_deg)
    rx, ry = x_mm - marco.origen_x_mm, y_mm - marco.origen_y_mm
    return (
        (rx * math.cos(a) + ry * math.sin(a)) / 1000.0,
        (-rx * math.sin(a) + ry * math.cos(a)) / 1000.0,
    )


def dock_a_base(x_m: float, y_m: float, marco: MarcoDock) -> Tuple[float, float]:
    """Punto en el marco del dock (m) -> base del brazo (mm)."""
    a = math.radians(marco.rumbo_deg)
    x, y = x_m * 1000.0, y_m * 1000.0
    return (
        marco.origen_x_mm + x * math.cos(a) - y * math.sin(a),
        marco.origen_y_mm + x * math.sin(a) + y * math.cos(a),
    )


def normalizar_grados(angulo: float) -> float:
    """Lleva un ángulo a [-180, 180)."""
    return (angulo + 180.0) % 360.0 - 180.0


def corregir_coords(coords: Sequence[float], pose, marco: MarcoDock) -> Tuple[float, ...]:
    """Corrige un punto enseñado sobre el carrito [x, y, z, rx, ry, rz] (base del brazo).

    Solo cambian x, y y el giro de la pinza (rz). Supone la pinza apuntando hacia abajo.
    """
    x, y, z, rx, ry, rz = coords
    xd, yd = base_a_dock(x, y, marco)
    xb, yb = dock_a_base(*corregir(xd, yd, pose), marco=marco)
    return (xb, yb, z, rx, ry, normalizar_grados(rz + marco.signo_giro * pose.dth))


def pose_en_tolerancia(pose, max_posicion_m: float = 0.04, max_angulo_deg: float = 6.0) -> bool:
    """Tolerancia de acople: distancia <= 4 cm y giro <= 6 grados."""
    if not all(math.isfinite(v) for v in (pose.dx, pose.dy, pose.dth)):
        return False
    return (
        math.hypot(pose.dx, pose.dy) <= max_posicion_m + EPS
        and abs(pose.dth) <= max_angulo_deg + EPS
    )


def calibrar_marco(
    origen_mm: Sequence[float], hacia_tag_mm: Sequence[float], signo_giro: int = 1
) -> MarcoDock:
    """Calcula el marco con dos puntos medidos en la base del brazo.

    origen_mm     punto de referencia del carrito en su pose ideal
    hacia_tag_mm  otro punto sobre el eje del carrito, en dirección al tag
    """
    dx, dy = hacia_tag_mm[0] - origen_mm[0], hacia_tag_mm[1] - origen_mm[1]
    if math.hypot(dx, dy) < 20.0:
        raise ValueError("los dos puntos deben estar separados al menos 20 mm")
    return MarcoDock(origen_mm[0], origen_mm[1], math.degrees(math.atan2(dy, dx)), signo_giro)
