"""Visión: detección del cubo por color, quietud (carro frenado) y video anotado.

La detección usa los rangos HSV de Logística 2 (notebook 5): máscara por bandas de tono,
apertura morfológica y el contorno más grande dentro de la ROI (zona donde frena el carro).
"""

from __future__ import annotations

import collections
import math
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ColorBGR = Tuple[int, int, int]
COLOR_DIBUJO: Dict[str, ColorBGR] = {"verde": (60, 200, 60), "rojo": (60, 60, 230),
                                     "azul": (230, 120, 40), "amarillo": (40, 220, 240)}


@dataclass
class Deteccion:
    encontrado: bool
    color: str
    t: float
    n: int = 0
    centro: Optional[Tuple[float, float]] = None
    area: float = 0.0
    caja: Optional[Tuple[int, int, int, int]] = None


def roi_en_pixeles(roi: Sequence[float], ancho: int, alto: int) -> Tuple[int, int, int, int]:
    x0, y0, x1, y1 = roi
    return int(x0 * ancho), int(y0 * alto), int(x1 * ancho), int(y1 * alto)


def realzar_saturacion(hsv, realce: Optional[Dict[str, Any]]):
    """Sube el canal S antes de aplicar el umbral, sin tocar el tono.

    La cara iluminada del cubo de esponja tira a blanco y su saturación cae por debajo de
    s_min, así que la máscara solo cubre media cara y el centroide se corre. Bajar s_min
    dejaría entrar el piso rosado, que también es saturado; levantar S no.

      gamma > 1   sube sobre todo los píxeles poco saturados (el reflejo). Es el que sirve.
      ganancia    multiplica todo por igual, útil si la escena entera sale apagada.
    """
    if not realce:
        return hsv
    import numpy as np
    try:
        ganancia = float(realce.get("ganancia_saturacion", 1.0) or 1.0)
        gamma = float(realce.get("gamma_saturacion", 1.0) or 1.0)
    except (TypeError, ValueError):
        return hsv
    if abs(ganancia - 1.0) < 1e-6 and abs(gamma - 1.0) < 1e-6:
        return hsv
    s = hsv[:, :, 1].astype(np.float32) / 255.0
    if abs(gamma - 1.0) >= 1e-6:
        s = np.power(s, 1.0 / max(0.05, gamma))
    if abs(ganancia - 1.0) >= 1e-6:
        s = s * ganancia
    hsv = hsv.copy()
    hsv[:, :, 1] = np.clip(s * 255.0, 0.0, 255.0).astype(np.uint8)
    return hsv


def mascara_color(hsv, rango: Dict[str, Any]):
    import cv2
    import numpy as np
    mascara = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for h_min, h_max in rango["h"]:
        mascara |= cv2.inRange(hsv, (int(h_min), int(rango["s_min"]), int(rango["v_min"])),
                               (int(h_max), 255, 255))
    return mascara


def detectar(cuadro, color: str, rangos: Dict[str, Any], roi: Sequence[float],
             area_min: float, t: float = 0.0, n: int = 0,
             realce: Optional[Dict[str, Any]] = None) -> Deteccion:
    """Cubo más grande del color pedido dentro de la ROI."""
    import cv2
    import numpy as np
    alto, ancho = cuadro.shape[:2]
    x0, y0, x1, y1 = roi_en_pixeles(roi, ancho, alto)
    region = cuadro[y0:y1, x0:x1]
    if region.size == 0:
        return Deteccion(False, color, t, n)
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    hsv = realzar_saturacion(hsv, realce)
    mascara = mascara_color(hsv, rangos[color])
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mejor, mejor_area = None, 0.0
    for contorno in contornos:
        area = cv2.contourArea(contorno)
        if area > mejor_area:
            mejor, mejor_area = contorno, area
    if mejor is None or mejor_area < area_min:
        return Deteccion(False, color, t, n, area=float(mejor_area))
    momentos = cv2.moments(mejor)
    if momentos["m00"] <= 0:
        return Deteccion(False, color, t, n)
    cx = momentos["m10"] / momentos["m00"] + x0
    cy = momentos["m01"] / momentos["m00"] + y0
    bx, by, bw, bh = cv2.boundingRect(mejor)
    return Deteccion(True, color, t, n, (float(cx), float(cy)), float(mejor_area),
                     (bx + x0, by + y0, bw, bh))


