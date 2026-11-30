"""Adaptador pymycobot con un robot falso, y herramientas de calibración y medición."""

import dataclasses
import threading

import pytest
import yaml
from app_equipo.brazo_simulado import BrazoSimulado
from app_equipo.config import cargar, ruta_poses
from app_equipo.estrategia import Estrategia
from app_equipo.interfaz import (
    BrazoCongelado,
    Destino,
    ErrorBrazo,
    MovimientoFallido,
    PoseDock,
)
from brazo_pymycobot import BrazoPyMyCobot
from calibrar_dock import main as calibrar
from ensenar_poses import ensenar
from medir_cambios import medir, puntos_estacion, resumen


class RobotFalso:
    """Imita las llamadas de pymycobot que usa el adaptador; llega al instante."""

    def __init__(self, llega=True, pinza=40):
        self.llamadas = []
        self.llega, self.pinza = llega, pinza
        self.angulos, self.coords = [0.0] * 6, [0.0] * 6

    def send_angles(self, valores, velocidad):
        self.llamadas.append(("send_angles", valores, velocidad))
        if self.llega:
            self.angulos = list(valores)

    def send_coords(self, valores, velocidad, modo):
        self.llamadas.append(("send_coords", valores, velocidad, modo))
        if self.llega:
            self.coords = list(valores)

    def set_gripper_state(self, bandera, velocidad):
        self.llamadas.append(("pinza", bandera, velocidad))

    def get_angles(self):
        return self.angulos

    def get_coords(self):
        return self.coords

    def get_gripper_value(self):
        return self.pinza

    def is_moving(self):
        return 0

    def is_power_on(self):
        return 1

    def stop(self):
        self.llamadas.append(("stop",))

    def release_all_servos(self):
        self.llamadas.append(("release",))

    def power_on(self):
        self.llamadas.append(("power_on",))


def adaptador(robot, **kw):
    return BrazoPyMyCobot(robot=robot, pinza_espera_s=0.0, **kw)


def test_ordenes_y_modo_lineal():
    robot = RobotFalso()
    brazo = adaptador(robot)
    meta = (200.0, 0.0, 120.0, 180.0, 0.0, 0.0)
    brazo.mover(Destino("coords", meta), 30, lineal=True)
    brazo.mover(Destino("angulos", (0,) * 6), 50)
    brazo.abrir_pinza()
    assert brazo.cerrar_pinza() is None
    assert robot.llamadas == [
        ("send_coords", list(meta), 30, 1), ("send_angles", [0.0] * 6, 50),
        ("pinza", 0, 80), ("pinza", 1, 80)]


def test_orientacion_equivalente_cuenta_como_llegada():
    robot = RobotFalso(llega=False)
    robot.coords = [201.0, 1.0, 119.0, -179.0, 0.5, 0.0]
    adaptador(robot).mover(Destino("coords", (200, 0, 120, 180, 0, 0)), 30)


@pytest.mark.parametrize("lectura", [None, -1, [], [0.0] * 6])
def test_si_no_llega_falla(lectura):
    robot = RobotFalso(llega=False)
    robot.coords = lectura
    brazo = adaptador(robot, tiempo_movimiento_s=0.1)
    with pytest.raises(MovimientoFallido):
        brazo.mover(Destino("coords", (200, 0, 120, 180, 0, 0)), 30)


@pytest.mark.parametrize("valor,agarro", [(40, True), (3, False)])
def test_deteccion_de_agarre(valor, agarro):
    assert adaptador(RobotFalso(pinza=valor), umbral_vacio=10).cerrar_pinza() is agarro


def test_pinza_ilegible_con_umbral_es_falla():
    with pytest.raises(ErrorBrazo):
        adaptador(RobotFalso(pinza=-1), umbral_vacio=10).cerrar_pinza()


def test_congelar_interrumpe_y_nada_se_envia_despues_de_stop():
    robot = RobotFalso(llega=False)
    brazo = adaptador(robot, tiempo_movimiento_s=3.0)
    threading.Timer(0.15, brazo.congelar).start()
    with pytest.raises(BrazoCongelado):
        brazo.mover(Destino("coords", (200, 0, 120, 180, 0, 0)), 30)
    with pytest.raises(BrazoCongelado):
        brazo.abrir_pinza()
    assert robot.llamadas[-1] == ("stop",)
    brazo.soltar_torque()
    brazo.rearmar()
    assert robot.llamadas[-2:] == [("release",), ("power_on",)]
    brazo.abrir_pinza()


def test_estrategia_completa_sobre_el_adaptador():
    config = cargar(ruta_poses())
    robot = RobotFalso()
    brazo = adaptador(robot)
    estrategia = Estrategia(brazo, 2, dataclasses.replace(config, calibrado=True))
    assert estrategia.cambiar(PoseDock(0.01, 0.0, 1.0), "A").ok
    assert sum(1 for c in robot.llamadas if c[0].startswith("send_")) == 13
    assert [c[1] for c in robot.llamadas if c[0] == "pinza"] == [0, 1, 0, 1, 0]


def test_ensenar_guarda_y_deja_sin_calibrar():
    robot = RobotFalso()
    robot.coords, robot.angulos = [201.0, 2.0, 99.0, 180.0, 0.0, 5.0], [1.0] * 6
    datos = yaml.safe_load(ruta_poses().read_text(encoding="utf-8"))
    datos["calibrado"] = True
    respuestas = iter(["", "", "s"])
    guardados = []
    ensenar(adaptador(robot), datos, ["reposo", "carrito", "almacen_A"],
            pedir=lambda _: next(respuestas), guardar=lambda d: guardados.append(1))
    assert datos["calibrado"] is False and len(guardados) == 2
    assert datos["puntos"]["carrito"] == robot.coords
    assert datos["reposo"] == {"angulos": [1.0] * 6}


def test_calibrar_dock(capsys):
    assert calibrar(["--origen", "200", "0", "--hacia-tag", "260", "0",
                     "--izquierda", "200", "50"]) == 0
    assert "rumbo_deg: 0.00" in capsys.readouterr().out
    assert calibrar(["--origen", "200", "0", "--hacia-tag", "260", "0",
                     "--izquierda", "200", "-50"]) == 1


def test_medicion_y_puntaje():
    brazo = BrazoSimulado(falla_en_movimiento=5)
    filas = medir(Estrategia(brazo, 3, cargar(ruta_poses())), brazo, 10, auto=True)
    datos = resumen(filas)
    assert datos["cambios"] == 10 and datos["correctas_pct"] == 90.0
    assert datos["puntos_estimados"] == 3
    assert [puntos_estacion(p) for p in (89.9, 75, 50, 49)] == [2, 2, 1, 0]
