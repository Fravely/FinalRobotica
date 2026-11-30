"""Acople fino: movimientos para llevar el carrito de (dx, dy, dth) a la cruz del dock.

Un carrito diferencial no se mueve de lado. Si el error lateral es pequeño basta con
girar -dth y avanzar -dx. Si no, retrocede por donde vino, apunta a la cruz, avanza y
vuelve a quedar con el rumbo nominal. Con los valores por defecto un reintento dura unos
3 a 4 s, como los +4 s del simulador.

Todo en unidades reales: el piloto los divide por cd y ca antes de ejecutarlos.
"""
from __future__ import annotations

import math

from .geometria import Pose2D, wrap


def plan_directo(e: Pose2D) -> list[tuple[str, float]]:
    movs = []
    if abs(e.th) > math.radians(0.3):
        movs.append(("giro", -e.th))
    if abs(e.x) > 0.002:
        movs.append(("avance", -e.x))
    return movs


def plan_reaproximacion(e: Pose2D, retroceso: float) -> list[tuple[str, float]]:
    xb = e.x - retroceso * math.cos(e.th)
    yb = e.y - retroceso * math.sin(e.th)
    rumbo = math.atan2(-yb, -xb)
    phi1 = wrap(rumbo - e.th)
    largo = math.hypot(xb, yb)
    phi2 = wrap(-(e.th + phi1))
    return [("avance", -retroceso), ("giro", phi1), ("avance", largo), ("giro", phi2)]


def plan_correccion(e: Pose2D, pit) -> list[tuple[str, float]]:
    if abs(e.y) <= pit.lateral_directo_m:
        return plan_directo(e)
    return plan_reaproximacion(e, pit.retroceso_m)


def simular_plan(e: Pose2D, movs) -> Pose2D:
    """Pose final si los movimientos se ejecutan perfecto (para pruebas)."""
    p = e
    for tipo, v in movs:
        if tipo == "giro":
            p = Pose2D(p.x, p.y, wrap(p.th + v))
        elif tipo == "avance":
            p = Pose2D(p.x + v * math.cos(p.th), p.y + v * math.sin(p.th), p.th)
    return p