_buscador_tags = None


def buscar_tags(gris):
    """AprilTags tag36h11 de una imagen en gris: lista de (id, esquinas 4x2)."""
    global _buscador_tags
    import cv2
    if _buscador_tags is None:
        aruco = cv2.aruco
        diccionario = aruco.getPredefinedDictionary(aruco.DICT_APRILTAG_36h11)
        nuevo = hasattr(aruco, "ArucoDetector")      # OpenCV 4.7 o superior
        parametros = aruco.DetectorParameters() if nuevo else aruco.DetectorParameters_create()
        # El borde negro del cubo rodea al tag: con el valor por defecto (0.125)
        # OpenCV puede juntar los dos cuadrados y no leer el de dentro.
        parametros.minMarkerDistanceRate = 0.02
        if nuevo:
            _buscador_tags = aruco.ArucoDetector(diccionario, parametros).detectMarkers
        else:
            _buscador_tags = lambda g: aruco.detectMarkers(g, diccionario, parameters=parametros)
    esquinas, ids, _ = _buscador_tags(gris)
    if ids is None:
        return []
    return [(int(i), e.reshape(4, 2)) for e, i in zip(esquinas, ids.ravel())]


def detectar_tag(cuadro, color: str, tags: Dict[str, str], roi: Sequence[float],
                 area_min: float, t: float = 0.0, n: int = 0) -> Deteccion:
    """Cubo del color pedido según el id de su AprilTag, con el centro dentro de la ROI."""
    import cv2
    alto, ancho = cuadro.shape[:2]
    x0, y0, x1, y1 = roi_en_pixeles(roi, ancho, alto)
    gris = cv2.cvtColor(cuadro, cv2.COLOR_BGR2GRAY)
    mejor, mejor_area = None, 0.0
    for tag_id, esquinas in buscar_tags(gris):
        if tags.get(str(tag_id)) != color:
            continue
        cx, cy = esquinas.mean(axis=0)
        if not (x0 <= cx < x1 and y0 <= cy < y1):
            continue
        area = float(cv2.contourArea(esquinas))
        if area > mejor_area:
            mejor, mejor_area = esquinas, area
    if mejor is None or mejor_area < area_min:
        return Deteccion(False, color, t, n, area=mejor_area)
    cx, cy = mejor.mean(axis=0)
    return Deteccion(True, color, t, n, (float(cx), float(cy)), mejor_area,
                     cv2.boundingRect(mejor))


class DetectorQuietud:
    """Dice si un punto (px o mm) estuvo quieto durante `ventana_s`.

    Quieto = la ventana está completa y ninguna muestra se aleja más de `umbral` de la media.
    Si el punto deja de llegar más de `hueco_max_s`, se empieza de cero.
    """

    def __init__(self, ventana_s: float, umbral: float, hueco_max_s: float = 0.4) -> None:
        self.ventana_s = ventana_s
        self.umbral = umbral
        self.hueco_max_s = hueco_max_s
        self._muestras: "collections.deque[Tuple[float, Tuple[float, float]]]" = collections.deque()

    def reiniciar(self) -> None:
        self._muestras.clear()

    @property
    def ultimo_t(self) -> Optional[float]:
        return self._muestras[-1][0] if self._muestras else None

    def agregar(self, t: float, punto: Tuple[float, float]) -> None:
        if self._muestras and t - self._muestras[-1][0] > self.hueco_max_s:
            self._muestras.clear()
        self._muestras.append((t, (float(punto[0]), float(punto[1]))))
        while self._muestras and t - self._muestras[0][0] > self.ventana_s + 0.5:
            self._muestras.popleft()

    def _ventana(self, t: float) -> List[Tuple[float, float]]:
        return [p for (ti, p) in self._muestras if t - ti <= self.ventana_s]

    def media(self) -> Optional[Tuple[float, float]]:
        if not self._muestras:
            return None
        t = self._muestras[-1][0]
        puntos = self._ventana(t)
        return (sum(p[0] for p in puntos) / len(puntos), sum(p[1] for p in puntos) / len(puntos))

    def quieto(self, t: Optional[float] = None) -> bool:
        if len(self._muestras) < 3:
            return False
        t = self._muestras[-1][0] if t is None else t
        if t - self._muestras[0][0] < self.ventana_s:
            return False                      # aún no hay una ventana completa
        puntos = self._ventana(t)
        if len(puntos) < 3:
            return False
        mx = sum(p[0] for p in puntos) / len(puntos)
        my = sum(p[1] for p in puntos) / len(puntos)
        return all(math.hypot(p[0] - mx, p[1] - my) <= self.umbral for p in puntos)


