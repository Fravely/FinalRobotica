"""Prueba de integración: todos los nodos en un proceso con un rclpy falso (fake_ros/),
el broker de desarrollo, las 4 estaciones simuladas y el tablero por HTTP.

    python3 test/integracion_ros.py [--vueltas 2] [--escenario completo|seguridad|rechazo|calibracion]

  completo   tanda entera con las 4 estaciones simuladas por MQTT
  seguridad  E-STOP en pleno tramo (Reset Estado + Reanudar) y caída del broker (vigilante)
  rechazo    cada estación rechaza la primera solicitud con motivo: el carrito vuelve a medir,
             corrige y reenvía, y la vuelta termina igual
  calibracion  pestaña CALIBRACIÓN por HTTP con el robot simulado (cámara girada 1,5°): montaje,
             recta y giro aplicados en vivo a odom_corrector (servicio de parámetros) y en una
             copia de wheel_params.yaml; sentido horario, RESET A CERO y una vuelta completa

El rclpy falso verifica los tipos de los campos como el real (un int en un campo float
falla), y que publicador y suscriptor de un tópico usen el mismo tipo.
"""
import argparse
import csv
import json
import os
import re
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


def http_girando(nodos, puerto, ruta, datos):
    """POST desde otro hilo mientras el ejecutor (este hilo) sigue girando: el tablero espera la
    respuesta del servicio de parámetros, que la atiende el ejecutor (como en el robot)."""
    caja = {}
    h = threading.Thread(target=lambda: caja.update(r=http(puerto, ruta, datos)))
    h.start()
    while h.is_alive():
        rclpy.spin_varios(nodos, 0.05)
    return caja['r']


def preparar(tmp, puerto_mqtt, puerto_web, vueltas, requiere_broker=False, escenario='completo'):
    lado = 0.6
    cfg = yaml.safe_load(open(os.path.join(PKG, 'config', 'carrera.yaml'), encoding='utf-8'))
    cfg.update({'equipo': 10, 'vueltas': vueltas, 'dock_frames': None})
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
    import shutil
    shutil.copy(os.path.join(PKG, 'config', 'wheel_params.yaml'), os.path.join(tmp, 'wheel_params.yaml'))
    rclpy.PARAMETROS['carrito'] = {'config': ruta, 'wheel_params': os.path.join(tmp, 'wheel_params.yaml')}
    if escenario == 'calibracion':
        # cámara girada 1,5° y el carrito puesto exacto en la cruz (como pide calibrar_montaje)
        rclpy.PARAMETROS['robot_simulado'].update(cam_yaw_deg=1.5, deriva_inicial_deg=0.0, pos_inicial=0.0)
    return ruta


def verificar_api(e):
    """Campos que usa el tablero nuevo (tablero_html.py)."""
    for k in ('config', 'nav', 'pit', 'metricas', 'docks', 'pista', 'bandera_pista', 'mqtt', 'ntp',
              'camara', 'evidencia_estado', 'eventos', 'seq_eventos', 'dev', 'tol', 'ros_domain_id'):
        assert k in e, f'falta {k} en /api/estado'
    assert len(e['docks']) == 4 and e['pista']['perimetro_m'] > 0
    assert e['evidencia_estado']['csv']['total'] == 5


def calibracion(web, nodos, car, tmp):
    """Pestaña CALIBRACIÓN de punta a punta (antes de iniciar)."""
    out = {}
    corr = nodos[1]   # odom_corrector
    rclpy.spin_varios(nodos, 3.0, parar=lambda: car.rueda_vivo is not None)
    c = http(web, '/api/calibracion')
    out['rueda_leida_en_vivo'] = (c['rueda']['vivo'] or {}).get('r')
    assert out['rueda_leida_en_vivo'] == c['rueda']['r'], 'no se leyó wheel_radius de odom_corrector'
    # tag antes del montaje (cámara girada 1,5° en el simulador)
    assert http(web, '/api/calibracion', {'accion': 'medir_tag', 'n': 30})['ok']
    rclpy.spin_varios(nodos, 6.0, parar=lambda: car.piloto.medidor.resultado is not None)
    out['tag_antes_dth'] = car.piloto.medidor.resultado['dth_deg']['media']
    assert http(web, '/api/calibracion', {'accion': 'montaje_medir', 'n': 40})['ok']
    rclpy.spin_varios(nodos, 8.0, parar=lambda: car.piloto.medidor.resultado is not None)
    out['montaje_medido'] = car.piloto.medidor.resultado['montaje']
    r = http(web, '/api/calibracion', {'accion': 'montaje_guardar'})
    assert r['ok'], r
    assert http(web, '/api/calibracion', {'accion': 'medir_tag', 'n': 30})['ok']
    rclpy.spin_varios(nodos, 6.0, parar=lambda: car.piloto.medidor.resultado is not None)
    out['tag_despues_dth'] = car.piloto.medidor.resultado['dth_deg']['media']
    assert abs(out['tag_despues_dth']) < abs(out['tag_antes_dth']), out
    # recta y giro, aplicados en vivo y en el archivo
    for accion, datos, clave in (('ensayo_recta', {'distancia': 0.5}, 'd_real_sim_m'),
                                 ('ensayo_giro', {'angulo': 360}, 'ang_real_sim_deg')):
        r = http(web, '/api/calibracion', dict(accion=accion, **datos))
        assert r['ok'], r
        rclpy.spin_varios(nodos, 30.0, parar=lambda: car.piloto.ensayo.estado != 'moviendo'
                          and car.piloto.ensayo.estado != 'asentando')
        ens = http(web, '/api/calibracion')['ensayo']
        assert ens['estado'] == 'listo', ens
        r = http_girando(nodos, web, '/api/calibracion', {'accion': 'ensayo_aplicar', 'real': ens[clave]})
        assert r['ok'] and 'en vivo' in r['mensaje'], r
        out[accion] = {k: ens.get(k) for k in ('d_odom_m', 'd_real_sim_m', 'ang_odom_deg', 'ang_real_sim_deg')
                       if ens.get(k) is not None}
    w = yaml.safe_load(open(os.path.join(tmp, 'wheel_params.yaml')))['/**']['ros__parameters']
    out['wheel_params_archivo'] = (w['wheel_radius'], w['wheel_separation'])
    out['odom_corrector_vivo'] = (round(corr.r, 5), round(corr.b, 5))
    assert out['odom_corrector_vivo'] == pytest_aprox(out['wheel_params_archivo'])
    assert '# r [m]' in open(os.path.join(tmp, 'wheel_params.yaml'), encoding='utf-8').read()
    # sentido horario (el robot simulado se reubica en su pista) y RESET A CERO
    r = http(web, '/api/accion', {'accion': 'config', 'sentido': 'horario'})
    assert r['ok'] and 'derecha' in r['mensaje'], r
    rclpy.spin_varios(nodos, 1.5)
    r = http(web, '/api/accion', {'accion': 'iniciar'})
    assert not r['ok'] and 'RESET A CERO' in r['mensaje'], r
    r = http(web, '/api/accion', {'accion': 'reset_cero'})
    assert r['ok'], r
    rclpy.spin_varios(nodos, 2.5, parar=lambda: (car.piloto.cero or {}).get('estado') == 'ok')
    e = http(web, '/api/estado')
    out['cero'] = e['cero']['ultimo']['estado']
    assert out['cero'] == 'ok' and e['cero']['en_cero'], e['cero']
    out['salida'] = e['ruta']['salida']
    return out


