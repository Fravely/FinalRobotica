#!/usr/bin/env python3
"""Mide cambios repetidos y los compara con las metas (tarea A3).

    python3 medir_cambios.py --estacion 2 --brazo real --salida e2.csv
    python3 medir_cambios.py --estacion 2 --auto          # simulado, solo prueba el programa

Metas: >= 90 % con pieza correcta (3 pts; >= 75 %: 2; >= 50 %: 1) y cambio <= 5,8 s
(meta propia). Los puntos son la estimación del equipo, no la rúbrica oficial.
"""

from __future__ import annotations

import argparse
import csv
import random
import statistics

import _rutas  # noqa: F401
from app_equipo.estrategia import PIEZA_ENTRADA, Estrategia
from app_equipo.interfaz import PoseDock
from fabrica import cargar_config, crear_brazo, opciones_brazo

META_S = 5.8
COLUMNAS = ["n", "estacion", "dx", "dy", "dth", "ok_codigo", "pieza_correcta", "t_cambio",
            "error"]


def puntos_estacion(porcentaje: float) -> int:
    return 3 if porcentaje >= 90 else 2 if porcentaje >= 75 else 1 if porcentaje >= 50 else 0


def resumen(filas) -> dict:
    correctas = sum(1 for f in filas if f["pieza_correcta"])
    porcentaje = 100.0 * correctas / len(filas) if filas else 0.0
    tiempos = [f["t_cambio"] for f in filas if f["ok_codigo"]]
    return {
        "cambios": len(filas),
        "correctas_pct": porcentaje,
        "puntos_estimados": puntos_estacion(porcentaje),
        "t_mediana_s": statistics.median(tiempos) if tiempos else None,
        "t_max_s": max(tiempos) if tiempos else None,
        "sobre_la_meta": sum(1 for t in tiempos if t > META_S),
    }


def medir(estrategia, brazo, repeticiones: int, auto: bool, pedir=input) -> list:
    estacion = estrategia.estacion
    filas = []
    for n in range(1, repeticiones + 1):
        if auto:
            pose = PoseDock(random.uniform(-0.028, 0.028), random.uniform(-0.028, 0.028),
                            random.uniform(-6, 6))
        else:
            texto = pedir("[%d] Prepare la mesa. Pose real 'dx dy dth' (m m grados) [0 0 0]: "
                          % n).split()
            pose = PoseDock(*(float(v) for v in texto)) if texto else PoseDock(0.0, 0.0, 0.0)
        error, ok, t = "", False, 0.0
        try:
            r = estrategia.cambiar(pose, PIEZA_ENTRADA[estacion])
            ok, t, error = r.ok, r.t_cambio, r.error or ""
        except KeyboardInterrupt:
            brazo.congelar()
            raise
        except Exception as fallo:
            brazo.congelar()
            error = "%s: %s" % (type(fallo).__name__, fallo)
            print("FALLA:", error)
            if not auto:
                pedir("Revise la mesa y pulse Enter para rearmar... ")
            brazo.rearmar()
        correcta = ok if auto else ok and pedir("¿Pieza correcta y bien puesta? (s/n): "
                                                ).strip().lower() == "s"
        filas.append({"n": n, "estacion": estacion, "dx": round(pose.dx, 4),
                      "dy": round(pose.dy, 4), "dth": round(pose.dth, 2), "ok_codigo": ok,
                      "pieza_correcta": correcta, "t_cambio": round(t, 3), "error": error})
    return filas


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Medir cambios de pieza")
    opciones_brazo(p)
    p.add_argument("--repeticiones", type=int, default=20)
    p.add_argument("--salida", default="medicion.csv")
    p.add_argument("--auto", action="store_true", help="sin preguntas; solo brazo simulado")
    args = p.parse_args(argv)
    if args.auto and args.brazo != "simulado":
        raise SystemExit("--auto solo sirve con el brazo simulado")
    config = cargar_config(args)
    brazo = crear_brazo(args, config)
    filas = medir(Estrategia(brazo, args.estacion, config), brazo, args.repeticiones, args.auto)
    with open(args.salida, "w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, COLUMNAS)
        escritor.writeheader()
        escritor.writerows(filas)
    for clave, valor in resumen(filas).items():
        print("%-18s %s" % (clave, valor))
    if args.brazo == "simulado":
        print("SIMULADO: estos tiempos y porcentajes no dicen nada del robot real.")


if __name__ == "__main__":
    main()