class DetectorLlegada:
    """Recuerda si el cubo se movió desde que apareció (un cubo que llega en un carro).

    Evita recoger cubos que siempre estuvieron quietos, como la fila de reposición si
    quedara dentro de la ROI.
    """

    def __init__(self, umbral: float) -> None:
        self.umbral = umbral
        self.primero: Optional[Tuple[float, float]] = None
        self.llego = False

    def reiniciar(self) -> None:
        self.primero, self.llego = None, False

    def agregar(self, punto: Tuple[float, float]) -> None:
        if self.primero is None:
            self.primero = (float(punto[0]), float(punto[1]))
        elif math.hypot(punto[0] - self.primero[0], punto[1] - self.primero[1]) >= self.umbral:
            self.llego = True


class ProcesadorVision:
    """Hilo que detecta el color objetivo en cada cuadro y prepara el video anotado."""

    def __init__(self, camara, cfg_vision: Dict[str, Any], cfg_camara: Dict[str, Any],
                 superposicion: Optional[Callable[[], Dict[str, Any]]] = None) -> None:
        self.camara = camara
        self.cfg = cfg_vision
        self.fps_proceso = float(cfg_camara.get("fps_proceso", 15))
        self.calidad = int(cfg_camara.get("calidad_jpeg", 70))
        self.superposicion = superposicion or (lambda: {})
        self.color = "verde"
        self.espectadores = 0
        self._ultima: Optional[Deteccion] = None
        self._jpeg: Optional[bytes] = None
        self._seq = 0
        self._lock = threading.Lock()
        self._nuevo = threading.Condition(self._lock)
        self._fin = threading.Event()
        self._hilo: Optional[threading.Thread] = None
        self.tiempo_ms = 0.0

    def fijar_color(self, color: str) -> None:
        self.color = color

    def ultima(self) -> Optional[Deteccion]:
        with self._lock:
            return self._ultima

    def jpeg(self) -> Tuple[Optional[bytes], int]:
        with self._lock:
            return self._jpeg, self._seq

    def esperar_jpeg(self, seq_anterior: int, timeout: float = 2.0) -> Tuple[Optional[bytes], int]:
        with self._nuevo:
            self._nuevo.wait_for(lambda: self._seq != seq_anterior or self._fin.is_set(), timeout)
            return self._jpeg, self._seq

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, name="vision", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._fin.set()
        with self._nuevo:
            self._nuevo.notify_all()
        if self._hilo:
            self._hilo.join(timeout=2.0)

    def procesar(self, cuadro, t: float, n: int) -> Deteccion:
        area_min = float(self.cfg["area_min_px"])
        if self.cfg.get("metodo", "color") == "tag":
            d = detectar_tag(cuadro, self.color, self.cfg["tags"], self.cfg["roi"],
                             area_min, t, n)
            if d.encontrado:
                return d
            # Sin tag de ese color a la vista: se busca la cara de color liso. Se pide una
            # mancha grande para no confundir cables, fondo o dedos con un cubo.
            area_min = float(self.cfg.get("area_min_color_px", 10000))
        return detectar(cuadro, self.color, self.cfg["rangos"], self.cfg["roi"], area_min, t, n,
                        self.cfg.get("realce"))

    def _bucle(self) -> None:
        import cv2
        periodo = 1.0 / max(1.0, self.fps_proceso)
        n_visto = -1
        while not self._fin.is_set():
            cuadro, t, n = self.camara.esperar_nuevo(n_visto, timeout=1.0)
            if cuadro is None or n == n_visto:
                continue
            n_visto = n
            inicio = time.monotonic()
            try:
                deteccion = self.procesar(cuadro, t, n)
                anotado = dibujar(cuadro, deteccion, self.cfg["roi"], self.superposicion())
                ok, datos = cv2.imencode(".jpg", anotado, [cv2.IMWRITE_JPEG_QUALITY, self.calidad])
                with self._nuevo:
                    self._ultima = deteccion
                    if ok:
                        self._jpeg = datos.tobytes()
                        self._seq += 1
                    self._nuevo.notify_all()
            except Exception as error:  # un cuadro raro no debe tumbar el panel
                print("visión: %s" % error, flush=True)
            self.tiempo_ms = (time.monotonic() - inicio) * 1000.0
            self._fin.wait(max(0.0, periodo - (time.monotonic() - inicio)))


