"""Ejecutor de primitivas: giro en el sitio y avance recto, cerrados sobre la odometría.

"Lazo abierto" en el reto significa que en el tramo no se usa el tag: el carrito confía en
su odometría y en las escalas estimadas. Aquí cada primitiva frena cuando la odometría
(o la IMU, para los giros, si se elige) acumula el objetivo, que ya viene dividido por la
escala: para avanzar L reales se piden L / cd de odometría.

Durante el avance se sostiene el rumbo de odometría con un control proporcional: así el
carrito no se abre por diferencias entre motores.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geometria import wrap


@dataclass
class Primitiva:
    tipo: str                 # 'giro' (rad) | 'avance' (m) | 'espera' (s)
    objetivo: float           # en unidades de odometría, con signo
    etiqueta: str = ""
    acumulado: float = 0.0
    t_inicio: float | None = None
    t_max: float = 30.0
    rumbo_ref: float | None = None
    terminada: bool = False
    timeout: bool = False
    servo: bool = False       # en el final del avance, apuntar al tag del dock


@dataclass
class Acumulados:
    """Lo que midió la odometría durante un tramo (para el estimador de escalas)."""
    distancia: float = 0.0    # m, suma de |avance| con signo de cada primitiva
    angulo: float = 0.0       # rad, giro total con signo (giros + deriva de los avances)
    detalle: list = field(default_factory=list)


class Ejecutor:
    def __init__(self, mov):
        self.m = mov
        self.cola: list[Primitiva] = []
        self.actual: Primitiva | None = None
        self.pausado = False
        self.t_fin_pausa_entre: float | None = None
        self.v_cmd = 0.0
        self.w_cmd = 0.0
        self.t_ultimo = None
        self.odom_prev = None     # (x, y, th)
        self.giro_prev = None     # yaw de la fuente de giro (odom o imu, sin envolver)
        self.t_odom = None
        self.yaw_odom = 0.0
        self.acum = Acumulados()
        self.ultimo_timeout: Primitiva | None = None
        self.rumbo_tag = None     # (t, rumbo al centro del tag en el marco base [rad])
        self.servo_activo = False

    # ------------------------------------------------------------------ entrada
    def cargar(self, primitivas: list[Primitiva]) -> None:
        self.cola = list(primitivas)
        self.actual = None
        self.t_fin_pausa_entre = None
        self.ultimo_timeout = None

    def cancelar(self) -> None:
        self.cola = []
        self.actual = None
        self.t_fin_pausa_entre = None

    def reiniciar_acumulados(self) -> Acumulados:
        viejo = self.acum
        self.acum = Acumulados()
        return viejo

    @property
    def ocupado(self) -> bool:
        return self.actual is not None or bool(self.cola) or self.t_fin_pausa_entre is not None

    def pausar(self) -> None:
        self.pausado = True

    def reanudar(self) -> None:
        if self.pausado and self.actual is not None:
            self.actual.t_inicio = None  # el tiempo límite vuelve a contar al reanudar
        self.pausado = False

    def actualizar_odom(self, t: float, x: float, y: float, th: float) -> None:
        if self.odom_prev is not None:
            x0, y0, th0 = self.odom_prev
            dx, dy = x - x0, y - y0
            ds = dx * math.cos(th0) + dy * math.sin(th0)
            dth = wrap(th - th0)
            self.acum.distancia += ds
            if self.m.fuente_giro == "odom":
                self.acum.angulo += dth
            p = self.actual
            if p is not None and not p.terminada:
                if p.tipo == "avance":
                    p.acumulado += ds
                elif p.tipo == "giro" and self.m.fuente_giro == "odom":
                    p.acumulado += dth
        self.odom_prev = (x, y, th)
        self.yaw_odom = th
        self.t_odom = t

    def actualizar_giro_imu(self, t: float, yaw_acumulado: float) -> None:
        """Yaw integrado de la IMU (sin envolver). Solo se usa con fuente_giro = imu."""
        if self.m.fuente_giro != "imu":
            return
        if self.giro_prev is not None:
            d = yaw_acumulado - self.giro_prev
            self.acum.angulo += d
            p = self.actual
            if p is not None and p.tipo == "giro" and not p.terminada:
                p.acumulado += d
        self.giro_prev = yaw_acumulado

    # ------------------------------------------------------------------ salida
    def _rampa(self, actual: float, deseado: float, acel: float, dt: float) -> float:
        paso = acel * dt
        return actual + max(-paso, min(paso, deseado - actual))

    def comando(self, t: float) -> tuple[float, float]:
        dt = 0.05 if self.t_ultimo is None else max(0.0, min(0.2, t - self.t_ultimo))
        self.t_ultimo = t
        if self.pausado:
            self.v_cmd = self.w_cmd = 0.0
            return 0.0, 0.0
        if self.t_fin_pausa_entre is not None:
            if t < self.t_fin_pausa_entre:
                self.v_cmd = self.w_cmd = 0.0
                return 0.0, 0.0
            self.t_fin_pausa_entre = None
        if self.actual is None:
            if not self.cola:
                self.v_cmd = self.w_cmd = 0.0
                return 0.0, 0.0
            self.actual = self.cola.pop(0)
        p = self.actual
        if p.t_inicio is None:
            p.t_inicio = t
            if p.tipo == "avance":
                p.rumbo_ref = self.yaw_odom
                p.t_max = abs(p.objetivo) / (0.5 * self.m.v_lineal) + 4.0
            elif p.tipo == "giro":
                p.t_max = abs(p.objetivo) / (0.5 * self.m.v_angular) + 4.0
            else:
                p.t_max = p.objetivo + 1.0

        if p.tipo == "espera":
            if t - p.t_inicio >= p.objetivo:
                return self._terminar(p, t)
            return 0.0, 0.0

        if t - p.t_inicio > p.t_max:
            p.timeout = True
            self.ultimo_timeout = p
            self.cola = []
            return self._terminar(p, t, pausa=False)

        # extrapolación entre muestras de odometría (llega a ~11 Hz)
        extra = 0.0
        if self.t_odom is not None:
            h = max(0.0, min(0.15, t - self.t_odom))
            extra = (self.v_cmd if p.tipo == "avance" else self.w_cmd) * h
        signo = 1.0 if p.objetivo >= 0 else -1.0
        hecho = (p.acumulado + extra) * signo
        resta = abs(p.objetivo) - hecho

        if p.tipo == "avance":
            if resta <= self.m.anticipo_m:
                return self._terminar(p, t)
            z = max(1e-6, self.m.zona_lenta_m)
            v_des = self.m.v_lenta + (self.m.v_lineal - self.m.v_lenta) * min(1.0, resta / z)
            self.v_cmd = self._rampa(self.v_cmd, signo * v_des, self.m.acel_lineal, dt)
            self.servo_activo = False
            rt = self.rumbo_tag
            if (p.servo and self.m.servo_tag and signo > 0 and resta < self.m.servo_desde_m
                    and rt is not None and t - rt[0] < 0.25):
                # apunta el centro del carrito al centro del tag: el rumbo al tag sale de la
                # posición del tag en la imagen, que es precisa (no depende del giro del tag)
                w = self.m.kp_servo * rt[1]
                p.rumbo_ref = self.yaw_odom  # si se pierde el tag, sigue derecho desde aquí
                self.servo_activo = True
            else:
                err = wrap(p.rumbo_ref - self.yaw_odom) if p.rumbo_ref is not None else 0.0
                w = self.m.kp_rumbo * err
            self.w_cmd = max(-self.m.w_max_rumbo, min(self.m.w_max_rumbo, w))
        else:
            if resta <= math.radians(self.m.anticipo_deg):
                return self._terminar(p, t)
            z = max(1e-6, math.radians(self.m.zona_lenta_deg))
            w_des = self.m.w_lenta + (self.m.v_angular - self.m.w_lenta) * min(1.0, resta / z)
            self.w_cmd = self._rampa(self.w_cmd, signo * w_des, self.m.acel_angular, dt)
            self.v_cmd = 0.0
        v = max(-self.m.max_lineal, min(self.m.max_lineal, self.v_cmd))
        w = max(-self.m.max_angular, min(self.m.max_angular, self.w_cmd))
        return v, w

    def _terminar(self, p: Primitiva, t: float, pausa: bool = True) -> tuple[float, float]:
        p.terminada = True
        self.acum.detalle.append((p.tipo, p.etiqueta, p.objetivo, p.acumulado, p.timeout))
        self.actual = None
        self.v_cmd = self.w_cmd = 0.0
        if pausa and self.m.pausa_entre_s > 0:
            self.t_fin_pausa_entre = t + self.m.pausa_entre_s
        return 0.0, 0.0


def primitivas_reales(movs, cd: float, ca: float, etiqueta: str = "",
                      servo: bool = False) -> list[Primitiva]:
    """[('giro', rad_reales) | ('avance', m_reales)] -> primitivas en unidades de odometría."""
    out = []
    for tipo, valor in movs:
        if tipo == "giro":
            if abs(valor) < math.radians(0.3):
                continue
            out.append(Primitiva("giro", valor / ca, etiqueta))
        elif tipo == "avance":
            if abs(valor) < 0.002:
                continue
            out.append(Primitiva("avance", valor / cd, etiqueta, servo=servo))
        elif tipo == "espera":
            out.append(Primitiva("espera", valor, etiqueta))
    return out
