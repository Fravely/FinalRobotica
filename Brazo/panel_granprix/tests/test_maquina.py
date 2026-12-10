"""Máquina de estados: regla del frenado + 2 s, acciones, stock, seguridad y calibración.

Dos tipos de prueba:
  * cámara con guion (GuionVision): el cubo se mueve y frena en momentos exactos;
  * simulador completo (carro, brazo y cámara), con el tiempo del carro acelerado.
"""

import json
import time

import pytest

from granprix_panel.app import App
from granprix_panel.configuracion import guardar_json
from granprix_panel.simulador import ALMACEN, C_REF, J_SIM, REPOSICION
from granprix_panel.vision import Deteccion

RAPIDO = {"freno": {"margen_s": 0.6, "ventana_s": 0.3, "asentar_s": 0.15,
                    "espera_manual_s": 4.0, "salida_s": 0.5},
          "seguimiento": {"asentar_s": 0.25}}


def esperar(condicion, plazo=20.0, paso=0.01):
    limite = time.monotonic() + plazo
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(paso)
    return False


def crear_app(carpeta, ajustes=None, escala=4.0, poses=True, calibracion=True):
    carpeta.mkdir(parents=True, exist_ok=True)
    guardar_json(carpeta / "panel.json", ajustes if ajustes is not None else RAPIDO)
    app = App(carpeta, simulado=True, escala_simulacion=escala, imprimir=False)
    if not poses:
        app.archivos.poses = {"home": app.archivos.poses["home"]}
    if not calibracion:
        app.archivos.calibracion = {}
    app.iniciar()
    return app


@pytest.fixture
def apps():
    creadas = []
    yield creadas
    for app in creadas:
        app.detener()


SEL = {"estacion": 1, "color": "verde", "accion": "guardar", "modo": "fijo"}


def sel(**cambios):
    s = dict(SEL, **cambios)
    s["colores"] = {"1": s["color"], "2": "rojo", "3": "verde", "4": "azul"}
    return s


class GuionVision:
    """Cámara falsa a 15 cuadros/s. `guion(t)` da el centro del cubo o None."""

    def __init__(self, guion):
        self.guion = guion
        self.t0 = time.monotonic()
        self.color = "verde"

    def fijar_color(self, color):
        self.color = color

    def ultima(self):
        ahora = time.monotonic()
        n = int((ahora - self.t0) * 15)
        t = self.t0 + n / 15.0
        centro = self.guion(t - self.t0)
        if centro is None:
            return Deteccion(False, self.color, t, n)
        return Deteccion(True, self.color, t, n, centro, 6000.0, (0, 0, 10, 10))


def momentos(app, estados, plazo=25.0):
    """Primer instante (desde ahora) en que la máquina entra a cada estado."""
    vistos, t0 = {}, time.monotonic()
    def mirar():
        e = app.maquina.estado
        if e not in vistos:
            vistos[e] = time.monotonic() - t0
        return all(x in vistos for x in estados) or (not app.maquina.ocupado and
                                                     time.monotonic() - t0 > 0.3)
    esperar(mirar, plazo, 0.005)
    return vistos


# ---------------------------------------------------------------------- regla del margen
def evento(app, texto):
    return next(e for e in app.registro.eventos() if texto in e["texto"])


def sin_carro(app):
    """El carro del simulador no llega: solo cuenta la cámara con guion."""
    app.mundo.carro["t_llegada"] += 1e6


def test_respeta_frenado_mas_dos_segundos(tmp_path, apps):
    """Con los valores reales (ventana 0,5 s + margen 2 s): no baja antes."""
    app = crear_app(tmp_path / "c", {"freno": {"asentar_s": 0.1}}, calibracion=False)
    apps.append(app)
    sin_carro(app)
    frena = 1.0
    vision = GuionVision(lambda t: (100 + 200 * min(t, frena) / frena, 240.0))
    inicio = time.time()
    app.maquina.vision = vision
    app.maquina.manual(sel())
    assert esperar(lambda: any("Recogiendo el cubo" in e["texto"]
                               for e in app.registro.eventos()), 20)
    frenado = evento(app, "Carro frenado")["t"]
    recoger = evento(app, "Recogiendo el cubo")["t"]
    assert frenado - inicio >= frena + 0.5 - 0.1      # quieto 0,5 s = frenado total
    assert recoger - frenado >= 2.0 - 0.05            # y después, 2 s de margen