def pytest_aprox(t):
    class A:
        def __eq__(self, o):
            return all(abs(a - b) < 1e-5 for a, b in zip(o, t))
    return A()


def correr(vueltas=2, escenario='completo'):
    rclpy.reiniciar()
    tmp = tempfile.mkdtemp(prefix='capytown_')
    broker = BrokerEnHilo()
    puerto = broker.iniciar()
    web = 18080 + (os.getpid() % 500)
    preparar(tmp, puerto, web, vueltas, requiere_broker=(escenario == 'seguridad'), escenario=escenario)

    from capytown_esan.estacion_simulada import Estacion
    args = argparse.Namespace(broker='127.0.0.1', puerto=puerto, t_cambio=1.2, p_falla=0.0,
                              rechazos=1 if escenario == 'rechazo' else 0, p_rechazo=0.0,
                              motivo='pose fuera de tolerancia', solo_estacion=0)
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
    verificar_api(e)
    with urllib.request.urlopen(f'http://127.0.0.1:{web}/', timeout=3) as r:
        pagina = r.read().decode()
    assert 'ROSCAR PIT DASHBOARD' in pagina
    assert not re.search(r'(src|href)\s*=\s*["\']?\s*(https?:)?//|url\(\s*["\']?\s*(https?:)?//|@import', pagina, re.I), \
        'la página carga algo de afuera (sin internet en la carrera)'
    resultado = {'tmp': tmp, 'web': web}
    if escenario == 'calibracion':
        resultado.update(calibracion(web, nodos, car, tmp))
    r = http(web, '/api/accion', {'accion': 'iniciar'})
    assert not r['ok'] and 'Bloque verificado' in r['mensaje'], r   # interbloqueo previo al arranque
    r = http(web, '/api/accion', {'accion': 'config', 'bloque_verificado': True})
    assert r['ok'], r
    r = http(web, '/api/accion', {'accion': 'iniciar'})
    assert r['ok'], r
    t0 = time.monotonic()
    if escenario in ('completo', 'rechazo', 'calibracion'):
        rclpy.spin_varios(nodos, 40.0 * vueltas + 30, parar=lambda: car.piloto.estado in ('FIN', 'FALLA'))
        e = http(web, '/api/estado')
        resultado.update({'estado': e['estado'], 'falla': e['falla'], 'vueltas': e['crono']['vueltas'],
                          'cd': e['cd'], 'ca': e['ca'], 'intervenciones': e['intervenciones'],
                          'duracion': round(time.monotonic() - t0, 1),
                          'rechazos': sum(p.rechazos for p in car.piloto.pits),
                          'rechazos_estaciones': sum(es.rechazadas for es in estaciones),
                          'mejora_pct': e['metricas']['mejora_pct']})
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
        r = http(web, '/api/accion', {'accion': 'reset'})          # bloqueado hasta Reset Estado
        resultado['bloqueado_con_estop'] = not r['ok']
        http(web, '/api/accion', {'accion': 'reset_estado'})
        rclpy.spin_varios(nodos, 1.0)
        resultado['quieto_tras_reset'] = abs(pub.ultimo.linear.x) < 1e-9 and abs(pub.ultimo.angular.z) < 1e-9
        http(web, '/api/accion', {'accion': 'reanudar'})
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
