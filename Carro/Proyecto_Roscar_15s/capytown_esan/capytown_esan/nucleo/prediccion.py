"""prediccion.json (la predicción firmada): estado para el tablero y firma.

[ADAPTAR] El curso todavía no definió cómo se firma la predicción. Aquí "firmada" quiere decir
que el JSON trae `firma` con el sha256 del resto del contenido (claves ordenadas), el equipo y la
fecha: si alguien cambia un número después de firmar, el tablero lo muestra como «alterada».
Los campos de la predicción son los que lee analizar_tanda: reintentos, t_vuelta_s,
fuera_tolerancia_pct (pueden faltar).

    python3 -m capytown_esan.nucleo.prediccion firmar /root/yahboomcar_ws/prediccion.json --equipo 20
    python3 -m capytown_esan.nucleo.prediccion ver /root/yahboomcar_ws/prediccion.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time

_cache: dict = {}


def _canonico(d: dict) -> bytes:
    resto = {k: v for k, v in d.items() if k != "firma"}
    return json.dumps(resto, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def estado(ruta: str | None) -> dict:
    """{'estado': firmada | sin_firma | alterada | invalida | falta, 'archivo', 'detalle', ...}."""
    if not ruta or not os.path.exists(ruta):
        return {"estado": "falta", "archivo": ruta, "detalle": "no existe"}
    try:
        mt = os.path.getmtime(ruta)
    except OSError as e:
        return {"estado": "falta", "archivo": ruta, "detalle": str(e)}
    c = _cache.get(ruta)
    if c and c[0] == mt:
        return c[1]
    try:
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("no es un objeto JSON")
    except (OSError, ValueError) as e:
        r = {"estado": "invalida", "archivo": ruta, "detalle": str(e)}
    else:
        firma = d.get("firma")
        if not isinstance(firma, dict) or "sha256" not in firma:
            r = {"estado": "sin_firma", "archivo": ruta, "detalle": "sin campo firma.sha256"}
        else:
            ok = firma["sha256"] == hashlib.sha256(_canonico(d)).hexdigest()
            r = {"estado": "firmada" if ok else "alterada", "archivo": ruta,
                 "equipo": firma.get("equipo"), "fecha": firma.get("fecha"),
                 "detalle": "sha256 verificado" if ok else "el contenido cambió después de firmar"}
    _cache[ruta] = (mt, r)
    return r


def firmar(ruta: str, equipo: int, autor: str | None = None) -> dict:
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    d.pop("firma", None)
    d["firma"] = {"equipo": int(equipo), "autor": autor, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "sha256": hashlib.sha256(_canonico(d)).hexdigest()}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    _cache.pop(ruta, None)
    return d["firma"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("firmar")
    f.add_argument("ruta")
    f.add_argument("--equipo", type=int, required=True)
    f.add_argument("--autor", default=None)
    v = sub.add_parser("ver")
    v.add_argument("ruta")
    a = ap.parse_args()
    if a.cmd == "firmar":
        print(json.dumps(firmar(a.ruta, a.equipo, a.autor), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(estado(a.ruta), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
