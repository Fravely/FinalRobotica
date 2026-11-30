"""Estación de prueba: validación, estados, latido, seguridad y reenvíos."""

import threading

import pytest
from app_equipo.brazo_simulado import BrazoSimulado
from app_equipo.config import cargar, ruta_poses
from app_equipo.estrategia import Estrategia
from ejecutar_local import despachar
from estacion_logica import CAMBIANDO, ESPERANDO, LIBRE, LISTA, EstacionLogica

CONFIG = cargar(ruta_poses())


class Reloj:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Banco:
    def __init__(self, estacion=2, turno=20, estrategia=None, **brazo):
        self.reloj = Reloj()
        self.brazo = BrazoSimulado(**brazo)
        self.estrategia = estrategia or Estrategia(self.brazo, estacion, CONFIG)
        self.mensajes = []
        self.logica = EstacionLogica(
            self.estrategia, self.brazo,
            lambda canal, m, r: self.mensajes.append((canal, m, r)),
            turno=turno, monotono=self.reloj, avisar=lambda texto: None)
        self.logica.contacto_broker()
        self.logica.tick()

    def pedir(self, ts=1.0, equipo=20, trae="A", **pose):
        p = dict({"dx": 0.01, "dy": -0.01, "dth": 2.0}, **pose)
        self.logica.al_solicitud(
            {"v": 1, "ts": ts, "equipo": equipo, "dock": 2, "pose": p, "pieza_trae": trae})

    def terminar(self):
        self.logica._hilo.join(2)
        self.logica.tick()

    def avanzar(self, segundos, broker=True):
        paso = 0.5
        for _ in range(int(segundos / paso)):
            self.reloj.t += paso
            if broker:
                self.logica.contacto_broker()
            self.logica.tick()

    def resultados(self):
        return [m for canal, m, _ in self.mensajes if canal == "resultado"]

    def estados(self):
        return [m["estado"] for canal, m, _ in self.mensajes if canal == "estado"]

    def movimientos(self):
        return sum(1 for r in self.brazo.registro if r[0] == "mover")


class Lenta:
    """Estrategia que no termina hasta que se le permite."""

    def __init__(self):
        self.seguir = threading.Event()

    def cambiar(self, pose, pieza_trae):
        self.seguir.wait(5)
        raise RuntimeError("terminó tarde")


def test_cambio_correcto_publica_cambiando_resultado_y_lista():
    b = Banco()
    assert b.logica.estado == ESPERANDO
    b.mensajes.clear()
    b.pedir()
    assert b.mensajes[0][0] == "estado" and b.mensajes[0][1]["estado"] == CAMBIANDO
    b.terminar()
    (r,) = b.resultados()
    assert r["ok"] is True and r["pieza_dejo"] == "B" and r["equipo"] == 20
    assert b.logica.estado == LISTA
    b.avanzar(6)
    assert b.logica.estado == ESPERANDO


@pytest.mark.parametrize("cambios,motivo", [
    ({"equipo": 7}, "turno"),
    ({"dx": 0.05}, "tolerancia"),
    ({"dth": -7.0}, "tolerancia"),
    ({"trae": "C"}, "pieza inesperada"),
])
def test_rechazos_con_motivo_sin_mover_y_permiten_reintento(cambios, motivo):
    b = Banco()
    b.pedir(**cambios)
    if b.logica.estado == CAMBIANDO:
        b.terminar()
    (r,) = b.resultados()
    assert r["ok"] is False and motivo in r["motivo"]
    assert b.movimientos() == 0
    assert b.logica.estado == ESPERANDO
    b.pedir(ts=2.0)
    b.terminar()
    assert b.resultados()[-1]["ok"] is True


def test_sin_turno_esta_libre_y_rechaza():
    b = Banco(turno=None)
    assert b.logica.estado == LIBRE
    b.pedir()
    assert "turno" in b.resultados()[0]["motivo"]
    b.logica.al_turno({"v": 1, "ts": 0, "equipo": 20})
    assert b.logica.estado == ESPERANDO


def test_latido_cada_segundo():
    b = Banco()
    b.mensajes.clear()
    b.avanzar(5)
    assert 4 <= len(b.estados()) <= 6


def test_reenvio_durante_el_cambio_no_es_rechazo():
    lenta = Lenta()
    b = Banco(estrategia=lenta)
    b.pedir(ts=1.0)
    b.pedir(ts=5.0)  # el carrito reenvía a los 4 s
    assert b.resultados() == [] and b.logica.estado == CAMBIANDO
    lenta.seguir.set()


def test_reenvio_despues_del_resultado_no_repite_el_cambio():
    b = Banco()
    b.pedir(ts=1.0)
    b.terminar()
    hechos = b.movimientos()
    b.pedir(ts=1.0)
    b.pedir(ts=5.0)
    assert b.movimientos() == hechos
    assert b.resultados() == [b.resultados()[0]] * 3


