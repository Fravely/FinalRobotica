#!/usr/bin/env python3
"""Verificacion del angulo girado con el giroscopio de /imu (independiente de las ruedas).

Uso (otra terminal, bringup corriendo, robot QUIETO al iniciar):
  python3 scripts/imu_giro.py
  1) Durante 3 s mide el sesgo del giroscopio (el robot no debe moverse).
  2) Cuando diga LISTO, lanza el giro (calibrate_beff) en otra terminal.
  3) Cuando el robot se detenga, Ctrl+C aqui: imprime el angulo total girado.
Es solo una verificacion del transportador; el valor oficial sigue siendo el medido.
"""
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu


class ImuGiro(Node):
    def __init__(self):
        super().__init__('imu_giro')
        self.total = 0.0
        self.bias = 0.0
        self.muestras = []
        self.estado = 'sesgo'
        self.t_ini = time.monotonic()
        self.t_last = None
        self.t_print = 0.0
        self.n = 0
        self.create_subscription(Imu, '/imu', self._cb, qos_profile_sensor_data)

    def _cb(self, m):
        ahora = time.monotonic()
        wz = m.angular_velocity.z
        self.n += 1
        if self.estado == 'sesgo':
            self.muestras.append(wz)
            if ahora - self.t_ini > 3.0 and len(self.muestras) > 10:
                self.bias = sum(self.muestras) / len(self.muestras)
                self.estado = 'giro'
                print(f' LISTO. sesgo = {math.degrees(self.bias):+.3f} grados/s '
                      f'({len(self.muestras)} muestras). Lanza el giro ahora.', flush=True)
            self.t_last = ahora
            return
        if self.t_last is not None:
            dt = ahora - self.t_last
            if 0.0 < dt < 0.5:
                self.total += (wz - self.bias) * dt
        self.t_last = ahora
        if ahora - self.t_print > 1.0:
            self.t_print = ahora
            print(f'   giro acumulado IMU = {math.degrees(self.total):+8.1f} grados', flush=True)


def main():
    rclpy.init()
    node = ImuGiro()
    print(' Midiendo sesgo del giroscopio 3 s: NO muevas el robot...', flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        g = math.degrees(node.total)
        print('\n ==============================================')
        print(f'  Angulo girado segun IMU: {abs(g):.1f} grados '
              f'({"horario" if g < 0 else "antihorario"})')
        print('  Comparalo con el transportador. Si difieren mas de 5 grados, re-mide.')
        print(' ==============================================')
        if node.n == 0:
            print('  [AVISO] No llego ningun mensaje de /imu: revisa ros2 topic hz /imu')
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
