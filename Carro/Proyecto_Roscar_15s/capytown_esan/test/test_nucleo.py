"""Pruebas de la lógica sin ROS:  cd capytown_esan && python3 -m pytest test/ -q"""
import math
import os
import sys
import time

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from capytown_esan.nucleo import config as CF  # noqa: E402
from capytown_esan.nucleo import contrato as C  # noqa: E402
from capytown_esan.nucleo.acople import plan_correccion, simular_plan  # noqa: E402
from capytown_esan.nucleo.cronometro import Cronometro  # noqa: E402
from capytown_esan.nucleo.escalas import EstimadorEscalas  # noqa: E402
from capytown_esan.nucleo.geometria import (Pose2D, map_a_odom, obs_desde_pose,  # noqa: E402
                                            pose_desde_obs, wrap)
from capytown_esan.nucleo.intervenciones import Intervenciones  # noqa: E402

RAIZ = os.path.dirname(AQUI)


def cfg(extra=None):
    return CF.cargar(None, extra=extra, entorno=False)[0]


def test_carrera_yaml_sin_claves_desconocidas():
    c, avisos = CF.cargar(os.path.join(RAIZ, 'config', 'carrera.yaml'), entorno=False)
    assert avisos == []
    assert c.docks[1].rumbo == pytest.approx(-math.pi / 2)
    assert c.docks_origen == 'dock_frames.yaml'          # los docks salen de dock_frames.yaml
    assert (c.docks[3].x, c.docks[3].y) == pytest.approx((2.40, 2.40))
    assert c.estaciones.piezas[2] == ('A', 'B')
    assert c.usuario_mqtt == 'carrito20' and c.equipo == 20


def test_modo_carrera_fuerza_turno_y_broker():
    c = cfg({'modo': 'carrera', 'estaciones': {'modo': 'local'}})
    assert c.red.requiere_turno and c.red.requiere_broker and c.estaciones.modo == 'mqtt'


def test_velocidad_sobre_el_limite_falla():
    with pytest.raises(CF.ErrorConfig):
        cfg({'movimiento': {'v_lineal': 0.25}})


def test_geometria_ida_y_vuelta():
    c = cfg()
    d = c.docks[3]
    for p in (Pose2D(0.02, -0.01, 0.05), Pose2D(-0.03, 0.03, -0.1)):
        assert d.pose_en_dock(d.pose_en_mapa(p)).x == pytest.approx(p.x)
        o = obs_desde_pose(p, d)
        q = pose_desde_obs(o, o.dth, d)
        assert (q.x, q.y, q.th) == pytest.approx((p.x, p.y, p.th))
    medida, odom = Pose2D(1.0, 2.0, 0.3), Pose2D(0.5, -0.2, 1.0)
    assert map_a_odom(medida, odom).componer(odom).x == pytest.approx(1.0)
    assert wrap(3 * math.pi) == pytest.approx(math.pi)


@pytest.mark.parametrize('e', [Pose2D(0.03, 0.01, 0.05), Pose2D(-0.02, 0.035, -0.08),
                               Pose2D(0.01, -0.05, 0.02)])
def test_acople_lleva_a_la_cruz(e):
    c = cfg()
    fin = simular_plan(e, plan_correccion(e, c.pit))
    assert math.hypot(fin.x, fin.y) < 0.016 and abs(fin.th) < 1e-6


def test_escalas_convergen_con_paso_limitado():
    est = EstimadorEscalas(cfg().calibracion)
    for _ in range(12):
        est.actualizar(2.0 * 1.03, 2.0, math.radians(90) * 0.97, math.radians(90))
    assert est.cd == pytest.approx(1.03, abs=0.002)
    assert est.ca == pytest.approx(0.97, abs=0.002)
    pasos = [abs(b['cd'] - b['cd_antes']) for b in est.historia]
    assert max(pasos) <= 0.02 + 1e-12


def test_cronometro_sectores_y_colores():
    cr = Cronometro()
    cr.iniciar(0.0, 1000.0)
    t = 0.0
    for v in range(2):
        for est, dur in ((2, 20 + v), (3, 22 - v), (4, 21), (1, 20)):
            t += dur
            cerrada = cr.llegada(t, 1000 + t, est)
    assert cerrada.numero == 2 and cerrada.tiempo == pytest.approx(83)
    r = cr.resumen(t)
    assert r['vueltas'][0]['colores'][0] == 'morado' and r['vueltas'][1]['colores'][1] == 'morado'
    assert r['vueltas'][1]['colores'][0] == 'amarillo'


