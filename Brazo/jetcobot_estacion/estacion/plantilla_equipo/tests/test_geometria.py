import math

import pytest
from app_equipo.geometria_pit import (
    MarcoDock,
    base_a_dock,
    calibrar_marco,
    corregir,
    corregir_coords,
    dock_a_base,
    pose_en_tolerancia,
)
from app_equipo.interfaz import PoseDock


def test_corregir_traslada_y_gira():
    assert corregir(0.0, 0.0, PoseDock(0.02, -0.01, 5.0)) == pytest.approx((0.02, -0.01))
    assert corregir(0.1, 0.0, PoseDock(0.0, 0.0, 90.0)) == pytest.approx((0.0, 0.1))


def test_ida_y_vuelta_entre_marcos():
    marco = MarcoDock(210.0, -15.0, 37.0)
    assert dock_a_base(*base_a_dock(123.0, 45.0, marco), marco=marco) == pytest.approx(
        (123.0, 45.0))


def test_dx_positivo_va_hacia_el_tag_segun_el_rumbo():
    marco = MarcoDock(0.0, 200.0, 90.0)  # el tag está hacia +y de la base
    punto = (0.0, 200.0, 110.0, 180.0, 0.0, 10.0)
    x, y, z, rx, ry, rz = corregir_coords(punto, PoseDock(0.03, 0.0, 0.0), marco)
    assert (x, y) == pytest.approx((0.0, 230.0))
    assert (z, rx, ry, rz) == (110.0, 180.0, 0.0, 10.0)


def test_giro_suma_a_la_pinza_y_se_normaliza():
    marco = MarcoDock(200.0, 0.0, 0.0)
    punto = (200.0, 0.0, 110.0, 180.0, 0.0, 177.0)
    assert corregir_coords(punto, PoseDock(0, 0, 6.0), marco)[5] == pytest.approx(-177.0)
    invertido = MarcoDock(200.0, 0.0, 0.0, signo_giro=-1)
    assert corregir_coords(punto, PoseDock(0, 0, 6.0), invertido)[5] == pytest.approx(171.0)


def test_punto_alejado_del_centro_gira_con_el_carrito():
    marco = MarcoDock(200.0, 0.0, 0.0)
    punto = (250.0, 0.0, 110.0, 180.0, 0.0, 0.0)  # 50 mm delante del centro del carrito
    x, y = corregir_coords(punto, PoseDock(0, 0, 6.0), marco)[:2]
    assert x == pytest.approx(200 + 50 * math.cos(math.radians(6)))
    assert y == pytest.approx(50 * math.sin(math.radians(6)))


def test_tolerancia_incluye_el_borde():
    assert pose_en_tolerancia(PoseDock(0.04, 0.0, -6.0))
    assert not pose_en_tolerancia(PoseDock(0.04, 0.001, 0.0))


def test_calibrar_marco():
    marco = calibrar_marco((100.0, 100.0), (100.0, 160.0))
    assert marco.rumbo_deg == pytest.approx(90.0)
    with pytest.raises(ValueError):
        calibrar_marco((0.0, 0.0), (5.0, 0.0))
