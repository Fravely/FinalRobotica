"""Brazo, cámara y carro simulados: el panel completo funciona en cualquier PC sin robot.

No intenta imitar la física: sirve para ensayar el panel, la máquina de estados y el
stock. Lo que mide el simulador (tiempos, aciertos) no dice nada del robot real.

Mundo (mm, marco de la base del brazo, como get_coords):
  * el carro llega por +y, frena con el cubo en `punto_frenado`, espera y se va;
  * la cámara va en la muñeca: proyecta los cubos según la posición del brazo;
  * la pinza agarra un cubo si cierra a menos de 12 mm de él.
"""

from __future__ import annotations

import math
import random
import threading
import time
from typing import Any, Dict, List, Optional

# Cinemática directa de Logística 2 (DH estándar). Coincide con get_coords en posición:
# en home da (49.5, -65.5, 413.0) y el JetCobot 03 leyó (53.5, -64.9, 408.6).
DH = [
    (math.pi / 2.0, 0.0, 132.5, 0.0),
    (0.0, -111.5, 0.0, -math.pi / 2.0),
    (0.0, -95.0, 0.0, 0.0),
    (math.pi / 2.0, 0.0, 65.5, -math.pi / 2.0),
    (-math.pi / 2.0, 0.0, 74.0, math.pi / 2.0),
    (0.0, 0.0, 49.5, 0.0),
]

COLOR_BGR = {"verde": (40, 175, 45), "rojo": (40, 40, 205),
             "azul": (205, 70, 30), "amarillo": (30, 205, 230)}

ALTURA_MESA = 110.0  # z de agarre de los cubos en el simulador


