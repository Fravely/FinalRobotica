"""Llegada de los ángulos: el brazo real se asienta ~2° corto y eso debe bastar."""
import pytest
from granprix_panel.brazo import BrazoJetCobot, ErrorBrazo
from granprix_panel.configuracion import POR_DEFECTO
from tests.test_brazo import RobotFalso


class RobotCorto(RobotFalso):
    """Se queda a `desvio` grados del destino, como el JetCobot bajo su propio peso."""
    def __init__(self, desvio=1.9, siempre_moviendo=False):
        super().__init__()
        self.desvio, self.siempre_moviendo = desvio, siempre_moviendo

    def send_angles(self, a, v):
        self.llamadas.append(("send_angles", list(a), v))
        self.angulos = [x - self.desvio for x in a]

    def send_angle(self, joint, angulo, v):
        self.llamadas.append(("send_angle", joint, angulo, v))
        self.angulos[int(joint) - 1] = angulo - self.desvio

    def is_moving(self):
        return 1 if self.siempre_moviendo else 0


def armar(robot):
    b = BrazoJetCobot(dict(POR_DEFECTO["brazo"]))
    b.robot, b.torque, b.conectado = robot, True, True
    return b


@pytest.mark.parametrize("salto", [2.0, 5.0, 40.0])
def test_se_acepta_asentarse_dentro_de_tolerancia(salto):
    """El caso del laboratorio: el brazo se asienta 1,9° corto y tolerancia_grados es 3,0.

    Falla solo en los movimientos CORTOS, que es lo que hace la calibración al ir de
    carro_agarre a observacion: con la tolerancia atada al tamaño del paso, un salto de 5°
    la dejaba en 1,5° y el brazo no puede dar eso."""
    robot = RobotCorto(1.9)
    robot.angulos = [0.0] * 6
    b = armar(robot)
    llegada = b.mover_angulos([salto] * 6, timeout=8.0)
    assert llegada == pytest.approx([salto - 1.9] * 6, abs=0.01)


def test_fuera_de_tolerancia_sigue_fallando():
    b = armar(RobotCorto(6.0))
    with pytest.raises(ErrorBrazo, match="no llegó"):
        b.mover_angulos([10.0] * 6, timeout=3.0)


def test_si_is_moving_nunca_baja_igual_termina():
    """Antes se esperaba el plazo entero aunque el brazo ya estuviera en su sitio."""
    b = armar(RobotCorto(0.5, siempre_moviendo=True))
    import time
    t0 = time.monotonic()
    b.mover_angulos([20.0] * 6, timeout=12.0)
    assert time.monotonic() - t0 < 6.0, "debería cortar por CERCA_S, no por el plazo"


def test_un_paso_chico_no_se_da_por_llegado_sin_moverse():
    """El bug original: pedir 1° con tolerancia 3° devolvía 'llegado' sin mover el servo."""
    class Pegado(RobotFalso):
        def send_angle(self, joint, angulo, v):
            self.llamadas.append(("send_angle", joint, angulo, v))   # no se mueve
    b = armar(Pegado())
    b.angulos = [0.0] * 6
    with pytest.raises(ErrorBrazo):
        b.mover_joint(1, 1.0, timeout=5.0)


def test_un_paso_chico_que_si_se_mueve_termina_bien():
    b = armar(RobotCorto(0.2))
    assert b.mover_joint(1, 1.0)[0] == pytest.approx(0.8, abs=0.01)
