"""Envoltura del brazo con un robot falso: llegada, plazos, límites, PARAR y puerto ocupado."""

import subprocess
import sys
import threading
import time

import pytest

from granprix_panel.brazo import (
    BrazoJetCobot,
    Cancelado,
    ErrorBrazo,
    procesos_que_usan,
    seis_validos,
)
from granprix_panel.configuracion import POR_DEFECTO


class RobotFalso:
    def __init__(self, llega=True, respuestas_malas=0, mueve_coords=True):
        self.llamadas = []
        self.angulos = [0.0] * 6
        self.coords = [150.0, 0.0, 200.0, 180.0, 0.0, 0.0]
        self.llega = llega
        self.mueve_coords = mueve_coords
        self.malas = respuestas_malas
        self.pinza = 100

    def get_angles(self):
        if self.malas > 0:
            self.malas -= 1
            return -1
        return list(self.angulos)

    def get_coords(self):
        return list(self.coords)

    def send_angles(self, a, v):
        self.llamadas.append(("send_angles", list(a), v))
        if self.llega:
            self.angulos = list(a)

    def send_angle(self, joint, angulo, v):
        self.llamadas.append(("send_angle", joint, angulo, v))
        if self.llega:
            self.angulos[int(joint) - 1] = angulo

    def send_coords(self, c, v, modo):
        self.llamadas.append(("send_coords", list(c), v, modo))
        if self.mueve_coords:
            self.coords = list(c)

    def is_moving(self):
        return 0

    def set_gripper_value(self, valor, v):
        self.llamadas.append(("pinza", valor, v))
        self.pinza = valor

    def get_gripper_value(self):
        return self.pinza

    def is_gripper_moving(self):
        return 0

    def stop(self):
        self.llamadas.append(("stop",))

    def release_all_servos(self):
        self.llamadas.append(("release",))

    def power_on(self):
        self.llamadas.append(("power_on",))


def brazo(robot, **cambios):
    cfg = dict(POR_DEFECTO["brazo"], **dict({"timeout_movimiento_s": 1.0}, **cambios))
    b = BrazoJetCobot(cfg, robot=robot, simulado=True)
    b.conectar()
    return b


def test_seis_validos():
    assert seis_validos([0, 1, 2, 3, 4, 5])
    assert not seis_validos(-1) and not seis_validos([-1] * 6)
    assert not seis_validos([0, 1, 2, 3, 4, float("nan")]) and not seis_validos([0] * 5)


def test_mover_angulos_llega_y_respeta_velocidad_maxima():
    r = RobotFalso()
    b = brazo(r)
    final = b.mover_angulos([10, -20, 30, 0, 5, -45], velocidad=99)
    assert final == [10, -20, 30, 0, 5, -45]
    assert r.llamadas[-1] == ("send_angles", [10, -20, 30, 0, 5, -45], 60)


def test_lecturas_invalidas_se_reintentan():
    r = RobotFalso(respuestas_malas=2)
    b = BrazoJetCobot(dict(POR_DEFECTO["brazo"]), robot=r, simulado=True)
    b.conectar()
    assert b.conectado


def test_si_no_llega_se_vence_el_plazo():
    b = brazo(RobotFalso(llega=False))
    with pytest.raises(ErrorBrazo, match="no llegó"):
        b.mover_angulos([10, 0, 0, 0, 0, -45])


@pytest.mark.parametrize("angulos", [[170, 0, 0, 0, 0, 0], [0, 95, 0, 0, 0, 0], [0, 0, 0, 0, 0]])
def test_limites_articulares_de_ctrl_joints(angulos):
    with pytest.raises(ErrorBrazo):
        brazo(RobotFalso()).mover_angulos(angulos)


def test_limites_cartesianos_y_piso():
    b = brazo(RobotFalso())
    with pytest.raises(ErrorBrazo, match="x ="):
        b.validar_coords([300, 0, 200, 180, 0, 0])
    with pytest.raises(ErrorBrazo, match="mínimo seguro"):
        b.validar_coords([150, 0, 80, 180, 0, 0], z_minimo=100)
    assert b.validar_coords([150, 0, 120, 180, 0, 0], z_minimo=100)


