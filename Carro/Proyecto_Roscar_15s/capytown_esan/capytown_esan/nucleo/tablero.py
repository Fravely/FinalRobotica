"""Servidor del Tablero de Pits (sección 8): http://IP_DEL_CARRITO:8080

Solo biblioteca estándar. Rutas:
  GET  /              la página (tablero_html.py), refresca a 4 Hz
  GET  /api/estado    estado completo en JSON
  POST /api/accion    {"accion": "iniciar" | "estop" | "liberar_estop" | "reset" | ...}
  POST /api/teleop    {"v": m/s, "w": rad/s}  (solo con el control manual tomado)
  GET  /video.mjpg    video en vivo (solo con el turno, si así está configurado)
  GET  /video.jpg     un cuadro
  GET  /api/calibracion   pestaña CALIBRACIÓN: wheel_params, cámara, montaje, docks, cd/ca,
                          ensayo y medición en curso (la página lo pide solo con la pestaña abierta)
  POST /api/calibracion   {"accion": "rueda_guardar" | "ensayo_recta" | "ensayo_giro" |
                          "ensayo_cancelar" | "ensayo_aplicar" | "medir_tag" | "montaje_medir" |
                          "montaje_guardar" | "montaje_manual" | "camara_captura" | "camara_calcular" |
                          "camara_recargar" | "escalas_reset" | "escalas_guardar_base" |
                          "rueda_desde_escalas" | "carrera_guardar", ...}  (nucleo/calibracion.py)

Acciones de /api/accion (las resuelve Piloto.accion; ver nucleo/piloto.py):
  iniciar, estop, reset_estado, reanudar, reset_cero (RESET A CERO: /odom_reset + pose en la
  cruz; en FIN también tanda nueva), reset_odom, declarar {subtipo}, config
  {estacion_inicial, sentido, modo_espera, t_temporizador, bloque_verificado}, turno_prueba {activo},
  bandera_prueba {activa}, tag_visible {visible}, simular_rechazo, nueva_tanda, ntp_medir,
  recargar_docks y las de antes (reset, reiniciar_vuelta, reintentar_estacion,
  saltar_estacion, liberar_estop, teleop_tomar, teleop_soltar).
No hay WebSocket: el tablero consulta /api/estado cada 250 ms (cabe en la biblioteca estándar,
se recupera solo si se corta el WiFi) y las órdenes van por POST, sin esperar al refresco.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .tablero_html import PAGINA


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        import sys
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # una pestaña que se cerró: no es un error del tablero
        super().handle_error(request, client_address)


class Tablero:
    def __init__(self, puerto: int, estado, accion, teleop=None, jpeg=None,
                 video_permitido=None, log=None, host: str = "0.0.0.0", fps_video: float = 8.0,
                 calib_estado=None, calib_accion=None):
        self.puerto = int(puerto)
        self.host = host
        self.estado = estado
        self.accion = accion
        self.teleop = teleop or (lambda v, w: (False, "sin teleoperación"))
        self.jpeg = jpeg or (lambda: None)
        self.video_permitido = video_permitido or (lambda: True)
        self.log = log or (lambda *a: None)
        self.fps_video = float(fps_video)
        self.calib_estado = calib_estado or (lambda: {"error": "sin calibración en este nodo"})
        self.calib_accion = calib_accion or (lambda n, d: (False, "sin calibración en este nodo"))
        self._srv = None
        self._hilo = None
        self.clientes_video = 0

    def iniciar(self) -> None:
        tablero = self

        class Manejador(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # sin ruido en la terminal
                pass

            def _json(self, codigo, dic):
                cuerpo = json.dumps(dic, ensure_ascii=False, default=str).encode("utf-8")
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(cuerpo)

            def _leer(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0:
                    return {}
                try:
                    return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except ValueError:
                    return None

            def do_GET(self):
                ruta = self.path.split("?")[0]
                if ruta in ("/", "/index.html"):
                    cuerpo = PAGINA.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(cuerpo)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(cuerpo)
                elif ruta == "/favicon.ico":
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif ruta == "/api/estado":
                    try:
                        self._json(200, tablero.estado())
                    except Exception as e:  # noqa: BLE001
                        self._json(500, {"error": repr(e)})
                elif ruta == "/api/calibracion":
                    try:
                        self._json(200, tablero.calib_estado())
                    except Exception as e:  # noqa: BLE001
                        self._json(500, {"error": repr(e)})
                elif ruta == "/video.jpg":
                    if not tablero.video_permitido():
                        self._json(403, {"error": "video solo con el turno"})
                        return
                    j = tablero.jpeg()
                    if j is None:
                        self._json(404, {"error": "sin cuadros de cámara"})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(j)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(j)
                elif ruta == "/video.mjpg":
                    self._mjpeg()
                else:
                    self._json(404, {"error": "no existe"})

            def _mjpeg(self):
                if not tablero.video_permitido():
                    self._json(403, {"error": "video solo con el turno"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=cuadro")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                tablero.clientes_video += 1
                try:
                    while tablero.video_permitido():
                        j = tablero.jpeg()
                        if j is not None:
                            self.wfile.write(b"--cuadro\r\nContent-Type: image/jpeg\r\n"
                                             + f"Content-Length: {len(j)}\r\n\r\n".encode() + j + b"\r\n")
                            self.wfile.flush()
                        time.sleep(1.0 / max(1.0, tablero.fps_video))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    tablero.clientes_video -= 1
                    self.close_connection = True

            def do_POST(self):
                ruta = self.path.split("?")[0]
                datos = self._leer()
                if datos is None:
                    self._json(400, {"ok": False, "mensaje": "JSON inválido"})
                    return
                try:
                    if ruta == "/api/accion":
                        nombre = str(datos.pop("accion", ""))
                        ok, msg = tablero.accion(nombre, datos)
                        tablero.log(f"tablero: {nombre} -> {msg}")
                        self._json(200, {"ok": ok, "mensaje": msg})
                    elif ruta == "/api/calibracion":
                        nombre = str(datos.pop("accion", ""))
                        ok, msg = tablero.calib_accion(nombre, datos)
                        tablero.log(f"tablero (calibración): {nombre} -> {msg}")
                        self._json(200, {"ok": ok, "mensaje": msg})
                    elif ruta == "/api/teleop":
                        ok, msg = tablero.teleop(float(datos.get("v", 0.0)), float(datos.get("w", 0.0)))
                        self._json(200, {"ok": ok, "mensaje": msg})
                    else:
                        self._json(404, {"ok": False, "mensaje": "no existe"})
                except Exception as e:  # noqa: BLE001
                    self._json(500, {"ok": False, "mensaje": repr(e)})

        self._srv = _Servidor((self.host, self.puerto), Manejador)
        self.puerto = self._srv.server_address[1]
        self._hilo = threading.Thread(target=self._srv.serve_forever, name="tablero", daemon=True)
        self._hilo.start()
        self.log(f"tablero en http://{self.host}:{self.puerto}")

    def detener(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