def test_bandera_roja_en_reposo_congela_suelta_y_pide_rearme():
    b = Banco()
    b.logica.al_bandera("roja")
    assert b.brazo.congelado and not b.brazo.torque and b.logica.estado == LIBRE
    b.pedir()
    assert b.resultados()[-1]["motivo"] == "bandera roja"
    assert not b.logica.rearmar()[0]
    b.logica.al_estado_carrera({"fase": "carrera"})
    assert b.brazo.congelado and b.logica.estado == LIBRE  # no se rearma solo
    assert b.logica.rearmar()[0] and not b.brazo.congelado and b.logica.estado == ESPERANDO


def test_bandera_roja_durante_el_cambio_exige_rearme_manual():
    b = Banco(duracion_movimiento_s=1.0)
    b.pedir()
    b.logica.al_bandera("roja")
    assert b.resultados()[-1]["ok"] is False
    assert "bandera roja" in b.resultados()[-1]["error"] and not b.brazo.torque
    b.logica._hilo.join(2)
    hechos = b.movimientos()
    b.logica.al_bandera("verde")
    assert b.brazo.congelado and b.logica.estado == LIBRE
    assert b.logica.rearmar()[0] and b.logica.estado == ESPERANDO
    assert b.movimientos() == hechos


def test_sin_broker_mas_de_3_s_congela_sin_soltar_torque():
    b = Banco()
    b.avanzar(3, broker=False)
    assert not b.brazo.congelado
    b.avanzar(1, broker=False)
    assert b.brazo.congelado and b.brazo.torque and b.logica.estado == LIBRE
    assert not b.logica.rearmar()[0]
    b.logica.contacto_broker()
    assert not b.brazo.congelado and b.logica.estado == ESPERANDO


def test_sin_broker_durante_el_cambio_repite_el_resultado_al_volver():
    b = Banco(duracion_movimiento_s=1.0)
    b.pedir()
    b.avanzar(4, broker=False)
    assert len(b.resultados()) == 1 and not b.resultados()[0]["ok"]
    b.logica.contacto_broker()
    assert len(b.resultados()) == 2 and b.resultados()[0] == b.resultados()[1]
    assert b.logica.requiere_rearme and b.brazo.congelado


def test_tiempo_maximo_corta_el_mando_y_no_rearma_con_la_app_viva():
    lenta = Lenta()
    b = Banco(estrategia=lenta)
    b.pedir()
    b.avanzar(14)
    assert "tiempo máximo" in b.resultados()[-1]["error"] and b.brazo.congelado
    assert not b.logica.rearmar()[0]
    lenta.seguir.set()
    b.logica._hilo.join(2)
    b.logica.tick()
    assert len(b.resultados()) == 1  # el final tardío no publica otro resultado
    assert b.logica.rearmar()[0]


def test_excepcion_de_la_app_congela_publica_y_bloquea():
    b = Banco(falla_en_movimiento=3)
    b.pedir()
    b.terminar()
    r = b.resultados()[-1]
    assert not r["ok"] and "MovimientoFallido" in r["error"] and b.brazo.congelado
    b.pedir(ts=2.0)
    assert "rearme" in b.resultados()[-1]["motivo"]
    assert b.logica.rearmar()[0]


@pytest.mark.parametrize("mensaje", [
    {}, {"equipo": 20, "ts": 1}, {"v": 2, "equipo": 20, "ts": 1, "pose": {}},
    {"equipo": 20, "ts": 1, "pose": {"dx": "x", "dy": 0, "dth": 0}},
    {"equipo": 20, "ts": 1, "pose": {"dx": 0, "dy": 0, "dth": 0}, "pieza_trae": 3},
])
def test_solicitud_invalida_se_descarta(mensaje):
    b = Banco()
    b.logica.al_solicitud(mensaje)
    assert b.resultados() == [] and b.logica.estado == ESPERANDO


def test_despachar_topicos_y_basura():
    b = Banco(turno=None)
    despachar(b.logica, "granprix/estacion/2/turno", b'{"v":1,"ts":0,"equipo":20}')
    assert b.logica.estado == ESPERANDO
    despachar(b.logica, "granprix/carrera/bandera", b'{"v":1,"ts":0,"bandera":"roja"}')
    assert b.logica.bandera_roja
    despachar(b.logica, "granprix/carrera/estado", b'{"v":1,"ts":0,"fase":"carrera"}')
    assert not b.logica.bandera_roja
    for basura in (b"\xff", b"[1]", b"no es json"):
        despachar(b.logica, "granprix/estacion/2/solicitud", basura)
    despachar(b.logica, "granprix/estacion/2/estado", b'{"estado":"OFFLINE"}')
    assert b.logica.rearmar()[0]
    assert b.logica.estado == ESPERANDO and b.resultados() == []
