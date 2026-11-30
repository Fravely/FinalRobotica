#!/usr/bin/env python3
"""Recta en lazo cerrado: avanza hasta que /odom (ya calibrada) marque la distancia objetivo.

Con r calibrado, /odom coincide con la cinta, asi que frenar cuando /odom llega a 1.000 m
deja al robot fisicamente en ~1.00 m de forma repetible (no depende del arranque de
ros2 topic pub ni del tiempo). Los ultimos 15 cm los hace mas lento para que el freno
no lo pase de largo.

Uso (dentro de ros2_dev, bringup corriendo, desde la carpeta del paquete):
  python3 scripts/recta_hasta.py                 # objetivo 1.000 m, CSV recta_1m.csv
  python3 scripts/recta_hasta.py --objetivo 1.0 --anticipo 0.005
  python3 scripts/recta_hasta.py --csv validacion_recta.csv
--anticipo: cuanto antes del objetivo frena (m). Si se pasa sistematicamente 5 mm, usa 0.005.
"""
import argparse
import csv
import math
import os
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import Empty
from rcl_interfaces.srv import GetParameters

HEADER = ['corrida', 'r', 'objetivo', 'd_real', 'd_odom', 'error_%', 'desvio_lateral']


def yaw_from_quat(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def leer_float(texto):
    while True:
        s = input(texto).strip().replace(',', '.')
        try:
            return float(s)
        except ValueError:
            print('   Valor no valido, escribe solo el numero.')


class RectaHasta(Node):
    def __init__(self):
        super().__init__('recta_hasta')
        self.pub_cmd = self.create_publisher(Twist, '/cmd_vel', 10)
        self.pub_reset = self.create_publisher(Empty, '/odom_reset', 10)
        self.odom = None
        self.create_subscription(Odometry, '/odom', self._cb, 10)
        self.cli = self.create_client(GetParameters, '/odom_corrector/get_parameters')

    def _cb(self, msg):
        self.odom = msg

    def spin_for(self, seg):
        fin = time.time() + seg
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)

    def esperar_conexiones(self, timeout=10.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            rclpy.spin_once(self, timeout_sec=0.1)
            if (self.pub_cmd.get_subscription_count() > 0
                    and self.pub_reset.get_subscription_count() > 0
                    and self.odom is not None):
                return True
        return False

    def leer_r(self):
        if not self.cli.wait_for_service(timeout_sec=3.0):
            return None
        req = GetParameters.Request()
        req.names = ['wheel_radius']
        fut = self.cli.call_async(req)
        rclpy.spin_until_future_complete(self, fut, timeout_sec=3.0)
        return None if fut.result() is None else fut.result().values[0].double_value

    def frenar(self):
        try:
            for _ in range(10):
                self.pub_cmd.publish(Twist())
                self.spin_for(0.05)
        except Exception:
            pass

    def avanzar_hasta(self, objetivo, anticipo, v=0.10, v_lenta=0.05, zona_lenta=0.15):
        self.pub_reset.publish(Empty())
        self.spin_for(1.0)
        meta = objetivo - anticipo
        tw = Twist()
        t0 = time.time()
        max_t = 3.0 * objetivo / v_lenta
        ult = -1
        while rclpy.ok():
            x = self.odom.pose.pose.position.x
            if x >= meta:
                break
            tw.linear.x = v if (meta - x) > zona_lenta else v_lenta
            self.pub_cmd.publish(tw)
            rclpy.spin_once(self, timeout_sec=0.05)
            dec = int(x * 10)
            if dec != ult:
                ult = dec
                print(f'   x = {x:.3f} m', flush=True)
            if time.time() - t0 > max_t:
                print('   [AVISO] tiempo maximo alcanzado, freno de seguridad.')
                break
        self.frenar()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--objetivo', type=float, default=1.0)
    ap.add_argument('--anticipo', type=float, default=0.0)
    ap.add_argument('--csv', default='recta_1m.csv')
    args = ap.parse_args()

    rclpy.init()
    node = RectaHasta()
    path = os.path.join(os.getcwd(), args.csv)
    try:
        if not node.esperar_conexiones():
            print('[ERROR] Sin conexion: revisa entorno.sh, bringup y que teleop_key este cerrado.')
            return
        r = node.leer_r()
        print(f' r activo = {r} m | objetivo = {args.objetivo:.3f} m | anticipo = {args.anticipo:.3f} m')
        input(' Robot en la linea de inicio. ENTER para avanzar (Ctrl+C aborta)... ')
        node.avanzar_hasta(args.objetivo, args.anticipo)
        node.spin_for(2.0)
        p = node.odom.pose.pose
        x, y = p.position.x, p.position.y
        print(f'\n /odom final: x = {x:.4f} m  y = {y:+.4f} m  '
              f'yaw = {math.degrees(yaw_from_quat(p.orientation)):+.2f} grados')
        d_real = leer_float('   d_real con cinta (m, ej. 0.998): ')
        if d_real > 3.0:
            d_real /= 100.0
            print(f'   (lo tomo como cm -> {d_real:.4f} m)')
        lat_cm = leer_float('   desvio lateral (cm, + izq / - der): ')
        if abs(lat_cm) < 0.3 and lat_cm != 0.0:
            print('   (ojo: parece un valor en metros; se registra como cm tal cual)')
        err = abs(d_real - x) / d_real * 100.0
        nuevo = not os.path.exists(path)
        n = 1
        if not nuevo:
            with open(path, newline='') as f:
                n = sum(1 for _ in f)
        with open(path, 'a', newline='') as f:
            w = csv.writer(f)
            if nuevo:
                w.writerow(HEADER)
            w.writerow([n, f'{r:.5f}', f'{args.objetivo:.3f}', f'{d_real:.4f}', f'{x:.4f}',
                        f'{err:.2f}', f'{lat_cm / 100.0:.3f}'])
        print(f'\n   error odom vs cinta = {err:.2f} %   '
              f'| distancia al objetivo (cinta) = {(d_real - args.objetivo) * 100:+.1f} cm')
        print(f'   CSV: {path}')
    except KeyboardInterrupt:
        print('\n Abortado.')
    finally:
        node.frenar()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
