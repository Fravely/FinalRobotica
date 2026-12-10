"""Servidor web: páginas, estado, video MJPEG, código de acceso y órdenes."""

import json
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from granprix_panel.app import App
from granprix_panel.configuracion import guardar_json
from granprix_panel.servidor import Servidor

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture
def panel(tmp_path):
    carpeta = tmp_path / "config"
    carpeta.mkdir()
    guardar_json(carpeta / "panel.json", {"freno": {"margen_s": 0.5, "ventana_s": 0.3}})
    app = App(carpeta, simulado=True, escala_simulacion=4.0, imprimir=False)
    app.iniciar()
    servidor = Servidor(app, "127.0.0.1", 0, WEB)
    servidor.iniciar()
    base = "http://127.0.0.1:%d" % servidor.puerto
    yield app, base
    servidor.detener()
    app.detener()


def pedir(url, datos=None, token=None, crudo=None):
    cabeceras = {"Content-Type": "application/json"}
    if token:
        cabeceras["X-Token"] = token
    cuerpo = crudo if crudo is not None else (json.dumps(datos).encode() if datos is not None else None)
    req = urllib.request.Request(url, data=cuerpo, headers=cabeceras,
                                 method="POST" if cuerpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


def test_paginas_y_estado(panel):
    app, base = panel
    codigo, cuerpo, cab = pedir(base + "/")
    assert codigo == 200 and b"Automatizar" in cuerpo and "text/html" in cab["Content-Type"]
    assert pedir(base + "/static/panel.js")[0] == 200
    assert pedir(base + "/static/panel.css")[0] == 200
    assert pedir(base + "/static/../panel.py")[0] == 404
    assert pedir(base + "/../config/stock.json")[0] == 404
    codigo, cuerpo, _ = pedir(base + "/api/estado")
    estado = json.loads(cuerpo)
    assert codigo == 200 and estado["simulado"] and estado["brazo"]["conectado"]
    assert set(estado["stock"]["estaciones"]) == {"1", "2", "3", "4"}
    opciones = json.loads(pedir(base + "/api/opciones")[1])
    assert list(opciones["acciones"]) == ["guardar", "cambiar", "mantener", "nada"]


def test_captura_y_video(panel):
    app, base = panel
    time.sleep(0.6)
    codigo, cuerpo, cab = pedir(base + "/captura.jpg")
    assert codigo == 200 and cuerpo[:2] == b"\xff\xd8"
    puerto = int(base.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", puerto), timeout=5) as s:
        s.sendall(b"GET /video.mjpg HTTP/1.1\r\nHost: x\r\n\r\n")
        datos = b""
        limite = time.monotonic() + 5
        while datos.count(b"--cuadro") < 2 and time.monotonic() < limite:
            datos += s.recv(65536)
    assert b"multipart/x-mixed-replace" in datos and datos.count(b"--cuadro") >= 2


def test_ordenes_exigen_codigo(panel):
    app, base = panel
    codigo, cuerpo, _ = pedir(base + "/api/parar", {})
    assert codigo == 403 and not app.brazo.detenido
    codigo, cuerpo, _ = pedir(base + "/api/parar", {}, token="malo")
    assert codigo == 403
    codigo, cuerpo, _ = pedir(base + "/api/manual", crudo=b"{no es json", token=app.token)
    assert codigo == 400
    codigo, cuerpo, _ = pedir(base + "/api/manual", {"estacion": 9, "accion": "guardar",
                                                     "modo": "fijo"}, token=app.token)
    assert codigo == 409 and "estación" in json.loads(cuerpo)["mensaje"]


def test_manual_por_la_web_actualiza_el_stock(panel):
    app, base = panel
    sel = {"estacion": 2, "color": "verde", "accion": "guardar", "modo": "fijo"}
    codigo, cuerpo, _ = pedir(base + "/api/manual", sel, token=app.token)
    assert codigo == 200, cuerpo
    limite = time.monotonic() + 40
    while time.monotonic() < limite:
        estado = json.loads(pedir(base + "/api/estado")[1])
        if estado["stock"]["estaciones"]["2"] == 1 and not estado["maquina"]["ocupado"]:
            break
        time.sleep(0.2)
    assert estado["stock"]["estaciones"]["2"] == 1
    assert any("stock de la estación 2" in e["texto"] for e in estado["eventos"])
    # el color elegido para la estación 2 no se guarda con Manual (solo con Automatizar)
    assert app.archivos.seleccion["colores"]["2"] == "rojo"


def test_parar_y_rearmar_por_la_web(panel):
    app, base = panel
    assert pedir(base + "/api/parar", {}, token=app.token)[0] == 200
    estado = json.loads(pedir(base + "/api/estado")[1])
    assert estado["maquina"]["estado"] == "PARADO" and estado["brazo"]["detenido"]
    assert pedir(base + "/api/rearmar", {}, token=app.token)[0] == 200
    assert not app.brazo.detenido


def test_roi_y_stock(panel):
    app, base = panel
    assert pedir(base + "/api/roi", {"roi": [0.1, 0.2, 0.9, 1.0]}, token=app.token)[0] == 200
    assert app.archivos.panel["vision"]["roi"] == [0.1, 0.2, 0.9, 1.0]
    assert pedir(base + "/api/roi", {"roi": [0.9, 0.2, 0.1, 1.0]}, token=app.token)[0] == 409
    app.stock.registrar_guardado(1)
    assert pedir(base + "/api/stock", {"accion": "vaciar", "estacion": 1}, token=app.token)[0] == 200
    assert app.stock.contar(1) == 0


def esperar_libre(app, plazo=15.0):
    limite = time.monotonic() + plazo
    while time.monotonic() < limite:
        if not app.maquina.ocupado:
            return True
        time.sleep(0.05)
    return False


def test_velocidad_desde_el_panel(panel):
    app, base = panel
    estado = json.loads(pedir(base + "/api/estado")[1])
    assert estado["velocidad"]["general"] == 35 and estado["velocidad"]["aproximacion"] == 20
    assert pedir(base + "/api/velocidad", {"valor": 50}, token=app.token)[0] == 200
    assert app.brazo._velocidad(None) == 50                       # movimientos normales
    assert app.brazo._velocidad(20) == round(20 * 50 / 35)        # bajadas: misma proporción
    assert app.brazo._velocidad(15, escalar=False) == 15          # bloquear torque no cambia
    guardado = json.loads((app.archivos.carpeta / "panel.json").read_text(encoding="utf-8"))
    assert guardado["brazo"]["velocidad_general"] == 50
    assert pedir(base + "/api/velocidad", {"valor": 99}, token=app.token)[0] == 409  # > máximo
    assert pedir(base + "/api/velocidad", {"valor": "x"}, token=app.token)[0] == 409
    assert app.brazo._velocidad(None) == 50


def test_ajuste_de_joints(panel):
    app, base = panel
    assert esperar_libre(app)
    antes = app.brazo.leer_angulos()
    assert pedir(base + "/api/mover_joint", {"joint": 1, "delta": 10}, token=app.token)[0] == 200
    assert esperar_libre(app)
    despues = app.brazo.leer_angulos()
    assert abs(despues[0] - (antes[0] + 10)) <= 3.0
    # las otras cinco no reciben orden: no se mueven NADA (no solo "poco")
    assert despues[1:] == antes[1:]
    antes = app.brazo.leer_angulos()
    assert pedir(base + "/api/mover_joint", {"joint": 2, "angulo": 10}, token=app.token)[0] == 200
    assert esperar_libre(app)
    despues = app.brazo.leer_angulos()
    assert abs(despues[1] - 10) <= 3.0
    assert despues[0] == antes[0] and despues[2:] == antes[2:]
    # fuera de límite, joint inválido o paso grande: se rechaza sin mover
    assert pedir(base + "/api/mover_joint", {"joint": 2, "angulo": 120}, token=app.token)[0] == 409
    assert pedir(base + "/api/mover_joint", {"joint": 7, "delta": 5}, token=app.token)[0] == 409
    assert pedir(base + "/api/mover_joint", {"joint": 1, "delta": 45}, token=app.token)[0] == 409
    destino = [0, 0, 0, 0, 0, -45]
    assert pedir(base + "/api/mover_angulos", {"angulos": destino}, token=app.token)[0] == 200
    assert esperar_libre(app)
    assert app.maquina.estado == "INACTIVO"
    assert all(abs(a - b) <= 3.0 for a, b in zip(app.brazo.leer_angulos(), destino))
