#!/usr/bin/env python3
"""Lee ángulos, coordenadas, pinza y encendido SIN mover el brazo (tarea A4).

    python3 diagnostico.py --puerto-serie /dev/ttyUSB0 --baudios 1000000
"""

from __future__ import annotations

import argparse

from brazo_pymycobot import BrazoPyMyCobot
from fabrica import opciones_serie


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Diagnóstico sin movimiento")
    opciones_serie(p)
    args = p.parse_args(argv)
    estado = BrazoPyMyCobot(args.puerto_serie, args.baudios).leer_estado()
    for nombre, valor in estado.items():
        print("%-12s %r" % (nombre, valor))
    bien = isinstance(estado["angulos"], list) and len(estado["angulos"]) == 6
    print("Comunicación correcta." if bien
          else "Sin respuesta válida: revise puerto, velocidad serie y permisos.")
    return 0 if bien else 1


if __name__ == "__main__":
    raise SystemExit(main())
