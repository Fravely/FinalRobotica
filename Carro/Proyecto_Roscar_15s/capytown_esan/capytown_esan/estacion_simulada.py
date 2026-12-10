#!/usr/bin/env python3
"""Las 4 estaciones simuladas (y, si se pide, un Race Control mínimo) por MQTT.

El curso promete estacion_simulada/ en granprix-esan, pero el repositorio todavía no la
trae. Esta responde con los mismos tópicos del contrato para ensayar sin brazos:

    ros2 run capytown_esan broker_dev                                # broker (si no hay otro)
    ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 10 --race-control

Cada estación publica su estado retenido cada segundo (LIBRE), y ante una solicitud de
quien tiene el turno: CAMBIANDO, espera --t-cambio s, publica el resultado y vuelve a
LIBRE. Con --p-falla algunas solicitudes dan ok=false y la estación reintenta sola (sin motivo,
como el simulador del curso).

Rechazos con motivo (como la estación del JetCobot, que no mueve el brazo y responde al
momento con ok=false y `motivo`): --rechazos N rechaza las N primeras solicitudes de cada pit
(misma vuelta y estación), --p-rechazo P rechaza al azar, --motivo fija el texto y
--solo-estacion n limita los rechazos a esa estación. El carrito vuelve a medir, corrige y
reenvía hasta 2 veces; con --rechazos 3 debe terminar en FALLA:

    ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 20 --race-control --rechazos 1
    ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --rechazos 2 --solo-estacion 2 --motivo "pose fuera de tolerancia"

Con --race-control además publica la tanda en fase carrera, el turno del equipo y la
bandera verde, y muestra los eventos y vueltas del carrito. Teclas (ENTER después):
  r = bandera roja   v = verde   f = fin de la tanda   q = salir
También corre en la laptop, sin ROS: python -m capytown_esan.estacion_simulada ...
"""
import argparse
import json
import os
import random
import sys
import threading
import time

from capytown_esan.nucleo import contrato as C
from capytown_esan.nucleo.mqtt_min import ClienteMQTT

ROLES = {1: (None, "A"), 2: ("A", "B"), 3: ("B", "C"), 4: ("C", None)}


def js(**k):
    return dict({"v": 1, "ts": time.time()}, **k)


def motivo_rechazo(args, n: int, pedidos: int) -> str | None:
    """Motivo del rechazo de la solicitud número `pedidos` de un pit en la estación n, o None."""
    solo = getattr(args, "solo_estacion", None)
    if solo not in (None, 0) and int(solo) != n:
        return None
    if pedidos <= int(getattr(args, "rechazos", 0) or 0):
        return getattr(args, "motivo", None) or "pose fuera de tolerancia"
    p = float(getattr(args, "p_rechazo", 0.0) or 0.0)
    if p > 0 and random.random() < p:
        return getattr(args, "motivo", None) or "pose fuera de tolerancia"
    return None


