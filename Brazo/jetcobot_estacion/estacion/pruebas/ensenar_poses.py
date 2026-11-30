#!/usr/bin/env python3
"""Enseña las posiciones moviendo el brazo a mano y las guarda en un YAML (tarea A4).

    python3 ensenar_poses.py --salida poses_nuevo.yaml
    python3 ensenar_poses.py --base poses_nuevo.yaml --salida poses_2.yaml --puntos carrito

SE SUELTA EL TORQUE: sostenga el brazo. Para el punto "carrito", el carrito debe estar en
su pose ideal (dx = dy = dth = 0). El archivo queda con calibrado: false hasta que usted
pruebe los puntos y lo cambie a mano.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import _rutas  # noqa: F401
import yaml
from app_equipo.config import PUNTOS_REQUERIDOS, ruta_poses
from brazo_pymycobot import BrazoPyMyCobot
from fabrica import opciones_serie


def leer_seis(brazo, clave: str, intentos: int = 10):
    for _ in range(intentos):
        valor = brazo.leer_estado()[clave]
        if isinstance(valor, list) and len(valor) == 6:
            return [round(float(v), 2) for v in valor]
        time.sleep(0.1)
    raise RuntimeError("el brazo no devolvió %s válidos" % clave)


def ensenar(brazo, datos: dict, puntos, pedir=input, guardar=lambda d: None) -> dict:
    datos["calibrado"] = False
    for nombre in puntos:
        if pedir("Lleve el brazo a '%s' y pulse Enter (s = saltar): " % nombre) == "s":
            continue
        if nombre == "reposo":
            datos["reposo"] = {"angulos": leer_seis(brazo, "angulos")}
        else:
            datos["puntos"][nombre] = leer_seis(brazo, "coordenadas")
        guardar(datos)  # se guarda punto a punto
        print("  guardado")
    return datos


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Enseñar posiciones")
    opciones_serie(p)
    p.add_argument("--base", default=str(ruta_poses()), help="YAML de partida")
    p.add_argument("--salida", default="poses_nuevo.yaml")
    p.add_argument("--puntos", nargs="+", choices=("reposo",) + PUNTOS_REQUERIDOS,
                   default=("reposo",) + PUNTOS_REQUERIDOS)
    args = p.parse_args(argv)
    if Path(args.salida).exists():
        raise SystemExit("%s ya existe: elija otro nombre" % args.salida)
    datos = yaml.safe_load(Path(args.base).read_text(encoding="utf-8"))

    def guardar(d: dict) -> None:
        Path(args.salida).write_text(
            yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")

    brazo = BrazoPyMyCobot(args.puerto_serie, args.baudios)
    if input("SOSTENGA EL BRAZO. Escriba SI para soltar el torque: ") != "SI":
        raise SystemExit("cancelado")
    brazo.soltar_torque()
    try:
        ensenar(brazo, datos, args.puntos, guardar=guardar)
    finally:
        input("Sostenga el brazo y pulse Enter para volver a activar el torque... ")
        brazo.rearmar()
    print("Archivo escrito en %s" % args.salida)


if __name__ == "__main__":
    main()
