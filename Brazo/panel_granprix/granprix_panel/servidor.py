"""Servidor web del panel con la biblioteca estándar de Python (no hay que instalar nada).

    GET  /                 panel
    GET  /static/<archivo> estilos y JavaScript
    GET  /video.mjpg       video de la cámara con anotaciones (MJPEG)
    GET  /captura.jpg      una foto
    GET  /api/estado       estado completo (JSON)
    GET  /api/opciones     listas para los selectores
    POST /api/<orden>      órdenes; exigen la cabecera X-Token (el código que se imprime al iniciar)
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

ESTATICOS = {"panel.css": "text/css; charset=utf-8",
             "panel.js": "application/javascript; charset=utf-8"}
MAX_CUERPO = 64 * 1024
MAX_VIDEOS = 4


class Servidor:
    def __init__(self, app, host: str, puerto: int, carpeta_web: Path) -> None:
        self.app = app
        self.carpeta_web = Path(carpeta_web)
        self.videos = 0
        self._lock = threading.Lock()
        manejador = type("Manejador", (Manejador,), {"servidor": self})
        self.http = ThreadingHTTPServer((host, puerto), manejador)
        self.http.daemon_threads = True
        self._hilo: Optional[threading.Thread] = None

    @property
    def puerto(self) -> int:
        return self.http.server_address[1]

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self.http.serve_forever, name="http", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self.http.shutdown()
        self.http.server_close()


class Manejador(BaseHTTPRequestHandler):
    servidor: Servidor
    server_version = "PanelGranPrix/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, formato: str, *args: Any) -> None:  # silencio: el panel pide mucho
        pass

    # ------------------------------------------------------------------ respuestas
    def _enviar(self, codigo: int, cuerpo: bytes, tipo: str) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, datos: Any, codigo: int = 200) -> None:
        self._enviar(codigo, json.dumps(datos, ensure_ascii=False).encode("utf-8"),
                     "application/json; charset=utf-8")

    # ------------------------------------------------------------------ GET
    def do_GET(self) -> None:
        url = urlparse(self.path)
        ruta = url.path
        app = self.servidor.app
        try:
            if ruta in ("/", "/index.html"):
                self._archivo("index.html", "text/html; charset=utf-8")
            elif ruta.startswith("/static/") and ruta[8:] in ESTATICOS:
                self._archivo(ruta[8:], ESTATICOS[ruta[8:]])
            elif ruta == "/api/estado":
                desde = int(parse_qs(url.query).get("desde", ["0"])[0] or 0)
                self._json(app.estado(desde))
            elif ruta == "/api/opciones":
                self._json(app.opciones())
            elif ruta == "/video.mjpg":
                self._video()
            elif ruta == "/captura.jpg":
                jpeg, _ = app.vision.jpeg()
                if jpeg is None:
                    self._json({"ok": False, "mensaje": "sin imagen"}, 503)
                else:
                    self._enviar(200, jpeg, "image/jpeg")
            else:
                self._json({"ok": False, "mensaje": "no existe"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _archivo(self, nombre: str, tipo: str) -> None:
        ruta = self.servidor.carpeta_web / nombre
        self._enviar(200, ruta.read_bytes(), tipo)

    def _video(self) -> None:
        servidor = self.servidor
        with servidor._lock:
            if servidor.videos >= MAX_VIDEOS:
                self._json({"ok": False, "mensaje": "demasiados videos abiertos"}, 503)
                return
            servidor.videos += 1
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=cuadro")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            seq = -1
            vision = servidor.app.vision
            while True:
                jpeg, seq = vision.esperar_jpeg(seq, timeout=2.0)
                if jpeg is None:
                    continue
                self.wfile.write(b"--cuadro\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with servidor._lock:
                servidor.videos -= 1
            self.close_connection = True

    # ------------------------------------------------------------------ POST
    def do_POST(self) -> None:
        url = urlparse(self.path)
        app = self.servidor.app
        if not url.path.startswith("/api/"):
            self._json({"ok": False, "mensaje": "no existe"}, 404)
            return
        if self.headers.get("X-Token", "") != app.token:
            self._json({"ok": False, "mensaje": "código de acceso incorrecto: abra el enlace "
                                                "que muestra la terminal"}, 403)
            return
        try:
            largo = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            largo = -1
        if not 0 <= largo <= MAX_CUERPO:
            self._json({"ok": False, "mensaje": "cuerpo inválido"}, 400)
            return
        try:
            datos = json.loads(self.rfile.read(largo).decode("utf-8") or "{}") if largo else {}
            if not isinstance(datos, dict):
                raise ValueError("se esperaba un objeto")
        except (UnicodeDecodeError, ValueError):
            self._json({"ok": False, "mensaje": "JSON inválido"}, 400)
            return
        ok, mensaje = app.orden(url.path[5:], datos)
        self._json({"ok": ok, "mensaje": mensaje}, 200 if ok else 409)
