#!/usr/bin/env python3
"""Nodo de carrera del carrito: conecta el Piloto (nucleo/piloto.py) con ROS 2, la cámara,
MQTT, la evidencia y el Tablero de Pits.

    ros2 launch capytown_esan carrera.launch.py            # todo junto (ver README)
    ros2 run capytown_esan carrito --ros-args -p config:=/ruta/carrera.yaml

Tópicos:
  lee    /odom (Odometry, de odom_corrector), /imu, /battery (tipo detectado), /tag/sim
  publica /cmd_vel_auto y /cmd_vel_teleop (los filtra guardia_cmd), /guardia/estop,
          /granprix/enlace (vigilante), /pit/medicion, /pit/calibracion, /battery_state,
          /granprix/estado, /granprix/estacion_inicial (Int32) y /granprix/sentido (String),
          para robot_simulado, /odom_reset (Empty, botón «RESET A CERO» del tablero) y la tf
          map -> odom (REP-105)
  servicios /odom_corrector/set_parameters y get_parameters (pestaña CALIBRACIÓN: wheel_radius
          y wheel_separation en vivo; odom_corrector ya los acepta sin relanzar)

Tablero (nucleo/tablero.py, http://10.42.0.1:8080): GET /api/estado (4 Hz), POST /api/accion,
POST /api/teleop, GET /video.mjpg (solo con turno), GET/POST /api/calibracion
(nucleo/calibracion.py). Además mide el desfase NTP cada red.ntp_periodo_s y lo muestra en la
cabecera (alerta si pasa de 50 ms).
"""
import importlib
import json
import math
import os
import signal
import subprocess
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import Twist, TransformStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, BatteryState
from std_msgs.msg import Bool, Empty, Int32, String
from tf2_ros import TransformBroadcaster

from capytown_esan.nucleo import config as CF
from capytown_esan.nucleo import contrato as C
from capytown_esan.nucleo.calibracion import PanelCalibracion
from capytown_esan.nucleo.geometria import ObsTag, Pose2D, quat_de_yaw, remontar, yaw_de_quat
from capytown_esan.nucleo.mqtt_min import ClienteMQTT
from capytown_esan.nucleo import prediccion as PRED
from capytown_esan.nucleo.piloto import Piloto, Salida, ESPERA, FIN
from capytown_esan.nucleo.registro import ESQUEMAS, Registro
from capytown_esan.nucleo.tablero import Tablero

VERSION = '2.2.0'


def config_por_defecto():
    try:
        from ament_index_python.packages import get_package_share_directory
        return os.path.join(get_package_share_directory('capytown_esan'), 'config', 'carrera.yaml')
    except Exception:  # noqa: BLE001
        return ''


TIPOS_BATERIA = {
    'std_msgs/msg/Float32': ('std_msgs.msg', 'Float32'), 'std_msgs/msg/Float64': ('std_msgs.msg', 'Float64'),
    'std_msgs/msg/UInt16': ('std_msgs.msg', 'UInt16'), 'std_msgs/msg/Int32': ('std_msgs.msg', 'Int32'),
    'std_msgs/msg/Int16': ('std_msgs.msg', 'Int16'), 'std_msgs/msg/UInt8': ('std_msgs.msg', 'UInt8'),
    'sensor_msgs/msg/BatteryState': ('sensor_msgs.msg', 'BatteryState'),
}


def a_voltios(v: float) -> float:
    if v > 1000:      # mV
        return v / 1000.0
    if v > 30:        # décimas de voltio
        return v / 10.0
    return v


class SalidaROS(Salida):
    def __init__(self, nodo):
        self.n = nodo

    def mqtt(self, topico, dic, qos=1, retain=False):
        if self.n.mqtt is not None:
            self.n.mqtt.publicar(topico, dic, qos, retain, encolar=(qos == 1))

    def log(self, texto, nivel='info'):
        lg = self.n.get_logger()
        if nivel == 'error':
            lg.error(texto)
        elif nivel == 'aviso':
            lg.warn(texto)
        else:
            lg.info(texto)

    def fila(self, archivo, dic):
        self.n.registro.fila(archivo, dic)

    def registro_inicio(self, pared):
        self.n.iniciar_evidencia(pared)

    def registro_vuelta(self, n):
        self.n.video_vuelta(n)

    def registro_fin(self):
        self.n.terminar_evidencia()

    def estop(self, activo):
        self.n.pub_estop.publish(Bool(data=bool(activo)))
        self.n.estop_local = bool(activo)

    def pit_medicion(self, dic):
        self.n.pub_med.publish(String(data=json.dumps(dic)))

    def pit_calibracion(self, dic):
        self.n.pub_cal.publish(String(data=json.dumps(dic, default=str)))

    def pose_reset(self, mo):
        self.n.map_odom = mo

    def odom_reset(self):
        self.n.pub_odom_reset.publish(Empty())


