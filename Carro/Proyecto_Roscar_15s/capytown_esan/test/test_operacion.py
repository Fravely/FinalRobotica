"""Lógica operativa del tablero: E-STOP / Reset Estado / Reanudar, modos de espera, estación
inicial, turno y video, bandera roja de prueba, vigilante, pad, Reset /odom, dock_frames.yaml,
predicción firmada y la página offline.

    cd ~/yahboomcar_ws/src/capytown_esan && python3 -m pytest test/test_operacion.py -v
"""
import json
import math
import os
import re
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, AQUI)

from capytown_esan.nucleo import config as CF  # noqa: E402
from capytown_esan.nucleo.piloto import Piloto, Salida  # noqa: E402
from sim_tanda import correr  # noqa: E402


class SalidaPrueba(Salida):
    def __init__(self):
        self.estops, self.odom_resets, self.mqtt_out = [], 0, []

    def estop(self, activo):
        self.estops.append(activo)

    def odom_reset(self):
        self.odom_resets += 1

    def mqtt(self, topico, dic, qos=1, retain=False):
        self.mqtt_out.append((topico, dic))


def piloto(extra=None, salida=None):
    cfg, _ = CF.cargar(None, extra=extra or {}, entorno=False)
    p = Piloto(cfg, salida or SalidaPrueba(), pared=lambda: 1.7e9)
    p.actualizar_odom(0.0, 0.0, 0.0, 0.0)
    p.paso(0.0)
    return p


def avanzar(p, desde, hasta, dt=0.05):
    t, v, w = desde, 0.0, 0.0
    while t < hasta:
        t += dt
        v, w = p.paso(t)
    return t, v, w


def en_carrera(p):
    assert p.accion('iniciar')[0]
    t, _, _ = avanzar(p, 0.0, 3.2)        # cuenta regresiva -> primer pit en E1
    assert p.estado == 'ACOPLANDO'
    return t


# ------------------------------------------------------------------ E-STOP y Reset Estado
def test_estop_bloquea_hasta_reset_estado_y_no_arranca_solo():
    sal = SalidaPrueba()
    p = piloto({'estaciones': {'modo': 'local'}}, sal)
    t = en_carrera(p)
    assert p.accion('estop')[0] and sal.estops == [True]
    for acc in ('reset', 'reiniciar_vuelta', 'saltar_estacion', 'teleop_tomar', 'reanudar', 'iniciar'):
        ok, msg = p.accion(acc)
        assert not ok and 'Reset Estado' in msg, acc
    assert p.accion('declarar', subtipo='fisica')[0]          # declarar sí se puede
    t, v, w = avanzar(p, t, t + 1.0)
    assert (v, w) == (0.0, 0.0)
    ok, msg = p.accion('reset_estado')
    assert ok and 'REANUDAR' in msg and sal.estops == [True, False]
    assert p.pausas['hold'] and not p.pausas['estop']
    t, v, w = avanzar(p, t, t + 1.0)
    assert (v, w) == (0.0, 0.0)                               # resetear no arranca solo
    assert p.teleop_permitido()[0]                            # en espera se puede usar el pad
    assert p.accion('reanudar')[0] and not p.pausas['hold']
    # E-STOP, declarar, Reset Estado y Reanudar dentro de 10 s: un solo episodio
    assert p.interv.total == 1


def test_estop_en_espera_no_cuenta_y_se_libera_sin_pausa():
    p = piloto()
    assert p.accion('estop')[0]
    assert p._motivo_no_inicia().startswith('E-STOP')
    assert p.accion('reset_estado')[0] and not p.pausas['hold'] and p.interv.total == 0
    assert p.accion('liberar_estop') == (False, 'no hay E-STOP activo')


def test_liberar_estop_compatible_reanuda_en_un_paso():
    p = piloto({'estaciones': {'modo': 'local'}})
    en_carrera(p)
    p.accion('estop')
    assert p.accion('liberar_estop')[0]
    assert not p.pausas['estop'] and not p.pausas['hold']


def test_reset_estado_recupera_una_falla_de_tramo():
    p = piloto({'estaciones': {'modo': 'local'}})
    en_carrera(p)
    p.pit = None                          # falla en pleno tramo (sin pit)
    p._a('NAVEGANDO')
    p._a_falla('el carrito no completó el tramo a tiempo')
    assert p.estado == 'FALLA'
    assert p.accion('reset')[0] and p.estado == 'NAVEGANDO'   # antes: AttributeError con pit None
    p._a_falla('otra vez')
    assert p.accion('reset_estado')[0] and p.estado == 'NAVEGANDO' and p.pausas['hold']


