#!/usr/bin/env python3
"""Calcula `marco_dock` a partir de puntos medidos en la base del brazo, en mm (tarea A4).

    python3 calibrar_dock.py --origen 200 5 --hacia-tag 260 5 --izquierda 200 65

Con el carrito en su pose ideal, lleve la punta de la pinza (ver ensenar_poses.py o
diagnostico.py para leer x, y):
    --origen     punto de referencia del carrito (el mismo que usa para medir dx, dy)
    --hacia-tag  otro punto de su eje central, en dirección al tag
    --izquierda  un punto a la izquierda del carrito (opcional, comprueba la convención)
"""

from __future__ import annotations

import argparse

import _rutas  # noqa: F401
from app_equipo.geometria_pit import base_a_dock, calibrar_marco


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Calibrar el marco del dock")
    p.add_argument("--origen", nargs=2, type=float, required=True, metavar=("X", "Y"))
    p.add_argument("--hacia-tag", nargs=2, type=float, required=True, metavar=("X", "Y"))
    p.add_argument("--izquierda", nargs=2, type=float, metavar=("X", "Y"))
    args = p.parse_args(argv)
    marco = calibrar_marco(args.origen, args.hacia_tag)
    print("marco_dock:")
    print("  origen_mm: [%.1f, %.1f]" % (marco.origen_x_mm, marco.origen_y_mm))
    print("  rumbo_deg: %.2f" % marco.rumbo_deg)
    print("  signo_giro: 1")
    if args.izquierda and base_a_dock(*args.izquierda, marco=marco)[1] <= 0:
        print("ERROR: el punto 'izquierda' queda a la derecha. Revise las medidas.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
