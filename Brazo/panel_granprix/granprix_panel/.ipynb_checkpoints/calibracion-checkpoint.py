"""Calibración de la cámara de la muñeca: de píxeles a milímetros sobre la mesa.

Procedimiento (botón "Calibrar cámara"):
  1. Con el cubo en el punto de agarre del carro, el brazo va a la pose de observación y
     anota el píxel del cubo: c_ref.
  2. Mueve la cámara +paso mm en X y anota el píxel; vuelve; lo mismo en Y.
  3. J (2x2) = cuánto se corre el cubo en la imagen por cada mm que se mueve la cámara.

Con eso, si el brazo está desplazado s mm respecto de la observación y el cubo aparece en
el píxel c, el cubo está desplazado δ respecto del punto de agarre enseñado:

        δ = s − J⁻¹ · (c − c_ref)

En modo fijo s = (0, 0). No hace falta regla ni medir nada a mano.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

Matriz = Tuple[Tuple[float, float], Tuple[float, float]]
Punto = Tuple[float, float]


def jacobiano(c0: Sequence[float], cx: Sequence[float], cy: Sequence[float],
              paso_x: float, paso_y: float) -> Matriz:
    return (((cx[0] - c0[0]) / paso_x, (cy[0] - c0[0]) / paso_y),
            ((cx[1] - c0[1]) / paso_x, (cy[1] - c0[1]) / paso_y))


def jacobiano_desde(d1: Sequence[float], d2: Sequence[float],
                    e1: Sequence[float], e2: Sequence[float]) -> Matriz:
    """J (px/mm) a partir de DOS movimientos medidos de la cámara y su efecto en la imagen.

    d1, d2: cuánto se movió de verdad la cámara (mm, ejes X e Y de la mesa).
    e1, e2: cuánto se corrió el cubo en la imagen en cada uno (px).

    Resuelve E = J·D con D = [d1 d2] y E = [e1 e2] por columnas, así que vale para cualquier
    par de movimientos y no solo para X puro e Y puro. Es lo que permite calibrar ladeando la
    muñeca, y también usar el recorrido real en vez del pedido cuando el brazo se queda corto.
    """
    det = d1[0] * d2[1] - d2[0] * d1[1]
    if abs(det) < 1e-6:
        raise ValueError("los dos movimientos de la cámara salieron casi paralelos: "
                         "no se puede separar X de Y")
    i11, i12 = d2[1] / det, -d2[0] / det
    i21, i22 = -d1[1] / det, d1[0] / det
    return ((e1[0] * i11 + e2[0] * i21, e1[0] * i12 + e2[0] * i22),
            (e1[1] * i11 + e2[1] * i21, e1[1] * i12 + e2[1] * i22))


def inversa(J: Matriz) -> Matriz:
    (a, b), (c, d) = J
    det = a * d - b * c
    if abs(det) < 1e-9:
        raise ValueError("la calibración no sirve: la cámara no vio moverse el cubo")
    return ((d / det, -b / det), (-c / det, a / det))


def validar(J: Matriz) -> Tuple[bool, str]:
    """Comprueba que la escala sea razonable y que los dos ejes no estén alineados."""
    (a, b), (c, d) = J
    escala_x, escala_y = math.hypot(a, c), math.hypot(b, d)
    if not (0.3 <= escala_x <= 40 and 0.3 <= escala_y <= 40):
        return False, ("escala fuera de rango (%.2f y %.2f px/mm): revise que el cubo no se "
                       "haya movido y que la cámara lo vea bien" % (escala_x, escala_y))
    det = abs(a * d - b * c)
    seno = det / (escala_x * escala_y)
    if seno < 0.5:
        return False, "los ejes X e Y de la imagen salieron casi paralelos: repita la calibración"
    if max(escala_x, escala_y) / min(escala_x, escala_y) > 2.5:
        return False, ("escalas X e Y muy distintas (%.2f y %.2f px/mm): la cámara está muy "
                       "inclinada respecto de la mesa, o el cubo se movió durante la medida"
                       % (escala_x, escala_y))
    return True, "%.2f px/mm" % ((escala_x + escala_y) / 2)


def desplazamiento_cubo(c: Sequence[float], c_ref: Sequence[float], J: Matriz,
                        s: Optional[Sequence[float]] = None) -> Punto:
    """δ = s − J⁻¹ (c − c_ref), en mm."""
    (i11, i12), (i21, i22) = inversa(J)
    du, dv = c[0] - c_ref[0], c[1] - c_ref[1]
    sx, sy = (s[0], s[1]) if s is not None else (0.0, 0.0)
    return sx - (i11 * du + i12 * dv), sy - (i21 * du + i22 * dv)


def pixel_esperado(delta: Sequence[float], c_ref: Sequence[float], J: Matriz,
                   s: Optional[Sequence[float]] = None) -> Punto:
    """Inverso de desplazamiento_cubo: dónde debería verse un cubo desplazado δ."""
    sx, sy = (s[0], s[1]) if s is not None else (0.0, 0.0)
    rx, ry = sx - delta[0], sy - delta[1]
    return (c_ref[0] + J[0][0] * rx + J[0][1] * ry, c_ref[1] + J[1][0] * rx + J[1][1] * ry)
