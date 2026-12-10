#!/usr/bin/env python3
"""Calibra los intrínsecos de la cámara con un tablero de ajedrez y escribe camara.yaml.

    ros2 run capytown_esan calibrar_camara --columnas 9 --filas 6 --cuadro-mm 25
    ros2 run capytown_esan calibrar_camara --imagenes fotos_tablero/      # desde fotos

`--columnas` y `--filas` cuentan las esquinas INTERIORES (un tablero de 10 x 7 cuadros
tiene 9 x 6). Impriman al 100 % y midan el cuadro con regla.

En vivo no hace falta pantalla: cada vez que ve el tablero entero en una posición nueva
guarda una foto (pide 20). Muevan el tablero despacio: cerca y lejos, inclinado, en las
esquinas de la imagen y, sobre todo, a unos 28 cm, donde estará el tag del dock.
Escribe fx, fy, cx, cy y la distorsión en config/camara.yaml del paquete (o --salida).
Después, `calibrar_montaje` y `medir_tag` los usan solos.
"""
import argparse
import glob
import os
import time

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--columnas', type=int, default=9)
    ap.add_argument('--filas', type=int, default=6)
    ap.add_argument('--cuadro-mm', type=float, default=25.0)
    ap.add_argument('--fotos', type=int, default=20)
    ap.add_argument('--camara', default='0')
    ap.add_argument('--ancho', type=int, default=640)
    ap.add_argument('--alto', type=int, default=480)
    ap.add_argument('--imagenes', default=None, help='carpeta con fotos del tablero (.png/.jpg)')
    ap.add_argument('--guardar-fotos', default='calib_fotos')
    ap.add_argument('--salida', default=None)
    a, _ = ap.parse_known_args()
    patron = (a.columnas, a.filas)
    obj = np.zeros((a.columnas * a.filas, 3), np.float32)
    obj[:, :2] = np.mgrid[0:a.columnas, 0:a.filas].T.reshape(-1, 2) * (a.cuadro_mm / 1000.0)
    criterio = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
    pts_obj, pts_img, tam = [], [], None

    def buscar(img):
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        ok, esq = cv2.findChessboardCorners(gris, patron, cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE)
        if not ok:
            return None, gris
        return cv2.cornerSubPix(gris, esq, (11, 11), (-1, -1), criterio), gris

    if a.imagenes:
        archivos = sorted(glob.glob(os.path.join(a.imagenes, '*.png')) + glob.glob(os.path.join(a.imagenes, '*.jpg')))
        for f in archivos:
            img = cv2.imread(f)
            if img is None:
                continue
            esq, gris = buscar(img)
            tam = gris.shape[::-1]
            print(f'{os.path.basename(f)}: {"tablero" if esq is not None else "no se ve el tablero"}')
            if esq is not None:
                pts_obj.append(obj)
                pts_img.append(esq)
    else:
        try:
            fuente = int(a.camara)
        except ValueError:
            fuente = a.camara
        cap = cv2.VideoCapture(fuente)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.ancho)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, a.alto)
        if not cap.isOpened():
            raise SystemExit(f'no abre la cámara {a.camara} (¿la usa carrera.launch.py?)')
        os.makedirs(a.guardar_fotos, exist_ok=True)
        ultimo, t_ult = None, 0.0
        print(f'Muestren el tablero de {a.columnas}x{a.filas} esquinas. Se guardan {a.fotos} fotos. Ctrl+C termina antes.')
        try:
            while len(pts_img) < a.fotos:
                ok, img = cap.read()
                if not ok:
                    continue
                esq, gris = buscar(img)
                tam = gris.shape[::-1]
                if esq is None:
                    continue
                c = esq.reshape(-1, 2)
                firma = np.array([c[:, 0].mean(), c[:, 1].mean(), np.ptp(c[:, 0]), np.ptp(c[:, 1])])
                if ultimo is not None and np.abs(firma - ultimo).max() < 25 or time.time() - t_ult < 1.0:
                    continue
                ultimo, t_ult = firma, time.time()
                pts_obj.append(obj)
                pts_img.append(esq)
                cv2.imwrite(os.path.join(a.guardar_fotos, f'tablero_{len(pts_img):02d}.png'), img)
                print(f'  foto {len(pts_img)}/{a.fotos}  (centro {firma[0]:.0f},{firma[1]:.0f}  tamaño {firma[2]:.0f} px)')
        except KeyboardInterrupt:
            pass
        cap.release()
    if len(pts_img) < 8:
        raise SystemExit(f'solo {len(pts_img)} fotos con el tablero: hacen falta al menos 8 (mejor 15-20)')
    rms, K, dist, _, _ = cv2.calibrateCamera(pts_obj, pts_img, tam, None, None)
    ancho, alto = tam
    fov = 2 * np.degrees(np.arctan(ancho / (2 * K[0, 0])))
    print(f'\nerror de reproyección {rms:.3f} px (bueno si < 0.5) · fx {K[0, 0]:.1f} fy {K[1, 1]:.1f} '
          f'cx {K[0, 2]:.1f} cy {K[1, 2]:.1f} · FOV horizontal {fov:.1f}°')
    salida = a.salida
    if salida is None:
        try:
            from ament_index_python.packages import get_package_prefix
            pref = get_package_prefix('capytown_esan')
            src = os.path.join(os.path.dirname(os.path.dirname(pref)), 'src', 'capytown_esan', 'config')
            salida = os.path.join(src if os.path.isdir(src) else os.getcwd(), 'camara.yaml')
        except Exception:  # noqa: BLE001
            salida = 'camara.yaml'
    with open(salida, 'w', encoding='utf-8') as f:
        f.write('# Intrínsecos de la cámara del carrito (calibrar_camara, '
                f'{time.strftime("%Y-%m-%d %H:%M")}, {len(pts_img)} fotos, rms {rms:.3f} px)\n')
        f.write(f'ancho: {ancho}\nalto: {alto}\n')
        f.write(f'fx: {K[0, 0]:.4f}\nfy: {K[1, 1]:.4f}\ncx: {K[0, 2]:.4f}\ncy: {K[1, 2]:.4f}\n')
        f.write('dist: [' + ', '.join(f'{d:.6f}' for d in dist.ravel()) + ']\n')
        f.write(f'fov_h_deg: {fov:.2f}\nrms_px: {rms:.4f}\n')
    print(f'escrito {salida}. Si cambian la resolución, recalibren.')


if __name__ == '__main__':
    main()
