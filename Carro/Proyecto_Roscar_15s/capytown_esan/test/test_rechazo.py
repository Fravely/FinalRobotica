"""Rechazos de la estación (ok=false con motivo): el carrito vuelve a medir, corrige la posición y
reenvía la solicitud hasta 2 veces; al tercer rechazo pasa a FALLA.

    cd ~/yahboomcar_ws/src/capytown_esan && python3 -m pytest test/test_rechazo.py -v
"""
import argparse
import json
import os
import sys
import time

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from capytown_esan.nucleo import contrato as C  # noqa: E402
from sim_tanda import correr  # noqa: E402

MOTIVO = 'pose fuera de tolerancia'


def _solicitudes(r, vuelta, estacion):
    return [d for t, d in r['mqtt'] if t == C.t_estacion(estacion, 'solicitud') and d.get('vuelta') == vuelta]


def _transiciones(registro):
    """al_paso que guarda los cambios de (estado, sub) del pit de la vuelta 1 en E2."""
    def al_paso(t, pil):
        if pil.pit is not None and pil.pit.vuelta == 1 and pil.pit.estacion == 2:
            clave = (pil.estado, pil.sub)
            if not registro or registro[-1][1:] != clave:
                registro.append((round(t, 2),) + clave)
    return al_paso


# ------------------------------------------------------------------ contrato
def test_contrato_conserva_motivo_y_error():
    r = C.resultado({'v': 1, 'equipo': 20, 'id': 'eq20-v1-e2-3', 'ok': False,
                     'motivo': MOTIVO, 'error': 'brazo sin respuesta'})
    assert r['ok'] is False and r['equipo'] == 20 and r['id'] == 'eq20-v1-e2-3'
    assert r['motivo'] == MOTIVO and r['error'] == 'brazo sin respuesta'
    r = C.resultado({'ok': True, 'pieza_dejo': 'B'})
    assert r['ok'] is True and r['pieza'] == 'B' and r['motivo'] is None and r['error'] is None
    assert C.resultado({'ok': 'false', 'motivo': ' bandera roja '})['ok'] is False   # texto, no verdadero
    assert C.resultado({'ok': 'false', 'motivo': ' bandera roja '})['motivo'] == 'bandera roja'
    assert C.resultado({'ok': False, 'razon': 'requiere rearme'})['motivo'] == 'requiere rearme'
    assert C.resultado({'motivo': 'x'}) is None and C.resultado('ok') is None


# ------------------------------------------------------------------ piloto (simulación)
def test_dos_rechazos_vuelve_a_medir_corrige_y_reenvia():
    tr = []
    r = correr(semilla=3, extra={'vueltas': 1},
               verdad={'rechazos_por_pit': 2, 'rechazo_solo_en': (1, 2), 'motivo_rechazo': MOTIVO},
               detalle=True, al_paso=_transiciones(tr))
    assert r['estado'] == 'FIN', r['falla']
    pit = next(p for p in r['pits_detalle'] if p['vuelta'] == 1 and p['estacion'] == 2)
    assert pit['rechazos'] == 2 and pit['motivo'] == MOTIVO
    assert pit['ok'] == 1 and pit['valido'] == 1           # el tercer envío se aceptó
    sol = _solicitudes(r, 1, 2)
    assert len(sol) == 3                                    # 1 + 2 reintentos
    assert len({s['id'] for s in sol}) == 3                 # cada reintento es una solicitud nueva
    # después de cada rechazo vuelve a ACOPLANDO: asentar -> medir (muestras nuevas) -> reenvía
    vueltas_a_medir = [i for i in range(1, len(tr))
                       if tr[i][1:] == ('ACOPLANDO', 'asentar') and tr[i - 1][1] in ('ESPERANDO', 'INTERCAMBIO')]
    assert len(vueltas_a_medir) == 2, tr
    for i in vueltas_a_medir:
        siguientes = [x[1:] for x in tr[i:i + 6]]
        assert ('ACOPLANDO', 'medir') in siguientes, tr
    textos = [t for _, t in r['logs']]
    assert sum('rechazó la solicitud' in t for t in textos) == 2
    assert any('antes de reenviar' in t for t in textos)   # corrigió la posición antes de reenviar
    # el evento "reintento" del contrato lleva el motivo
    ev = [d for t, d in r['mqtt'] if t.endswith('/evento') and d.get('tipo') == 'reintento' and d.get('motivo')]
    assert len(ev) == 2 and all(e['motivo'] == MOTIVO for e in ev)


def test_tercer_rechazo_pasa_a_falla():
    r = correr(semilla=3, extra={'vueltas': 1},
               verdad={'rechazos_por_pit': 3, 'rechazo_solo_en': (1, 2), 'motivo_rechazo': MOTIVO},
               detalle=True)
    assert r['estado'] == 'FALLA'
    assert 'E2 rechazó la solicitud 3 veces' in r['falla'] and MOTIVO in r['falla']
    assert len(_solicitudes(r, 1, 2)) == 3                  # no hubo un cuarto envío


