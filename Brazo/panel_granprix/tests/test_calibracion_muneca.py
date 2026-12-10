"""Calibración de la cámara ladeando la muñeca, sobre el simulador."""
import copy

import pytest

from tests.test_maquina import J_SIM, RAPIDO, apps, crear_app, esperar  # noqa: F401


@pytest.mark.parametrize("par", [[4, 5], [1, 5]])
def test_calibrar_ladeando_la_muneca(tmp_path, apps, par):
    """Con el recorrido medido, dos giros de muñeca dan la misma escala que mover en X e Y."""
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "muneca", "joints": par, "paso_grados": 8.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 60)
    c = app.archivos.calibracion
    assert c, [e["texto"] for e in app.registro.eventos()][-6:]
    assert c["modo"] == "muneca"
    for fila, esperada in zip(c["J"], J_SIM):
        assert fila == pytest.approx(esperada, abs=0.35), (c["J"], J_SIM)


def test_j6_se_rechaza_porque_no_traslada_la_camara(tmp_path, apps):
    """J6 gira la brida sobre su eje: el TCP no se mueve y no hay con qué medir la escala."""
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "muneca", "joints": [5, 6], "paso_grados": 8.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    app.orden("calibrar_camara", {})
    assert esperar(lambda: not app.maquina.ocupado, 60)
    assert not app.archivos.calibracion
    assert any("J6" in e["texto"] and "0.0 mm" in e["texto"]
               for e in app.registro.eventos()), [e["texto"] for e in app.registro.eventos()]