def fk(angulos_grados) -> List[float]:
    T = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
    for (alfa, a, d, off), q in zip(DH, angulos_grados):
        th = math.radians(q) + off
        ca, sa, ct, st = math.cos(alfa), math.sin(alfa), math.cos(th), math.sin(th)
        M = [[ct, -st * ca, st * sa, a * ct], [st, ct * ca, -ct * sa, a * st],
             [0.0, sa, ca, d], [0.0, 0.0, 0.0, 1.0]]
        T = [[sum(T[i][k] * M[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
    return [T[0][3], T[1][3], T[2][3], 180.0, 0.0, 0.0]


# Poses del simulador (equivalen a las que el equipo enseña en el robot real).
OBSERVACION_ANG = [0.0, -20.0, -60.0, -10.0, 0.0, -45.0]
ELEVADO_ANG = [0.0, -10.0, -30.0, -50.0, 0.0, -45.0]
PUNTO_FRENADO = (230.0, -40.0)
ALMACEN = ((60.0, 170.0), (160.0, 170.0))
REPOSICION = ((60.0, -190.0), (160.0, -190.0))
C_REF = (330.0, 300.0)                    # píxel del cubo en el punto de frenado
J_SIM = ((0.0, -3.2), (-3.2, 0.0))        # píxeles por mm de movimiento de la cámara


def poses_simuladas() -> Dict[str, Any]:
    def en_mesa(x, y):
        return [round(x, 1), round(y, 1), ALTURA_MESA, 180.0, 0.0, 0.0]
    obs = [round(v, 1) for v in fk(OBSERVACION_ANG)]
    elev = [round(v, 1) for v in fk(ELEVADO_ANG)]
    return {
        "home": {"angulos": [0.0, 0.0, 0.0, 0.0, 0.0, -45.0], "coords": None},
        "observacion": {"angulos": OBSERVACION_ANG, "coords": obs},
        "punto_elevado": {"angulos": ELEVADO_ANG, "coords": elev},
        "carro_agarre": {"angulos": [0.0] * 6, "coords": en_mesa(*PUNTO_FRENADO)},
        "almacen_primero": {"angulos": [0.0] * 6, "coords": en_mesa(*ALMACEN[0])},
        "almacen_ultimo": {"angulos": [0.0] * 6, "coords": en_mesa(*ALMACEN[1])},
        "reposicion_primero": {"angulos": [0.0] * 6, "coords": en_mesa(*REPOSICION[0])},
        "reposicion_ultimo": {"angulos": [0.0] * 6, "coords": en_mesa(*REPOSICION[1])},
    }


class Mundo:
    """Carro, cubos y cámara simulados. `escala` acelera el tiempo del carro (pruebas)."""

    def __init__(self, color_carro: str = "verde", color_reposicion: str = "azul",
                 cantidad_reposicion: int = 6, escala: float = 1.0, semilla: int = 7) -> None:
        self.lock = threading.RLock()
        self.escala = escala
        self.rng = random.Random(semilla)
        self.color_carro = color_carro
        self.cubos: List[Dict[str, Any]] = []
        self.sujeto: Optional[Dict[str, Any]] = None
        self.robot: Optional["RobotSimulado"] = None
        self.t0 = time.monotonic()
        self.carro: Dict[str, Any] = {}
        self.obs = fk(OBSERVACION_ANG)
        (x0, y0), (x1, y1) = REPOSICION
        for i in range(cantidad_reposicion):
            f = i / max(1, cantidad_reposicion - 1)
            self.cubos.append({"color": color_reposicion, "x": x0 + f * (x1 - x0),
                               "y": y0 + f * (y1 - y0), "z": ALTURA_MESA, "en_carro": False})
        self._nuevo_carro(inicio=1.5)

    # ------------------------------------------------------------------ carro
    def _ahora(self) -> float:
        return (time.monotonic() - self.t0) * self.escala

    def _nuevo_carro(self, inicio: float) -> None:
        t = self._ahora() + inicio
        frenado = (PUNTO_FRENADO[0] + self.rng.uniform(-12, 12),
                   PUNTO_FRENADO[1] + self.rng.uniform(-12, 12))
        cubo = {"color": self.color_carro, "x": frenado[0], "y": frenado[1] - 260.0,
                "z": ALTURA_MESA, "en_carro": True}
        self.cubos.append(cubo)
        self.carro = {"t_llegada": t, "duracion": 3.5, "frenado": frenado, "fase": "llegando",
                      "t_frenado": None, "t_salida": None, "y": frenado[1] - 260.0}

    def _posicion_carro(self, t: float) -> float:
        c = self.carro
        y1 = c["frenado"][1]
        if c["fase"] == "llegando":
            u = (t - c["t_llegada"]) / c["duracion"]
            if u <= 0:
                return y1 - 260.0
            if u >= 1:
                c["fase"], c["t_frenado"] = "detenido", t
                return y1
            return y1 - 260.0 * (1 - u) ** 2   # frena suavemente
        if c["fase"] == "detenido":
            return y1
        return y1 + 120.0 * (t - c["t_salida"])

    def actualizar(self) -> None:
        with self.lock:
            t = self._ahora()
            c = self.carro
            anterior = c["y"]
            c["y"] = self._posicion_carro(t)
            dy = c["y"] - anterior
            en_carro = [k for k in self.cubos if k["en_carro"]]
            for cubo in en_carro:
                cubo["y"] += dy
            if c["fase"] == "detenido":
                propio = [k for k in en_carro if k["color"] == self.color_carro]
                espera = t - c["t_frenado"]
                # Se va 3 s después de quedar sin su cubo, o a los 25 s pase lo que pase.
                if (not propio and espera > 3.0 and self.sujeto is None) or espera > 25.0:
                    c["fase"], c["t_salida"] = "saliendo", t
            if c["fase"] == "saliendo" and c["y"] > c["frenado"][1] + 300:
                self.cubos = [k for k in self.cubos if not k["en_carro"]]
                self._nuevo_carro(inicio=4.0)

    # ------------------------------------------------------------------ pinza
    def cerrar_pinza(self, coords) -> bool:
        with self.lock:
            if self.sujeto is not None:
                return True
            for cubo in self.cubos:
                if (math.hypot(cubo["x"] - coords[0], cubo["y"] - coords[1]) <= 12.0
                        and abs(cubo["z"] - coords[2]) <= 20.0):
                    self.sujeto = cubo
                    self.cubos.remove(cubo)
                    return True
            return False

    def abrir_pinza(self, coords) -> None:
        with self.lock:
            if self.sujeto is None:
                return
            cubo, self.sujeto = self.sujeto, None
            cubo.update(x=coords[0], y=coords[1], z=ALTURA_MESA)
            fx, fy = self.carro["frenado"]
            cubo["en_carro"] = (self.carro["fase"] == "detenido"
                                and math.hypot(coords[0] - fx, coords[1] - fy) < 25.0)
            self.cubos.append(cubo)

    def cubos_en(self, x: float, y: float, radio: float = 12.0) -> List[str]:
        with self.lock:
            return [k["color"] for k in self.cubos if math.hypot(k["x"] - x, k["y"] - y) <= radio]

    # ------------------------------------------------------------------ cámara
    def imagen(self, ancho: int = 640, alto: int = 480):
        import cv2
        import numpy as np
        self.actualizar()
        cuadro = np.full((alto, ancho, 3), (205, 208, 210), dtype=np.uint8)
        robot = self.robot
        coords = robot.coords_actuales() if robot else self.obs
        with self.lock:
            if abs(coords[2] - self.obs[2]) > 25.0:
                cv2.putText(cuadro, "brazo en movimiento", (170, 240), cv2.FONT_HERSHEY_SIMPLEX,
                            0.9, (120, 120, 120), 2)
            else:
                sx, sy = coords[0] - self.obs[0], coords[1] - self.obs[1]

                def pixel(x, y):
                    rx = sx - (x - PUNTO_FRENADO[0])
                    ry = sy - (y - PUNTO_FRENADO[1])
                    return (C_REF[0] + J_SIM[0][0] * rx + J_SIM[0][1] * ry,
                            C_REF[1] + J_SIM[1][0] * rx + J_SIM[1][1] * ry)
                fx, fy = self.carro["frenado"]
                u, v = pixel(fx, self.carro["y"])
                cv2.rectangle(cuadro, (int(u - 120), int(v - 80)), (int(u + 120), int(v + 80)),
                              (70, 70, 75), -1)
                for cubo in self.cubos:
                    u, v = pixel(cubo["x"], cubo["y"])
                    lado = 48
                    if -lado < u < ancho + lado and -lado < v < alto + lado:
                        cv2.rectangle(cuadro, (int(u - lado), int(v - lado)),
                                      (int(u + lado), int(v + lado)), COLOR_BGR[cubo["color"]], -1)
        ruido = np.random.default_rng().integers(-6, 7, cuadro.shape, dtype=np.int16)
        cuadro = np.clip(cuadro.astype(np.int16) + ruido, 0, 255).astype(np.uint8)
        cv2.putText(cuadro, "SIMULADO", (10, alto - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (90, 90, 90), 2)
        return cuadro


class RobotSimulado:
    """Imita las llamadas de pymycobot que usa el panel."""

    GRADOS_POR_S_POR_VEL = 2.0
    MM_POR_S_POR_VEL = 3.0

    def __init__(self, mundo: Mundo, escala: float = 1.0) -> None:
        self.mundo = mundo
        mundo.robot = self
        self.escala = escala
        self.lock = threading.RLock()
        self.angulos = [0.0, 0.0, 0.0, 0.0, 0.0, -45.0]
        self.coords = fk(self.angulos)
        self.mov: Optional[Dict[str, Any]] = None
        self.pinza_valor = 100
        self.t_pinza = 0.0
        self.torque = True

    def _avanzar(self) -> None:
        if self.mov is None:
            return
        m = self.mov
        u = min(1.0, (time.monotonic() - m["t0"]) * self.escala / m["duracion"])
        self.angulos = [a + (b - a) * u for a, b in zip(m["a0"], m["a1"])]
        if m["tipo"] == "angulos":
            self.coords = fk(self.angulos)
        else:
            self.coords = [a + (b - a) * u for a, b in zip(m["c0"], m["c1"])]
        if u >= 1.0:
            self.mov = None

    def coords_actuales(self) -> List[float]:
        with self.lock:
            self._avanzar()
            return list(self.coords)

    # pymycobot ----------------------------------------------------------
    def get_angles(self):
        with self.lock:
            self._avanzar()
            return [round(a, 2) for a in self.angulos]

    def get_coords(self):
        with self.lock:
            self._avanzar()
            return [round(c, 1) for c in self.coords]

    def send_angles(self, angulos, velocidad):
        with self.lock:
            self._avanzar()
            delta = max(abs(a - b) for a, b in zip(angulos, self.angulos))
            duracion = max(0.25, delta / (self.GRADOS_POR_S_POR_VEL * velocidad))
            self.mov = {"tipo": "angulos", "t0": time.monotonic(), "duracion": duracion,
                        "a0": list(self.angulos), "a1": list(angulos),
                        "c0": list(self.coords), "c1": fk(angulos)}
            return 1

    def send_angle(self, joint, angulo, velocidad):
        """Una sola articulación: las demás se quedan donde están."""
        with self.lock:
            self._avanzar()
            destino = list(self.angulos)
            destino[int(joint) - 1] = float(angulo)
            delta = max(abs(a - b) for a, b in zip(destino, self.angulos))
            duracion = max(0.25, delta / (self.GRADOS_POR_S_POR_VEL * velocidad))
            self.mov = {"tipo": "angulos", "t0": time.monotonic(), "duracion": duracion,
                        "a0": list(self.angulos), "a1": destino,
                        "c0": list(self.coords), "c1": fk(destino)}
            return 1

    def send_coords(self, coords, velocidad, modo=0):
        with self.lock:
            self._avanzar()
            distancia = math.dist(coords[:3], self.coords[:3])
            duracion = max(0.25, distancia / (self.MM_POR_S_POR_VEL * velocidad))
            self.mov = {"tipo": "coords", "t0": time.monotonic(), "duracion": duracion,
                        "a0": list(self.angulos), "a1": list(self.angulos),
                        "c0": list(self.coords), "c1": list(coords)}
            return 1

    def is_moving(self):
        with self.lock:
            self._avanzar()
            return 1 if self.mov else 0

    def stop(self):
        with self.lock:
            self._avanzar()
            self.mov = None
            return 1

    def set_gripper_value(self, valor, velocidad):
        with self.lock:
            self._avanzar()
            if valor <= 40:
                agarro = self.mundo.cerrar_pinza(self.coords)
                self.pinza_valor = 40 if agarro else 2
            else:
                self.mundo.abrir_pinza(self.coords)
                self.pinza_valor = int(valor)
            self.t_pinza = time.monotonic()
            return 1

    def get_gripper_value(self):
        return self.pinza_valor

    def is_gripper_moving(self):
        return 1 if (time.monotonic() - self.t_pinza) * self.escala < 0.6 else 0

    def release_all_servos(self):
        self.torque = False
        return 1

    def power_on(self):
        self.torque = True
        return 1
