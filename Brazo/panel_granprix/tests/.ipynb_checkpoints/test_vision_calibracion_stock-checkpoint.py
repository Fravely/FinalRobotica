"""Visión, quietud, calibración y stock (sin brazo)."""

import random

import numpy as np
import pytest

from granprix_panel.calibracion import (
    desplazamiento_cubo,
    inversa,
    jacobiano,
    pixel_esperado,
    validar,
)
from granprix_panel.configuracion import POR_DEFECTO
from granprix_panel.simulador import COLOR_BGR
from granprix_panel.stock import AlmacenLleno, SinReposicion, Stock
from granprix_panel.vision import DetectorLlegada, DetectorQuietud, ascii, detectar, dibujar

RANGOS = POR_DEFECTO["vision"]["rangos"]


def cuadro_con(cubos, ancho=640, alto=480):
    imagen = np.full((alto, ancho, 3), (205, 208, 210), dtype=np.uint8)
    for color, (u, v) in cubos:
        imagen[v - 40:v + 40, u - 40:u + 40] = COLOR_BGR[color]
    return imagen


@pytest.mark.parametrize("color", ["verde", "rojo", "azul", "amarillo"])
def test_detecta_cada_color_en_su_lugar(color):
    otros = [c for c in COLOR_BGR if c != color]
    imagen = cuadro_con([(color, (300, 200))] + [(c, (100 + 150 * i, 400)) for i, c in enumerate(otros)])
    d = detectar(imagen, color, RANGOS, [0, 0, 1, 1], 800)
    assert d.encontrado
    assert d.centro == pytest.approx((299.5, 199.5), abs=1.5)
    assert d.area > 5000


def test_la_roi_excluye_la_fila_de_reposicion():
    imagen = cuadro_con([("verde", (100, 100)), ("verde", (500, 300))])
    d = detectar(imagen, "verde", RANGOS, [0.5, 0.3, 1.0, 1.0], 800)
    assert d.encontrado and d.centro[0] > 400
    vacio = detectar(cuadro_con([("verde", (100, 100))]), "verde", RANGOS, [0.5, 0.3, 1, 1], 800)
    assert not vacio.encontrado


def test_manchas_chicas_no_cuentan():
    imagen = cuadro_con([])
    imagen[10:30, 10:30] = COLOR_BGR["rojo"]   # 400 px < área mínima
    assert not detectar(imagen, "rojo", RANGOS, [0, 0, 1, 1], 800).encontrado


def test_dibujar_no_falla_con_tildes_y_sin_deteccion():
    imagen = cuadro_con([("azul", (320, 240))])
    d = detectar(imagen, "azul", RANGOS, [0, 0, 1, 1], 800)
    salida = dibujar(imagen, d, [0.1, 0.1, 0.9, 0.9], {"estado": "Acción: corrección",
                     "margen_restante": 1.0, "referencia": (300, 200), "delta_mm": (1, 2)})
    assert salida.shape == imagen.shape
    assert ascii("corrección almacén") == "correccion almacen"


def test_quietud_necesita_la_ventana_completa():
    q = DetectorQuietud(ventana_s=0.5, umbral=3.0)
    for i in range(5):
        q.agregar(i * 0.1, (100.0, 50.0))
    assert not q.quieto()                 # 0,4 s todavía no alcanza
    q.agregar(0.6, (100.5, 50.2))
    assert q.quieto()
    assert q.media() == pytest.approx((100.1, 50.04), abs=0.2)


def test_quietud_detecta_movimiento_y_huecos():
    q = DetectorQuietud(ventana_s=0.5, umbral=3.0, hueco_max_s=0.3)
    for i in range(8):
        q.agregar(i * 0.1, (100.0 + 2.0 * i, 0.0))   # 20 mm/s
    assert not q.quieto()
    q.reiniciar()
    for i in range(8):
        q.agregar(i * 0.1, (0.0, 0.0))
    assert q.quieto()
    q.agregar(1.5, (0.0, 0.0))            # hueco de 0,8 s: empieza de cero
    assert not q.quieto()


def test_llegada():
    llegada = DetectorLlegada(umbral=25.0)
    for x in (0, 5, 10):
        llegada.agregar((x, 0))
    assert not llegada.llego
    llegada.agregar((30, 0))
    assert llegada.llego


def test_calibracion_ida_y_vuelta():
    rng = random.Random(3)
    for _ in range(50):
        J = ((rng.uniform(-4, 4), rng.uniform(-4, 4)), (rng.uniform(-4, 4), rng.uniform(-4, 4)))
        if abs(J[0][0] * J[1][1] - J[0][1] * J[1][0]) < 0.5:
            continue
        c_ref = (rng.uniform(200, 400), rng.uniform(150, 300))
        delta = (rng.uniform(-30, 30), rng.uniform(-30, 30))
        s = (rng.uniform(-40, 40), rng.uniform(-40, 40))
        c = pixel_esperado(delta, c_ref, J, s)
        assert desplazamiento_cubo(c, c_ref, J, s) == pytest.approx(delta, abs=1e-6)


def test_jacobiano_desde_mediciones():
    J = ((0.0, -3.2), (-3.2, 0.0))
    c0 = (330.0, 300.0)
    cx = pixel_esperado((0, 0), c0, J, (20, 0))
    cy = pixel_esperado((0, 0), c0, J, (0, 20))
    medido = jacobiano(c0, cx, cy, 20, 20)
    assert medido[0] == pytest.approx(J[0]) and medido[1] == pytest.approx(J[1])
    assert validar(medido)[0]


@pytest.mark.parametrize("J", [((0.0, 0.0), (0.0, 0.0)), ((3.0, 3.0), (3.0, 3.0)),
                               ((50.0, 0.0), (0.0, 50.0)), ((3.0, 0.0), (0.0, 0.5))])
def test_calibraciones_malas_se_rechazan(J):
    assert not validar(J)[0]


def test_inversa_singular():
    with pytest.raises(ValueError):
        inversa(((1.0, 2.0), (2.0, 4.0)))


def test_stock(tmp_path):
    ruta = tmp_path / "stock.json"
    s = Stock(ruta, capacidad=2, cantidad_reposicion=2, color_reposicion="azul")
    assert s.siguiente_hueco(1) == 0
    assert s.registrar_guardado(1) == 1
    assert s.siguiente_hueco(1) == 1
    s.registrar_guardado(1)
    with pytest.raises(AlmacenLleno):
        s.siguiente_hueco(1)
    assert s.siguiente_hueco(2) == 0              # cada estación tiene su stock
    assert s.siguiente_reposicion() == 0
    s.registrar_reposicion_usada()
    assert s.siguiente_reposicion() == 1
    s.registrar_reposicion_usada()
    with pytest.raises(SinReposicion):
        s.siguiente_reposicion()
    otra = Stock(ruta, 2, 2, "azul")             # sobrevive a un reinicio
    assert otra.contar(1) == 2 and otra.resumen()["reposicion_restantes"] == 0
    otra.vaciar(1)
    otra.reponer()
    assert otra.contar(1) == 0 and otra.resumen()["reposicion_restantes"] == 2