def ascii(texto: str) -> str:
    """OpenCV 4 (el del Jetson) no dibuja tildes: 'corrección' -> 'correccion'."""
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")


def dibujar(cuadro, deteccion: Deteccion, roi: Sequence[float], extra: Dict[str, Any]):
    """ROI, cubo detectado, punto de referencia, estado y cuenta regresiva del margen."""
    import cv2
    imagen = cuadro.copy()
    alto, ancho = imagen.shape[:2]
    x0, y0, x1, y1 = roi_en_pixeles(roi, ancho, alto)
    cv2.rectangle(imagen, (x0, y0), (x1 - 1, y1 - 1), (255, 255, 255), 1)
    referencia = extra.get("referencia")
    if referencia:
        u, v = int(referencia[0]), int(referencia[1])
        cv2.drawMarker(imagen, (u, v), (255, 255, 255), cv2.MARKER_CROSS, 22, 1)
    if deteccion.encontrado and deteccion.caja:
        bx, by, bw, bh = deteccion.caja
        color = COLOR_DIBUJO.get(deteccion.color, (255, 255, 255))
        quieto = extra.get("quieto")
        cv2.rectangle(imagen, (bx, by), (bx + bw, by + bh), (255, 255, 255) if quieto else color, 2)
        cx, cy = int(deteccion.centro[0]), int(deteccion.centro[1])
        cv2.circle(imagen, (cx, cy), 5, (255, 255, 255), -1)
        cv2.circle(imagen, (cx, cy), 5, (0, 0, 0), 1)
        delta = extra.get("delta_mm")
        texto = "%s %.0f px" % (deteccion.color, deteccion.area)
        if delta:
            texto += "  (%+.0f, %+.0f) mm" % (delta[0], delta[1])
        cv2.putText(imagen, texto, (bx, max(18, by - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (0, 0, 0), 3)
        cv2.putText(imagen, texto, (bx, max(18, by - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (255, 255, 255), 1)
    estado = extra.get("estado")
    if estado:
        cv2.rectangle(imagen, (0, 0), (ancho, 26), (20, 20, 20), -1)
        cv2.putText(imagen, ascii(estado), (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (255, 255, 255), 1)
    restante = extra.get("margen_restante")
    total = extra.get("margen_total") or 2.0
    if restante is not None:
        frac = max(0.0, min(1.0, 1.0 - restante / total))
        cv2.rectangle(imagen, (0, alto - 8), (int(ancho * frac), alto), (40, 200, 255), -1)
    return imagen