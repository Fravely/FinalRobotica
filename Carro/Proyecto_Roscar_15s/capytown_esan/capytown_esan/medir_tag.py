#!/usr/bin/env python3
"""M3 de la Misión 1 y prueba de la cámara: lee el tag con el carrito quieto.

    ros2 run capytown_esan medir_tag --max-cuadros 50 --salida m3_28cm.jsonl --anotada m3_28cm.png
    python3 analizar_mision1.py importar-tag m3_28cm.jsonl --id 1 >> mision1_medidas.csv

No necesita pupil_apriltags: usa el detector AprilTag 36h11 de OpenCV (cv2.aruco). Cada
línea JSON tiene el mismo formato que `herramienta_apriltag.py detectar` (id, centro,
esquinas, pose x/y/z/dth en el marco de la cámara), más la pose del carrito en el dock.
Toma la cámara, el tamaño del tag, los intrínsecos y el montaje de carrera.yaml.

También: --video archivo.avi (camino B del protocolo) o --imagen foto.png.
No usar con carrera.launch.py corriendo: la cámara la tendría el nodo carrito.
"""
import argparse
import json
import math
import os
import statistics as st
import sys
import time

from capytown_esan.nucleo import config as CF
from capytown_esan.nucleo.geometria import pose_desde_obs
from capytown_esan.nucleo.tag import DetectorTags, Intrinsecos, elegir_obs, json_herramienta


def ruta_config_defecto():
    try:
        from ament_index_python.packages import get_package_share_directory
        return os.path.join(get_package_share_directory('capytown_esan'), 'config', 'carrera.yaml')
    except Exception:  # noqa: BLE001
        aqui = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'carrera.yaml')
        return aqui if os.path.exists(aqui) else None


def preparar(config=None, fov=None, tamano_mm=None, detector='auto'):
    cfg, avisos = CF.cargar(config or ruta_config_defecto(), entorno=False)
    cc = cfg.camara
    ruta_k = cc.archivo_intrinsecos
    if ruta_k and not os.path.isabs(ruta_k):
        ruta_k = os.path.join(cfg.carpeta_config, ruta_k)
    k = Intrinsecos.cargar(ruta_k, cc.ancho, cc.alto, fov if fov else cc.fov_h_deg)
    if fov:
        k = Intrinsecos.desde_fov(cc.ancho, cc.alto, fov)
    tam = (tamano_mm / 1000.0) if tamano_mm else float(cc.tag_tamano_m)
    det = DetectorTags(cc.familia, detector or cc.detector)
    return cfg, k, det, tam


def cuadros(args, cfg):
    import cv2
    if args.imagen:
        img = cv2.imread(args.imagen)
        if img is None:
            raise SystemExit(f'no se pudo leer {args.imagen}')
        yield img
        return
    fuente = args.video if args.video else (args.camara if args.camara is not None else cfg.camara.dispositivo)
    try:
        fuente = int(fuente)
    except (TypeError, ValueError):
        pass
    cap = cv2.VideoCapture(fuente)
    if not args.video:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.camara.ancho)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.camara.alto)
    if not cap.isOpened():
        raise SystemExit(f'no abre la cámara/video {fuente}. ¿Está corriendo carrera.launch.py? ls /dev/video*')
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                return
            yield img
    finally:
        cap.release()


