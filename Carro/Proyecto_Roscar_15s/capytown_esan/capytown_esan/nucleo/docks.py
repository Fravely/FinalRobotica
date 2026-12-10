"""Lectura de dock_frames.yaml: posición oficial de los 4 docks.

[ADAPTAR] El curso todavía no publicó el formato de `docks/dock_frames.yaml` (no venía en lo
que recibimos). Este lector acepta las formas más probables y falla con un mensaje claro si no
reconoce el archivo; en ese caso el carrito sigue con los `docks:` de carrera.yaml y el tablero
lo muestra. Cuando llegue el archivo oficial, revisen `_dock_de` (nombres de campos), las
unidades y, sobre todo, la convención del ángulo: aquí `rumbo` es hacia dónde mira el carrito al
llegar (hacia el tag), como en carrera.yaml.

Formas aceptadas (las unidades se leen de `unidades`/`units`; si falta y algún valor pasa de
10, se asume cm):

    unidades: cm
    docks:
      D1: {x: 40, y: 40, rumbo_deg: -90, tag_id: 1, tag_distancia: 40}
      D2: {x: 240, y: 40, yaw_deg: 0}
    ---
    docks: [{numero: 1, x: 0.40, y: 0.40, yaw: -1.5708}, ...]          # yaw en radianes
    ---
    E1: {position: {x: 0.4, y: 0.4}, orientation: {z: -0.7071, w: 0.7071}}
    ---
    frames: [{id: D1, pose: [0.40, 0.40, -90]}, ...]                    # [x, y, ángulo]
"""
from __future__ import annotations

import math
import re

RUMBO_RETO = {1: -90.0, 2: 0.0, 3: 90.0, 4: 180.0}
_CONTENEDORES = ("docks", "dock_frames", "frames", "estaciones", "stations")
_GRADOS = ("rumbo_deg", "yaw_deg", "theta_deg", "heading_deg", "angulo_deg", "orientacion_deg")
_RADIANES = ("rumbo", "yaw", "theta", "heading", "angulo")


class ErrorDocks(ValueError):
    pass


def _numero(clave, valor) -> int | None:
    for c in (valor.get("numero"), valor.get("estacion"), valor.get("dock"), valor.get("id"),
              valor.get("name"), clave):
        if c is None:
            continue
        m = re.search(r"([1-4])\s*$", str(c))
        if m:
            return int(m.group(1))
    return None


def _xy(v: dict):
    if "x" in v and "y" in v:
        return float(v["x"]), float(v["y"])
    for k in ("position", "posicion", "pos", "xy", "pose"):
        p = v.get(k)
        if isinstance(p, dict) and "x" in p and "y" in p:
            return float(p["x"]), float(p["y"])
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            return float(p[0]), float(p[1])
    raise ErrorDocks("un dock no tiene x, y (ni position/pose)")


def _angulo_deg(v: dict, n: int) -> tuple[float, bool]:
    """(rumbo en grados, si vino en el archivo)."""
    for k in _GRADOS:
        if k in v:
            return float(v[k]), True
    for k in _RADIANES:
        if k in v and isinstance(v[k], (int, float)):
            a = float(v[k])
            return (a if abs(a) > 2 * math.pi + 0.1 else math.degrees(a)), True
    for k in ("orientation", "orientacion", "quaternion", "q"):
        q = v.get(k)
        if isinstance(q, dict) and "z" in q and "w" in q:
            return math.degrees(2.0 * math.atan2(float(q["z"]), float(q["w"]))), True
    p = v.get("pose")
    if isinstance(p, (list, tuple)) and len(p) >= 3:
        a = float(p[2])
        return (a if abs(a) > 2 * math.pi + 0.1 else math.degrees(a)), True
    return RUMBO_RETO[n], False


def _dock_de(clave, v) -> dict:
    if not isinstance(v, dict):
        raise ErrorDocks(f"el dock {clave!r} no es un diccionario")
    n = _numero(clave, v)
    if n is None:
        raise ErrorDocks(f"no se sabe qué dock es {clave!r} (se esperaba D1..D4 o E1..E4)")
    x, y = _xy(v)
    ang, del_archivo = _angulo_deg(v, n)
    d = {"numero": n, "x": x, "y": y, "rumbo_deg": ang, "_rumbo_archivo": del_archivo,
         "tag_id": int(v.get("tag_id", v.get("tag", v.get("apriltag", n))))}
    for k in ("tag_distancia", "tag_distance", "distancia_tag", "tag_dist"):
        if k in v:
            d["tag_distancia"] = float(v[k])
            break
    if "tag_lateral" in v:
        d["tag_lateral"] = float(v["tag_lateral"])
    return d


def interpretar(datos) -> list[dict]:
    """Lista de docks en el formato de carrera.yaml (metros y grados)."""
    unidades = None
    cont = datos
    if isinstance(datos, dict):
        unidades = datos.get("unidades", datos.get("units", datos.get("unit")))
        for k in _CONTENEDORES:
            if k in datos:
                cont = datos[k]
                break
        if isinstance(cont, dict):
            unidades = cont.get("unidades", cont.get("units", unidades))
    if isinstance(cont, dict):
        pares = [(k, v) for k, v in cont.items() if k not in ("unidades", "units", "unit", "frame_id")]
    elif isinstance(cont, list):
        pares = [(None, v) for v in cont]
    else:
        raise ErrorDocks("formato no reconocido (se esperaba un diccionario o una lista de docks)")
    docks = [_dock_de(k, v) for k, v in pares if isinstance(v, (dict,)) or k is None]
    if sorted(d["numero"] for d in docks) != [1, 2, 3, 4]:
        raise ErrorDocks(f"se esperaban los docks 1 a 4 (hay {sorted(d['numero'] for d in docks)})")
    u = str(unidades).strip().lower() if unidades else None
    if u is None:
        u = "cm" if max(max(abs(d["x"]), abs(d["y"])) for d in docks) > 10.0 else "m"
    escala = {"m": 1.0, "cm": 0.01, "mm": 0.001}.get(u)
    if escala is None:
        raise ErrorDocks(f"unidades desconocidas: {unidades!r} (m, cm o mm)")
    for d in docks:
        d["x"] *= escala
        d["y"] *= escala
        if "tag_distancia" in d:
            d["tag_distancia"] *= escala
        if "tag_lateral" in d:
            d["tag_lateral"] *= escala
        d.setdefault("tag_distancia", 0.40)
    return sorted(docks, key=lambda d: d["numero"])


def leer_dock_frames(ruta: str) -> list[dict]:
    import os
    if not os.path.exists(ruta):
        raise ErrorDocks(f"no existe {ruta}")
    import yaml
    with open(ruta, encoding="utf-8") as f:
        datos = yaml.safe_load(f)
    docks = interpretar(datos)
    for d in docks:
        d.pop("_rumbo_archivo", None)
    return docks
