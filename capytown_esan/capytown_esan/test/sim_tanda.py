"""Tanda completa simulada en tiempo acelerado, sin ROS ni red: el Piloto real contra un
carrito con errores de escala y ruido, un tag con ruido y 4 estaciones.

    python3 test/sim_tanda.py --semillas 20

Modelo del carrito (mismo espíritu que el simulador del reto):
  * La velocidad real sigue a la comandada con un retardo de primer orden (tau), así que
    frena un poco pasado.
  * La odometría ve el movimiento real dividido por la escala real (kd, ka) con ruido
    multiplicativo por primitiva (sdd, sth).
  * En las rectas hay una deriva de rumbo que la odometría no ve (sdh).
  * El tag da (fx, fy, dth) del centro del tag en el marco base con ruido por imagen.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from capytown_esan.nucleo import config as CF  # noqa: E402
from capytown_esan.nucleo import contrato as C  # noqa: E402
from capytown_esan.nucleo.piloto import Piloto, Salida, EN_PIT  # noqa: E402

from capytown_esan.nucleo.simulacion import Mundo, VERDAD  # noqa: E402

VERDAD = dict(VERDAD, t_cambio=5.8, p_falla_estacion=0.0)


class SalidaSim(Salida):
    def __init__(self):
        self.mqtt_out = []
        self.filas = {}
        self.logs = []
        self.resets = 0

    def mqtt(self, topico, dic, qos=1, retain=False):
        self.mqtt_out.append((topico, dic))

    def fila(self, archivo, dic):
        self.filas.setdefault(archivo, []).append(dic)

    def log(self, texto, nivel="info"):
        self.logs.append((nivel, texto))

    def pose_reset(self, mo):
        self.resets += 1


def correr(semilla=1, extra=None, verdad=None, t_max=900.0, dt=0.02, detalle=False):
    rng = random.Random(semilla)
    cfg, _ = CF.cargar(None, extra=extra or {}, entorno=False)
    ver = dict(VERDAD, **(verdad or {}))
    sal = SalidaSim()
    reloj = [1.7e9]
    pil = Piloto(cfg, sal, pared=lambda: reloj[0])
    mundo = Mundo.en_dock(cfg.docks[1], ver, rng)
    t = 0.0
    t_odom = t_cam = 0.0
    agenda = []          # (t, topico, dato) mensajes de estaciones por llegar
    visto = 0
    pil.actualizar_odom(t, 0, 0, 0)
    pil.paso(t)
    pil.accion("iniciar")
    v = w = 0.0
    while t < t_max:
        t += dt
        reloj[0] += dt
        mundo.paso(dt, v, w)
        if t - t_odom >= 0.09:
            t_odom = t
            o = mundo.odom
            pil.actualizar_odom(t, o.x, o.y, o.th, mundo.vr, mundo.wr)
        if t - t_cam >= 1 / 15 and (pil.estado in EN_PIT or pil.estado == "NAVEGANDO"):
            t_cam = t
            ob = mundo.obs(cfg.docks[pil.estacion])
            if ob is not None:
                pil.muestra_tag(t, pil.estacion, ob)
        for topico, dic in sal.mqtt_out[visto:]:
            if topico.endswith("/solicitud"):
                n = int(topico.split("/")[2])
                agenda.append((t + 0.3, C.t_estacion(n, "estado"), {"estado": "CAMBIANDO"}))
                ok = rng.random() >= ver["p_falla_estacion"]
                tc = ver["t_cambio"] + rng.uniform(-0.5, 0.5)
                agenda.append((t + tc, C.t_estacion(n, "resultado"),
                               {"v": 1, "ts": reloj[0], "equipo": cfg.equipo, "ok": ok,
                                "pieza_dejo": cfg.estaciones.piezas[n][1], "t_cambio": tc}))
        visto = len(sal.mqtt_out)
        agenda.sort(key=lambda x: x[0])
        while agenda and agenda[0][0] <= t:
            _, topico, dato = agenda.pop(0)
            pil.mqtt_entrante(topico, dato)
        v, w = pil.paso(t)
        if pil.estado in ("FIN", "FALLA"):
            break
    pits = sal.filas.get("pits", [])
    vueltas = sal.filas.get("vueltas", [])
    res = {
        "semilla": semilla, "estado": pil.estado, "falla": pil.falla, "t": round(t, 1),
        "vueltas": len(vueltas), "validas": sum(int(x["valida"]) for x in vueltas),
        "t_vuelta": [x["tiempo"] for x in vueltas],
        "pits": len(pits), "reintentos": sum(p["reintentos"] for p in pits),
        "fuera_antes": sum(1 for p in pits if p["err_pos_antes_cm"] > 4 or p["err_ang_antes_deg"] > 6),
        "mejora": sum(1 for p in pits if (p["err_pos_despues_cm"] < p["err_pos_antes_cm"])),
        "t_pit_max": max((p["t_pit"] for p in pits), default=0),
        "cd": pil.esc.cd, "ca": pil.esc.ca, "resets": sal.resets,
        "err_real_salida_cm": [], "mensajes": len(sal.mqtt_out),
    }
    if detalle:
        res["pits_detalle"] = pits
        res["logs"] = sal.logs
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--semillas", type=int, default=10)
    ap.add_argument("--estrategia", default="recal")
    a = ap.parse_args()
    rs = [correr(s, {"estrategia": a.estrategia}) for s in range(1, a.semillas + 1)]
    for r in rs:
        print(json.dumps({k: v for k, v in r.items() if k not in ("err_real_salida_cm",)}))
    fin = [r for r in rs if r["estado"] == "FIN"]
    print(f"\n{len(fin)}/{len(rs)} terminaron las 4 vueltas; "
          f"reintentos medios {statistics.mean(r['reintentos'] for r in rs):.2f}; "
          f"llegadas fuera {statistics.mean(r['fuera_antes'] / max(1, r['pits']) for r in rs) * 100:.0f} %")


if __name__ == "__main__":
    main()
