"""Opciones comunes y creación del brazo (simulado o real)."""

from __future__ import annotations

import argparse

import _rutas  # noqa: F401
from app_equipo.brazo_simulado import BrazoSimulado
from app_equipo.config import Config, cargar, ruta_poses
from brazo_pymycobot import BAUDIOS, PUERTO, BrazoPyMyCobot


def opciones_serie(p: argparse.ArgumentParser) -> None:
    p.add_argument("--puerto-serie", default=PUERTO)
    p.add_argument("--baudios", type=int, default=BAUDIOS)


def opciones_brazo(p: argparse.ArgumentParser) -> None:
    p.add_argument("--estacion", type=int, choices=[1, 2, 3, 4], required=True)
    p.add_argument("--brazo", choices=["simulado", "real"], default="simulado")
    p.add_argument("--poses", help="ruta a poses.yaml")
    opciones_serie(p)


def cargar_config(args) -> Config:
    return cargar(args.poses or ruta_poses(args.estacion))


def crear_brazo(args, config: Config):
    if args.brazo == "simulado":
        return BrazoSimulado(duracion_movimiento_s=0.25)
    if not config.calibrado:
        raise SystemExit("poses.yaml tiene calibrado: false. No se mueve el brazo real.")
    return BrazoPyMyCobot(
        args.puerto_serie, args.baudios, pinza_velocidad=config.pinza_velocidad,
        pinza_espera_s=config.pinza_espera_s, umbral_vacio=config.pinza_umbral_vacio)
