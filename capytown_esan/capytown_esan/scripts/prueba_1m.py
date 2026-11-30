#!/usr/bin/env python3
"""RC-0 Parte B - Una corrida de la recta de 1.0 m y su registro en linea_recta.csv.

Hace exactamente la secuencia del Anexo B del enunciado:
  1) /odom_reset  ->  pose en cero
  2) /cmd_vel linear.x = 0.10 m/s, 100 mensajes a 10 Hz (10 s)
  3) freno (Twist vacio)
  4) espera a que el robot se detenga y lee /odom
Luego pide la medida con cinta (d_real) y el desvio lateral, calcula el error
y agrega una fila a linea_recta.csv (columnas pedidas por el RC-0).

Uso (dentro de ros2_dev, con el bringup corriendo y ROS_DOMAIN_ID=20):
  python3 prueba_recta.py              # mueve el robot y registra la corrida
  python3 prueba_recta.py --sin-mover  # no mueve: solo lee /odom y registra
El CSV se escribe en la carpeta desde donde se ejecuta.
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

CSV_NAME = 'linea_recta.csv'
HEADER = ['corrida', 'r', 'd_real', 'd_odom', 'error_%', 'desvio_lateral']
LIMITE_PCT = 2.0


def yaw_from_quat(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def leer_float(texto):
    while True:
        s = input(texto).strip().replace(',', '.')
        try:
            return float(s)
        except ValueError:
            print('   Valor no valido, escribe solo el numero (ej. 1.032).')


class PruebaRecta(Node):
    def __init__(self):
        super().__init__('prueba_recta')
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
        """Espera a que la placa escuche /cmd_vel y odom_corrector escuche /odom_reset."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            rclpy.spin_once(self, timeout_sec=0.1)
            if (self.pub_cmd.get_subscription_count() > 0
                    and self.pub_reset.get_subscription_count() > 0
                    and self.odom is not None):
                return True
        return False

    def leer_parametros(self):
        if not self.cli.wait_for_service(timeout_sec=3.0):
            return None, None
        req = GetParameters.Request()
        req.names = ['wheel_radius', 'wheel_separation']
        fut = self.cli.call_async(req)
        rclpy.spin_until_future_complete(self, fut, timeout_sec=3.0)
        if fut.result() is None:
            return None, None
        v = fut.result().values
        return v[0].double_value, v[1].double_value

    def frenar(self):
        for _ in range(10):
            self.pub_cmd.publish(Twist())
            self.spin_for(0.05)

    def reset_odom(self):
        self.pub_reset.publish(Empty())
        self.spin_for(1.0)

    def recta(self, v=0.10, n=100, hz=10.0):
        tw = Twist()
        tw.linear.x = v
        periodo = 1.0 / hz
        t_sig = time.time()
        for i in range(n):
            self.pub_cmd.publish(tw)
            t_sig += periodo
            while time.time() < t_sig:
                rclpy.spin_once(self, timeout_sec=0.005)
            if (i + 1) % 10 == 0:
                print(f'   ... {i + 1}/{n} mensajes', flush=True)
        self.frenar()


def filas_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline='') as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sin-mover', action='store_true',
                    help='no mueve el robot; solo lee /odom y registra')
    args = ap.parse_args()

    rclpy.init()
    node = PruebaRecta()
    path = os.path.join(os.getcwd(), CSV_NAME)
    try:
        print('=' * 60)
        print(' RC-0 Parte B - recta de 1.0 m (A3: B4-C4, oeste -> este)')
        print('=' * 60)
        if not node.esperar_conexiones():
            print('[ERROR] No hay conexion con el robot. Revisa:')
            print('  - export ROS_DOMAIN_ID=20 en ESTA terminal')
            print('  - bringup lanzado (ros2 node list debe mostrar /odom_corrector)')
            print('  - teleop_key cerrado (publica velocidad cero y frena el robot)')
            return

        r, b = node.leer_parametros()
        if r is None:
            r = leer_float('No pude leer wheel_radius del nodo. Escribelo (m): ')
        print(f' Parametros activos en odom_corrector: r = {r:.5f} m   b_eff = {b} m')

        if not args.sin_mover:
            input('\n Robot con el eje de ruedas sobre la linea A4|B4, mirando al este.'
                  '\n ENTER para resetear /odom y avanzar 10 s (Ctrl+C aborta)... ')
            node.reset_odom()
            o = node.odom.pose.pose.position
            print(f'   /odom tras reset: x={o.x:.4f}  y={o.y:.4f}')
            node.recta(n=106)
            print('   Freno enviado. Esperando 2 s a que el robot se detenga...')
            node.spin_for(2.0)
        else:
            node.spin_for(0.5)

        p = node.odom.pose.pose
        x, y = p.position.x, p.position.y
        yaw = math.degrees(yaw_from_quat(p.orientation))
        d_odom = x
        print('\n ---- Lectura de /odom ----')
        print(f'   x = {x:.4f} m  (d_odom)   y = {y:+.4f} m   yaw = {yaw:+.2f} grados')
        print(f'   distancia euclidiana = {math.hypot(x, y):.4f} m')

        print('\n Mide con cinta desde la linea de inicio hasta el EJE de las ruedas.')
        d_real = leer_float('   d_real (en metros, ej. 1.035): ')
        lat_cm = leer_float('   desvio lateral (en cm, + izquierda / - derecha, 0 si no hay): ')
        desvio = lat_cm / 100.0

        error = abs(d_real - d_odom) / d_real * 100.0
        r_sug = r * d_real / d_odom

        filas = filas_csv(path)
        corrida = len(filas) + 1
        nuevo = not os.path.exists(path)
        with open(path, 'a', newline='') as f:
            w = csv.writer(f)
            if nuevo:
                w.writerow(HEADER)
            w.writerow([corrida, f'{r:.5f}', f'{d_real:.3f}', f'{d_odom:.4f}',
                        f'{error:.2f}', f'{desvio:.3f}'])

        print('\n ---- Resultado ----')
        print(f'   corrida {corrida}: error = {error:.2f} %  '
              f'({"OK <= 2 %" if error <= LIMITE_PCT else "SUPERA 2 %"})')
        print(f'   r que haria coincidir esta corrida: {r:.5f} x {d_real:.3f} / {d_odom:.4f}'
              f' = {r_sug:.5f} m')

        # Resumen de las corridas hechas con el r actual
        mismas = [f for f in filas_csv(path) if abs(float(f['r']) - r) < 1e-6]
        if mismas:
            ratios = [float(f['d_real']) / float(f['d_odom']) for f in mismas]
            errores = [float(f['error_%']) for f in mismas]
            r_prom = r * sum(ratios) / len(ratios)
            print(f'\n   Corridas con r = {r:.5f}: {len(mismas)}  '
                  f'| errores: {", ".join(f"{e:.2f}" for e in errores)} %')
            if len(mismas) >= 3:
                print(f'   r_nuevo con el promedio de esas corridas = {r_prom:.5f} m')
        print(f'\n CSV: {path}')
    except KeyboardInterrupt:
        print('\n Abortado.')
    finally:
        node.frenar()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