def medir(args, cfg, k, det, tam, al_cuadro=None):
    """Recorre los cuadros y devuelve [(det, obs, sol, ts)] del tag pedido."""
    import cv2
    out = []
    n = 0
    t0 = time.time()
    for img in cuadros(args, cfg):
        n += 1
        if img.shape[1] != k.ancho or img.shape[0] != k.alto:
            k = k.a_resolucion(img.shape[1], img.shape[0])
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        for d in det.detectar(gris, k, tam):
            if args.id is not None and d['id'] != args.id:
                continue
            obs, sol = elegir_obs(d, cfg.montaje, None)
            out.append((d, obs, sol, time.time()))
            if al_cuadro:
                al_cuadro(img, d)
        if len(out) >= args.max_cuadros or n >= args.max_cuadros * 4 or time.time() - t0 > args.tiempo:
            break
    return out, n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', default=None)
    ap.add_argument('--camara', default=None, help='índice o ruta (por defecto la de carrera.yaml)')
    ap.add_argument('--video', default=None)
    ap.add_argument('--imagen', default=None)
    ap.add_argument('--id', type=int, default=None, help='solo este tag (por defecto cualquiera)')
    ap.add_argument('--dock', type=int, default=None, help='dock para la pose del carrito (por defecto = id)')
    ap.add_argument('--max-cuadros', type=int, default=50)
    ap.add_argument('--tiempo', type=float, default=30.0, help='segundos máximo')
    ap.add_argument('--tamano-mm', type=float, default=None, help='lado del tag impreso (por defecto 60)')
    ap.add_argument('--fov-h', type=float, default=None, help='forzar FOV horizontal en vez de camara.yaml')
    ap.add_argument('--detector', default=None, choices=['auto', 'aruco', 'pupil'])
    ap.add_argument('--salida', default=None, help='archivo JSONL (por defecto la pantalla)')
    ap.add_argument('--anotada', default=None, help='PNG con el tag marcado')
    a, _ = ap.parse_known_args()

    cfg, k, det, tam = preparar(a.config, a.fov_h, a.tamano_mm, a.detector)
    if not det.listo:
        raise SystemExit(f'sin detector: {det.error}')
    print(f'# detector {det.nombre} · intrínsecos {k.origen} · tag {tam * 1000:.1f} mm', file=sys.stderr)
    guardada = {}

    def anotar(img, d):
        if a.anotada and 'img' not in guardada:
            import cv2
            import numpy as np
            im = img.copy()
            cv2.polylines(im, [np.array(d['esquinas'], dtype=np.int32).reshape(-1, 1, 2)], True, (0, 255, 0), 2)
            guardada['img'] = im
    res, n = medir(a, cfg, k, det, tam, anotar)
    salida = open(a.salida, 'w', encoding='utf-8') if a.salida else sys.stdout
    dock_n = a.dock
    filas = []
    for d, obs, sol, ts in res:
        t, R, err = sol
        linea = json_herramienta(d, t, R, ts)
        dn = dock_n or (d['id'] if d['id'] in cfg.docks else None)
        if dn in cfg.docks:
            p = pose_desde_obs(obs, obs.dth, cfg.docks[dn])
            linea['dock'] = {'n': dn, 'dx': round(p.x, 4), 'dy': round(p.y, 4),
                             'dth': round(math.degrees(p.th), 2)}
            filas.append(p)
        linea['reproyeccion_px'] = round(err, 3)
        salida.write(json.dumps(linea) + '\n')
    if a.salida:
        salida.close()
    if a.anotada and 'img' in guardada:
        import cv2
        cv2.imwrite(a.anotada, guardada['img'])
    print(f'# {len(res)} detecciones en {n} cuadros', file=sys.stderr)
    if len(res) >= 2:
        z = [x[2][0][2] for x in res]
        xs = [x[2][0][0] for x in res]
        from capytown_esan.nucleo.tag import dth_herramienta
        th = [dth_herramienta(x[2][1]) for x in res]
        print(f'# cámara: z {st.mean(z) * 100:.2f} ± {st.stdev(z) * 100:.3f} cm · x {st.mean(xs) * 100:+.2f} ± '
              f'{st.stdev(xs) * 100:.3f} cm · dth {st.mean(th):+.2f} ± {st.stdev(th):.3f}°', file=sys.stderr)
    if len(filas) >= 2:
        print(f'# carrito en el dock: dx {st.mean(p.x for p in filas) * 100:+.2f} cm · dy '
              f'{st.mean(p.y for p in filas) * 100:+.2f} ± {st.stdev(p.y for p in filas) * 100:.2f} cm · dth '
              f'{math.degrees(st.mean(p.th for p in filas)):+.2f} ± {math.degrees(st.stdev(p.th for p in filas)):.2f}°',
              file=sys.stderr)


if __name__ == '__main__':
    main()
