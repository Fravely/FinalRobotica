"""La calibración debe usar el color elegido en la web, no el guardado en seleccion.json."""
import copy

import pytest

from tests.test_maquina import RAPIDO, apps, crear_app, esperar  # noqa: F401


def preparar(tmp_path, apps, color_cubo):
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "cartesiano", "tolerancia_mm": 25.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    app.mundo.color_carro = color_cubo
    for cubo in app.mundo.cubos:
        cubo["color"] = color_cubo
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    return app


def test_calibra_con_el_color_elegido_en_la_web(tmp_path, apps):
    """seleccion.json dice verde, pero en la web se eligió rojo: debe calibrar con rojo."""
    app = preparar(tmp_path, apps, "rojo")
    assert app.archivos.seleccion["color"] == "verde"
    ok, _ = app.orden("vista", {"color": "rojo"})          # el botón de color de la web
    assert ok
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 90)
    c = app.archivos.calibracion
    assert c, [e["texto"] for e in app.registro.eventos()][-5:]
    assert c["color"] == "rojo", c
    assert app.archivos.seleccion["color"] == "verde"      # no se tocó el archivo


def test_sin_elegir_nada_sigue_usando_el_guardado(tmp_path, apps):
    app = preparar(tmp_path, apps, "verde")
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 90)
    assert (app.archivos.calibracion or {}).get("color") == "verde"
