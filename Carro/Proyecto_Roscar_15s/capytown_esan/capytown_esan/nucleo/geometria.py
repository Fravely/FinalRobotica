"""Poses 2D, marcos de dock y la corrección map -> odom (REP-105).

Convenciones (las de todo el paquete):
  * Marco `map`: origen en la esquina suroeste de la zona de 2,8 x 2,8 m, x al este,
    y al norte, en metros. Ángulos en radianes, antihorario positivo.
  * Marco de dock n: origen en la cruz del dock, x hacia donde mira el carrito al llegar
    (hacia el tag), y a su izquierda. La pose del carrito en ese marco es (dx, dy, dth):
    dx > 0 si se pasó de la cruz, dy > 0 si quedó a la izquierda, dth > 0 si quedó
    girado a la izquierda. Es lo que va en la solicitud a la estación (dth en grados).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def wrap(a: float) -> float:
    """Ángulo en (-pi, pi]."""
    a = math.fmod(a + math.pi, 2.0 * math.pi)
    if a <= 0.0:
        a += 2.0 * math.pi
    return a - math.pi


def yaw_de_quat(q) -> float:
    """Yaw de un cuaternión con atributos x, y, z, w."""
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def quat_de_yaw(yaw: float):
    """(x, y, z, w) de un giro alrededor de z."""
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


@dataclass(frozen=True)
class Pose2D:
    x: float = 0.0
    y: float = 0.0
    th: float = 0.0

    def componer(self, otra: "Pose2D") -> "Pose2D":
        """self ∘ otra: `otra` expresada en el marco de `self`, llevada al marco padre."""
        c, s = math.cos(self.th), math.sin(self.th)
        return Pose2D(self.x + c * otra.x - s * otra.y,
                      self.y + s * otra.x + c * otra.y,
                      wrap(self.th + otra.th))

    def inversa(self) -> "Pose2D":
        c, s = math.cos(self.th), math.sin(self.th)
        return Pose2D(-c * self.x - s * self.y, s * self.x - c * self.y, wrap(-self.th))

    def relativa_a(self, marco: "Pose2D") -> "Pose2D":
        """Esta pose expresada en el marco `marco` (ambas en el mismo padre)."""
        return marco.inversa().componer(self)

    def distancia(self, otra: "Pose2D") -> float:
        return math.hypot(otra.x - self.x, otra.y - self.y)

    def como_dict(self) -> dict:
        return {"x": round(self.x, 4), "y": round(self.y, 4), "th": round(math.degrees(self.th), 2)}


@dataclass(frozen=True)
class Dock:
    """Una estación: la cruz del dock en `map` y el rumbo nominal de llegada."""
    numero: int
    x: float
    y: float
    rumbo: float          # rad
    tag_id: int
    tag_distancia: float  # m, de la cruz del dock al plano del tag, hacia adelante
    tag_lateral: float = 0.0  # m, + a la izquierda del carrito

    @property
    def pose(self) -> Pose2D:
        return Pose2D(self.x, self.y, self.rumbo)

    def pose_en_dock(self, pose_map: Pose2D) -> Pose2D:
        """(dx, dy, dth) del carrito en el marco de este dock."""
        return pose_map.relativa_a(self.pose)

    def pose_en_mapa(self, pose_dock: Pose2D) -> Pose2D:
        return self.pose.componer(pose_dock)


def error_pose(p: Pose2D) -> tuple[float, float]:
    """(error de posición en m, error de ángulo en rad absoluto) de una pose en el dock."""
    return math.hypot(p.x, p.y), abs(wrap(p.th))


def map_a_odom(pose_map_medida: Pose2D, pose_odom_actual: Pose2D) -> Pose2D:
    """Transformación map -> odom que hace coincidir la pose creída con la medida.

    T_map_odom = T_map_base(medida) ∘ T_odom_base(actual)^-1
    """
    return pose_map_medida.componer(pose_odom_actual.inversa())


# ------------------------------------------------------------------- cámara -> dock


@dataclass(frozen=True)
class MontajeCamara:
    """Dónde está la cámara en el carrito (marco base: x adelante, y izquierda)."""
    x: float = 0.12        # m delante del centro del carrito
    y: float = 0.0         # m a la izquierda
    yaw: float = 0.0       # rad, giro de la cámara respecto al frente
    pitch: float = 0.0     # rad, + si mira hacia abajo


def tag_en_base(t_cam, r_cam, montaje: MontajeCamara) -> tuple[float, float, float]:
    """Centro del tag (adelante, izquierda) y ángulo del eje x del tag en el marco base.

    `t_cam` (3) y `r_cam` (3x3, columnas = ejes del tag) en el marco óptico de la cámara
    (x derecha, y abajo, z adelante). El eje x del tag apunta a la derecha visto de frente,
    tanto en pupil_apriltags como en ArUco, así que no depende del detector.
    """
    cp, sp = math.cos(montaje.pitch), math.sin(montaje.pitch)

    def a_base(vx: float, vy: float, vz: float) -> tuple[float, float]:
        adelante = -vy * sp + vz * cp
        izquierda = -vx
        cy, sy = math.cos(montaje.yaw), math.sin(montaje.yaw)
        return cy * adelante - sy * izquierda, sy * adelante + cy * izquierda

    fx, fy = a_base(float(t_cam[0]), float(t_cam[1]), float(t_cam[2]))
    fx += montaje.x
    fy += montaje.y
    ex, ey = a_base(float(r_cam[0][0]), float(r_cam[1][0]), float(r_cam[2][0]))
    return fx, fy, math.atan2(ey, ex)


@dataclass(frozen=True)
class ObsTag:
    """Lo que dice una imagen: centro del tag en el marco base y rumbo según el tag.

    `fx`, `fy` son precisos (salen del tamaño y la posición del tag en la imagen). `dth`
    sale de la perspectiva de un cuadrado de 6 cm y es lo más ruidoso: un error de 1° en
    dth mueve dy unos 0,7 cm a 40 cm del tag. Por eso el piloto puede fusionar dth con el
    rumbo que cree la odometría antes de calcular (dx, dy).
    """
    fx: float
    fy: float
    dth: float


def obs_desde_tag(t_cam, r_cam, montaje: MontajeCamara) -> ObsTag:
    """El tag está de frente al carrito: su eje x (derecha vista de frente) apunta a -y
    del dock, es decir a -90°. Si el carrito está girado dth, ese eje se ve en el marco
    base a -90° - dth."""
    fx, fy, beta = tag_en_base(t_cam, r_cam, montaje)
    return ObsTag(fx, fy, wrap(-math.pi / 2.0 - beta))


def pose_desde_obs(obs: ObsTag, dth: float, dock: Dock) -> Pose2D:
    """(dx, dy, dth) en el dock dado el rumbo `dth` y el centro del tag visto."""
    c, s = math.cos(dth), math.sin(dth)
    dx = dock.tag_distancia - (c * obs.fx - s * obs.fy)
    dy = dock.tag_lateral - (s * obs.fx + c * obs.fy)
    return Pose2D(dx, dy, wrap(dth))


def obs_desde_pose(p: Pose2D, dock: Dock) -> ObsTag:
    """Inversa de pose_desde_obs (para el simulador)."""
    c, s = math.cos(p.th), math.sin(p.th)
    ux, uy = dock.tag_distancia - p.x, dock.tag_lateral - p.y
    return ObsTag(c * ux + s * uy, -s * ux + c * uy, p.th)


def pose_dock_desde_tag(t_cam, r_cam, montaje: MontajeCamara, dock: Dock) -> Pose2D:
    """Pose del carrito en el marco del dock usando solo el tag."""
    o = obs_desde_tag(t_cam, r_cam, montaje)
    return pose_desde_obs(o, o.dth, dock)


def remontar(obs: ObsTag, viejo: MontajeCamara, nuevo: MontajeCamara) -> ObsTag:
    """Una lectura pasada al marco base con el montaje `viejo`, recalculada con `nuevo`
    (x, y y giro; el pitch no se puede rehacer sin la imagen). La usan la calibración del
    montaje y la cámara simulada cuando el tablero cambia camara.montaje en vivo."""
    u, v = obs.fx - viejo.x, obs.fy - viejo.y
    c, s = math.cos(viejo.yaw), math.sin(viejo.yaw)
    ax, ay = c * u + s * v, -s * u + c * v          # en el marco de la cámara nivelada
    c2, s2 = math.cos(nuevo.yaw), math.sin(nuevo.yaw)
    return ObsTag(c2 * ax - s2 * ay + nuevo.x, s2 * ax + c2 * ay + nuevo.y,
                  wrap(obs.dth - (nuevo.yaw - viejo.yaw)))