def test_punto_inalcanzable_falla_rapido():
    b = brazo(RobotFalso(mueve_coords=False), timeout_movimiento_s=10.0)
    inicio = time.monotonic()
    with pytest.raises(ErrorBrazo, match="inalcanzable"):
        b.mover_coords([200, 50, 200, 180, 0, 0])
    assert time.monotonic() - inicio < 4.0


def test_parar_corta_el_movimiento_y_bloquea_hasta_rearmar():
    r = RobotFalso(llega=False)
    b = brazo(r, timeout_movimiento_s=5.0)
    threading.Timer(0.3, b.parar).start()
    with pytest.raises(Cancelado):
        b.mover_angulos([10, 0, 0, 0, 0, -45])
    assert ("stop",) in r.llamadas
    with pytest.raises(Cancelado):
        b.pinza(100)
    assert not any(c[0] == "pinza" for c in r.llamadas)   # la pinza no se abre sola
    b.rearmar()
    assert b.pinza(100) == 100


def test_sin_torque_no_se_mueve():
    r = RobotFalso()
    b = brazo(r)
    b.soltar_torque()
    with pytest.raises(ErrorBrazo, match="torque"):
        b.mover_angulos([0, 0, 0, 0, 0, -45])
    b.bloquear_torque()
    # bloquear_torque: lee la pose, energiza y fija esa misma pose a velocidad 15
    nombres = [l[0] for l in r.llamadas]
    assert nombres.index("release") < len(nombres) - 1 - nombres[::-1].index("power_on")
    assert r.llamadas[-1][0] == "send_angles" and r.llamadas[-1][-1] == 15
    b.mover_angulos([0, 0, 0, 0, 0, -45])


def test_telemetria():
    b = brazo(RobotFalso())
    b.leer_coords()
    t = b.telemetria()
    assert t["angulos"] == [0.0] * 6 and t["coords"][0] == 150.0


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="usa /proc")
def test_detecta_otro_proceso_con_el_dispositivo(tmp_path):
    archivo = tmp_path / "ttyFALSO"
    archivo.write_text("")
    proceso = subprocess.Popen([sys.executable, "-c",
                                "import time; f = open(%r); time.sleep(10)" % str(archivo)])
    try:
        time.sleep(0.5)
        usados = procesos_que_usan(str(archivo))
        assert any(pid == proceso.pid for pid, _ in usados)
    finally:
        proceso.kill()
        proceso.wait()
    assert procesos_que_usan(str(archivo)) == []


def test_mover_joint_solo_toca_esa_articulacion():
    r = RobotFalso()
    r.angulos = [10.0, 20.0, 30.0, 40.0, 50.0, -45.0]
    b = brazo(r)
    b.mover_joint(4, -30.0)
    # una sola orden, y es send_angle con el número de articulación (como control_articular.py)
    envios = [l for l in r.llamadas if l[0].startswith("send_")]
    assert envios == [("send_angle", 4, -30.0, 35)]
    assert r.angulos == [10.0, 20.0, 30.0, -30.0, 50.0, -45.0]


def test_mover_joint_rechaza_fuera_de_limite_y_joint_malo():
    b = brazo(RobotFalso())
    with pytest.raises(ErrorBrazo, match="fuera del límite"):
        b.mover_joint(2, 120.0)          # J2 llega a 90°
    with pytest.raises(ErrorBrazo, match="1 a 6"):
        b.mover_joint(7, 0.0)
    with pytest.raises(ErrorBrazo, match="1 a 6"):
        b.mover_joint(0, 0.0)


def test_mover_joint_avisa_si_el_servo_no_se_mueve():
    """Caso J4 trabado: el brazo responde pero la articulación se queda donde estaba."""
    r = RobotFalso(llega=False)
    b = brazo(r, timeout_movimiento_s=8.0)
    with pytest.raises(ErrorBrazo, match="J4 no se movió"):
        b.mover_joint(4, 30.0)
    assert len([l for l in r.llamadas if l[0] == "send_angle"]) == 2   # el envío y un reenvío
