"""Tanda completa simulada en tiempo acelerado, sin ROS ni red: el Piloto real contra un
carrito con errores de escala y ruido, un tag con ruido y 4 estaciones.

    python3 test/sim_tanda.py --semillas 50                       # OFICIAL MQTT (por defecto)
    python3 test/sim_tanda.py --semillas 10 --modo-espera temporizador --t-temporizador 20
    python3 test/sim_tanda.py --semillas 10 --rechazos-por-pit 1 --motivo "pose fuera de tolerancia"

El resumen final muestra las metas del pit: t_pit ≤ 10 s y ≥ 70 % de paradas con menos error
después que antes (la misma cuenta que analizar_tanda y la rúbrica).

Modelo del carrito (mismo espíritu que el simulador del reto):
  * La velocidad real sigue a la comandada con un retardo de primer orden (tau), así que
    frena un poco pasado.
  * La odometría ve el movimiento real dividido por la escala real (kd, ka) con ruido
    multiplicativo por primitiva (sdd, sth).
  * En las rectas hay una deriva de rumbo que la odometría no ve (sdh).
  * El tag da (fx, fy, dth) del centro del tag en el marco base con ruido por imagen.

Estaciones: ante una solicitud pasan a CAMBIANDO y responden ok=true a los ~5,8 s. Con
`rechazos_por_pit` (o `p_rechazo`) responden ok=false con `motivo` sin hacer el cambio, como la
estación del JetCobot; `p_falla_estacion` imita al simulador del curso (ok=false sin motivo).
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

VERDAD = dict(VERDAD, t_cambio=5.8, p_falla_estacion=0.0, falla_con_reintento=False,
              rechazos_por_pit=0, p_rechazo=0.0, motivo_rechazo="pose fuera de tolerancia",
              rechazo_solo_en=None)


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


def correr(semilla=1, extra=None, verdad=None, t_max=900.0, dt=0.02, detalle=False, al_paso=None):
    rng = random.Random(semilla)
    cfg, _ = CF.cargar(None, extra=extra or {}, entorno=False)
    ver = dict(VERDAD, **(verdad or {}))
    sal = SalidaSim()
    reloj = [1.7e9]
    pil = Piloto(cfg, sal, pared=lambda: reloj[0])
    mundo = Mundo.en_dock(cfg.docks[cfg.estacion_inicial], ver, rng)
    t = 0.0
    t_odom = t_cam = 0.0
    agenda = []          # (t, topico, dato) mensajes de estaciones por llegar
    visto = 0
    pedidos = {}         # (vuelta, dock) -> solicitudes recibidas en ese pit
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
                clave = (dic.get("vuelta"), n)
                pedidos[clave] = pedidos.get(clave, 0) + 1
                aplica = ver["rechazo_solo_en"] is None or tuple(ver["rechazo_solo_en"]) == clave
                # (sin rechazos configurados no se toca el generador: mismas tandas que antes)
                if aplica and (pedidos[clave] <= ver["rechazos_por_pit"]
                               or (ver["p_rechazo"] > 0 and rng.random() < ver["p_rechazo"])):
                    agenda.append((t + 0.3, C.t_estacion(n, "resultado"),
                                   {"v": 1, "ts": reloj[0], "equipo": cfg.equipo, "id": dic.get("id"),
                                    "ok": False, "motivo": ver["motivo_rechazo"], "pieza_dejo": None,
                                    "t_cambio": 0.0}))
                    continue
                agenda.append((t + 0.3, C.t_estacion(n, "estado"), {"estado": "CAMBIANDO"}))
                ok = rng.random() >= ver["p_falla_estacion"]
                tc = ver["t_cambio"] + rng.uniform(-0.5, 0.5)
                agenda.append((t + tc, C.t_estacion(n, "resultado"),
                               {"v": 1, "ts": reloj[0], "equipo": cfg.equipo, "ok": ok,
                                "pieza_dejo": cfg.estaciones.piezas[n][1], "t_cambio": tc}))
                if not ok and ver["falla_con_reintento"]:   # como estacion_simulada --p-falla
                    agenda.append((t + tc + 1.0, C.t_estacion(n, "resultado"),
                                   {"v": 1, "ts": reloj[0], "equipo": cfg.equipo, "ok": True,
                                    "pieza_dejo": cfg.estaciones.piezas[n][1], "t_cambio": tc + 1.0}))
        visto = len(sal.mqtt_out)
        agenda.sort(key=lambda x: x[0])
        while agenda and agenda[0][0] <= t:
            _, topico, dato = agenda.pop(0)
            pil.mqtt_entrante(topico, dato)
        v, w = pil.paso(t)
        if al_paso is not None:
            al_paso(t, pil)
        if pil.estado in ("FIN", "FALLA"):
            break
    pits = sal.filas.get("pits", [])
    vueltas = sal.filas.get("vueltas", [])
    # misma cuenta que analizar_tanda: sobre todas las paradas (una saltada no mejora)
    medidos = pits
    mejoran = sum(1 for p in pits if p["err_pos_despues_cm"] != "" and p["err_pos_antes_cm"] != ""
                  and p["err_pos_despues_cm"] < p["err_pos_antes_cm"])
    res = {
        "semilla": semilla, "estado": pil.estado, "falla": pil.falla, "t": round(t, 1),
        "vueltas": len(vueltas), "validas": sum(int(x["valida"]) for x in vueltas),
        "t_vuelta": [x["tiempo"] for x in vueltas],
        "pits": len(pits), "reintentos": sum(p["reintentos"] for p in pits),
        "rechazos": sum(int(p.get("rechazos", 0)) for p in pits),
        "fuera_antes": sum(1 for p in pits if p["err_pos_antes_cm"] != ""
                           and (p["err_pos_antes_cm"] > 4 or p["err_ang_antes_deg"] > 6)),
        "mejora": mejoran, "pits_medidos": len(medidos),
        "mejora_pct": round(100.0 * mejoran / len(medidos), 1) if medidos else None,
        "t_pit_max": max((p["t_pit"] for p in pits), default=0),
        "pits_largos": sum(1 for p in pits if p["t_pit"] > 10.0),
        "cd": pil.esc.cd, "ca": pil.esc.ca, "resets": sal.resets,
        "err_real_salida_cm": [], "mensajes": len(sal.mqtt_out),
    }
    if detalle:
        res["pits_detalle"] = pits
        res["logs"] = sal.logs
        res["piloto"] = pil
        res["mqtt"] = sal.mqtt_out
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--semillas", type=int, default=10)
    ap.add_argument("--estrategia", default="recal")
    ap.add_argument("--modo-espera", default="mqtt", choices=("mqtt", "temporizador", "local"))
    ap.add_argument("--t-temporizador", type=float, default=20.0)
    ap.add_argument("--estacion-inicial", type=int, default=1, choices=(1, 2, 3, 4))
    ap.add_argument("--sentido", default="antihorario", choices=("antihorario", "horario"),
                    help="giros a la izquierda (docks del reto) o a la derecha (pista reflejada)")
    ap.add_argument("--cam-yaw", type=float, default=0.0, help="cámara girada en su soporte [°] (verdad)")
    ap.add_argument("--rechazos-por-pit", type=int, default=0, help="la estación rechaza las primeras N solicitudes de cada pit")
    ap.add_argument("--p-rechazo", type=float, default=0.0, help="probabilidad de rechazo con motivo por solicitud")
    ap.add_argument("--motivo", default="pose fuera de tolerancia")
    a = ap.parse_args()
    extra = {"estrategia": a.estrategia, "estacion_inicial": a.estacion_inicial, "sentido": a.sentido,
             "estaciones": {"modo": a.modo_espera, "t_temporizador_s": a.t_temporizador}}
    verdad = {"rechazos_por_pit": a.rechazos_por_pit, "p_rechazo": a.p_rechazo, "motivo_rechazo": a.motivo}
    if a.cam_yaw:
        verdad["cam_yaw_deg"] = a.cam_yaw
    rs = [correr(s, extra, verdad) for s in range(1, a.semillas + 1)]
    for r in rs:
        print(json.dumps({k: v for k, v in r.items() if k not in ("err_real_salida_cm",)}, ensure_ascii=False))
    fin = [r for r in rs if r["estado"] == "FIN"]
    n_pits = sum(r["pits"] for r in rs)
    largos = sum(r["pits_largos"] for r in rs)
    con_mejora = [r for r in rs if r["mejora_pct"] is not None]
    print(f"\n{len(fin)}/{len(rs)} terminaron las {extra.get('vueltas', 4)} vueltas; "
          f"{sum(1 for r in rs if r['validas'] == 4)}/{len(rs)} con 4 vueltas válidas; "
          f"reintentos medios {statistics.mean(r['reintentos'] for r in rs):.2f}; "
          f"rechazos medios {statistics.mean(r['rechazos'] for r in rs):.2f}; "
          f"llegadas fuera {statistics.mean(r['fuera_antes'] / max(1, r['pits']) for r in rs) * 100:.0f} %")
    if a.modo_espera == "mqtt":
        print(f"META t_pit ≤ 10 s: {n_pits - largos}/{n_pits} pits "
              f"({100.0 * (n_pits - largos) / max(1, n_pits):.1f} %) · máximo {max(r['t_pit_max'] for r in rs):.2f} s")
    else:
        print(f"modo {a.modo_espera}: cada pit dura al menos la espera configurada "
              f"(máximo {max(r['t_pit_max'] for r in rs):.2f} s)")
    if con_mejora:
        tot_m = sum(r["mejora"] for r in con_mejora)
        tot_n = sum(r["pits_medidos"] for r in con_mejora)
        print(f"META mejora ≥ 70 %: {100.0 * tot_m / max(1, tot_n):.1f} % de las paradas con menos error después · "
              f"{sum(1 for r in con_mejora if r['mejora_pct'] >= 70)}/{len(con_mejora)} tandas ≥ 70 %")


if __name__ == "__main__":
    main()