def test_si_el_carro_se_mueve_en_el_margen_se_reinicia(tmp_path, apps):
    app = crear_app(tmp_path / "c", calibracion=False)
    apps.append(app)
    sin_carro(app)
    app.ops.ir_a("observacion")

    def guion(t):
        if t < 1.0:
            return (100 + 200 * t, 240.0)        # llega
        if t < 1.5:
            return (300.0, 240.0)                # frena: empieza el margen (0,3 s + 0,6 s)
        if t < 1.7:
            return (300 + 200 * (t - 1.5), 240.0)  # se vuelve a mover dentro del margen
        return (340.0, 240.0)                    # frena del todo
    vision = GuionVision(guion)
    app.maquina.vision = vision
    app.maquina.manual(sel())
    assert esperar(lambda: any("Recogiendo el cubo" in e["texto"] for e in app.registro.eventos()))
    textos = [e["texto"] for e in app.registro.eventos()]
    assert any("se movió durante el margen" in t for t in textos)
    recoger = [e for e in app.registro.eventos() if "Recogiendo el cubo" in e["texto"]][0]
    inicio = time.time() - (time.monotonic() - vision.t0)
    # quieto desde t = 1,7 s: 0,3 s de ventana + 0,6 s de margen
    assert recoger["t"] - inicio >= 1.7 + 0.3 + 0.6 - 0.1


def test_automatico_ignora_un_cubo_que_nunca_se_movio(tmp_path, apps):
    app = crear_app(tmp_path / "c", calibracion=False)
    apps.append(app)
    sin_carro(app)
    app.maquina.vision = GuionVision(lambda t: (320.0, 240.0))
    app.maquina.automatizar(sel())
    assert esperar(lambda: "no se vio llegar" in app.maquina.detalle, 10)
    time.sleep(1.5)
    assert not any("Recogiendo" in e["texto"] for e in app.registro.eventos())
    app.maquina.detener_automatico()
    assert esperar(lambda: not app.maquina.ocupado, 5)
    # Manual sí lo recoge (el operador decide que hay un carro).
    app.maquina.manual(sel())
    assert esperar(lambda: any("Recogiendo" in e["texto"] for e in app.registro.eventos()), 10)


def test_manual_sin_cubo_avisa_y_no_exige_rearmar(tmp_path, apps):
    app = crear_app(tmp_path / "c", calibracion=False)
    apps.append(app)
    sin_carro(app)
    app.maquina.vision = GuionVision(lambda t: None)
    app.maquina.manual(sel())
    assert esperar(lambda: not app.maquina.ocupado, 15)
    assert app.maquina.estado == "INACTIVO" and "no apareció" in app.maquina.detalle
    assert not app.brazo.detenido


def test_pinza_vacia_es_error_y_detiene(tmp_path, apps):
    ajustes = dict(RAPIDO, brazo={"umbral_pinza_vacia": 10})
    app = crear_app(tmp_path / "c", ajustes, calibracion=False)
    apps.append(app)
    sin_carro(app)                                                 # no hay cubo real en la mesa
    app.maquina.vision = GuionVision(lambda t: (320.0, 240.0))
    app.maquina.manual(sel())
    assert esperar(lambda: app.maquina.estado == "ERROR", 20)
    assert "vacía" in app.maquina.error and app.brazo.detenido
    assert app.stock.contar(1) == 0
    assert app.orden("automatizar", dict(sel(), activar=True))[0] is False
    assert app.maquina.rearmar() == "rearmado" and not app.brazo.detenido


# ---------------------------------------------------------------------- simulador completo
def test_automatico_cambiar_dos_carros(tmp_path, apps):
    app = crear_app(tmp_path / "c")
    apps.append(app)
    ok, texto = app.orden("automatizar", dict(sel(accion="cambiar"), activar=True))
    assert ok, texto
    assert json.loads((tmp_path / "c" / "seleccion.json").read_text())["accion"] == "cambiar"
    # en "cambiar" el stock sube al guardar y la reposición baja después: se esperan ambas
    assert esperar(lambda: app.stock.contar(1) >= 2
                   and app.stock.resumen()["reposicion_restantes"] <= 4, 90)
    assert app.stock.resumen()["reposicion_restantes"] == 4
    # los dos cubos verdes están en los huecos 1 y 2 del almacén
    (x0, y0), (x1, y1) = ALMACEN
    paso = (x1 - x0) / 5
    assert app.mundo.cubos_en(x0, y0) == ["verde"]
    assert app.mundo.cubos_en(x0 + paso, y0) == ["verde"]
    # y se usaron los dos primeros cubos azules de la reposición
    assert app.mundo.cubos_en(*REPOSICION[0]) == []
    app.orden("automatizar", {"activar": False})
    assert esperar(lambda: not app.maquina.ocupado, 30)
    filas = (tmp_path / "registros" / "ciclos.csv").read_text().splitlines()
    assert len(filas) >= 3 and "cambiar" in filas[1]


