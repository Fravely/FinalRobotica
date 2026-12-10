#!/usr/bin/env python3
"""Demo del ROSCAR PIT DASHBOARD sin ROS ni robot: el Piloto real, el servidor real del tablero,
un carrito simulado (nucleo/simulacion.py) y 4 estaciones simuladas, en tiempo real.

    python3 -m capytown_esan.demo_tablero                  # http://localhost:8080
    python3 -m capytown_esan.demo_tablero --rapido 3       # 3 veces más rápido
    python3 -m capytown_esan.demo_tablero --modo-espera temporizador --rechazos 1
    ros2 run capytown_esan demo_tablero --puerto 8081

Sirve para revisar la interfaz en la laptop antes de ir al robot y para ensayar la operación
(E-STOP, Reset Estado, bandera roja de prueba, turno, rechazos, sin tag al frenar, RESET A
CERO, sentido y la pestaña CALIBRACIÓN). La evidencia (CSV) queda en una carpeta temporal; no
hay video real (el tablero muestra la vista sintética) ni bag. Los YAML se copian a una carpeta
temporal: lo que se guarde desde CALIBRACIÓN no toca los del paquete. La odometría imita a
odom_corrector (wheel_radius y wheel_separation en vivo) y el simulador tiene la verdad (kd, ka
y una cámara girada --cam-yaw), así los ensayos de calibración dan números con sentido.
En el robot se usa `ros2 launch capytown_esan carrera.launch.py`.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import shutil
import tempfile
import threading
import time

from capytown_esan.nucleo import config as CF
from capytown_esan.nucleo import contrato as C
from capytown_esan.nucleo import prediccion as PRED
from capytown_esan.nucleo.calibracion import PanelCalibracion, leer_rueda
from capytown_esan.nucleo.geometria import Pose2D, remontar, wrap
from capytown_esan.nucleo.piloto import EN_PIT, Piloto, Salida
from capytown_esan.nucleo.registro import ESQUEMAS, Registro
from capytown_esan.nucleo.simulacion import Mundo, VERDAD
from capytown_esan.nucleo.tablero import Tablero


class SalidaDemo(Salida):
    def __init__(self, demo):
        self.d = demo

    def mqtt(self, topico, dic, qos=1, retain=False):
        self.d.bandeja.append((topico, dic))

    def log(self, texto, nivel="info"):
        print(f"[{nivel}] {texto}", flush=True)

    def fila(self, archivo, dic):
        self.d.registro.fila(archivo, dic)

    def registro_inicio(self, pared):
        self.d.registro.iniciar(pared, self.d.cfg.crudo)

    def registro_fin(self):
        self.d.registro.cerrar()

    def estop(self, activo):
        pass

    def odom_reset(self):
        self.d.odom_corr = Pose2D()


def config_paquete() -> str | None:
    """config/carrera.yaml instalado (ros2 run) o del árbol fuente (python3 -m)."""
    try:
        from ament_index_python.packages import get_package_share_directory
        r = os.path.join(get_package_share_directory("capytown_esan"), "config", "carrera.yaml")
        if os.path.exists(r):
            return r
    except Exception:  # noqa: BLE001  (sin ROS instalado)
        pass
    r = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "carrera.yaml")
    return r if os.path.exists(r) else None


def copiar_config(ruta: str | None) -> str | None:
    """Copia carrera.yaml y sus vecinos (wheel_params, camara, dock_frames) a una carpeta
    temporal: la demo guarda ahí lo que se calibre."""
    if not ruta:
        return None
    destino = os.path.join(tempfile.gettempdir(), "capytown_demo_config")
    os.makedirs(destino, exist_ok=True)
    origen = os.path.dirname(os.path.abspath(ruta))
    for n in ("wheel_params.yaml", "camara.yaml", "dock_frames.yaml"):
        if os.path.exists(os.path.join(origen, n)):
            shutil.copy(os.path.join(origen, n), os.path.join(destino, n))
    shutil.copy(ruta, os.path.join(destino, os.path.basename(ruta)))
    return os.path.join(destino, os.path.basename(ruta))


class Demo:
    def __init__(self, a):
        ruta = copiar_config(a.config or config_paquete())
        extra = {"modo": "ensayo", "camara": {"backend": "sim"},
                 "registro": {"carpeta": os.path.join(tempfile.gettempdir(), "capytown_demo")},
                 "tablero": {"puerto": a.puerto}}
        est = {}
        if a.modo_espera:
            est["modo"] = a.modo_espera
        if a.t_temporizador:
            est["t_temporizador_s"] = a.t_temporizador
        if est:
            extra["estaciones"] = est
        if a.equipo:
            extra["equipo"] = a.equipo
        self.cfg, avisos = CF.cargar(ruta, extra=extra, entorno=False)
        self.a = a
        self.lock = threading.RLock()
        self.bandeja = []
        self.agenda = []
        self.pedidos = {}
        self.rng = random.Random(a.semilla)
        self.registro = Registro(self.cfg.registro.carpeta, self.cfg.equipo, log=print)
        self.piloto = Piloto(self.cfg, SalidaDemo(self))
        self.verdad = dict(VERDAD, cam_yaw_deg=a.cam_yaw)
        self.mundo = Mundo.en_dock(self.cfg.docks[self.cfg.estacion_inicial], self.verdad, self.rng)
        self.dock_mundo = self.cfg.estacion_inicial
        self.sentido_mundo = self.cfg.sentido
        self.piloto.verdad = lambda: self.mundo.real
        self.montaje_lanzado = self.cfg.montaje
        # odom_corrector imitado: /odom = odometría del modelo * (r/r_lanzado), giro * (r/r_l)(b_l/b)
        ruta_rueda = os.path.join(self.cfg.carpeta_config, "wheel_params.yaml")
        w = leer_rueda(ruta_rueda)
        self.rueda0 = (w["r"] or 0.0325, w["b"] or 0.24)
        self.rueda = {"r": self.rueda0[0], "b": self.rueda0[1], "r0": w["r0"], "b0": w["b0"],
                      "ok": True, "leido": True, "t": time.strftime("%H:%M:%S")}
        self.odom_corr = Pose2D()
        self._odom_prev = None
        self.calib = PanelCalibracion(self.piloto, self.lock, ruta_rueda, aplicar_rueda=self.aplicar_rueda,
                                      rueda_vivo=lambda: self.rueda, camara=None, log=print)
        self.t = 0.0
        self.teleop = (0.0, 0.0, -1.0)
        self.ntp_ms = 14.0
        self.piloto.turno = True
        self.piloto.evento(f"Sistema listo · ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID', '20')} · demo sin ROS")
        self.piloto.evento(f"NTP sincronizado · desviación {self.ntp_ms:.0f} ms")
        self.piloto.set_enlace(True, 0.012)
        for x in avisos:
            self.piloto.evento(x, "aviso")
        self.tablero = Tablero(a.puerto, self.estado, self.accion, self.teleop_cmd, None,
                               lambda: False, log=print, host=a.host,
                               calib_estado=self.calib.estado, calib_accion=self.calib.accion)
        if ruta:
            print(f"demo: configuración copiada en {os.path.dirname(ruta)} (CALIBRACIÓN guarda ahí)", flush=True)

    # ------------------------------------------------------------------ tablero
    def estado(self):
        with self.lock:
            d = self.piloto.tablero()
        reg = self.registro
        d.update({
            "version": "demo", "paquete": "capytown_esan",
            "ros_domain_id": os.environ.get("ROS_DOMAIN_ID", "20"),
            "mqtt": {"estado": "ok", "enlace": True, "latencia_ms": 12.0 + self.rng.random() * 3,
                     "edad_rx_s": 0.2, "broker": "demo (sin red)", "timeout_s": 1.5,
                     "vigilante": self.piloto.vigilante_activo()},
            "ntp": {"servidor": "demo", "estado": "ok", "desfase_ms": self.ntp_ms, "rtt_ms": 2.0,
                    "max_ms": 50.0},
            "camara": {"disponible": False, "backend": "sim", "ancho": 640, "alto": 480, "fps": 15.0,
                       "fps_medido": None, "detector": None, "error": "", "familia": "tag36h11",
                       "tag_mm": 60.0},
            "video_ok": False, "video_motivo": "demo sin cámara",
            "evidencia_estado": {
                "carpeta": reg.carpeta,
                "video": {"activo": False, "archivo": None, "habilitado": False},
                "bag": {"activo": False, "formato": "sqlite3", "habilitado": False, "ruta": None},
                "csv": {"activos": len(reg.csv_abiertos), "total": len(ESQUEMAS), "nombres": reg.csv_abiertos},
                "prediccion": PRED.estado(self.cfg.registro.prediccion),
            },
        })
        return d

    def accion(self, nombre, datos):
        if nombre == "ntp_medir":
            return True, "NTP (demo) 14 ms"
        with self.lock:
            return self.piloto.accion(nombre, **(datos or {}))

    def aplicar_rueda(self, r, b):
        with self.lock:
            self.rueda.update(r=float(r), b=float(b), t=time.strftime("%H:%M:%S"), leido=False)
        return True, "aplicado en vivo (odom_corrector de la demo)"

    def _odometria(self):
        """Integra la odometría corregida como odom_corrector con los r y b en vivo."""
        o = self.mundo.odom
        if self._odom_prev is not None:
            x0, y0, th0 = self._odom_prev
            ds = (o.x - x0) * math.cos(th0) + (o.y - y0) * math.sin(th0)
            dth = wrap(o.th - th0)
            k_lin = self.rueda["r"] / self.rueda0[0]
            k_ang = k_lin * self.rueda0[1] / self.rueda["b"]
            ds, dth = ds * k_lin, dth * k_ang
            c = self.odom_corr
            thm = c.th + dth / 2
            self.odom_corr = Pose2D(c.x + ds * math.cos(thm), c.y + ds * math.sin(thm), wrap(c.th + dth))
        self._odom_prev = (o.x, o.y, o.th)
        return self.odom_corr

    def teleop_cmd(self, v, w):
        with self.lock:
            ok, msg = self.piloto.teleop_permitido()
            if not ok:
                return False, msg
            self.piloto.teleop_activar()
            self.teleop = (max(-0.2, min(0.2, v)), max(-0.8, min(0.8, w)), self.t)
        return True, "ok"

    # ------------------------------------------------------------------ simulación
    def _estaciones(self):
        p, cfg = self.piloto, self.cfg
        for topico, dic in self.bandeja:
            if not topico.endswith("/solicitud"):
                continue
            n = int(topico.split("/")[2])
            clave = (dic.get("vuelta"), n)
            self.pedidos[clave] = self.pedidos.get(clave, 0) + 1
            if self.pedidos[clave] <= self.a.rechazos:
                self.agenda.append((self.t + 0.4, C.t_estacion(n, "resultado"),
                                    {"v": 1, "ts": time.time(), "equipo": cfg.equipo, "id": dic.get("id"),
                                     "ok": False, "motivo": self.a.motivo, "pieza_dejo": None, "t_cambio": 0.0}))
                continue
            tc = self.a.t_cambio + self.rng.uniform(-0.5, 0.5)
            self.agenda.append((self.t + 0.3, C.t_estacion(n, "estado"), {"estado": "CAMBIANDO"}))
            self.agenda.append((self.t + tc, C.t_estacion(n, "resultado"),
                                {"v": 1, "ts": time.time(), "equipo": cfg.equipo, "ok": True,
                                 "pieza_dejo": cfg.estaciones.piezas[n][1], "t_cambio": round(tc, 2)}))
        self.bandeja.clear()
        self.agenda.sort(key=lambda x: x[0])
        while self.agenda and self.agenda[0][0] <= self.t:
            _, topico, dato = self.agenda.pop(0)
            p.mqtt_entrante(topico, dato)

    def bucle(self):
        dt, t_odom, t_cam, v, w = 0.02, 0.0, 0.0, 0.0, 0.0
        p = self.piloto
        with self.lock:
            p.actualizar_odom(0.0, 0.0, 0.0, 0.0)
            p.paso(0.0)
        while True:
            time.sleep(dt / max(0.1, self.a.rapido))
            with self.lock:
                self.t += dt
                if p.estado == "ESPERA" and (p.estacion_inicial != self.dock_mundo
                                             or self.cfg.sentido != self.sentido_mundo):
                    self.dock_mundo = p.estacion_inicial
                    self.sentido_mundo = self.cfg.sentido
                    self.mundo = Mundo.en_dock(self.cfg.docks[self.dock_mundo], self.verdad, self.rng)
                    self._odom_prev = None
                tv, tw, tt = self.teleop
                if p.pausas["teleop"] and self.t - tt < 0.3 and not (p.pausas["estop"] or p.pausas["roja"]):
                    v, w = tv, tw
                self.mundo.paso(dt, v, w)
                o = self._odometria()
                if self.t - t_odom >= 0.09:
                    t_odom = self.t
                    p.actualizar_odom(self.t, o.x, o.y, o.th, self.mundo.vr, self.mundo.wr)
                if self.t - t_cam >= 1 / 15:
                    t_cam = self.t
                    ob = self.mundo.obs(self.cfg.docks[p.estacion])
                    if ob is not None:
                        if self.cfg.montaje != self.montaje_lanzado:  # montaje nuevo desde CALIBRACIÓN
                            ob = remontar(ob, self.montaje_lanzado, self.cfg.montaje)
                        p.muestra_tag(self.t, p.estacion, ob)
                self._estaciones()
                v, w = p.paso(self.t)

    def correr(self):
        self.tablero.iniciar()
        print(f"ROSCAR PIT DASHBOARD (demo) en http://{self.a.host}:{self.tablero.puerto}  ·  Ctrl+C para salir",
              flush=True)
        try:
            self.bucle()
        except KeyboardInterrupt:
            pass
        finally:
            self.tablero.detener()
            self.registro.cerrar()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--puerto", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 para verlo desde otra máquina")
    ap.add_argument("--config", default="", help="carrera.yaml (por defecto los valores del paquete)")
    ap.add_argument("--equipo", type=int, default=0, help="por defecto el de carrera.yaml")
    ap.add_argument("--rapido", type=float, default=1.0, help="factor de tiempo (2 = el doble de rápido)")
    ap.add_argument("--modo-espera", default=None, choices=("mqtt", "temporizador", "local"),
                    help="por defecto el de carrera.yaml (se cambia también desde el tablero)")
    ap.add_argument("--t-temporizador", type=float, default=0.0)
    ap.add_argument("--t-cambio", type=float, default=5.8, help="segundos del cambio de las estaciones simuladas")
    ap.add_argument("--rechazos", type=int, default=0, help="rechazos con motivo por pit")
    ap.add_argument("--motivo", default="pose fuera de tolerancia")
    ap.add_argument("--semilla", type=int, default=1)
    ap.add_argument("--cam-yaw", type=float, default=1.2,
                    help="cámara girada en el simulador [°] (la corrige CALIBRACIÓN → Montaje)")
    a, _ = ap.parse_known_args()
    Demo(a).correr()


if __name__ == "__main__":
    main()