class Estacion:
    def __init__(self, n, args, turno):
        self.n = n
        self.a = args
        self.turno = turno
        self.ocupada = False
        self.pedidos = {}           # (equipo, vuelta) -> solicitudes recibidas en ese pit
        self.rechazadas = 0
        self.c = ClienteMQTT(args.broker, args.puerto, f"sim-estacion{n}", usuario=f"estacion{n}",
                             will=(C.t_estacion(n, "estado"), js(estado="OFFLINE"), 1, True),
                             al_mensaje=self._msg, al_conectar=self._latido)
        self.c.suscribir(C.t_estacion(n, "solicitud"), 1)
        self.c.iniciar()
        threading.Thread(target=self._latidos, daemon=True).start()

    def _latido(self):
        self.c.publicar(C.t_estacion(self.n, "estado"),
                        js(estado="CAMBIANDO" if self.ocupada else "LIBRE"), 1, True)

    def _latidos(self):
        while True:
            time.sleep(1.0)
            if self.c.conectado:
                self._latido()

    def _msg(self, topico, datos, retain):
        try:
            s = json.loads(datos)
        except ValueError:
            return
        eq = s.get("equipo")
        if self.turno[0] is not None and eq != self.turno[0]:
            print(f"E{self.n}: solicitud de eq{eq} rechazada (turno de eq{self.turno[0]})")
            return
        if self.ocupada:
            print(f"E{self.n}: ocupada, se ignora la solicitud repetida")
            return
        clave = (eq, s.get("vuelta"))
        self.pedidos[clave] = self.pedidos.get(clave, 0) + 1
        motivo = motivo_rechazo(self.a, self.n, self.pedidos[clave])
        if motivo:
            self.rechazar(s, motivo)
            return
        threading.Thread(target=self._cambio, args=(s,), daemon=True).start()

    def rechazar(self, s, motivo):
        """ok=false con motivo y sin mover el brazo (contrato de la app del JetCobot)."""
        self.rechazadas += 1
        self.c.publicar(C.t_estacion(self.n, "resultado"),
                        js(equipo=s.get("equipo"), id=s.get("id"), ok=False, motivo=motivo,
                           pieza_dejo=None, t_cambio=0.0), 1)
        print(f"E{self.n}: RECHAZO de la solicitud {s.get('id')} ({motivo})")

    def _cambio(self, s):
        self.ocupada = True
        n = self.n
        p = s.get("pose", {})
        print(f"E{n}: solicitud de eq{s.get('equipo')} vuelta {s.get('vuelta')} pose dx={p.get('dx')} "
              f"dy={p.get('dy')} dth={p.get('dth')} trae {s.get('pieza_trae')}")
        self.c.publicar(C.t_estacion(n, "estado"), js(estado="CAMBIANDO"), 1, True)
        t0 = time.time()
        intentos = 2 if random.random() < self.a.p_falla else 1
        for i in range(intentos):
            time.sleep(max(0.2, random.gauss(self.a.t_cambio, 0.4)) / intentos)
            ok = i == intentos - 1
            self.c.publicar(C.t_estacion(n, "resultado"),
                            js(equipo=s.get("equipo"), id=s.get("id"), ok=ok, pieza_dejo=ROLES[n][1],
                               pieza_recibida=ROLES[n][0], t_cambio=round(time.time() - t0, 2)), 1)
            print(f"E{n}: resultado ok={ok}")
        self.ocupada = False
        self.c.publicar(C.t_estacion(n, "estado"), js(estado="LIBRE"), 1, True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--puerto", type=int, default=1883)
    ap.add_argument("--equipo", type=int, default=int(os.environ.get("GRANPRIX_EQUIPO") or 20),
                    help="equipo con el turno (por defecto GRANPRIX_EQUIPO o 20)")
    ap.add_argument("--t-cambio", type=float, default=5.8, help="segundos del cambio de pieza")
    ap.add_argument("--p-falla", type=float, default=0.0, help="probabilidad de ok=false y reintento")
    ap.add_argument("--rechazos", type=int, default=0,
                    help="rechaza con motivo las N primeras solicitudes de cada pit")
    ap.add_argument("--p-rechazo", type=float, default=0.0, help="probabilidad de rechazo con motivo")
    ap.add_argument("--motivo", default="pose fuera de tolerancia", help="motivo de los rechazos")
    ap.add_argument("--solo-estacion", type=int, default=0, help="solo esta estación rechaza (0 = todas)")
    ap.add_argument("--race-control", action="store_true")
    ap.add_argument("--sin-turno", action="store_true", help="aceptar solicitudes de cualquier equipo")
    a, _ = ap.parse_known_args()
    turno = [None if a.sin_turno else a.equipo]
    estaciones = [Estacion(n, a, turno) for n in (1, 2, 3, 4)]
    rc = None
    if a.race_control:
        eq = a.equipo
        tanda = f"ensayo-{time.strftime('%H%M')}"

        def mostrar(topico, datos, retain):
            try:
                d = json.loads(datos)
            except ValueError:
                return
            if topico.endswith("/evento"):
                print(f"RC  evento: {d.get('tipo')} {d.get('subtipo') or ''} E{d.get('estacion')} {d.get('detalle', '')}")
            elif topico.endswith("/vuelta"):
                print(f"RC  vuelta {d.get('numero')}: {d.get('tiempo')} s válida={d.get('valida')} sectores={d.get('sectores')}")
        rc = ClienteMQTT(a.broker, a.puerto, "sim-racecontrol", usuario="racecontrol", al_mensaje=mostrar)
        rc.suscribir("granprix/+/evento", 1)
        rc.suscribir("granprix/+/vuelta", 1)
        rc.iniciar()
        time.sleep(0.5)

        def fase(f):
            rc.publicar(C.T_ESTADO_CARRERA, js(tanda=tanda, fase=f, equipos=[eq], turno=eq), 1, True)
        fase("carrera")
        rc.publicar(C.t_turno(eq), js(autorizado=True, tanda=tanda), 1, True)
        for n in (1, 2, 3, 4):
            rc.publicar(C.t_estacion(n, "turno"), js(equipo=eq), 1, True)
        rc.publicar(C.T_BANDERA, js(bandera="verde"), 1)
        print(f"Race Control simulado: tanda {tanda}, turno eq{eq:02d}. Teclas: r roja · v verde · f fin · q salir")
    else:
        print("4 estaciones simuladas listas. Ctrl+C para salir.")
    try:
        while True:
            if rc is None or not sys.stdin.isatty():
                time.sleep(1.0)
                continue
            k = sys.stdin.readline().strip().lower()
            if k == "r":
                rc.publicar(C.T_BANDERA, js(bandera="roja"), 1)
                print("RC  bandera ROJA")
            elif k == "v":
                rc.publicar(C.T_BANDERA, js(bandera="verde"), 1)
                print("RC  bandera verde")
            elif k == "f":
                rc.publicar(C.T_ESTADO_CARRERA, js(tanda=tanda, fase="fin", equipos=[a.equipo]), 1, True)
                print("RC  fin de la tanda")
            elif k == "q":
                break
    except KeyboardInterrupt:
        pass
    for e in estaciones:
        e.c.detener()
    if rc:
        rc.detener()


if __name__ == "__main__":
    main()
