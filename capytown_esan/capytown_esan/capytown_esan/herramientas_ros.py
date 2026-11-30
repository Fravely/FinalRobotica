"""Nodo base de los ensayos (ensayo_giro, ensayo_recta): mueve el robot con el mismo
Ejecutor que usa la carrera, así lo que se mide es lo que pasará en la tanda.

Publica directo en /cmd_vel: no lancen carrera.launch.py al mismo tiempo, ni teleop_key.
"""
import csv
import math
import os
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu
from std_msgs.msg import Empty

from capytown_esan.nucleo import config as CF
from capytown_esan.nucleo.ejecutor import Ejecutor, Primitiva
from capytown_esan.nucleo.geometria import yaw_de_quat

COLUMNAS_M1 = ["tipo", "corrida", "cinta_o_transportador", "odom", "tag_dx_cm", "tag_dy_cm",
               "tag_dth_deg", "desvio_lateral", "notas"]


class NodoEnsayo(Node):
    def __init__(self, nombre, v=None, w=None, config=None):
        super().__init__(nombre)
        cfg, _ = CF.cargar(config, entorno=False)
        if v is not None:
            cfg.movimiento.v_lineal = float(v)
        if w is not None:
            cfg.movimiento.v_angular = float(w)
        self.cfg = cfg
        self.ej = Ejecutor(cfg.movimiento)
        self.pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.pub_reset = self.create_publisher(Empty, '/odom_reset', 10)
        self.create_subscription(Odometry, '/odom', self._odom, 20)
        self.create_subscription(Imu, '/imu', self._imu, qos_profile_sensor_data)
        self.odom = None
        self.imu_t = None
        self.imu_yaw = 0.0
        self.imu_bias = 0.0
        self.imu_muestras = []
        self.midiendo_bias = False

    def _odom(self, m):
        p = m.pose.pose
        self.odom = (p.position.x, p.position.y, yaw_de_quat(p.orientation))
        self.ej.actualizar_odom(time.monotonic(), *self.odom)

    def _imu(self, m):
        t = time.monotonic()
        gz = m.angular_velocity.z
        if self.midiendo_bias:
            self.imu_muestras.append(gz)
        if self.imu_t is not None and 0 < t - self.imu_t < 0.5:
            self.imu_yaw += (gz - self.imu_bias) * (t - self.imu_t)
        self.imu_t = t

    def esperar(self, seg):
        fin = time.monotonic() + seg
        while time.monotonic() < fin and rclpy.ok():
            rclpy.spin_once(self, timeout_sec=0.02)

    def esperar_odom(self, timeout=10.0) -> bool:
        fin = time.monotonic() + timeout
        while self.odom is None and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.1)
        return self.odom is not None

    def medir_bias_imu(self, seg=2.0):
        self.imu_muestras = []
        self.midiendo_bias = True
        self.esperar(seg)
        self.midiendo_bias = False
        if self.imu_muestras:
            self.imu_bias = sum(self.imu_muestras) / len(self.imu_muestras)
        self.imu_yaw = 0.0

    def frenar(self):
        for _ in range(10):
            self.pub.publish(Twist())
            self.esperar(0.03)

    def ejecutar(self, primitivas) -> list:
        """Corre las primitivas a 20 Hz. Devuelve el detalle (tipo, etiqueta, objetivo, logrado, timeout)."""
        self.ej.reiniciar_acumulados()
        self.ej.cargar(primitivas)
        while rclpy.ok() and self.ej.ocupado:
            v, w = self.ej.comando(time.monotonic())
            tw = Twist()
            tw.linear.x, tw.angular.z = float(v), float(w)
            self.pub.publish(tw)
            rclpy.spin_once(self, timeout_sec=0.05)
        self.frenar()
        self.esperar(0.8)  # que termine de frenar y llegue la odometría final
        return self.ej.acum.detalle


def leer_float(texto):
    while True:
        s = input(texto).strip().replace(',', '.')
        if s.lower() in ('', 'x', 'saltar'):
            return None
        try:
            return float(s)
        except ValueError:
            print('   escribe solo el número (o ENTER para no registrar esta corrida)')


def agregar_fila_m1(ruta, tipo, valores: dict, marca: str = '') -> int:
    """Escribe una corrida en mision1_medidas.csv. Si hay una fila de plantilla vacía del
    mismo tipo (y con `marca` en notas, por ejemplo 'M2b'), la llena; si no, agrega una.
    Devuelve el número de corrida."""
    filas = []
    if os.path.exists(ruta) and os.path.getsize(ruta) > 0:
        with open(ruta, newline='', encoding='utf-8') as f:
            filas = list(csv.DictReader(f))
    hueco = None
    for i, f in enumerate(filas):
        vacia = not (f.get('cinta_o_transportador') or '').strip()
        if f.get('tipo') == tipo and vacia and (not marca or marca in (f.get('notas') or '')):
            hueco = i
            break
    if hueco is not None:
        fila = filas[hueco]
        nota_vieja = (fila.get('notas') or '').replace('[PENDIENTE]', '').strip(' ·')
        fila.update({k: v for k, v in valores.items() if k != 'notas'})
        nota = valores.get('notas', '')
        fila['notas'] = ' · '.join(x for x in (nota_vieja, nota) if x)
        corrida = int(fila.get('corrida') or hueco + 1)
    else:
        corrida = 1 + sum(1 for f in filas if f.get('tipo') == tipo)
        fila = {c: '' for c in COLUMNAS_M1}
        fila.update(valores)
        fila['tipo'], fila['corrida'] = tipo, corrida
        filas.append(fila)
    with open(ruta, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS_M1, extrasaction='ignore')
        w.writeheader()
        for fi in filas:
            w.writerow(fi)
    return corrida


def grados(x):
    return math.degrees(x)


def nueva_primitiva(tipo, valor, etiqueta=''):
    return Primitiva(tipo, valor, etiqueta)