def test_intervenciones_agrupadas_en_10_s():
    i = Intervenciones()
    i.registrar(0, 0, 'web', 'web', 'E-STOP', 'p1')
    i.registrar(4, 4, 'web', 'web', 'liberar', 'p1')
    i.registrar(9, 9, 'web', 'web', 'reset', 'p2')
    i.registrar(30, 30, 'web', 'web', 'reset', 'p1')
    assert i.total == 3


def test_contrato_lee_los_dos_vocabularios():
    assert C.estado_estacion({'estado': 'CAMBIANDO'}) == 'intercambiando'
    assert C.estado_estacion('intercambiando') == 'intercambiando'
    r = C.resultado({'equipo': 'eq07', 'ok': True, 'pieza_dejo': 'B', 't_cambio': 5.8})
    assert r['equipo'] == 7 and r['pieza'] == 'B'
    assert C.turno_de_estado_carrera({'fase': 'carrera', 'equipos': [7]}, 7) is True
    s = C.solicitud(1.0, 7, 2, 1, 'x', 0.01, -0.02, math.radians(1.5), 'A')
    assert s['pose']['dth'] == 1.5 and s['v'] == 1


def test_mqtt_con_broker_de_desarrollo():
    from capytown_esan.nucleo.broker_min import BrokerEnHilo
    from capytown_esan.nucleo.mqtt_min import ClienteMQTT
    b = BrokerEnHilo()
    p = b.iniciar()
    rx = []
    a = ClienteMQTT('127.0.0.1', p, 'a', al_mensaje=lambda t, d, r: rx.append((t, d, r)))
    a.suscribir('granprix/estacion/+/estado', 1)
    c = ClienteMQTT('127.0.0.1', p, 'c')
    c.publicar('granprix/estacion/2/estado', {'estado': 'LIBRE'}, 1, True)  # en cola, retenido
    c.iniciar()
    time.sleep(0.6)
    a.iniciar()
    fin = time.time() + 3
    while not rx and time.time() < fin:
        time.sleep(0.05)
    assert rx and rx[0][2] is True
    b.detener()
    fin = time.time() + 3
    while a.enlace and time.time() < fin:
        time.sleep(0.05)
    assert not a.enlace
    a.detener()
    c.detener()


def test_tanda_simulada_completa():
    from sim_tanda import correr
    r = correr(semilla=5)
    assert r['estado'] == 'FIN' and r['vueltas'] == 4 and r['pits'] == 16
    assert r['validas'] >= 3
    assert abs(r['cd'] - 1.01) < 0.01


def test_tanda_estaciones_locales_y_falla_por_tag():
    from sim_tanda import correr
    r = correr(semilla=2, extra={'estaciones': {'modo': 'local'}, 'vueltas': 1})
    assert r['estado'] == 'FIN'
    # pit.sin_tag = buscar (comportamiento anterior): gira buscando el tag y luego FALLA
    r = correr(semilla=2, verdad={'alcance': 0.0},
               extra={'movimiento': {'servo_tag': False}, 'pit': {'sin_tag': 'buscar'}})
    assert r['estado'] == 'FALLA' and 'tag' in r['falla']


def test_sin_tag_al_frenar_gira_y_sigue():
    """Regla del tablero: sin tag al frenar registra el evento, gira 90° y pasa a la siguiente."""
    from sim_tanda import correr
    r = correr(semilla=2, verdad={'alcance': 0.0}, extra={'vueltas': 1}, detalle=True)
    assert r['estado'] == 'FIN' and r['vueltas'] == 1 and r['validas'] == 0
    assert all(int(p['saltado']) == 1 for p in r['pits_detalle'])
    assert sum('sin AprilTag' in t for _, t in r['logs']) == 4


cv2 = pytest.importorskip('cv2')


def test_tag_sintetico_pose_correcta():
    from render_tag import render
    from capytown_esan.nucleo.tag import DetectorTags, Intrinsecos, elegir
    c = cfg()
    k = Intrinsecos.desde_fov(640, 480, 70)
    det = DetectorTags()
    assert det.listo, det.error
    v = Pose2D(0.015, -0.02, math.radians(3))
    img = render(v, c.docks[1], c.montaje, k.matriz(), ss=3)
    d = det.detectar(img, k, 0.06)
    assert d and d[0]['id'] == 1
    p, _ = elegir(d[0], c.montaje, c.docks[1], v.th)
    assert abs(p.x - v.x) < 0.005 and abs(p.y - v.y) < 0.01 and abs(p.th - v.th) < math.radians(1.5)
