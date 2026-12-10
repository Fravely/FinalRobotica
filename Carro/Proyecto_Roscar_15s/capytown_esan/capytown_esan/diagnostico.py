#!/usr/bin/env python3
"""Diagnóstico del carrito antes de ensayar o correr: revisa todo y deja un informe.

    ros2 run capytown_esan diagnostico                 # con el bringup corriendo
    ros2 run capytown_esan diagnostico --sin-camara    # si la cámara la tiene el nodo carrito

Escribe diagnostico_AAAAMMDD_HHMMSS.txt en la carpeta actual (sirve de captura para el
informe). Revisa: entorno ROS, bibliotecas (OpenCV, aruco, pupil_apriltags), cámara y
tags a la vista, tópicos y frecuencias, configuración, broker MQTT, NTP y disco.
"""
import argparse
import glob
import os
import platform
import shutil
import subprocess
import sys
import time

LINEAS = []


def out(txt=''):
    print(txt)
    LINEAS.append(txt)


def marca(ok, texto, detalle=''):
    out(f"  [{'OK' if ok else ('--' if ok is None else 'FALTA')}] {texto}" + (f' · {detalle}' if detalle else ''))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', default=None)
    ap.add_argument('--sin-camara', action='store_true')
    ap.add_argument('--sin-ros', action='store_true')
    ap.add_argument('--segundos', type=float, default=3.0, help='ventana para medir frecuencias')
    a, _ = ap.parse_known_args()
    out(f'Diagnóstico capytown_esan · {time.strftime("%Y-%m-%d %H:%M:%S")} · {platform.node()}')

    out('\n1. Entorno')
    out(f'  Python {sys.version.split()[0]} · {platform.platform()}')
    for v in ('ROS_DISTRO', 'ROS_DOMAIN_ID', 'ROS_LOCALHOST_ONLY', 'GRANPRIX_EQUIPO', 'GRANPRIX_BROKER'):
        out(f'  {v} = {os.environ.get(v, "(no definida)")}')
    marca(os.environ.get('ROS_DISTRO') == 'humble', 'ROS 2 Humble')
    if os.environ.get('ROS_LOCALHOST_ONLY') != '1':
        out('  [--] ROS_LOCALHOST_ONLY no es 1: el reto lo pide en la red de la carrera (en el hotspot del robot no importa)')
    out(f'  GRANPRIX_MQTT_CLAVE {"definida" if os.environ.get("GRANPRIX_MQTT_CLAVE") else "no definida"}')

    out('\n2. Bibliotecas')
    try:
        import numpy
        marca(True, 'numpy', numpy.__version__)
    except ImportError:
        marca(False, 'numpy')
    try:
        import cv2
        marca(True, 'OpenCV', cv2.__version__)
        ar = hasattr(cv2, 'aruco')
        marca(ar, 'cv2.aruco', 'API nueva' if ar and hasattr(cv2.aruco, 'ArucoDetector') else 'API vieja' if ar else '')
        marca(ar and hasattr(cv2.aruco, 'DICT_APRILTAG_36h11'), 'diccionario AprilTag 36h11 en OpenCV')
        marca(hasattr(cv2, 'solvePnPRefineLM'), 'solvePnPRefineLM', 'si falta se usa solvePnP iterativo')
    except ImportError:
        marca(False, 'OpenCV (sin él no hay cámara ni video)')
    try:
        import pupil_apriltags  # noqa: F401
        marca(True, 'pupil_apriltags (opcional)')
    except ImportError:
        marca(None, 'pupil_apriltags no está (no hace falta: se usa cv2.aruco)')
    try:
        import yaml  # noqa: F401
        marca(True, 'PyYAML')
    except ImportError:
        marca(False, 'PyYAML')
    try:
        import matplotlib  # noqa: F401
        marca(True, 'matplotlib (gráficas de analizar_tanda)')
    except ImportError:
        marca(None, 'matplotlib no está (analizar_tanda hace el resumen sin gráficas)')

    out('\n3. Configuración')
    cfg = None
    try:
        from capytown_esan.medir_tag import ruta_config_defecto
        from capytown_esan.nucleo import config as CF
        ruta = a.config or ruta_config_defecto()
        cfg, avisos = CF.cargar(ruta)
        marca(True, f'carrera.yaml: {ruta}')
        out(f'  equipo {cfg.equipo} · modo {cfg.modo} · estrategia {cfg.estrategia} · '
            f'estaciones {cfg.estaciones.modo} · broker {cfg.red.broker}:{cfg.red.puerto}')
        out(f'  v {cfg.movimiento.v_lineal} m/s · w {cfg.movimiento.v_angular} rad/s · servo al tag '
            f'{cfg.movimiento.servo_tag} · fusión de rumbo {cfg.pit.fusion_rumbo}')
        m = cfg.montaje
        import math
        out(f'  cámara: montaje x={m.x:.3f} y={m.y:.3f} yaw={math.degrees(m.yaw):.2f}° pitch={math.degrees(m.pitch):.2f}°')
        if abs(m.yaw) < 1e-9:
            out('  [--] montaje.yaw_deg = 0: ¿ya corrieron calibrar_montaje?')
        for av in avisos:
            out(f'  [--] {av}')
    except Exception as e:  # noqa: BLE001
        marca(False, f'no se pudo cargar la configuración: {e}')

    out('\n4. Cámara')
    vids = sorted(glob.glob('/dev/video*'))
    marca(bool(vids), 'dispositivos de video', ', '.join(vids) or 'ninguno (¿el contenedor tiene /dev/video*?)')
    if not a.sin_camara and cfg is not None and cfg.camara.backend == 'camara':
        try:
            import cv2
            from capytown_esan.medir_tag import preparar
            cfg2, k, det, tam = preparar(a.config)
            out(f'  intrínsecos: {k.origen}')
            cap = cv2.VideoCapture(int(cfg.camara.dispositivo) if str(cfg.camara.dispositivo).isdigit() else cfg.camara.dispositivo)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.camara.ancho)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.camara.alto)
            if not cap.isOpened():
                marca(False, f'abrir la cámara {cfg.camara.dispositivo}', '¿la tiene el nodo carrito u otro programa?')
            else:
                t0, n, ids, forma = time.time(), 0, set(), None
                while time.time() - t0 < 3.0:
                    ok, img = cap.read()
                    if not ok:
                        break
                    n += 1
                    forma = img.shape
                    if det.listo:
                        for d in det.detectar(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), k, tam):
                            ids.add(d['id'])
                cap.release()
                fps = n / max(1e-3, time.time() - t0)
                marca(n > 0, 'cuadros de la cámara', f'{forma[1]}x{forma[0]} a {fps:.1f} fps' if forma else 'ninguno')
                if forma and (forma[1], forma[0]) != (640, 480):
                    out('  [--] el reto pide video de 640x480')
                marca(bool(ids) or None, 'tags a la vista', ', '.join(map(str, sorted(ids))) or 'ninguno (pongan un tag delante para probar)')
                marca(det.listo, 'detector', det.nombre or det.error)
        except Exception as e:  # noqa: BLE001
            marca(False, f'prueba de cámara: {e}')

    if not a.sin_ros:
        out('\n5. ROS 2')
        try:
            import rclpy
            from rclpy.node import Node
            rclpy.init()
            nodo = Node('diagnostico_capytown')
            time.sleep(1.0)
            fin = time.time() + 1.5
            while time.time() < fin:
                rclpy.spin_once(nodo, timeout_sec=0.1)
            tipos = dict(nodo.get_topic_names_and_types())
            nodos = nodo.get_node_names()
            out(f'  nodos: {", ".join(sorted(nodos))}')
            for t in ('/odom_raw', '/odom', '/imu', '/battery', '/cmd_vel', '/scan', '/servo_s1', '/servo_s2'):
                marca(t in tipos if t not in ('/scan', '/servo_s1', '/servo_s2') else (t in tipos or None),
                      t, ', '.join(tipos.get(t, [])) or 'no está')
            marca('odom_corrector' in nodos, 'odom_corrector corriendo', '' if 'odom_corrector' in nodos else
                  'lancen: ros2 launch capytown_esan bringup.launch.py')
            # frecuencias
            import importlib
            cuentas = {}
            subs = []
            for t in ('/odom_raw', '/odom', '/imu', '/battery'):
                if t not in tipos:
                    continue
                mod, _, cls = tipos[t][0].partition('/msg/')
                try:
                    msg_t = getattr(importlib.import_module(mod + '.msg'), cls)
                except Exception:  # noqa: BLE001
                    continue
                cuentas[t] = 0
                from rclpy.qos import qos_profile_sensor_data

                def cb(_m, t=t):
                    cuentas[t] += 1
                subs.append(nodo.create_subscription(msg_t, t, cb, qos_profile_sensor_data))
            fin = time.time() + a.segundos
            while time.time() < fin:
                rclpy.spin_once(nodo, timeout_sec=0.05)
            for t, c in cuentas.items():
                hz = c / a.segundos
                esperado = {'/odom_raw': 10, '/odom': 10, '/imu': 20, '/battery': 0.5}.get(t, 1)
                marca(hz >= 0.8 * esperado, f'frecuencia {t}', f'{hz:.1f} Hz')
            nodo.destroy_node()
            rclpy.try_shutdown()
        except Exception as e:  # noqa: BLE001
            marca(False, f'ROS 2: {e}')
        rb = shutil.which('ros2')
        if rb:
            try:
                r = subprocess.run(['ros2', 'bag', 'record', '--help'], capture_output=True, text=True, timeout=15)
                marca('sqlite3' in r.stdout, 'ros2 bag record con sqlite3')
            except Exception as e:  # noqa: BLE001
                marca(False, f'ros2 bag: {e}')

    out('\n6. Red')
    if cfg is not None and cfg.red.broker:
        from capytown_esan.nucleo.mqtt_min import ClienteMQTT
        c = ClienteMQTT(cfg.red.broker, cfg.red.puerto, f'diag{cfg.equipo:02d}-{os.getpid()}',
                        usuario=cfg.usuario_mqtt, clave=os.environ.get('GRANPRIX_MQTT_CLAVE'))
        c.iniciar()
        fin = time.time() + 4.0
        while time.time() < fin and c.latencia is None:
            time.sleep(0.1)
        marca(c.conectado, f'broker MQTT {cfg.red.broker}:{cfg.red.puerto}',
              f'latencia {c.latencia * 1000:.1f} ms' if c.latencia else c.ultimo_error)
        c.detener()
        try:
            from capytown_esan.nucleo.sntp import desfase
            d, rt = desfase(cfg.red.ntp)
            marca(abs(d) <= 0.05, f'NTP {cfg.red.ntp}', f'desfase {d * 1000:+.1f} ms (máximo 50 ms), ida y vuelta {rt * 1000:.1f} ms')
        except Exception as e:  # noqa: BLE001
            marca(None, f'NTP {cfg.red.ntp} no responde', str(e))
    out('\n7. Disco')
    if cfg is not None:
        carpeta = cfg.registro.carpeta
        try:
            os.makedirs(carpeta, exist_ok=True)
            libre = shutil.disk_usage(carpeta).free / 1e9
            prueba = os.path.join(carpeta, '.prueba_escritura')
            with open(prueba, 'w') as f:
                f.write('ok')
            os.remove(prueba)
            marca(libre > 2, f'evidencia en {carpeta}', f'{libre:.1f} GB libres (una tanda con video ocupa ~0,5 GB)')
        except OSError as e:
            marca(False, f'no se puede escribir en {carpeta}: {e}')
    nombre = f'diagnostico_{time.strftime("%Y%m%d_%H%M%S")}.txt'
    with open(nombre, 'w', encoding='utf-8') as f:
        f.write('\n'.join(LINEAS) + '\n')
    print(f'\ninforme guardado en {os.path.abspath(nombre)}')


if __name__ == '__main__':
    main()
