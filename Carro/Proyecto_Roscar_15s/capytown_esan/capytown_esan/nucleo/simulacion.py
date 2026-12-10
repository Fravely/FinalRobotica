"""Modelo del carrito imperfecto para ensayar sin hardware (robot_simulado y pruebas).

  * La velocidad real sigue a la comandada con un retardo de primer orden (`tau`), así que
    al frenar se pasa un poco, como el robot real.
  * La odometría ve el movimiento real dividido por la escala real (kd, ka), con ruido
    multiplicativo nuevo en cada primitiva (sdd, sth) y una deriva de rumbo en las rectas
    que no ve (sdh), como en el simulador del reto.
  * El tag da (fx, fy, dth) del centro del tag en el marco base, con ruido que crece con
    la distancia, y solo si está a la vista. `cam_yaw_deg` simula una cámara girada en su
    soporte (alrededor de la cámara) que el software no conoce: la corrige calibrar_montaje.
"""
from __future__ import annotations

import math
import random

from .geometria import ObsTag, Pose2D, obs_desde_pose, wrap

VERDAD = {"kd": 1.01, "ka": 0.988, "sdd": 0.005, "sth": 0.4, "sdh": 0.3, "tau": 0.08,
          "tag_pos": 0.002, "tag_ang": 2.0, "alcance": 1.1, "cam_x": 0.12, "cam_yaw_deg": 0.0,
          "deriva_inicial_deg": 2.0, "pos_inicial": 0.01}


class Mundo:
    def __init__(self, pose_inicial: Pose2D, verdad: dict | None = None, rng=None):
        self.v = dict(VERDAD, **(verdad or {}))
        self.rng = rng or random.Random(1)
        self.real = pose_inicial
        self.odom = Pose2D(0.0, 0.0, 0.0)
        self.vr = 0.0
        self.wr = 0.0
        self.ruido_d = 1.0
        self.ruido_a = 1.0
        self.deriva = 0.0
        self._ultimo_cmd = (0.0, 0.0)

    @classmethod
    def en_dock(cls, dock, verdad=None, rng=None):
        v = dict(VERDAD, **(verdad or {}))
        rng = rng or random.Random(1)
        e0 = Pose2D(rng.gauss(0, v["pos_inicial"]), rng.gauss(0, v["pos_inicial"]),
                    math.radians(rng.gauss(0, v["deriva_inicial_deg"])))
        return cls(dock.pose_en_mapa(e0), v, rng)

    def paso(self, dt: float, v: float, w: float) -> tuple[float, float]:
        """Avanza dt con el comando (v, w). Devuelve (ds, dth) de la odometría."""
        a = 1.0 - math.exp(-dt / self.v["tau"])
        if (v, w) != self._ultimo_cmd:
            nuevo = (v != 0) != (self._ultimo_cmd[0] != 0) or (w != 0 and self._ultimo_cmd[1] == 0)
            if nuevo:
                self.ruido_d = 1.0 + self.rng.gauss(0, self.v["sdd"])
                self.ruido_a = 1.0 + self.rng.gauss(0, math.radians(self.v["sth"]) / (math.pi / 2))
                self.deriva = self.rng.gauss(0, math.radians(self.v["sdh"]))
            self._ultimo_cmd = (v, w)
        self.vr += a * (v - self.vr)
        self.wr += a * (w - self.wr)
        ds_o = self.vr * dt
        dth_o = self.wr * dt
        ds_r = ds_o * self.v["kd"] * self.ruido_d
        dth_r = dth_o * self.v["ka"] * self.ruido_a + self.deriva * abs(ds_r)
        r = self.real
        thm = r.th + dth_r / 2
        self.real = Pose2D(r.x + ds_r * math.cos(thm), r.y + ds_r * math.sin(thm), wrap(r.th + dth_r))
        o = self.odom
        thm = o.th + dth_o / 2
        self.odom = Pose2D(o.x + ds_o * math.cos(thm), o.y + ds_o * math.sin(thm), wrap(o.th + dth_o))
        return ds_o, dth_o

    def obs(self, dock) -> ObsTag | None:
        e = dock.pose_en_dock(self.real)
        o = obs_desde_pose(e, dock)
        dist = o.fx - self.v["cam_x"]
        if abs(e.th) > math.radians(30) or not 0.15 < dist < self.v["alcance"]:
            return None
        if abs(math.atan2(o.fy, dist)) > math.radians(30):
            return None
        dlt = math.radians(self.v["cam_yaw_deg"])
        if dlt:  # cámara girada dlt en su soporte (alrededor de la cámara, en cam_x)
            c, s = math.cos(dlt), math.sin(dlt)
            cx = self.v["cam_x"]
            u = o.fx - cx
            o = ObsTag(c * u + s * o.fy + cx, -s * u + c * o.fy, wrap(o.dth + dlt))
        k = dist / 0.28
        g = self.rng.gauss
        return ObsTag(o.fx + g(0, self.v["tag_pos"] * k * k), o.fy + g(0, self.v["tag_pos"] * k),
                      wrap(o.dth + math.radians(g(0, self.v["tag_ang"] * k))))
