"""Prueba de integración: todos los nodos en un proceso con un rclpy falso (fake_ros/),
el broker de desarrollo, las 4 estaciones simuladas y el tablero por HTTP.

    python3 test/integracion_ros.py [--vueltas 2] [--escenario completo|seguridad]

El rclpy falso verifica los tipos de los campos como el real (un int en un campo float
falla), y que publicador y suscriptor de un tópico usen el mismo tipo.
"""
import argparse
import csv
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(AQUI)
sys.path.insert(0, os.path.join(AQUI, 'fake_ros'))
sys.path.insert(0, PKG)
os.environ['FAKE_SHARE'] = PKG

import rclpy  # noqa: E402  (el falso)
import yaml  # noqa: E402

from capytown_esan.nucleo.broker_min import BrokerEnHilo  # noqa: E402
from capytown_esan.nucleo.mqtt_min import ClienteMQTT  # noqa: E402
from capytown_esan.nucleo import contrato as C  # noqa: E402


def http(puerto, ruta, datos=None):
    req = urllib.request.Request(f'http://127.0.0.1:{puerto}{ruta}',
                                 data=None if datos is None else json.dumps(datos).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read().decode())


def preparar(tmp, puerto_mqtt, puerto_web, vueltas, requiere_broker=False):
    lado = 0.6
    cfg = yaml.safe_load(open(os.path.join(PKG, 'config', 'carrera.yaml'), encoding='utf-8'))
    cfg.update({'equipo': 10, 'vueltas': vueltas})
    cfg['red'].update({'broker': '127.0.0.1', 'puerto': puerto_mqtt, 'requiere_broker': requiere_broker})
    cfg['movimiento'].update({'v_lineal': 0.20, 'v_angular': 0.8})
    cfg['camara']['backend'] = 'sim'
    cfg['registro'].update({'carpeta': os.path.join(tmp, 'evidencia'), 'bag': True})
    cfg['tablero']['puerto'] = puerto_web
    cfg['docks'] = [
        {'numero': 1, 'x': 0.4, 'y': 0.4, 'rumbo_deg': -90, 'tag_id': 1, 'tag_distancia': 0.40},
        {'numero': 2, 'x': 0.4 + lado, 'y': 0.4, 'rumbo_deg': 0, 'tag_id': 2, 'tag_distancia': 0.40},
        {'numero': 3, 'x': 0.4 + lado, 'y': 0.4 + lado, 'rumbo_deg': 90, 'tag_id': 3, 'tag_distancia': 0.40},
        {'numero': 4, 'x': 0.4, 'y': 0.4 + lado, 'rumbo_deg': 180, 'tag_id': 4, 'tag_distancia': 0.40}]
    ruta = os.path.join(tmp, 'carrera_prueba.yaml')
    with open(ruta, 'w', encoding='utf-8') as f:
        yaml.safe_dump(cfg, f, allow_unicode=True)
    wheel = yaml.safe_load(open(os.path.join(PKG, 'config', 'wheel_params.yaml')))['/**']['ros__parameters']
    rclpy.PARAMETROS.clear()
    rclpy.PARAMETROS['odom_corrector'] = dict(wheel)
    rclpy.PARAMETROS['robot_simulado'] = dict(wheel, config=ruta, semilla=3)
    rclpy.PARAMETROS['carrito'] = {'config': ruta}
    return ruta