# ------------------------------------------------------------------ modos de espera
def test_modo_temporizador_espera_fija_sin_solicitudes():
    r = correr(semilla=2, extra={'vueltas': 1, 'estaciones': {'modo': 'temporizador', 't_temporizador_s': 6}},
               detalle=True)
    assert r['estado'] == 'FIN' and r['validas'] == 1
    assert not [t for t, _ in r['mqtt'] if t.endswith('/solicitud')]
    for pit in r['pits_detalle']:
        assert pit['t_pit'] >= 6.0 and float(pit['t_cambio']) == 6.0 and pit['modo_espera'] == 'temporizador'


def test_temporizador_se_ajusta_de_5_a_30_s_solo_antes_de_iniciar():
    p = piloto()
    assert p.accion('config', modo_espera='temporizador', t_temporizador=45)[0]
    assert p.cfg.estaciones.t_temporizador_s == 30.0
    assert p.accion('config', t_temporizador=2)[0] and p.cfg.estaciones.t_temporizador_s == 5.0
    assert p.cfg.crudo['estaciones']['t_temporizador_s'] == 5.0       # queda en config_usada.yaml
    p.accion('config', modo_espera='mqtt')
    en_carrera(p)
    ok, msg = p.accion('config', t_temporizador=20)
    assert not ok and 'antes de iniciar' in msg


def test_estimado_de_la_tanda_avisa_si_no_caben_4_vueltas():
    p = piloto({'estaciones': {'modo': 'temporizador', 't_temporizador_s': 20}})
    assert p.estimado_tanda_s() > 720           # 20 s de temporizador: no caben en 12:00
    p.accion('config', t_temporizador=17)
    assert p.estimado_tanda_s() < 720
    assert p.tablero()['config']['cabe'] is True


# ------------------------------------------------------------------ estación inicial
def test_arranque_en_E3_cierra_la_vuelta_en_E3():
    r = correr(semilla=7, extra={'vueltas': 2, 'estacion_inicial': 3}, detalle=True)
    assert r['estado'] == 'FIN' and r['vueltas'] == 2 and r['validas'] == 2
    pits = r['pits_detalle']
    assert [p['estacion'] for p in pits[:5]] == [3, 4, 1, 2, 3]
    assert pits[0]['pieza_antes'] == 'B' and pits[0]['pieza'] == 'C'      # E3: B -> C


def test_cambiar_estacion_inicial_ancla_la_pose_y_pide_verificar():
    p = piloto({'tablero': {'requiere_verificacion': True}})
    assert p._motivo_no_inicia() and 'Bloque verificado' in p._motivo_no_inicia()
    p.accion('config', bloque_verificado=True)
    assert p._motivo_no_inicia() is None
    assert p.accion('config', estacion_inicial=4)[0]
    assert not p.bloque_verificado                      # otra pieza: hay que verificar de nuevo
    assert p.pieza == 'C' and p.tablero()['config']['regla']['4'] == ['C', 'Vacío']
    d = p.cfg.docks[4]
    pc = p.pose_creida()
    assert (pc.x, pc.y) == pytest.approx((d.x, d.y)) and math.cos(pc.th - d.rumbo) == pytest.approx(1.0)


# ------------------------------------------------------------------ turno, bandera, vigilante
def test_turno_del_equipo_controla_el_video():
    p = piloto()                                         # ensayo: lo decide el switch
    assert p.turno_efectivo() is True
    assert p.accion('turno_prueba', activo=False)[0] and p.turno_efectivo() is False
    c = piloto({'modo': 'carrera'})                      # carrera: lo da Race Control
    assert c.turno_efectivo() is False
    assert not c.accion('turno_prueba', activo=True)[0]
    c.mqtt_entrante('granprix/eq10/turno', {'autorizado': True})
    assert c.turno_efectivo() is True


def test_bandera_roja_de_prueba_detiene_y_no_deja_iniciar():
    p = piloto({'estaciones': {'modo': 'local'}})
    assert p.accion('bandera_prueba', activa=True)[0]
    assert p._motivo_no_inicia().startswith('bandera roja')
    assert p.bandera_pista() == {'color': 'roja', 'origen': 'prueba'}
    p.accion('bandera_prueba', activa=False)
    t = en_carrera(p)
    t, v, w = avanzar(p, t, t + 6.0)                     # pit local de E1 y empieza el tramo
    p.mqtt_entrante('granprix/carrera/bandera', {'bandera': 'roja'})
    t, v, w = avanzar(p, t, t + 0.1)
    assert (v, w) == (0.0, 0.0) and not p.teleop_permitido()[0]
    p.mqtt_entrante('granprix/carrera/bandera', {'bandera': 'verde'})
    assert not p.pausas['roja']
    assert not piloto({'modo': 'carrera'}).accion('bandera_prueba', activa=True)[0]


