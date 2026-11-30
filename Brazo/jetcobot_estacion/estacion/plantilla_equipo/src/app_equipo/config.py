"""Lectura y validación de poses.yaml."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

import yaml

from .geometria_pit import MarcoDock
from .interfaz import Destino

PUNTOS_REQUERIDOS = (
    "carrito",
    "almacen_A",
    "almacen_B",
    "almacen_C",
    "deposito_A",
    "deposito_B",
    "deposito_C",
)


class ErrorConfig(Exception):
    pass


@dataclass(frozen=True)
class ZonaSegura:
    radio_min_mm: float
    radio_max_mm: float
    z_min_mm: float
    z_max_mm: float

    def problema(self, coords) -> Optional[str]:
        radio, z = math.hypot(coords[0], coords[1]), coords[2]
        if not self.radio_min_mm <= radio <= self.radio_max_mm:
            return "radio %.0f mm fuera de [%.0f, %.0f]" % (
                radio, self.radio_min_mm, self.radio_max_mm)
        if not self.z_min_mm <= z <= self.z_max_mm:
            return "altura %.0f mm fuera de [%.0f, %.0f]" % (z, self.z_min_mm, self.z_max_mm)
        return None


@dataclass(frozen=True)
class Config:
    calibrado: bool
    estacion: Optional[int]
    velocidad_viaje: int
    velocidad_aproximacion: int
    altura_aproximacion_mm: float
    max_posicion_m: float
    max_angulo_deg: float
    zona: ZonaSegura
    pinza_velocidad: int
    pinza_espera_s: float
    pinza_umbral_vacio: Optional[int]
    marco: MarcoDock
    reposo: Destino
    puntos: Dict[str, Tuple[float, ...]]


def _seis(valor: Any, nombre: str) -> Tuple[float, ...]:
    if not isinstance(valor, (list, tuple)) or len(valor) != 6:
        raise ErrorConfig("%s debe tener 6 números" % nombre)
    try:
        numeros = tuple(float(v) for v in valor)
    except (TypeError, ValueError):
        raise ErrorConfig("%s debe tener 6 números" % nombre) from None
    if not all(math.isfinite(v) for v in numeros):
        raise ErrorConfig("%s tiene valores no finitos" % nombre)
    return numeros


def _velocidad(valor: Any, nombre: str) -> int:
    v = int(valor)
    if not 1 <= v <= 100:
        raise ErrorConfig("%s debe estar entre 1 y 100" % nombre)
    return v


def ruta_poses(estacion: Optional[int] = None) -> Path:
    """GRANPRIX_POSES, si no poses_E<n>.yaml (una mesa distinta por estación), si no poses.yaml."""
    if os.environ.get("GRANPRIX_POSES"):
        return Path(os.environ["GRANPRIX_POSES"])
    aqui = Path(__file__).resolve().parent
    if estacion is not None and (aqui / ("poses_E%d.yaml" % estacion)).exists():
        return aqui / ("poses_E%d.yaml" % estacion)
    return aqui / "poses.yaml"


def cargar(ruta: Union[str, Path]) -> Config:
    try:
        with open(str(ruta), encoding="utf-8") as archivo:
            d = yaml.safe_load(archivo)
        faltan = [n for n in PUNTOS_REQUERIDOS if n not in d["puntos"]]
        if faltan:
            raise ErrorConfig("faltan puntos: %s" % ", ".join(faltan))
        marco, zona, pinza = d["marco_dock"], d["zona_segura"], d["pinza"]
        signo = int(marco.get("signo_giro", 1))
        if signo not in (1, -1):
            raise ErrorConfig("signo_giro debe ser 1 o -1")
        if not isinstance(d["calibrado"], bool):
            raise ErrorConfig("calibrado debe ser true o false")
        (tipo, valores), = d["reposo"].items()
        umbral = pinza.get("umbral_vacio")
        return Config(
            calibrado=d["calibrado"],
            estacion=None if d.get("estacion") is None else int(d["estacion"]),
            velocidad_viaje=_velocidad(d["velocidad"]["viaje"], "velocidad.viaje"),
            velocidad_aproximacion=_velocidad(
                d["velocidad"]["aproximacion"], "velocidad.aproximacion"),
            altura_aproximacion_mm=float(d["altura_aproximacion_mm"]),
            max_posicion_m=float(d["tolerancia"]["posicion_m"]),
            max_angulo_deg=float(d["tolerancia"]["angulo_deg"]),
            zona=ZonaSegura(
                float(zona["radio_min_mm"]), float(zona["radio_max_mm"]),
                float(zona["z_min_mm"]), float(zona["z_max_mm"])),
            pinza_velocidad=_velocidad(pinza["velocidad"], "pinza.velocidad"),
            pinza_espera_s=float(pinza["espera_s"]),
            pinza_umbral_vacio=None if umbral is None else int(umbral),
            marco=MarcoDock(
                float(marco["origen_mm"][0]), float(marco["origen_mm"][1]),
                float(marco["rumbo_deg"]), signo),
            reposo=Destino(str(tipo), _seis(valores, "reposo")),
            puntos={n: _seis(v, n) for n, v in d["puntos"].items()},
        )
    except ErrorConfig:
        raise
    except (OSError, KeyError, TypeError, ValueError, IndexError, AttributeError,
            yaml.YAMLError) as error:
        raise ErrorConfig("no se pudo leer %s: %r" % (ruta, error)) from error
