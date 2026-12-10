"""Captura de la cámara del brazo en un hilo propio.

La cámara se abre una sola vez y el último cuadro queda disponible para la visión y el
video del panel. Si un notebook la tiene abierta (ctrl_joints o ctrl_coords abren
cv.VideoCapture(0)), el panel lo indica en vez de quedarse esperando.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional, Tuple

from .brazo import procesos_que_usan


class Camara:
    def __init__(self, indice: int = 0, ancho: int = 640, alto: int = 480,
                 fuente: Optional[Callable[[], object]] = None, fps_simulado: float = 15.0) -> None:
        self.indice = indice
        self.ancho = ancho
        self.alto = alto
        self.fuente = fuente            # simulador: función que devuelve un cuadro
        self.fps_simulado = fps_simulado
        self.conectada = False
        self.error = ""
        self.fps = 0.0
        self._cuadro = None
        self._t = 0.0
        self._n = 0
        self._lock = threading.Lock()
        self._nuevo = threading.Condition(self._lock)
        self._fin = threading.Event()
        self._hilo: Optional[threading.Thread] = None

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, name="camara", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._fin.set()
        if self._hilo:
            self._hilo.join(timeout=2.0)

    def ultimo(self) -> Tuple[Optional[object], float, int]:
        with self._lock:
            return self._cuadro, self._t, self._n

    def esperar_nuevo(self, n_anterior: int, timeout: float = 1.0) -> Tuple[Optional[object], float, int]:
        with self._nuevo:
            self._nuevo.wait_for(lambda: self._n != n_anterior or self._fin.is_set(), timeout)
            return self._cuadro, self._t, self._n

    def _publicar(self, cuadro) -> None:
        with self._nuevo:
            self._cuadro = cuadro
            self._t = time.monotonic()
            self._n += 1
            self._nuevo.notify_all()

    def _bucle(self) -> None:
        if self.fuente is not None:
            self._bucle_simulado()
        else:
            self._bucle_real()

    def _bucle_simulado(self) -> None:
        self.conectada = True
        periodo = 1.0 / self.fps_simulado
        while not self._fin.is_set():
            inicio = time.monotonic()
            try:
                self._publicar(self.fuente())
                self.fps = self.fps_simulado
            except Exception as error:  # el simulador no debe tumbar el panel
                self.error = "simulador: %s" % error
            self._fin.wait(max(0.0, periodo - (time.monotonic() - inicio)))

    def _bucle_real(self) -> None:
        import cv2
        espera = 1.0
        while not self._fin.is_set():
            dispositivo = "/dev/video%d" % self.indice
            ocupada = procesos_que_usan(dispositivo)
            if ocupada:
                self.conectada = False
                self.error = ("%s está abierta por otro programa (%s): cierre el kernel del "
                              "notebook" % (dispositivo, "; ".join("pid %d" % p for p, _ in ocupada)))
                self._fin.wait(3.0)
                continue
            cap = cv2.VideoCapture(self.indice)
            if not cap.isOpened():
                self.conectada = False
                self.error = "no se puede abrir la cámara %d (ls /dev/video*)" % self.indice
                cap.release()
                self._fin.wait(espera)
                espera = min(espera * 2, 8.0)
                continue
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.ancho)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.alto)
            self.conectada, self.error, espera = True, "", 1.0
            fallos, cuenta, t_cuenta = 0, 0, time.monotonic()
            while not self._fin.is_set():
                ok, cuadro = cap.read()
                if not ok or cuadro is None:
                    fallos += 1
                    if fallos >= 10:
                        self.error = "la cámara dejó de enviar imágenes: se reabre"
                        break
                    time.sleep(0.05)
                    continue
                fallos = 0
                self._publicar(cuadro)
                cuenta += 1
                if time.monotonic() - t_cuenta >= 2.0:
                    self.fps = cuenta / (time.monotonic() - t_cuenta)
                    cuenta, t_cuenta = 0, time.monotonic()
            cap.release()
            self.conectada = False
