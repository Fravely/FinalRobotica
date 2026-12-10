"""El brazo no alcanza en un sentido: la calibración debe probar el contrario y salir igual."""
import copy
import pytest
from granprix_panel.brazo import ErrorBrazo
from tests.test_maquina import J_SIM, RAPIDO, apps, crear_app, esperar  # noqa: F401


def preparar(tmp_path, apps, refusar):
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "cartesiano", "tolerancia_mm": 25.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    obs = app.archivos.poses["observacion"]["coords"]
    brazo = app.maquina.brazo
    real = brazo.mover_coords
    def filtrado(coords, *a, **k):
        if refusar(obs, coords):
            raise ErrorBrazo("no llegó a %s en 15 s (simulado: fuera de alcance)"
                             % [round(c) for c in coords[:3]])
        return real(coords, *a, **k)
    brazo.mover_coords = filtrado
    return app, obs


def test_si_no_alcanza_hacia_la_base_usa_el_otro_sentido(tmp_path, apps):
    # Se rechaza justo el sentido que el panel intenta primero (hacia la base).
    def refusar(obs, c):
        for eje in (0, 1):
            hacia = -1.0 if obs[eje] > 0 else 1.0
            if (c[eje] - obs[eje]) * hacia > 1.0:
                return True
        return False
    app, obs = preparar(tmp_path, apps, refusar)
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 90)
    eventos = [e["texto"] for e in app.registro.eventos()]
    c = app.archivos.calibracion
    assert c, eventos[-6:]
    assert any("pruebo el otro sentido" in t for t in eventos), eventos[-6:]
    for fila, esp in zip(c["J"], J_SIM):
        assert fila == pytest.approx(esp, abs=0.35), (c["J"], J_SIM)


def test_si_no_alcanza_en_ningun_sentido_avisa_que_hacer(tmp_path, apps):
    app, obs = preparar(tmp_path, apps, lambda obs, c: abs(c[1] - obs[1]) > 1.0)
    app.orden("calibrar_camara", {})
    assert esperar(lambda: not app.maquina.ocupado, 90)
    assert not app.archivos.calibracion
    eventos = [e["texto"] for e in app.registro.eventos()]
    assert any("al límite de su alcance" in t and "Acerque el carro" in t for t in eventos), eventos[-4:]