class Carrito(Node):
    def __init__(self):
        super().__init__('carrito')
        self.declare_parameter('config', config_por_defecto())
        self.declare_parameter('equipo', 0)
        self.declare_parameter('modo', 'yaml')
        self.declare_parameter('estrategia', 'yaml')
        self.declare_parameter('broker', 'yaml')
        self.declare_parameter('backend_camara', 'yaml')
        self.declare_parameter('estaciones', 'yaml')
        self.declare_parameter('carpeta_evidencia', 'yaml')
        self.declare_parameter('wheel_params', '')   # el mismo que lee odom_corrector
        def g(n):
            v = self.get_parameter(n).value
            return '' if v in (None, 'yaml') else v
        extra = {}
        if g('equipo') and int(g('equipo')):
            extra['equipo'] = int(g('equipo'))
        for clave in ('modo', 'estrategia'):
            if g(clave):
                extra[clave] = g(clave)
        if g('broker'):
            extra['red'] = {'broker': g('broker')}
        if g('backend_camara'):
            extra['camara'] = {'backend': g('backend_camara')}
        if g('estaciones'):
            extra['estaciones'] = {'modo': g('estaciones')}
        if g('carpeta_evidencia'):
            extra['registro'] = {'carpeta': g('carpeta_evidencia')}
        ruta = g('config') or None
        self.cfg, avisos = CF.cargar(ruta, extra=extra)
        for a in avisos:
            self.get_logger().warn(a)
        cfg = self.cfg
        self.lock = threading.RLock()
        self.map_odom = None
        self.estop_local = False
        self.bag = None
        self.camara = None
        self.mqtt = None
        self.guardia_estado = {}
        self.t_guardia = 0.0
        self.registro = Registro(cfg.registro.carpeta, cfg.equipo, log=self.get_logger().info)
        self.piloto = Piloto(cfg, SalidaROS(self))
        self.teleop_cmd = (0.0, 0.0, 0.0)
        self.t_fin_publicar = None
        self.montaje_lanzado = cfg.montaje      # cámara simulada: lecturas hechas con este montaje
        self.odom_true = None
        self.rueda_vivo = None                  # lo que respondió odom_corrector
        self._rueda_pedida = None
        self._ev_rueda = threading.Event()
        self._cli_set = self._cli_get = None
        self._n_consultas_rueda = 0
        self._t_consulta_rueda = 0.0
        self._sentido_publicado = None
        ruta_rueda = self.get_parameter('wheel_params').value or os.path.join(cfg.carpeta_config, 'wheel_params.yaml')

        self.pub_auto = self.create_publisher(Twist, '/cmd_vel_auto', 10)
        self.pub_tele = self.create_publisher(Twist, '/cmd_vel_teleop', 10)
        self.pub_estop = self.create_publisher(Bool, '/guardia/estop', 10)
        self.pub_enlace = self.create_publisher(Bool, '/granprix/enlace', 10)
        self.pub_med = self.create_publisher(String, '/pit/medicion', 10)
        self.pub_cal = self.create_publisher(String, '/pit/calibracion', 10)
        self.pub_bat = self.create_publisher(BatteryState, '/battery_state', 10)
        self.pub_estado = self.create_publisher(String, '/granprix/estado', 10)
        self.pub_odom_reset = self.create_publisher(Empty, '/odom_reset', 10)
        self.pub_ini = self.create_publisher(Int32, '/granprix/estacion_inicial', 10)
        self.pub_sentido = self.create_publisher(String, '/granprix/sentido', 10)
        self.tf = TransformBroadcaster(self)
        self.create_subscription(Odometry, '/odom', self._odom, 20)
        self.create_subscription(Imu, '/imu', self._imu, qos_profile_sensor_data)
        self.create_subscription(String, '/guardia/estado', self._guardia, 10)
        self.imu_t = None
        self.imu_yaw = 0.0
        self.imu_bias = 0.0
        self.imu_n_bias = 0
        self.sub_bat = None
        self.servos_pub = {}

        self._iniciar_camara()
        self._iniciar_mqtt()
        self._iniciar_ntp()
        self._iniciar_servicios_rueda()
        self.calib = PanelCalibracion(self.piloto, self.lock, ruta_rueda, aplicar_rueda=self._aplicar_rueda,
                                      rueda_vivo=lambda: self.rueda_vivo, camara=self.camara,
                                      al_montaje=self._al_montaje, log=self.get_logger().info)
        self.tablero = Tablero(cfg.tablero.puerto, self._estado_tablero, self._accion,
                               self._teleop, self.camara.jpeg if self.camara else None,
                               self._video_permitido, log=self.get_logger().info,
                               fps_video=cfg.tablero.fps_video,
                               calib_estado=self.calib.estado, calib_accion=self.calib.accion)
        try:
            self.tablero.iniciar()
        except OSError as e:
            self.get_logger().error(f'no se pudo abrir el tablero en el puerto {cfg.tablero.puerto}: {e}')

        self.create_timer(0.05, self._ciclo)
        self.create_timer(0.1, self._enlace)
        self.create_timer(0.1, self._tf)
        self.create_timer(0.5, self._estado_ros)
        self.create_timer(1.0, self._lento)
        self.create_timer(0.1, self._servicios_rueda)
        self.get_logger().info(
            f'carrito eq{cfg.equipo:02d} listo · modo {cfg.modo} · estrategia {cfg.estrategia} · '
            f'estaciones {cfg.estaciones.modo} · cámara {cfg.camara.backend} · '
            f'tablero http://<IP>:{cfg.tablero.puerto}')
        with self.lock:
            self.piloto.evento(f"Sistema listo · ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID', '?')} · "
                               f"eq{cfg.equipo:02d} · modo {cfg.modo} · docks de {cfg.docks_origen}")
            for a in avisos:
                self.piloto.evento(a, 'aviso')

    # ------------------------------------------------------------------ cámara
    def _iniciar_camara(self):
        cc = self.cfg.camara
        if cc.backend == 'sim':
            self.create_subscription(String, '/tag/sim', self._tag_sim, 20)
            # la pose real del simulador: la pestaña CALIBRACIÓN la muestra junto a /odom
            self.create_subscription(Odometry, '/odom_true', self._odom_true, 20)
            self.piloto.verdad = lambda: self.odom_true
            return
        if cc.backend not in ('camara', 'ros'):
            self.piloto.tag_disponible = False
            self.get_logger().warn('sin cámara: los pits no miden (estrategia efectiva: abierta)')
            return
        try:
            from capytown_esan.nucleo.camara import Camara
            from capytown_esan.nucleo.tag import DetectorTags, Intrinsecos
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'no se pudo cargar la cámara: {e}')
            self.piloto.tag_disponible = False
            return
        ruta_k = cc.archivo_intrinsecos
        if ruta_k and not os.path.isabs(ruta_k):
            ruta_k = os.path.join(self.cfg.carpeta_config, ruta_k)
        try:
            k = Intrinsecos.cargar(ruta_k, cc.ancho, cc.alto, cc.fov_h_deg)
            det = DetectorTags(cc.familia, cc.detector)
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'cámara no disponible: {e}')
            self.piloto.tag_disponible = False
            return
        if not det.listo:
            self.get_logger().error(f'sin detector de tags: {det.error}')
            self.piloto.tag_disponible = False
        self.get_logger().info(f'tag: detector {det.nombre} · intrínsecos {k.origen}')
        self.camara = Camara(cc, k, det, self.cfg.montaje, self.cfg.docks, al_obs=self._obs,
                             prior=self._prior, texto=self._texto_video,
                             log=self.get_logger().info)
        self.camara.fps_video_vivo = float(self.cfg.tablero.fps_video)
        self.camara.iniciar()
        if cc.backend == 'ros':
            self.create_subscription(__import__('sensor_msgs.msg', fromlist=['Image']).Image,
                                     cc.topico_imagen, self._imagen, qos_profile_sensor_data)

    def _imagen(self, m):
        import numpy as np
        try:
            buf = np.frombuffer(bytes(m.data), dtype=np.uint8)
            if m.encoding in ('bgr8', 'rgb8'):
                img = buf.reshape(m.height, m.step // 3 if m.step else m.width, 3)[:, :m.width]
                if m.encoding == 'rgb8':
                    img = img[:, :, ::-1]
            elif m.encoding in ('mono8',):
                img = np.repeat(buf.reshape(m.height, m.width)[:, :, None], 3, axis=2)
            elif m.encoding in ('yuyv', 'yuv422_yuy2'):
                import cv2
                img = cv2.cvtColor(buf.reshape(m.height, m.width, 2), cv2.COLOR_YUV2BGR_YUYV)
            else:
                return
            self.camara.empujar(np.ascontiguousarray(img), time.monotonic())
        except Exception as e:  # noqa: BLE001
            self.get_logger().warn(f'imagen no convertida ({m.encoding}): {e}', throttle_duration_sec=5.0)

    def _obs(self, t, dock, obs):
        with self.lock:
            self.piloto.muestra_tag(t, dock, obs)

    def _prior(self, dock):
        try:
            return self.piloto.prior_dth() if dock == self.piloto.estacion else None
        except Exception:  # noqa: BLE001
            return None

    def _odom_true(self, m):
        p = m.pose.pose
        self.odom_true = Pose2D(p.position.x, p.position.y, yaw_de_quat(p.orientation))

    def _al_montaje(self, m):
        """Montaje nuevo desde CALIBRACIÓN: la cámara real lo usa en el próximo cuadro; la
        simulada vuelve a calcular sus lecturas con él (ver _tag_sim)."""
        if self.camara is not None:
            self.camara.montaje = m

    def _tag_sim(self, m):
        try:
            d = json.loads(m.data)
            obs = ObsTag(float(d['fx']), float(d['fy']), float(d['dth']))
        except (ValueError, KeyError):
            return
        if self.cfg.montaje != self.montaje_lanzado:
            obs = remontar(obs, self.montaje_lanzado, self.cfg.montaje)
        with self.lock:
            self.piloto.muestra_tag(time.monotonic(), int(d['dock']), obs)

    def _texto_video(self):
        p = self.piloto
        cr = p.crono.tiempo(time.monotonic())
        m, s = int(cr // 60), cr - 60 * int(cr // 60)
        v = p.crono.vuelta.numero if p.crono.vuelta else 0
        return [f'eq{self.cfg.equipo:02d}  Vuelta {min(v, self.cfg.vueltas)}/{self.cfg.vueltas}  {m:02d}:{s:04.1f}',
                f'{p.estado} E{p.estacion}  pieza {p.pieza or "-"}  cd {p.esc.cd:.3f} ca {p.esc.ca:.3f}',
                time.strftime('%H:%M:%S')]

    # ------------------------------------------------------------------ wheel_params en vivo
    def _iniciar_servicios_rueda(self):
        try:
            from rcl_interfaces.srv import GetParameters, SetParameters
            self._cli_set = self.create_client(SetParameters, '/odom_corrector/set_parameters')
            self._cli_get = self.create_client(GetParameters, '/odom_corrector/get_parameters')
        except Exception as e:  # noqa: BLE001  (rclpy de pruebas sin servicios)
            self.get_logger().warn(f'sin cliente de parámetros de odom_corrector: {e}')

    def _servicios_rueda(self):
        """Corre en el ejecutor de ROS: manda el cambio pedido por el tablero y, al arrancar,
        pregunta a odom_corrector con qué r y b está corriendo."""
        if self._cli_set is None:
            return
        pedida = self._rueda_pedida
        if pedida is not None:
            if not self._cli_set.service_is_ready():
                if time.monotonic() - pedida[2] > 2.0:
                    self._rueda_pedida = None
                    self._rueda_respuesta = (False, 'odom_corrector no responde: se aplica al relanzar')
                    self._ev_rueda.set()
                return
            self._rueda_pedida = None
            from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
            from rcl_interfaces.srv import SetParameters
            req = SetParameters.Request()
            for nombre, valor in (('wheel_radius', pedida[0]), ('wheel_separation', pedida[1])):
                req.parameters.append(Parameter(name=nombre, value=ParameterValue(
                    type=ParameterType.PARAMETER_DOUBLE, double_value=float(valor))))
            fut = self._cli_set.call_async(req)

            def listo(f, r=pedida[0], b=pedida[1]):
                try:
                    res = f.result().results
                    ok = all(x.successful for x in res)
                    msg = 'aplicado en vivo en /odom_corrector' if ok else \
                        f"odom_corrector lo rechazó: {'; '.join(x.reason for x in res if not x.successful)}"
                except Exception as e:  # noqa: BLE001
                    ok, msg = False, f'odom_corrector: {e}'
                if ok:
                    v = dict(self.rueda_vivo or {})
                    v.update(r=r, b=b, t=time.strftime('%H:%M:%S'), ok=True)
                    self.rueda_vivo = v
                self._rueda_respuesta = (ok, msg)
                self._ev_rueda.set()
            fut.add_done_callback(listo)
            return
        if (self.rueda_vivo is None and self._n_consultas_rueda < 20
                and time.monotonic() - self._t_consulta_rueda > 2.0 and self._cli_get.service_is_ready()):
            self._t_consulta_rueda = time.monotonic()
            self._n_consultas_rueda += 1
            from rcl_interfaces.srv import GetParameters
            nombres = ['wheel_radius', 'wheel_separation', 'firmware_wheel_radius', 'firmware_wheel_separation']
            fut = self._cli_get.call_async(GetParameters.Request(names=nombres))

            def leido(f):
                try:
                    vals = [x.double_value for x in f.result().values]
                    if len(vals) == 4 and all(v > 0 for v in vals):
                        self.rueda_vivo = {'r': vals[0], 'b': vals[1], 'r0': vals[2], 'b0': vals[3],
                                           't': time.strftime('%H:%M:%S'), 'ok': True, 'leido': True}
                except Exception:  # noqa: BLE001
                    pass
            fut.add_done_callback(leido)

    def _aplicar_rueda(self, r, b):
        """Desde el hilo del tablero: pide el cambio y espera la respuesta (hasta 3 s)."""
        if self._cli_set is None:
            return False, 'sin servicio de parámetros: se aplica al relanzar odom_corrector'
        self._ev_rueda.clear()
        self._rueda_respuesta = (False, 'sin respuesta de odom_corrector: se aplica al relanzar')
        self._rueda_pedida = (float(r), float(b), time.monotonic())
        self._ev_rueda.wait(3.0)
        return self._rueda_respuesta

    # ------------------------------------------------------------------ MQTT
    def _iniciar_mqtt(self):
        r = self.cfg.red
        eq = self.cfg.equipo
        if not r.broker:
            self.get_logger().warn('sin broker configurado: MQTT apagado')
            return
        self.mqtt = ClienteMQTT(
            r.broker, r.puerto, client_id=f'carrito{eq:02d}', usuario=self.cfg.usuario_mqtt,
            clave=os.environ.get('GRANPRIX_MQTT_CLAVE'), keepalive=5,
            will=(C.t_carrito(eq, 'estado'), C.estado_carrito(0, eq, False), 1, True),
            al_mensaje=self._mqtt_msg, al_conectar=self._mqtt_conectado,
            timeout_enlace=r.timeout_enlace_s, intervalo_ping=r.intervalo_ping_s,
            registro=self.registro.mensaje, log=self.get_logger().info)
        for t, q in C.suscripciones(eq):
            self.mqtt.suscribir(t, q)
        self.mqtt.iniciar()

    def _mqtt_conectado(self):
        self.mqtt.publicar(C.t_carrito(self.cfg.equipo, 'estado'),
                           C.estado_carrito(time.time(), self.cfg.equipo, True), 1, True)

    def _mqtt_msg(self, topico, datos, retain):
        with self.lock:
            self.piloto.mqtt_entrante(topico, C.leer_json(datos))

    def _enlace(self):
        """Latido para guardia_cmd: False (y la guardia frena) si el vigilante está activo, la
        carrera corre y el broker no responde hace más de 1,5 s. En ESPERA/FIN siempre True:
        el pad sirve para ubicar el carrito aunque no haya broker."""
        lat = self.mqtt.latencia if self.mqtt is not None else None
        enlace = bool(self.mqtt.enlace) if self.mqtt is not None else False
        with self.lock:
            self.piloto.set_enlace(enlace, lat)
            ok = enlace or not self.piloto.vigilante_activo() or self.piloto.estado in (ESPERA, FIN)
        self.pub_enlace.publish(Bool(data=bool(ok)))

    # ------------------------------------------------------------------ NTP
    def _iniciar_ntp(self):
        r = self.cfg.red
        self.ntp = {'servidor': r.ntp, 'estado': 'midiendo' if r.ntp else 'apagado', 'desfase_ms': None,
                    'rtt_ms': None, 'max_ms': float(r.ntp_max_ms), 't': None, 'error': ''}
        self._ntp_ya = threading.Event()
        if r.ntp:
            threading.Thread(target=self._bucle_ntp, name='ntp', daemon=True).start()

    def _bucle_ntp(self):
        from capytown_esan.nucleo.sntp import desfase
        r = self.cfg.red
        previo = None
        while rclpy.ok():
            try:
                d, rt = desfase(r.ntp, timeout=1.0)
                ms = d * 1000.0
                estado = 'ok' if abs(ms) <= float(r.ntp_max_ms) else 'alerta'
                self.ntp.update(estado=estado, desfase_ms=round(ms, 1), rtt_ms=round(rt * 1000.0, 1),
                                t=time.monotonic(), error='')
            except (OSError, ValueError) as e:
                estado = 'sin_respuesta'
                self.ntp.update(estado=estado, t=time.monotonic(), error=str(e))
            if estado != previo:
                if estado == 'ok':
                    txt, nivel = f"NTP sincronizado · desviación {abs(self.ntp['desfase_ms']):.0f} ms", 'info'
                elif estado == 'alerta':
                    txt, nivel = (f"NTP: desfase {abs(self.ntp['desfase_ms']):.0f} ms > {r.ntp_max_ms:g} ms "
                                  "(sincronicen con chrony antes de la tanda)", 'aviso')
                else:
                    txt, nivel = f"NTP {r.ntp} sin respuesta", 'aviso'
                with self.lock:
                    self.piloto.evento(txt, nivel, 'seguridad' if estado != 'ok' else 'sistema')
                previo = estado
            self._ntp_ya.wait(max(2.0, float(r.ntp_periodo_s)))
            self._ntp_ya.clear()

    # ------------------------------------------------------------------ sensores
    def _odom(self, m):
        p = m.pose.pose
        with self.lock:
            self.piloto.actualizar_odom(time.monotonic(), p.position.x, p.position.y,
                                        yaw_de_quat(p.orientation), m.twist.twist.linear.x,
                                        m.twist.twist.angular.z)

    def _imu(self, m):
        t = time.monotonic()
        gz = m.angular_velocity.z
        quieto = abs(self.piloto.w_med) < 0.01 and abs(self.piloto.v_med) < 0.005
        if quieto and not self.piloto.ej.ocupado:
            self.imu_n_bias = min(self.imu_n_bias + 1, 500)
            self.imu_bias += (gz - self.imu_bias) / self.imu_n_bias
        if self.imu_t is not None and 0.0 < t - self.imu_t < 0.5:
            self.imu_yaw += (gz - self.imu_bias) * (t - self.imu_t)
        self.imu_t = t
        a, w = m.linear_acceleration, m.angular_velocity
        with self.lock:
            self.piloto.actualizar_imu(t, a.x, a.y, a.z, w.x, w.y, w.z, self.imu_yaw)

    def _bateria(self, m):
        v = m.voltage if hasattr(m, 'voltage') else float(m.data)
        v = a_voltios(float(v))
        with self.lock:
            self.piloto.actualizar_bateria(v)

    def _guardia(self, m):
        try:
            self.guardia_estado = json.loads(m.data)
            self.t_guardia = time.monotonic()
        except ValueError:
            pass

    def _lento(self):
        if self.sub_bat is None:
            tipos = dict(self.get_topic_names_and_types())
            for nombre in ('/battery', '/battery_state', '/voltage'):
                if nombre == '/battery_state':
                    continue  # lo publicamos nosotros
                for tipo in tipos.get(nombre, []):
                    if tipo in TIPOS_BATERIA:
                        mod, cls = TIPOS_BATERIA[tipo]
                        msg_t = getattr(importlib.import_module(mod), cls)
                        self.sub_bat = self.create_subscription(msg_t, nombre, self._bateria, 10)
                        self.get_logger().info(f'batería: {nombre} ({tipo})')
                        break
                if self.sub_bat is not None:
                    break
        with self.lock:
            ini, espera = self.piloto.estacion_inicial, self.piloto.estado == ESPERA
            sentido = self.cfg.sentido
        if espera:
            self.pub_ini.publish(Int32(data=int(ini)))
            self.pub_sentido.publish(String(data=str(sentido)))
        b = self.piloto.bateria
        if b is not None:
            msg = BatteryState()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.voltage = float(b)
            msg.present = True
            self.pub_bat.publish(msg)
        self._servos()

    def _servos(self):
        cc = self.cfg.camara
        for nombre, valor in (('/servo_s1', cc.servo_s1), ('/servo_s2', cc.servo_s2)):
            if valor is None or self.servos_pub.get(nombre, (None, 0))[1] >= 3:
                continue
            pub, n = self.servos_pub.get(nombre, (None, 0))
            if pub is None:
                tipos = dict(self.get_topic_names_and_types()).get(nombre, [])
                if not tipos:
                    continue
                mod, cls = tipos[0].replace('/msg/', '.msg/').split('/')
                msg_t = getattr(importlib.import_module(mod), cls)
                pub = self.create_publisher(msg_t, nombre, 10)
                self.servos_pub[nombre] = (pub, 0)
            msg_t = pub.msg_type
            m = msg_t()
            m.data = type(m.data)(valor)
            pub.publish(m)
            self.servos_pub[nombre] = (pub, n + 1)
            if n == 0:
                self.get_logger().info(f'cámara: {nombre} = {valor}')

    # ------------------------------------------------------------------ ciclo
    def _ciclo(self):
        t = time.monotonic()
        with self.lock:
            v, w = self.piloto.paso(t)
            estado = self.piloto.estado
            teleop = self.piloto.pausas['teleop']
            parado = self.piloto.pausas['estop'] or self.piloto.pausas['roja']
            ensayo = self.piloto.ensayo is not None and self.piloto.ensayo.activo
        if estado not in (ESPERA, FIN) or ensayo:   # el ensayo de calibración mueve en ESPERA
            tw = Twist()
            tw.linear.x = float(v)
            tw.angular.z = float(w)
            self.pub_auto.publish(tw)
            self.t_fin_publicar = None
        else:  # al terminar la carrera o un ensayo: 1 s de ceros y se calla
            if self.t_fin_publicar is None:
                self.t_fin_publicar = t
            if t - self.t_fin_publicar < 1.0:
                self.pub_auto.publish(Twist())
        if teleop:
            vv, ww, tt = self.teleop_cmd
            tw = Twist()
            if t - tt < 0.3 and not parado:
                tw.linear.x, tw.angular.z = float(vv), float(ww)
            self.pub_tele.publish(tw)

    def _tf(self):
        with self.lock:
            mo = self.map_odom if self.map_odom is not None else self.piloto.map_odom
        t = TransformStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id = 'map'
        t.child_frame_id = 'odom'
        t.transform.translation.x = float(mo.x)
        t.transform.translation.y = float(mo.y)
        qx, qy, qz, qw = quat_de_yaw(mo.th)
        t.transform.rotation.x, t.transform.rotation.y = qx, qy
        t.transform.rotation.z, t.transform.rotation.w = qz, qw
        self.tf.sendTransform(t)

    def _estado_ros(self):
        with self.lock:
            p = self.piloto
            d = {'estado': p.estado, 'sub': p.sub, 'vuelta': p.crono.vuelta.numero if p.crono.vuelta else 0,
                 'estacion': p.estacion, 'pieza': p.pieza, 'cd': round(p.esc.cd, 4),
                 'ca': round(p.esc.ca, 4), 'intervenciones': p.interv.total, 'falla': p.falla,
                 'pose': p.pose_creida().como_dict(), 'bandera': p.bandera()}
        self.pub_estado.publish(String(data=json.dumps(d)))

    # ------------------------------------------------------------------ evidencia
    def iniciar_evidencia(self, pared):
        carpeta = self.registro.iniciar(pared, self.cfg.crudo)
        pred = self.cfg.registro.prediccion
        if pred and os.path.exists(pred):
            try:
                import shutil
                shutil.copy2(pred, os.path.join(carpeta, 'prediccion.json'))
            except OSError as e:
                self.get_logger().warn(f'no se pudo copiar {pred}: {e}')
        if self.cfg.registro.bag:
            ruta = os.path.join(carpeta, 'bags', 'tanda')
            cmd = ['ros2', 'bag', 'record', '-s', 'sqlite3', '-o', ruta] + list(self.cfg.registro.topicos_bag)
            try:
                self.bag = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            start_new_session=True)
                self.get_logger().info(f'bag: {ruta}')
            except OSError as e:
                self.get_logger().error(f'no se pudo lanzar ros2 bag record: {e}')

    def video_vuelta(self, n):
        if self.camara is not None and self.cfg.registro.video and self.registro.carpeta:
            self.camara.grabar(os.path.join(self.registro.carpeta, 'videos', f'lap{n:02d}'))

    def terminar_evidencia(self):
        if self.camara is not None:
            self.camara.parar_grabacion()
        if self.bag is not None and self.bag.poll() is None:
            try:
                os.killpg(os.getpgid(self.bag.pid), signal.SIGINT)
                self.bag.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.bag.kill()
        self.bag = None
        p = self.piloto
        self.registro.resumen({
            'equipo': self.cfg.equipo, 'estrategia': self.cfg.estrategia, 'motivo_fin': p.motivo_fin,
            'vueltas': [{'numero': v.numero, 'tiempo': v.tiempo, 'sectores': v.sectores,
                         'valida': v.valida, 'limpia': v.limpia, 'intervenciones': v.intervenciones}
                        for v in p.crono.cerradas()],
            'intervenciones': p.interv.total, 'reintentos': sum(x.reintentos for x in p.pits),
            'cd_final': p.esc.cd, 'ca_final': p.esc.ca, 'escalas': p.esc.historia,
        })
        self.registro.cerrar()
        self.get_logger().info(f'evidencia cerrada en {self.registro.carpeta}')

    # ------------------------------------------------------------------ tablero
    def _video_permitido(self):
        """Video en vivo solo con el turno del equipo (Race Control en carrera; el switch
        «Turno del equipo activo» del tablero en ensayo)."""
        if self.camara is None:
            return False
        if self.cfg.tablero.video_solo_con_turno:
            return self.piloto.turno_efectivo()
        return True

    def _estado_tablero(self):
        with self.lock:
            d = self.piloto.tablero()
        cam = self.camara.estado() if self.camara else None
        g = self.guardia_estado if time.monotonic() - self.t_guardia < 2.0 else {}
        d['sistema'] = {
            'camara': (f"cámara {cam['fps']} fps · {cam['detector']}" + (f" · {cam['error']}" if cam['error'] else ''))
            if cam else f'cámara: {self.cfg.camara.backend}',
            'guardia': f"guardia: {g.get('motivo', 'SIN GUARDIA')}",
            'bag': 'bag grabando' if self.bag is not None and self.bag.poll() is None else '',
            'mqtt': (f"MQTT {'ok' if self.mqtt.enlace else 'CAÍDO'} {self.cfg.red.broker}"
                     if self.mqtt else 'MQTT apagado'),
        }
        d['video_ok'] = self._video_permitido()
        d['video_motivo'] = (f'sin cámara (backend {self.cfg.camara.backend})' if self.camara is None
                             else 'video en vivo solo con el turno')
        d['evidencia'] = self.registro.carpeta
        d.update(self._estado_sistema(cam))
        return d

    def _estado_sistema(self, cam):
        r, cc = self.cfg.red, self.cfg.camara
        if self.mqtt is None:
            mq = {'estado': 'apagado', 'enlace': False, 'latencia_ms': None, 'edad_rx_s': None}
        else:
            edad = self.mqtt.edad_rx
            lat = self.mqtt.latencia
            if not self.mqtt.enlace:
                est = 'caido'
            elif (lat is not None and lat > 0.25) or (edad is not None and edad > 0.8):
                est = 'lento'
            else:
                est = 'ok'
            mq = {'estado': est, 'enlace': bool(self.mqtt.enlace),
                  'latencia_ms': None if lat is None else round(lat * 1000.0, 1),
                  'edad_rx_s': None if edad is None else round(edad, 2),
                  'reconexiones': self.mqtt.reconexiones, 'error': self.mqtt.ultimo_error}
        mq.update({'broker': f'{r.broker}:{r.puerto}', 'timeout_s': float(r.timeout_enlace_s),
                   'vigilante': self.piloto.vigilante_activo()})
        bag_ok = self.bag is not None and self.bag.poll() is None
        grab = cam.get('grabando') if cam else None
        csvs = self.registro.csv_abiertos
        carpeta = self.registro.carpeta
        return {
            'version': VERSION, 'paquete': 'capytown_esan',
            'ros_domain_id': os.environ.get('ROS_DOMAIN_ID', '?'),
            'mqtt': mq, 'ntp': dict(self.ntp),
            'camara': {'disponible': self.camara is not None, 'backend': cc.backend,
                       'ancho': int(cc.ancho), 'alto': int(cc.alto), 'fps': float(cc.fps),
                       'fps_medido': cam['fps'] if cam else None,
                       'detector': cam['detector'] if cam else None,
                       'error': cam['error'] if cam else '', 'familia': cc.familia,
                       'tag_mm': round(float(cc.tag_tamano_m) * 1000.0, 1)},
            'evidencia_estado': {
                'carpeta': carpeta,
                'video': {'activo': bool(grab), 'archivo': os.path.basename(grab) if grab else None,
                          'habilitado': bool(self.cfg.registro.video) and self.camara is not None},
                'bag': {'activo': bag_ok, 'formato': 'sqlite3', 'habilitado': bool(self.cfg.registro.bag),
                        'ruta': os.path.join(carpeta, 'bags', 'tanda') if carpeta else None},
                'csv': {'activos': len(csvs), 'total': len(ESQUEMAS), 'nombres': csvs},
                'prediccion': PRED.estado(self.cfg.registro.prediccion),
            },
        }

    def _accion(self, nombre, datos):
        if nombre == 'ntp_medir':
            self._ntp_ya.set()
            return True, 'midiendo NTP'
        with self.lock:
            ok, msg = self.piloto.accion(nombre, **(datos or {}))
        if ok and nombre == 'recargar_docks' and self.camara is not None:
            self.camara.tag_a_dock = {d.tag_id: d.numero for d in self.cfg.docks.values()}
        return ok, msg

    def _teleop(self, v, w):
        """Pad del tablero: solo fuera de la carrera autónoma (ESPERA, FIN, FALLA o en espera)."""
        with self.lock:
            ok, msg = self.piloto.teleop_permitido()
            if not ok:
                return False, msg
            self.piloto.teleop_activar()
        m = self.cfg.movimiento
        self.teleop_cmd = (max(-m.max_lineal, min(m.max_lineal, v)),
                           max(-m.max_angular, min(m.max_angular, w)), time.monotonic())
        return True, 'ok'

    def cerrar(self):
        with self.lock:
            if self.piloto.registrando:
                self.piloto._fin(time.monotonic(), 'nodo detenido')
        try:
            self.pub_auto.publish(Twist())
        except Exception:  # noqa: BLE001
            pass
        if self.camara:
            self.camara.detener()
        if self.calib.captura is not None:
            self.calib.captura.detener()
        if self.mqtt:
            self.mqtt.detener()
        self.tablero.detener()


def main():
    rclpy.init()
    n = Carrito()
    try:
        rclpy.spin(n)
    except KeyboardInterrupt:
        pass
    finally:
        n.cerrar()
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