def test_seguimiento_mueve_el_brazo_y_recoge(tmp_path, apps):
    app = crear_app(tmp_path / "c")
    apps.append(app)
    vistos = set()
    app.maquina.manual(sel(modo="seguimiento"))
    def mirar():
        vistos.add(app.maquina.estado)
        return app.stock.contar(1) == 1 and not app.maquina.ocupado
    assert esperar(mirar, 40)
    assert "SIGUIENDO" in vistos
    assert app.mundo.cubos_en(*ALMACEN[0]) == ["verde"]


def test_mantener_y_liberar(tmp_path, apps):
    ajustes = dict(RAPIDO, acciones={"tras_mantener": "esperar"})
    app = crear_app(tmp_path / "c", ajustes)
    apps.append(app)
    app.maquina.manual(sel(accion="mantener"))
    assert esperar(lambda: app.maquina.esperando_liberar, 40)
    assert app.maquina.estado == "MANTENIENDO"
    assert app.mundo.sujeto is not None and app.mundo.sujeto["color"] == "verde"
    app.orden("liberar", {})
    assert esperar(lambda: app.stock.contar(1) == 1 and not app.maquina.ocupado, 30)


def test_mantener_y_devolver_al_carro(tmp_path, apps):
    ajustes = dict(RAPIDO, acciones={"tras_mantener": "carro", "mantener_s": 0.5})
    app = crear_app(tmp_path / "c", ajustes)
    apps.append(app)
    app.maquina.manual(sel(accion="mantener"))
    assert esperar(lambda: app.maquina.ciclos == 1 and not app.maquina.ocupado, 40)
    assert app.stock.contar(1) == 0
    assert app.mundo.sujeto is None
    assert any(k["en_carro"] and k["color"] == "verde" for k in app.mundo.cubos)


def test_parar_en_plena_accion(tmp_path, apps):
    app = crear_app(tmp_path / "c", escala=1.0)
    apps.append(app)
    app.maquina.manual(sel())
    assert esperar(lambda: app.maquina.estado == "RECOGIENDO", 30)
    ok, _ = app.orden("parar", {})
    assert ok
    assert esperar(lambda: not app.maquina.ocupado, 5)
    assert app.maquina.estado == "PARADO" and app.brazo.detenido
    assert app.orden("manual", sel())[0] is False
    assert app.orden("rearmar", {}) == (True, "rearmado")
    assert app.maquina.estado == "INACTIVO"


def test_almacen_lleno_no_agarra(tmp_path, apps):
    ajustes = dict(RAPIDO, almacen={"capacidad": 1})
    app = crear_app(tmp_path / "c", ajustes)
    apps.append(app)
    app.stock.registrar_guardado(1)
    ok, texto = app.orden("manual", sel())
    assert not ok and "lleno" in texto


def test_faltantes(tmp_path, apps):
    app = crear_app(tmp_path / "c", poses=False, calibracion=False)
    apps.append(app)
    faltan = app.maquina.faltantes(sel(accion="cambiar", modo="seguimiento"))
    texto = " ".join(faltan)
    for pose in ("observacion", "carro_agarre", "almacen_primero", "reposicion_primero"):
        assert pose in texto
    assert "calibrar la cámara" in texto
    assert app.orden("automatizar", dict(sel(), activar=True))[0] is False


def test_calibrar_camara_en_el_simulador(tmp_path, apps):
    app = crear_app(tmp_path / "c", calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 40)
    c = app.archivos.calibracion
    assert c, [e["texto"] for e in app.registro.eventos()][-5:]
    for fila_m, fila_s in zip(c["J"], J_SIM):
        assert fila_m == pytest.approx(fila_s, abs=0.35)
    frenado = app.mundo.carro["frenado"]
    esperado = (C_REF[0] + J_SIM[0][1] * -(frenado[1] - (-40.0)),
                C_REF[1] + J_SIM[1][0] * -(frenado[0] - 230.0))
    assert c["c_ref"] == pytest.approx(esperado, abs=4)


def test_guardar_pose_borra_la_calibracion(tmp_path, apps):
    app = crear_app(tmp_path / "c")
    apps.append(app)
    assert app.orden("torque", {"activo": False})[0]
    assert esperar(lambda: not app.maquina.ocupado and not app.brazo.torque, 5)
    assert app.orden("guardar_pose", {"nombre": "observacion"})[0]
    assert esperar(lambda: not app.maquina.ocupado, 5)
    assert app.archivos.calibracion == {}
    guardadas = json.loads((tmp_path / "c" / "poses.json").read_text())
    assert "fecha" in guardadas["observacion"]
    assert "torque suelto" in " ".join(app.maquina.faltantes(sel()))
    app.orden("torque", {"activo": True})
    assert esperar(lambda: app.brazo.torque, 5)
