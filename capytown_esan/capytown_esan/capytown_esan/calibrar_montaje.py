#!/usr/bin/env python3
"""Calibra dónde quedó la cámara en el carrito (camara.montaje de carrera.yaml).

Es imprescindible: con 1,5° de giro de la cámara sin corregir, el simulador del paquete
da 5 reintentos por tanda; con 3° casi ninguna llegada queda dentro de 6°.

Procedimiento:
  1. Peguen el tag del dock (6 cm) vertical, a la altura de la cámara.
  2. Pongan el carrito con el centro de su eje EXACTAMENTE en la cruz del dock y mirando
     al tag de frente (usen escuadra y cinta: el eje del carrito perpendicular al tag).
     La cruz está a `tag_distancia` (40 cm) del plano del tag.
  3. ros2 run capytown_esan calibrar_montaje --dock 1
  4. Copien los valores sugeridos a camara.montaje en config/carrera.yaml.
  5. Muevan el carrito 2 cm a un lado y 3° y repitan sin --sugerir: la pose medida debe
     dar esos 2 cm y 3°.

Cómo calcula: con el carrito en la cruz, el centro del tag está justo adelante. El rumbo
al centro del tag (sale de su posición en la imagen, muy preciso) da el giro de la
cámara; la distancia da cuánto adelante del eje está la cámara. Además compara el giro
que da la perspectiva del tag: si difiere más de 1° del otro, revisen los intrínsecos
(calibrar_camara) o el tamaño real del tag impreso.
"""
import argparse
import math
import statistics as st

from capytown_esan.medir_tag import medir, preparar
from capytown_esan.nucleo.geometria import MontajeCamara, pose_desde_obs, tag_en_base


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dock', type=int, default=1)
    ap.add_argument('--config', default=None)
    ap.add_argument('--camara', default=None)
    ap.add_argument('--video', default=None)
    ap.add_argument('--imagen', default=None)
    ap.add_argument('--max-cuadros', type=int, default=120)
    ap.add_argument('--tiempo', type=float, default=30.0)
    ap.add_argument('--tamano-mm', type=float, default=None)
    ap.add_argument('--fov-h', type=float, default=None)
    ap.add_argument('--detector', default=None)
    a, _ = ap.parse_known_args()
    cfg, k, det, tam = preparar(a.config, a.fov_h, a.tamano_mm, a.detector)
    dock = cfg.docks[a.dock]
    a.id = dock.tag_id
    res, n = medir(a, cfg, k, det, tam)
    if len(res) < 10:
        raise SystemExit(f'solo {len(res)} detecciones del tag {dock.tag_id} en {n} cuadros: acerquen la luz, '
                         'revisen el enfoque y que se vea el tag entero')
    m0 = cfg.montaje
    cero = MontajeCamara(0.0, 0.0, 0.0, m0.pitch)  # el tag en el marco de la cámara nivelada
    rumbos, dist, giros_tag = [], [], []
    for d, obs, (t, R, e), ts in res:
        fx, fy, beta = tag_en_base(t, R, cero)
        rumbos.append(math.atan2(fy, fx))
        dist.append(math.hypot(fx, fy))
        giros_tag.append(-math.pi / 2 - beta)
    b = st.median(rumbos)
    dcam = st.median(dist)
    gt = st.median(giros_tag)
    # carrito en la cruz: tag en (D, L) del carrito; cámara en (cx, cy) con giro psi
    D, L = dock.tag_distancia, dock.tag_lateral
    cy = m0.y
    # rumbo del tag visto desde la cámara = atan2(L - cy, D - cx) - psi ; se toma cx del paso siguiente
    cx = D - math.sqrt(max(0.0, dcam ** 2 - (L - cy) ** 2))
    psi = math.atan2(L - cy, D - cx) - b
    print(f'detector {det.nombre} · intrínsecos {k.origen}')
    print(f'{len(res)} lecturas del tag {dock.tag_id}:')
    print(f'  rumbo al centro del tag (cámara)  {math.degrees(b):+.3f}° ± {math.degrees(st.pstdev(rumbos)):.3f}°')
    print(f'  distancia cámara-tag              {dcam * 100:.2f} ± {st.pstdev(dist) * 100:.3f} cm')
    print(f'  giro según la perspectiva del tag {math.degrees(gt):+.2f}° ± {math.degrees(st.pstdev(giros_tag)):.2f}°')
    print('\nSugerido para camara.montaje en carrera.yaml (carrito en la cruz, mirando al tag):')
    print(f'    montaje: {{x: {cx:.4f}, y: {cy:.4f}, yaw_deg: {math.degrees(psi):.3f}, '
          f'pitch_deg: {math.degrees(m0.pitch):.2f}}}')
    dif = math.degrees(gt - psi)  # con el carrito en la cruz deberían coincidir
    if abs(dif) > 1.0:
        print(f'\n[AVISO] la perspectiva del tag da {math.degrees(gt):+.2f}° y el rumbo pide {math.degrees(psi):+.2f}°: '
              f'difieren {dif:+.2f}°. Calibren la cámara (calibrar_camara) o midan el tag impreso (--tamano-mm).')
    nuevo = MontajeCamara(cx, cy, psi, m0.pitch)
    ps = []
    for d, obs, (t, R, e), ts in res:
        from capytown_esan.nucleo.geometria import obs_desde_tag
        o = obs_desde_tag(t, R, nuevo)
        ps.append(pose_desde_obs(o, o.dth, dock))
    print(f'\nCon ese montaje la pose medida sería dx {st.mean(p.x for p in ps) * 100:+.2f} cm, '
          f'dy {st.mean(p.y for p in ps) * 100:+.2f} cm, dth {math.degrees(st.mean(p.th for p in ps)):+.2f}° '
          f'(debe dar ~0 con el carrito en la cruz).')
    print(f'Con el montaje actual ({m0.x:.3f}, {m0.y:.3f}, {math.degrees(m0.yaw):.2f}°) da:')
    ps = [pose_desde_obs(o, o.dth, dock) for _, o, _, _ in res]
    print(f'  dx {st.mean(p.x for p in ps) * 100:+.2f} cm, dy {st.mean(p.y for p in ps) * 100:+.2f} cm, '
          f'dth {math.degrees(st.mean(p.th for p in ps)):+.2f}°')


if __name__ == '__main__':
    main()
