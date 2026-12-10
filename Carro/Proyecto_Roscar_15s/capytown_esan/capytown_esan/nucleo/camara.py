"""Cámara del carrito en un hilo: captura, detección del tag, video por vuelta y MJPEG.

  * Captura de /dev/videoN con OpenCV (backend 'camara') o cuadros que llegan de un
    tópico de ROS (backend 'ros', el nodo los empuja con `empujar`).
  * Detecta el tag en cada cuadro y avisa al piloto con la observación (ObsTag).
  * Graba videos/lapNN.mp4 a 640x480 y 15 fps con la vuelta y el tiempo encima
    (sección 9). Si la captura va más lenta, repite cuadros para que el video dure lo
    mismo que la vuelta.
  * Guarda el último cuadro en JPEG para la transmisión en vivo del tablero.
"""
from __future__ import annotations

import threading
import time

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

from .tag import elegir_obs


class Camara:
    def __init__(self, cc, intrinsecos, detector, montaje, docks, al_obs=None, prior=None,
                 texto=None, log=None):
        self.cc = cc
        self.k = intrinsecos
        self.det = detector
        self.montaje = montaje
        self.tag_a_dock = {d.tag_id: d.numero for d in docks.values()}
        self.al_obs = al_obs or (lambda *a: None)
        self.prior = prior or (lambda dock: None)
        self.texto = texto or (lambda: [])
        self.log = log or (lambda *a: None)
        self.ancho, self.alto, self.fps = int(cc.ancho), int(cc.alto), float(cc.fps)
        self._cap = None
        self._hilo = None
        self._corriendo = False
        self._lock = threading.Lock()
        self._ultimo = None           # último cuadro BGR
        self._t_ultimo = 0.0
        self._jpeg = None
        self._t_jpeg = 0.0
        self.clientes_video = 0
        self.fps_video_vivo = 8.0
        self._grab = None             # (writer, ruta, t0, escritos)
        self.n_cuadros = 0
        self.n_detecciones = 0
        self.fps_medido = 0.0
        self.error = ""
        self.ultima_deteccion = None  # (t, id, esquinas)
        self.detectar = True

    @property
    def disponible(self) -> bool:
        return cv2 is not None

    # ------------------------------------------------------------------ ciclo
    def iniciar(self) -> None:
        if cv2 is None:
            self.error = "OpenCV no está instalado: sin cámara"
            self.log(self.error)
            return
        self._corriendo = True
        if self.cc.backend == "camara":
            self._hilo = threading.Thread(target=self._bucle_captura, name="camara", daemon=True)
            self._hilo.start()

    def detener(self) -> None:
        self._corriendo = False
        if self._hilo:
            self._hilo.join(timeout=2.0)
        self.parar_grabacion()
        if self._cap is not None:
            self._cap.release()

    def _abrir(self) -> bool:
        dev = self.cc.dispositivo
        try:
            dev = int(dev)
        except (TypeError, ValueError):
            pass
        cap = cv2.VideoCapture(dev, cv2.CAP_V4L2) if isinstance(dev, int) else cv2.VideoCapture(dev)
        if not cap.isOpened():
            cap = cv2.VideoCapture(dev)
        if not cap.isOpened():
            self.error = f"no abre la cámara {self.cc.dispositivo} (¿la usa otro programa? ¿/dev/video* en el contenedor?)"
            return False
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.ancho)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.alto)
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:  # noqa: BLE001
            pass
        self._cap = cap
        self.error = ""
        self.log(f"cámara {self.cc.dispositivo} abierta: "
                 f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}"
                 f" a {cap.get(cv2.CAP_PROP_FPS):.0f} fps")
        return True

    def _bucle_captura(self) -> None:
        t_fps, n_fps = time.monotonic(), 0
        ultimo_log = ""
        while self._corriendo:
            if self._cap is None and not self._abrir():
                if self.error != ultimo_log:  # sin repetir el mismo aviso cada 2 s
                    self.log(self.error + " (se reintenta cada 2 s)")
                    ultimo_log = self.error
                time.sleep(2.0)
                continue
            ultimo_log = ""
            ok, cuadro = self._cap.read()
            if not ok or cuadro is None:
                self.error = "la cámara dejó de entregar cuadros; se reabre"
                self._cap.release()
                self._cap = None
                time.sleep(0.5)
                continue
            self.procesar(cuadro, time.monotonic())
            n_fps += 1
            ahora = time.monotonic()
            if ahora - t_fps >= 2.0:
                self.fps_medido = n_fps / (ahora - t_fps)
                t_fps, n_fps = ahora, 0

    def empujar(self, cuadro, t: float | None = None) -> None:
        """Backend 'ros': el nodo entrega cada imagen convertida a BGR."""
        self.procesar(cuadro, t if t is not None else time.monotonic())

    # ------------------------------------------------------------------ cuadro
    def procesar(self, cuadro, t: float) -> None:
        if cuadro.shape[1] != self.ancho or cuadro.shape[0] != self.alto:
            cuadro = cv2.resize(cuadro, (self.ancho, self.alto))
        self.n_cuadros += 1
        if self.detectar and self.det is not None and self.det.listo:
            gris = cv2.cvtColor(cuadro, cv2.COLOR_BGR2GRAY) if cuadro.ndim == 3 else cuadro
            try:
                dets = self.det.detectar(gris, self.k, float(self.cc.tag_tamano_m))
            except Exception as e:  # noqa: BLE001
                dets = []
                self.error = f"detector: {e!r}"
            for d in dets:
                dock = self.tag_a_dock.get(d["id"])
                if dock is None:
                    continue
                obs, _ = elegir_obs(d, self.montaje, self.prior(dock))
                self.n_detecciones += 1
                self.ultima_deteccion = (t, d["id"], d["esquinas"])
                self.al_obs(t, dock, obs)
        with self._lock:
            self._ultimo = cuadro
            self._t_ultimo = t
        if self._grab is not None:
            self._escribir_video(cuadro, t)

    # ------------------------------------------------------------------ video
    def _superponer(self, cuadro):
        img = cuadro.copy()
        lineas = self.texto() or []
        if lineas:  # banda oscura arriba: el texto se lee bien aunque el video comprima
            alto = 12 + 24 * len(lineas)
            img[:alto] = (img[:alto] * 0.35).astype(img.dtype)
        y = 26
        for ln in lineas:
            cv2.putText(img, ln, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2, cv2.LINE_AA)
            y += 24
        u = self.ultima_deteccion
        if u and time.monotonic() - u[0] < 0.3:
            pts = np.array(u[2], dtype=np.int32).reshape(-1, 1, 2)
            cv2.polylines(img, [pts], True, (0, 255, 0), 2)
        return img

    def grabar(self, ruta_sin_ext: str) -> str | None:
        """Empieza un archivo de video nuevo (cierra el anterior)."""
        if cv2 is None:
            return None
        self.parar_grabacion()
        for ext, codec in ((".mp4", "mp4v"), (".avi", "MJPG")):
            ruta = ruta_sin_ext + ext
            w = cv2.VideoWriter(ruta, cv2.VideoWriter_fourcc(*codec), self.fps,
                                (self.ancho, self.alto))
            if w.isOpened():
                self._grab = [w, ruta, None, 0]
                self.log(f"grabando {ruta}")
                return ruta
            w.release()
        self.error = f"no se pudo abrir el video {ruta_sin_ext}.mp4 ni .avi"
        self.log(self.error)
        return None

    def _escribir_video(self, cuadro, t: float) -> None:
        g = self._grab
        if g is None:
            return
        w, _, t0, escritos = g
        if t0 is None:
            g[2] = t0 = t
        debe = int((t - t0) * self.fps) + 1  # cuadros que ya debería tener a 15 fps
        faltan = min(debe - escritos, int(self.fps))
        if faltan <= 0:
            return  # la cámara va más rápido que 15 fps: se salta este cuadro
        img = self._superponer(cuadro)
        for _ in range(faltan):  # si va más lenta, repite para que dure lo que dura la vuelta
            w.write(img)
            escritos += 1
        g[3] = escritos

    def parar_grabacion(self) -> None:
        g, self._grab = self._grab, None
        if g is not None:
            g[0].release()
            self.log(f"video cerrado: {g[1]} ({g[3]} cuadros)")

    # ------------------------------------------------------------------ vivo
    def jpeg(self) -> bytes | None:
        with self._lock:
            cuadro, t = self._ultimo, self._t_ultimo
        if cuadro is None:
            return None
        if self._jpeg is not None and t - self._t_jpeg < 1.0 / max(1.0, self.fps_video_vivo):
            return self._jpeg
        ok, buf = cv2.imencode(".jpg", self._superponer(cuadro), [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            self._jpeg, self._t_jpeg = buf.tobytes(), t
        return self._jpeg

    # ------------------------------------------------------------------ calibración en vivo
    def ultimo_cuadro(self):
        """Copia del último cuadro BGR (captura del tablero de ajedrez) o None."""
        with self._lock:
            if self._ultimo is None or time.monotonic() - self._t_ultimo > 1.0:
                return None
            return self._ultimo.copy()

    def recargar_intrinsecos(self, ruta, cc) -> str:
        """Vuelve a leer camara.yaml (después de calibrar) sin reiniciar el nodo."""
        from .tag import Intrinsecos
        self.k = Intrinsecos.cargar(ruta, cc.ancho, cc.alto, cc.fov_h_deg)
        self.log(f"cámara: intrínsecos {self.k.origen}")
        return f"intrínsecos: {self.k.origen}"

    def estado(self) -> dict:
        return {"backend": self.cc.backend, "detector": self.det.nombre if self.det else None,
                "error": self.error, "fps": round(self.fps_medido, 1), "cuadros": self.n_cuadros,
                "detecciones": self.n_detecciones, "grabando": self._grab[1] if self._grab else None,
                "intrinsecos": self.k.origen if self.k else None}