def test_con_cero_reintentos_falla_al_primer_rechazo():
    r = correr(semilla=3, extra={'vueltas': 1, 'estaciones': {'reintentos_rechazo': 0}},
               verdad={'rechazos_por_pit': 1, 'rechazo_solo_en': (1, 2)}, detalle=True)
    assert r['estado'] == 'FALLA' and len(_solicitudes(r, 1, 2)) == 1


def test_un_rechazo_en_cada_pit_y_la_vuelta_es_valida():
    r = correr(semilla=4, extra={'vueltas': 1}, verdad={'rechazos_por_pit': 1}, detalle=True)
    assert r['estado'] == 'FIN' and r['validas'] == 1
    assert [p['rechazos'] for p in r['pits_detalle']] == [1, 1, 1, 1]


def test_rechazo_sin_motivo_y_ok_tardio_del_simulador_del_curso():
    # estacion_simulada --p-falla: ok=false sin motivo y, un segundo después, ok=true del mismo cambio
    r = correr(semilla=5, extra={'vueltas': 1},
               verdad={'p_falla_estacion': 1.0, 'falla_con_reintento': True}, detalle=True)
    assert r['estado'] == 'FIN' and r['validas'] == 1
    assert all(p['rechazos'] >= 1 and p['motivo'] == 'sin motivo' for p in r['pits_detalle'])


def test_simular_rechazo_desde_el_tablero():
    """Botón SIMULAR RECHAZO (solo en ensayo): el próximo pit recibe un rechazo y reintenta."""
    armado = []

    def al_paso(t, pil):
        if not armado and pil.estado == 'ACOPLANDO' and pil.pit and pil.pit.estacion == 2:
            armado.append(pil.accion('simular_rechazo'))
    r = correr(semilla=6, extra={'vueltas': 1}, detalle=True, al_paso=al_paso)
    assert armado and armado[0][0], armado
    assert r['estado'] == 'FIN'
    pit = next(p for p in r['pits_detalle'] if p['estacion'] == 2)
    assert pit['rechazos'] == 1 and 'simulado' in pit['motivo']
    assert len(_solicitudes(r, 1, 2)) == 2
    # en modo carrera no existe
    from capytown_esan.nucleo import config as CF
    from capytown_esan.nucleo.piloto import Piloto
    cfg, _ = CF.cargar(None, extra={'modo': 'carrera'}, entorno=False)
    ok, msg = Piloto(cfg).accion('simular_rechazo')
    assert not ok and 'ensayo' in msg


# ------------------------------------------------------------------ estación simulada por MQTT
def test_estacion_simulada_rechaza_con_motivo_por_mqtt():
    from capytown_esan.estacion_simulada import Estacion
    from capytown_esan.nucleo.broker_min import BrokerEnHilo
    from capytown_esan.nucleo.mqtt_min import ClienteMQTT
    b = BrokerEnHilo()
    puerto = b.iniciar()
    args = argparse.Namespace(broker='127.0.0.1', puerto=puerto, t_cambio=0.4, p_falla=0.0,
                              rechazos=2, p_rechazo=0.0, motivo=MOTIVO, solo_estacion=0)
    est = Estacion(2, args, [20])
    rx = []
    cli = ClienteMQTT('127.0.0.1', puerto, 'carrito20', al_mensaje=lambda t, d, r: rx.append((t, json.loads(d))))
    cli.suscribir(C.t_estacion(2, 'resultado'), 1)
    cli.iniciar()
    t0 = time.time()
    while not (cli.conectado and est.c.conectado) and time.time() - t0 < 5:
        time.sleep(0.05)
    time.sleep(0.3)
    try:
        for k in range(1, 4):
            cli.publicar(C.t_estacion(2, 'solicitud'),
                         C.solicitud(time.time(), 20, 2, 1, f'eq20-v1-e2-{k}', 0.01, 0.0, 0.0, 'A'), 1)
            t0 = time.time()
            while len([d for _, d in rx if d.get('id') == f'eq20-v1-e2-{k}']) < 1 and time.time() - t0 < 4:
                time.sleep(0.05)
        t0 = time.time()
        while not any(d.get('ok') for _, d in rx) and time.time() - t0 < 4:
            time.sleep(0.05)
    finally:
        cli.detener()
        est.c.detener()
        b.detener()
    res = [C.resultado(d) for _, d in rx]
    assert [x['ok'] for x in res] == [False, False, True]
    assert res[0]['motivo'] == MOTIVO and res[1]['motivo'] == MOTIVO and res[2]['motivo'] is None
    assert res[2]['pieza'] == 'B' and est.rechazadas == 2
