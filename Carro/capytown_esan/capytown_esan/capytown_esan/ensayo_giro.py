#!/usr/bin/env python3
"""M2 de la Misión 1: un giro en el sitio con el ejecutor de la carrera y su registro.

    ros2 run capytown_esan ensayo_giro --angulo 90           # M2b, giro de cada dock
    ros2 run capytown_esan ensayo_giro --angulo 360          # M2a
    ros2 run capytown_esan ensayo_giro --angulo 90 --repetir 10

Gira hasta que /odom acumula el ángulo (con la zona lenta y el anticipo de la carrera),
muestra lo que midió /odom y la IMU, y pide el ángulo real (puntero o transportador).
Escribe la fila en mision1_medidas.csv (en la carpeta actual o --csv). Antihorario por
defecto, como en la carrera. No cambia ningún parámetro del robot.
"""
import argparse
import math
import os

import rclpy

from capytown_esan.herramientas_ros import NodoEnsayo, agregar_fila_m1, leer_float, nueva_primitiva


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--angulo', type=float, default=90.0, help='grados según /odom (+ antihorario)')
    ap.add_argument('--w', type=float, default=None, help='rad/s (por defecto el de carrera.yaml)')
    ap.add_argument('--repetir', type=int, default=1)
    ap.add_argument('--csv', default='mision1_medidas.csv')
    ap.add_argument('--config', default=None, help='carrera.yaml (para velocidades y anticipos)')
    ap.add_argument('--nota', default='')
    ap.add_argument('--sin-preguntar', action='store_true', help='no pide el ángulo real (solo prueba)')
    a, _ = ap.parse_known_args()

    rclpy.init()
    n = NodoEnsayo('ensayo_giro', w=a.w, config=a.config)
    marca = 'M2b' if abs(a.angulo) < 180 else 'M2a'
    ruta = os.path.abspath(a.csv)
    try:
        if not n.esperar_odom():
            print('[ERROR] no llega /odom: lancen el bringup y revisen ROS_DOMAIN_ID. teleop_key cerrado.')
            return
        m = n.cfg.movimiento
        print(f' Giro de {a.angulo:+.0f}° a {m.v_angular:.2f} rad/s (zona lenta {m.zona_lenta_deg:g}°, '
              f'anticipo {m.anticipo_deg:g}°). CSV: {ruta}')
        for i in range(a.repetir):
            input(f'\n [{i + 1}/{a.repetir}] Marca la posición del puntero. ENTER para girar (Ctrl+C sale)... ')
            n.medir_bias_imu(1.5)
            det = n.ejecutar([nueva_primitiva('giro', math.radians(a.angulo), 'ensayo')])
            odom_deg = math.degrees(det[-1][3]) if det else float('nan')
            imu_deg = math.degrees(n.imu_yaw)
            to = ' (TIMEOUT: ¿se mueve el robot?)' if det and det[-1][4] else ''
            print(f'   /odom acumuló {odom_deg:+.2f}°   IMU {imu_deg:+.2f}°{to}')
            if a.sin_preguntar:
                continue
            real = leer_float('   ángulo REAL girado (°, valor absoluto; ENTER = no registrar): ')
            if real is None:
                print('   no se registró.')
                continue
            c = agregar_fila_m1(ruta, 'giro', {'cinta_o_transportador': f'{abs(real):.2f}',
                                               'odom': f'{abs(odom_deg):.2f}',
                                               'notas': f'ensayo_giro w={m.v_angular:g} imu={imu_deg:+.2f} {a.nota}'.strip()},
                                marca=marca)
            print(f'   corrida {c} guardada · error real/odom = {(abs(real) / abs(odom_deg) - 1) * 100:+.2f} %')
    except KeyboardInterrupt:
        print('\n abortado')
    finally:
        n.frenar()
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
