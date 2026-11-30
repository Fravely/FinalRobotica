"""E1 a E4 y casos de error sobre el brazo simulado (tarea M2)."""

import dataclasses

import pytest
from app_equipo.brazo_simulado import BrazoSimulado
from app_equipo.config import ErrorConfig, cargar, ruta_poses
from app_equipo.estrategia import PIEZA_ENTRADA, PIEZA_SALIDA, Estrategia
from app_equipo.interfaz import AgarreFallido, BrazoCongelado, MovimientoFallido, PoseDock

CONFIG = cargar(ruta_poses())
CERO = PoseDock(0.0, 0.0, 0.0)
POSES = [
    CERO,
    PoseDock(0.04, 0.0, 6.0),
    PoseDock(-0.04, 0.0, -6.0),
    PoseDock(0.0, 0.04, -6.0),
    PoseDock(0.0, -0.04, 6.0),
    PoseDock(0.028, -0.028, 3.0),
]


def preparar(estacion, pose=CERO, **kwargs):
    """Mundo: la pieza de entrada sobre el carrito real y la de salida en su almacén."""
    brazo = BrazoSimulado(mundo=True, **kwargs)
    estrategia = Estrategia(brazo, estacion, CONFIG)
    carrito = estrategia.manipulador.resolver("carrito", pose)
    entra, sale = PIEZA_ENTRADA[estacion], PIEZA_SALIDA[estacion]
    if entra:
        brazo.poner_pieza(carrito, entra)
    if sale:
        brazo.poner_pieza(CONFIG.puntos["almacen_" + sale], sale)
    return brazo, estrategia, carrito


@pytest.mark.parametrize("pose", POSES)
@pytest.mark.parametrize("estacion", [1, 2, 3, 4])
def test_intercambio_correcto_en_toda_la_tolerancia(estacion, pose):
    brazo, estrategia, carrito = preparar(estacion, pose)
    entra, sale = PIEZA_ENTRADA[estacion], PIEZA_SALIDA[estacion]

    resultado = estrategia.cambiar(pose, entra)

    assert resultado.ok and resultado.error is None
    assert resultado.pieza_dejo == sale
    assert resultado.t_cambio >= 0
    assert brazo.pieza_en(carrito) == sale
    if entra:
        assert brazo.pieza_en(CONFIG.puntos["deposito_" + entra]) == entra
    assert brazo.en_pinza is None
    assert brazo.registro[-1][:3] == ("mover", "angulos", CONFIG.reposo.valores)


def test_si_el_carrito_no_esta_donde_dice_la_pose_el_agarre_falla():
    brazo, estrategia, _ = preparar(2, PoseDock(0.03, 0.0, 0.0))
    with pytest.raises(AgarreFallido):
        estrategia.cambiar(CERO, "A")


@pytest.mark.parametrize("estacion,trae", [
    (1, "A"), (2, None), (2, "B"), (3, "A"), (3, None), (4, None), (4, "B"), (2, "a"),
])
def test_pieza_inesperada_se_rechaza_sin_mover(estacion, trae):
    brazo, estrategia, _ = preparar(estacion)
    resultado = estrategia.cambiar(CERO, trae)
    assert not resultado.ok and "pieza inesperada" in resultado.error
    assert resultado.pieza_dejo is None
    assert brazo.registro == []


@pytest.mark.parametrize("pose", [
    PoseDock(0.0401, 0.0, 0.0),
    PoseDock(0.03, 0.03, 0.0),
    PoseDock(0.0, 0.0, 6.01),
    PoseDock(float("nan"), 0.0, 0.0),
    PoseDock(0.0, 0.0, float("inf")),
])
def test_pose_fuera_de_tolerancia_se_rechaza_sin_mover(pose):
    brazo, estrategia, _ = preparar(2)
    resultado = estrategia.cambiar(pose, "A")
    assert not resultado.ok and "tolerancia" in resultado.error
    assert brazo.registro == []


def test_punto_fuera_de_zona_se_rechaza_antes_de_mover():
    puntos = dict(CONFIG.puntos, almacen_B=(400.0, 0.0, 100.0, 180.0, 0.0, 0.0))
    brazo = BrazoSimulado()
    estrategia = Estrategia(brazo, 2, dataclasses.replace(CONFIG, puntos=puntos))
    resultado = estrategia.cambiar(CERO, "A")
    assert not resultado.ok and "zona segura" in resultado.error
    assert brazo.registro == []


def test_brazo_real_sin_calibrar_no_se_mueve():
    brazo = BrazoSimulado()
    brazo.es_simulado = False
    resultado = Estrategia(brazo, 1, CONFIG).cambiar(CERO, None)
    assert not resultado.ok and "calibrar" in resultado.error
    assert brazo.registro == []


def test_falla_de_movimiento_sube_y_no_sigue():
    brazo, estrategia, _ = preparar(3, falla_en_movimiento=4)
    with pytest.raises(MovimientoFallido):
        estrategia.cambiar(CERO, "B")
    assert sum(1 for r in brazo.registro if r[0] == "mover") == 4


def test_agarre_vacio_sube():
    brazo, estrategia, _ = preparar(1, agarres_vacios=[1])
    with pytest.raises(AgarreFallido):
        estrategia.cambiar(CERO, None)


def test_brazo_congelado_no_acepta_ordenes():
    brazo, estrategia, _ = preparar(1)
    brazo.congelar()
    with pytest.raises(BrazoCongelado):
        estrategia.cambiar(CERO, None)
    assert not any(r[0] == "mover" for r in brazo.registro)


def test_estacion_por_variable_de_entorno(monkeypatch):
    monkeypatch.setenv("GRANPRIX_ESTACION", "3")
    assert Estrategia(BrazoSimulado()).estacion == 3


@pytest.mark.parametrize("estacion", [None, 0, 5])
def test_sin_estacion_valida_falla_claro(monkeypatch, estacion):
    monkeypatch.delenv("GRANPRIX_ESTACION", raising=False)
    with pytest.raises(ValueError):
        Estrategia(BrazoSimulado(), estacion, CONFIG)


def test_poses_incompletas_se_rechazan(tmp_path):
    ruta = tmp_path / "poses.yaml"
    texto = ruta_poses().read_text(encoding="utf-8")
    ruta.write_text(texto.replace("almacen_C:", "otro:"), encoding="utf-8")
    with pytest.raises(ErrorConfig, match="almacen_C"):
        cargar(ruta)