def test_vigilante_tras_ver_el_broker_detiene_aunque_sea_temporizador():
    p = piloto({'estaciones': {'modo': 'temporizador'}})
    assert not p.vigilante_activo()                      # sin broker nunca visto (ensayo en casa)
    p.set_enlace(True, 0.012)
    assert p.vigilante_activo()                          # la bandera roja llega por MQTT
    t = en_carrera(p)
    p.set_enlace(False)
    t, v, w = avanzar(p, t, t + 0.2)
    assert p.pausas['enlace'] and (v, w) == (0.0, 0.0)
    p.set_enlace(True, 0.010)
    avanzar(p, t, t + 0.1)
    assert not p.pausas['enlace']
    assert any('Watchdog MQTT armado' in e['texto'] for e in p.eventos)


# ------------------------------------------------------------------ pad y Reset /odom
def test_pad_solo_fuera_de_la_carrera_autonoma():
    p = piloto({'estaciones': {'modo': 'local'}})
    assert p.teleop_permitido()[0]                       # ESPERA
    en_carrera(p)
    ok, msg = p.teleop_permitido()
    assert not ok and 'autónoma' in msg
    p._a_falla('prueba')
    assert p.teleop_permitido()[0]                       # FALLA: se puede mover a mano (cuenta)
    p.teleop_activar()
    assert p.interv.total == 1


def test_reset_odom_solo_antes_de_iniciar():
    sal = SalidaPrueba()
    p = piloto(salida=sal)
    assert p.accion('reset_odom')[0] and sal.odom_resets == 1
    p.actualizar_odom(0.1, 0.0, 0.0, 0.0)                # llega la odometría en cero
    d = p.cfg.docks[1]
    assert p.pose_creida().x == pytest.approx(d.x)
    en_carrera(p)
    assert not p.accion('reset_odom')[0] and sal.odom_resets == 1


def test_nueva_tanda_conserva_escalas():
    r = correr(semilla=1, extra={'vueltas': 1}, detalle=True)
    p = r['piloto']
    cd = p.esc.cd
    assert p.estado == 'FIN' and p.accion('nueva_tanda')[0]
    assert p.estado == 'ESPERA' and p.pits == [] and p.esc.cd == cd and p.interv.total == 0


# ------------------------------------------------------------------ dock_frames.yaml
@pytest.mark.parametrize('datos', [
    {'unidades': 'cm', 'docks': {'D1': {'x': 40, 'y': 40, 'rumbo_deg': -90}, 'D2': {'x': 240, 'y': 40, 'yaw_deg': 0},
                                 'D3': {'x': 240, 'y': 240, 'yaw_deg': 90}, 'D4': {'x': 40, 'y': 240, 'yaw_deg': 180}}},
    {'docks': [{'numero': 1, 'x': 0.4, 'y': 0.4, 'yaw': -math.pi / 2}, {'numero': 2, 'x': 2.4, 'y': 0.4, 'yaw': 0.0},
               {'numero': 3, 'x': 2.4, 'y': 2.4, 'yaw': math.pi / 2}, {'numero': 4, 'x': 0.4, 'y': 2.4, 'yaw': math.pi}]},
    {'E1': {'position': {'x': 0.4, 'y': 0.4}, 'orientation': {'z': -math.sqrt(0.5), 'w': math.sqrt(0.5)}},
     'E2': {'position': {'x': 2.4, 'y': 0.4}, 'orientation': {'z': 0.0, 'w': 1.0}},
     'E3': {'position': {'x': 2.4, 'y': 2.4}, 'orientation': {'z': math.sqrt(0.5), 'w': math.sqrt(0.5)}},
     'E4': {'position': {'x': 0.4, 'y': 2.4}, 'orientation': {'z': 1.0, 'w': 0.0}}},
    {'frames': [{'id': 'D1', 'pose': [40, 40, -90]}, {'id': 'D2', 'pose': [240, 40, 0]},
                {'id': 'D3', 'pose': [240, 240, 90]}, {'id': 'D4', 'pose': [40, 240, 180]}]},
])
def test_dock_frames_formatos(datos):
    from capytown_esan.nucleo.docks import interpretar
    ds = interpretar(datos)
    assert [(d['numero'], round(d['x'], 3), round(d['y'], 3)) for d in ds] == \
        [(1, 0.4, 0.4), (2, 2.4, 0.4), (3, 2.4, 2.4), (4, 0.4, 2.4)]
    assert [round(d['rumbo_deg']) % 360 for d in ds] == [270, 0, 90, 180]