def correr(vueltas=2, escenario='completo'):
    rclpy.reiniciar()
    tmp = tempfile.mkdtemp(prefix='capytown_')
    broker = BrokerEnHilo()
    puerto = broker.iniciar()
    web = 18080 + (os.getpid() % 500)
    preparar(tmp, puerto, web, vueltas, requiere_broker=(escenario == 'seguridad'))

    from capytown_esan.estacion_simulada import Estacion
    args = argparse.Namespace(broker='127.0.0.1', puerto=puerto, t_cambio=1.2, p_falla=0.0)
    turno = [10]
    estaciones = [Estacion(n, args, turno) for n in (1, 2, 3, 4)]
    rc = ClienteMQTT('127.0.0.1', puerto, 'rc')
    rc.iniciar()
    vistos = []
    obs = ClienteMQTT('127.0.0.1', puerto, 'observador', al_mensaje=lambda t, d, r: vistos.append((t, d)))
    obs.suscribir('granprix/#', 1)
    obs.iniciar()
    time.sleep(0.6)
    rc.publicar(C.T_ESTADO_CARRERA, {'v': 1, 'ts': time.time(), 'tanda': 't1', 'fase': 'carrera', 'equipos': [10]}, 1, True)
    rc.publicar(C.t_turno(10), {'v': 1, 'ts': time.time(), 'autorizado': True}, 1, True)

    rclpy.init()
    from capytown_esan.odom_corrector import OdomCorrector
    from capytown_esan.robot_simulado import RobotSimulado
    from capytown_esan.guardia_cmd import Guardia
    from capytown_esan.carrito import Carrito
    nodos = [RobotSimulado(), OdomCorrector(), Guardia(), Carrito()]
    car = nodos[-1]
    guardia = nodos[2]
    rclpy.spin_varios(nodos, 2.0)
    e = http(web, '/api/estado')
    assert e['estado'] == 'ESPERA', e['estado']
    assert e['turno'] is True, 'el turno retenido no llegó'
    r = http(web, '/api/accion', {'accion': 'iniciar'})
    assert r['ok'], r
    resultado = {'tmp': tmp, 'web': web}
    t0 = time.monotonic()
    if escenario == 'completo':
        rclpy.spin_varios(nodos, 40.0 * vueltas + 30, parar=lambda: car.piloto.estado in ('FIN', 'FALLA'))
        e = http(web, '/api/estado')
        resultado.update({'estado': e['estado'], 'falla': e['falla'], 'vueltas': e['crono']['vueltas'],
                          'cd': e['cd'], 'ca': e['ca'], 'intervenciones': e['intervenciones'],
                          'duracion': round(time.monotonic() - t0, 1)})
    else:
        # E-STOP en pleno tramo
        rclpy.spin_varios(nodos, 30.0, parar=lambda: car.piloto.estado == 'NAVEGANDO'
                          and car.piloto.ej.actual is not None and car.piloto.ej.actual.tipo == 'avance')
        rclpy.spin_varios(nodos, 0.6)
        pub = guardia.pub
        assert abs(pub.ultimo.linear.x) > 0.01, 'debería estar avanzando'
        http(web, '/api/accion', {'accion': 'estop'})
        t1 = time.monotonic()
        rclpy.spin_varios(nodos, 2.0, parar=lambda: abs(pub.ultimo.linear.x) < 1e-9)
        resultado['estop_s'] = round(time.monotonic() - t1, 3)
        rclpy.spin_varios(nodos, 1.0)
        resultado['estop_cero'] = abs(pub.ultimo.linear.x) < 1e-9 and abs(pub.ultimo.angular.z) < 1e-9
        e = http(web, '/api/estado')
        resultado['interv_tras_estop'] = e['intervenciones']
        resultado['bandera_estop'] = e['bandera']
        http(web, '/api/accion', {'accion': 'liberar_estop'})
        rclpy.spin_varios(nodos, 1.5)
        resultado['se_mueve_tras_liberar'] = abs(pub.ultimo.linear.x) > 0.005 or abs(pub.ultimo.angular.z) > 0.005
        # se cae el broker
        rclpy.spin_varios(nodos, 30.0, parar=lambda: car.piloto.ej.actual is not None and car.piloto.ej.actual.tipo == 'avance')
        rclpy.spin_varios(nodos, 0.4)
        broker.detener()
        t1 = time.monotonic()
        rclpy.spin_varios(nodos, 4.0, parar=lambda: abs(pub.ultimo.linear.x) < 1e-9 and abs(pub.ultimo.angular.z) < 1e-9)
        resultado['parada_sin_broker_s'] = round(time.monotonic() - t1, 3)
        e = http(web, '/api/estado')
        resultado['bandera_sin_broker'] = e['bandera']
        resultado['estado'] = e['estado']
        resultado['interv_final'] = e['intervenciones']
    car.cerrar()
    rclpy.spin_varios(nodos, 0.5)
    evid = car.registro.carpeta
    resultado['evidencia'] = evid
    if evid:
        for nombre in ('sensores', 'vueltas', 'pits', 'intervenciones', 'mensajes'):
            with open(os.path.join(evid, f'{nombre}.csv'), encoding='utf-8') as f:
                resultado[f'filas_{nombre}'] = sum(1 for _ in csv.DictReader(f))
        resultado['archivos'] = sorted(os.listdir(evid))
    resultado['mqtt_vistos'] = sorted({t for t, _ in vistos})
    resultado['solicitudes'] = [json.loads(d) for t, d in vistos if t.endswith('/solicitud')][:2]
    resultado['errores_log'] = [l for n in nodos for l in n.get_logger().lineas if l[0] == 'error']
    for es in estaciones:
        es.c.detener()
    rc.detener()
    obs.detener()
    broker.detener()
    rclpy.shutdown()
    return resultado


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--vueltas', type=int, default=2)
    ap.add_argument('--escenario', default='completo')
    a = ap.parse_args()
    r = correr(a.vueltas, a.escenario)
    print('\nRESULTADO ' + json.dumps(r, indent=1, ensure_ascii=False, default=str))
