#!/usr/bin/env python3
"""M1 (y M5) de la Misión 1: una recta y su registro en mision1_medidas.csv.

    ros2 run capytown_esan ensayo_recta                       # 1,0 m frenando por odometría
    ros2 run capytown_esan ensayo_recta --distancia 2.0       # un tramo de la carrera (M5)
    ros2 run capytown_esan ensayo_recta --por-tiempo          # como el Anexo B: 10 s a 0,10 m/s

Por defecto frena cuando /odom llega a la distancia, con el sostén de rumbo de la carrera
(así se mide lo que hará el carrito en la tanda). Pide la cinta y el desvío lateral.
"""
import argparse
import math
import os
import time

import rclpy
from geometry_msgs.msg import Twist

from capytown_esan.herramientas_ros import NodoEnsayo, agregar_fila_m1, leer_float, nueva_primitiva


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--distancia', type=float, default=1.0, help='m según /odom')
    ap.add_argument('--v', type=float, default=None, help='m/s (por defecto el de carrera.yaml)')
    ap.add_argument('--por-tiempo', action='store_true', help='10 s a v fija, sin frenar por odometría')
    ap.add_argument('--repetir', type=int, default=1)
    ap.add_argument('--csv', default='mision1_medidas.csv')
    ap.add_argument('--config', default=None)
    ap.add_argument('--nota', default='')
    ap.add_argument('--sin-preguntar', action='store_true')
    a, _ = ap.parse_known_args()

    rclpy.init()
    n = NodoEnsayo('ensayo_recta', v=a.v, config=a.config)
    ruta = os.path.abspath(a.csv)
    try:
        if not n.esperar_odom():
            print('[ERROR] no llega /odom: lancen el bringup y revisen ROS_DOMAIN_ID. teleop_key cerrado.')
            return
        m = n.cfg.movimiento
        modo = 'por tiempo (10 s)' if a.por_tiempo else f'{a.distancia:.2f} m por odometría'
        print(f' Recta {modo} a {m.v_lineal:.2f} m/s. CSV: {ruta}')
        for i in range(a.repetir):
            input(f'\n [{i + 1}/{a.repetir}] Robot en la línea de inicio. ENTER para avanzar (Ctrl+C sale)... ')
            n.pub_reset.publish(__import__('std_msgs.msg', fromlist=['Empty']).Empty())
            n.esperar(1.0)
            if a.por_tiempo:
                tw = Twist()
                tw.linear.x = float(m.v_lineal)
                fin = time.monotonic() + 10.0
                while time.monotonic() < fin:
                    n.pub.publish(tw)
                    n.esperar(0.1)
                n.frenar()
                n.esperar(1.5)
            else:
                n.ejecutar([nueva_primitiva('avance', a.distancia, 'ensayo')])
            x, y, th = n.odom
            print(f'   /odom: x = {x:.4f} m   y = {y:+.4f} m   yaw = {math.degrees(th):+.2f}°')
            if a.sin_preguntar:
                continue
            real = leer_float('   distancia REAL con cinta (m; ENTER = no registrar): ')
            if real is None:
                print('   no se registró.')
                continue
            if real > 5:
                real /= 100.0
                print(f'   (lo tomo como cm -> {real:.4f} m)')
            lat = leer_float('   desvío lateral (cm, + izquierda; ENTER = 0): ')
            c = agregar_fila_m1(ruta, 'recta', {
                'cinta_o_transportador': f'{real:.4f}', 'odom': f'{x:.4f}',
                'desvio_lateral': f'{(lat or 0.0):.2f}',
                'notas': f'ensayo_recta {modo} v={m.v_lineal:g} y_odom={y:+.4f} {a.nota}'.strip()})
            print(f'   corrida {c} guardada · cinta/odom = {real / x:.4f}')
    except KeyboardInterrupt:
        print('\n abortado')
    finally:
        n.frenar()
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
