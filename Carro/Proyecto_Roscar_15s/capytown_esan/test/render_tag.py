"""Dibuja lo que vería la cámara del carrito frente al tag de un dock (para pruebas).

Proyecta las 4 esquinas del tag con un modelo pinhole y pega la imagen del tag con una
homografía. Sirve para comprobar signos y unidades de toda la cadena tag -> dock.
"""
import math

import cv2
import numpy as np


def esquinas_dock(dock, s):
    """Esquinas TL, TR, BR, BL (vistas de frente) en el marco del dock, z hacia arriba."""
    D, L = dock.tag_distancia, dock.tag_lateral
    h = s / 2.0
    return [(D, L + h, h), (D, L - h, h), (D, L - h, -h), (D, L + h, -h)]


def a_camara(p, pose, montaje):
    x, y, z = p
    c, s_ = math.cos(-pose.th), math.sin(-pose.th)
    bx = c * (x - pose.x) - s_ * (y - pose.y)
    by = s_ * (x - pose.x) + c * (y - pose.y)
    c2, s2 = math.cos(-montaje.yaw), math.sin(-montaje.yaw)
    fx = c2 * (bx - montaje.x) - s2 * (by - montaje.y)
    fy = s2 * (bx - montaje.x) + c2 * (by - montaje.y)
    up = z
    cp, sp = math.cos(montaje.pitch), math.sin(montaje.pitch)
    tz = fx * cp - up * sp
    ty = -fx * sp - up * cp
    tx = -fy
    return tx, ty, tz


def render(pose_dock, dock, montaje, K, tag_id=1, tam_m=0.06, ancho=640, alto=480,
           ruido_px=0.0, rng=None, fondo=170, ss=1):
    """`ss` > 1 dibuja a mayor resolución y reduce (bordes más realistas)."""
    if ss > 1:
        K2 = np.array(K, dtype=np.float64).copy()
        K2[0, 0] *= ss
        K2[1, 1] *= ss
        K2[0, 2] = K2[0, 2] * ss + (ss - 1) / 2.0
        K2[1, 2] = K2[1, 2] * ss + (ss - 1) / 2.0
        grande = render(pose_dock, dock, montaje, K2, tag_id, tam_m, ancho * ss, alto * ss, 0.0, None, fondo, 1)
        img = cv2.resize(grande, (ancho, alto), interpolation=cv2.INTER_AREA)
        if ruido_px > 0:
            rng = rng or np.random.default_rng(0)
            img = np.clip(img.astype(np.float32) + rng.normal(0, ruido_px, img.shape), 0, 255).astype(np.uint8)
        return img
    dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    n = 8 * 30
    tag = cv2.aruco.generateImageMarker(dic, tag_id, n)
    m = 2 * 30
    tag_m = np.pad(tag, m, constant_values=255)
    src = np.array([[m, m], [m + n, m], [m + n, m + n], [m, m + n]], dtype=np.float32)
    k = 1.0 + 2.0 * (2.0 / 8.0)  # el margen blanco también se proyecta
    pts3 = []
    for (x, y, z) in esquinas_dock(dock, tam_m * k):
        pts3.append(a_camara((x, y, z), pose_dock, montaje))
    dst = []
    for tx, ty, tz in pts3:
        dst.append([K[0][0] * tx / tz + K[0][2], K[1][1] * ty / tz + K[1][2]])
    dst = np.array(dst, dtype=np.float32)
    w_, h_ = tag_m.shape[1] - 0.5, tag_m.shape[0] - 0.5  # convención de centros de píxel
    src_m = np.array([[-0.5, -0.5], [w_, -0.5], [w_, h_], [-0.5, h_]], dtype=np.float32)
    H = cv2.getPerspectiveTransform(src_m, dst)
    img = np.full((alto, ancho), fondo, np.uint8)
    warp = cv2.warpPerspective(tag_m, H, (ancho, alto), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    mask = cv2.warpPerspective(np.full_like(tag_m, 255), H, (ancho, alto)) > 0
    img[mask] = warp[mask]
    if ruido_px > 0:
        rng = rng or np.random.default_rng(0)
        img = np.clip(img.astype(np.float32) + rng.normal(0, ruido_px, img.shape), 0, 255).astype(np.uint8)
    return img
