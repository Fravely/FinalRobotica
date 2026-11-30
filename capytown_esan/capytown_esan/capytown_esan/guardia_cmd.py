#!/usr/bin/env python3
"""Guardia de /cmd_vel: el único nodo que publica /cmd_vel durante la carrera.

Entradas:
  /cmd_vel_auto    (Twist)  lo que pide el piloto (nodo carrito)
  /cmd_vel_teleop  (Twist)  el control manual del tablero (cuenta como intervención)
  /guardia/estop   (Bool)   E-STOP del tablero: mientras sea true, cero
  /granprix/enlace (Bool)   el carrito avisa si hay broker (vigilante, sección 2)

Reglas, en orden:
  1. E-STOP activo, enlace en false o enlace sin noticias por `timeout_enlace` s -> cero.
     Si el nodo carrito se cae, deja de llegar el enlace y el robot se detiene.
  2. Teleoperación reciente -> se reenvía.
  3. Piloto reciente -> se reenvía.
  4. Nada reciente -> manda cero durante 0,5 s y se calla (para no pelear con otras
     herramientas cuando la carrera no corre).
Siempre recorta a 0,20 m/s y 0,8 rad/s (límites del reto).
"""
import json
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from std_msgs.msg import Bool, String


class Guardia(Node):
    def __init__(self):
        super().__init__('guardia_cmd')
        self.declare_parameter('max_lineal', 0.20)
        self.declare_parameter('max_angular', 0.80)
        self.declare_parameter('timeout_cmd', 0.40)
        self.declare_parameter('timeout_enlace', 0.60)
        self.declare_parameter('requiere_enlace', True)
        self.declare_parameter('rate_hz', 20.0)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.max_v = float(g('max_lineal'))
        self.max_w = float(g('max_angular'))
        self.t_cmd = float(g('timeout_cmd'))
        self.t_enl = float(g('timeout_enlace'))
        self.requiere_enlace = bool(g('requiere_enlace'))

        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.pub_estado = self.create_publisher(String, '/guardia/estado', 10)
        self.create_subscription(Twist, '/cmd_vel_auto', self._auto, 10)
        self.create_subscription(Twist, '/cmd_vel_teleop', self._teleop, 10)
        self.create_subscription(Bool, '/guardia/estop', self._estop, 10)
        self.create_subscription(Bool, '/granprix/enlace', self._enlace, 10)

        self.auto = (None, 0.0)
        self.tele = (None, 0.0)
        self.estop = False
        self.enlace = (False, 0.0)
        self.callado_desde = None
        self.ultimo_motivo = ''
        self.t_estado = 0.0
        self.create_timer(1.0 / float(g('rate_hz')), self._ciclo)
        self.get_logger().info(
            f'guardia: límites {self.max_v:.2f} m/s, {self.max_w:.2f} rad/s; '
            f'requiere enlace={self.requiere_enlace}')

    def _auto(self, m):
        self.auto = (m, time.monotonic())

    def _teleop(self, m):
        self.tele = (m, time.monotonic())

    def _estop(self, m):
        if bool(m.data) != self.estop:
            self.get_logger().warn('E-STOP ACTIVO' if m.data else 'E-STOP liberado')
        self.estop = bool(m.data)

    def _enlace(self, m):
        self.enlace = (bool(m.data), time.monotonic())

    def _recortar(self, m):
        t = Twist()
        t.linear.x = float(max(-self.max_v, min(self.max_v, m.linear.x)))
        t.angular.z = float(max(-self.max_w, min(self.max_w, m.angular.z)))
        return t

    def _ciclo(self):
        ahora = time.monotonic()
        motivo, salida = '', None
        enl_ok, t_enl = self.enlace
        if self.estop:
            motivo = 'estop'
        elif self.requiere_enlace and (not enl_ok or ahora - t_enl > self.t_enl):
            motivo = 'sin enlace' if ahora - t_enl <= self.t_enl else 'carrito sin latido'
        if motivo:
            salida = Twist()
        else:
            m, t = self.tele
            if m is not None and ahora - t < self.t_cmd:
                salida, motivo = self._recortar(m), 'teleop'
            else:
                m, t = self.auto
                if m is not None and ahora - t < self.t_cmd:
                    salida, motivo = self._recortar(m), 'auto'
        if salida is None:
            # nada reciente: frena medio segundo y se calla
            if self.callado_desde is None:
                self.callado_desde = ahora
            if ahora - self.callado_desde < 0.5:
                self.pub.publish(Twist())
            motivo = 'en reposo'
        else:
            self.callado_desde = None
            if self.estop or motivo in ('sin enlace', 'carrito sin latido'):
                # cero mientras dure, salvo que nadie esté mandando nada hace rato
                if (self.auto[0] is not None and ahora - self.auto[1] < 5.0) or self.estop:
                    self.pub.publish(salida)
            else:
                self.pub.publish(salida)
        if motivo != self.ultimo_motivo:
            alguna_vez = self.auto[0] is not None or self.enlace[1] > 0.0
            if motivo in ('estop', 'sin enlace', 'carrito sin latido') and (alguna_vez or self.estop):
                self.get_logger().warn(f'parada: {motivo}')
            self.ultimo_motivo = motivo
        if ahora - self.t_estado > 0.5:
            self.t_estado = ahora
            self.pub_estado.publish(String(data=json.dumps({'motivo': motivo, 'estop': self.estop})))


def main():
    rclpy.init()
    n = Guardia()
    try:
        rclpy.spin(n)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            n.pub.publish(Twist())
        except Exception:  # noqa: BLE001
            pass
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