def test_dock_frames_ilegible_avisa_y_usa_carrera_yaml(tmp_path):
    import yaml
    cfg_dir = tmp_path
    (cfg_dir / 'dock_frames.yaml').write_text('docks: {D1: {x: 1}}\n')
    datos = yaml.safe_load(open(os.path.join(RAIZ, 'config', 'carrera.yaml'), encoding='utf-8'))
    (cfg_dir / 'carrera.yaml').write_text(yaml.safe_dump(datos, allow_unicode=True))
    c, avisos = CF.cargar(str(cfg_dir / 'carrera.yaml'), entorno=False)
    assert any('dock_frames' in a for a in avisos) and c.docks_origen == 'carrera.yaml'
    assert c.docks[2].x == pytest.approx(2.40)


# ------------------------------------------------------------------ predicción firmada
def test_prediccion_firmada_y_alterada(tmp_path):
    from capytown_esan.nucleo import prediccion as PRED
    ruta = str(tmp_path / 'prediccion.json')
    assert PRED.estado(ruta)['estado'] == 'falta'
    json.dump({'reintentos': 3.3, 't_vuelta_s': 119, 'fuera_tolerancia_pct': 22}, open(ruta, 'w'))
    assert PRED.estado(ruta)['estado'] == 'sin_firma'
    PRED.firmar(ruta, 20, 'I4')
    e = PRED.estado(ruta)
    assert e['estado'] == 'firmada' and e['equipo'] == 20
    d = json.load(open(ruta))
    d['t_vuelta_s'] = 100
    json.dump(d, open(ruta, 'w'))
    os.utime(ruta, (1, 1))                               # otra fecha: la caché no lo tapa
    assert PRED.estado(ruta)['estado'] == 'alterada'


# ------------------------------------------------------------------ página offline
def test_tablero_html_offline_y_completo():
    from capytown_esan.nucleo.tablero_html import PAGINA
    assert 'ROSCAR PIT DASHBOARD' in PAGINA
    externo = re.compile(r'(src|href)\s*=\s*["\']?\s*(https?:)?//|url\(\s*["\']?\s*(https?:)?//|@import|<link\b',
                         re.I)
    assert not externo.search(PAGINA), externo.search(PAGINA)
    for prohibido in ('googleapis', 'gstatic', 'cdnjs', 'jsdelivr', 'unpkg', 'tailwind', 'fontawesome'):
        assert prohibido not in PAGINA.lower()
    ids = set(re.findall(r'id="([^"]+)"', PAGINA))
    usados = set(re.findall(r"\$\('([A-Za-z0-9_]+)'\)", PAGINA)) | set(re.findall(r"txt\('([A-Za-z0-9_]+)'", PAGINA))
    faltan = sorted(u for u in usados if u not in ids and not u.startswith('m'))   # m*: piezas del SVG del mapa
    assert not faltan, faltan
    for texto in ('Cámara frontal', 'Mapa de pista', 'Configuración de carrera', 'Lógica activa de navegación',
                  'Controles operativos', 'Métricas de tanda', 'Recalibración en pit', 'Evidencia y grabación',
                  'Consola de eventos', 'Turno del equipo activo', 'Bloque verificado sobre el Roscar',
                  'TEMPORIZADOR', 'OFICIAL MQTT', 'Iniciar Grand Prix', 'SIMULAR RECHAZO', 'Tag visible al frenar',
                  'Declarar toque', 'Reset /odom', 'Reset estado', 'rosbag2 (sqlite3)', 'prediccion.json firmada'):
        assert texto in PAGINA, texto


def test_api_del_tablero_trae_lo_que_pinta_la_pagina():
    p = piloto()
    d = p.tablero()
    json.dumps(d)                                        # serializable
    for k in ('config', 'nav', 'pit', 'metricas', 'docks', 'pista', 'bandera_pista', 'dev', 'tol',
              'turno_efectivo', 'turno_editable', 'teleop_permitido', 'eventos', 'seq_eventos', 'ultimo_pit'):
        assert k in d, k
    assert d['pista']['perimetro_m'] == pytest.approx(8.0) and d['pista']['ancho_m'] == pytest.approx(2.0)
    assert [x['tag_id'] for x in d['docks']] == [1, 2, 3, 4]
    assert d['config']['regla']['1'] == ['Vacío', 'A'] and d['config']['regla']['4'] == ['C', 'Vacío']
    assert d['metricas']['puntos_autonomia'] == 3 and d['nav']['recta_total_m'] == pytest.approx(2.0)
