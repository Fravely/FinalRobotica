#!/usr/bin/env python3
"""Robot simulado para ensayar la carrera completa en cualquier PC con ROS 2 Humble.

Hace de placa del Yahboom: escucha /cmd_vel y publica /odom_raw (como el firmware, con
r0 y b0), /imu y /battery. Hace de cámara: publica /tag/sim con lo que vería del tag del
dock más cercano (el nodo carrito lo lee con camara.backend = sim). Publica /odom_true
con la pose real en `map` para comparar.

    ros2 launch capytown_esan carrera_sim.launch.py      (lo lanza junto con todo)

Parámetros de la "verdad": kd, ka (escala real/odometría), sdd, sth, sdh, tag_ang,
tag_pos, cam_yaw_deg (cámara girada que el software no conoce). Ver nucleo/simulacion.py.

Arranca en la estación inicial de carrera.yaml y, si el tablero la cambia antes de iniciar
(/granprix/estacion_inicial), se reubica en esa cruz siempre que esté quieto. Lo mismo con el
sentido (/granprix/sentido): la pista simulada se refleja como la del carrito (config.py), así
el robot simulado "está" en una pista horaria o antihoraria.
"""
import json
import math
import random

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu
from std_msgs.msg import Float32, Int32, String

from capytown_esan.nucleo import config as CF
from capytown_esan.nucleo.geometria import Pose2D, quat_de_yaw, wrap
from capytown_esan.nucleo.simulacion import Mundo, VERDAD


class RobotSimulado(Node):
    def __init__(self):
        super().__init__('robot_simulado')
        self.declare_parameter('config', '')
        self.declare_parameter('semilla', 1)
        self.declare_parameter('wheel_radius', 0.0325)
        self.declare_parameter('wheel_separation', 0.24)
        self.declare_parameter('firmware_wheel_radius', 0.0325)
        self.declare_parameter('firmware_wheel_separation', 0.24)
        for k, v in VERDAD.items():
            self.declare_parameter(k, float(v))
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        cfg, _ = CF.cargar(g('config') or None, entorno=False)
        self.cfg = cfg
        verdad = {k: float(g(k)) for k in VERDAD}
        self.verdad = verdad
        self.rng = random.Random(int(g('semilla')))
        self.dock_inicial = int(cfg.estacion_inicial)
        self.mundo = Mundo.en_dock(cfg.docks[self.dock_inicial], verdad, self.rng)
        # /odom = /odom_raw * k (lo hace odom_corrector); aquí se deshace para que /odom
        # quede igual a la odometría del modelo
        r, b = float(g('wheel_radius')), float(g('wheel_separation'))
        r0, b0 = float(g('firmware_wheel_radius')), float(g('firmware_wheel_separation'))
        self.k_lin = r / r0
        self.k_ang = (r / r0) * (b0 / b)
        self.raw = Pose2D()
        self.cmd = (0.0, 0.0)
        self.t_cmd = self.get_clock().now()
        self.bat = 8.2
        self.n = 0
        self.pub_raw = self.create_publisher(Odometry, '/odom_raw', 20)
        self.pub_true = self.create_publisher(Odometry, '/odom_true', 20)
        self.pub_imu = self.create_publisher(Imu, '/imu', 20)
        self.pub_bat = self.create_publisher(Float32, '/battery', 10)
        self.pub_tag = self.create_publisher(String, '/tag/sim', 20)
        self.create_subscription(Twist, '/cmd_vel', self._cmd, 10)
        self.create_subscription(Int32, '/granprix/estacion_inicial', self._estacion_inicial, 10)
        self.create_subscription(String, '/granprix/sentido', self._sentido, 10)
        self.dt = 0.02
        self.create_timer(self.dt, self._paso)
        self.get_logger().info(
            f'robot simulado: kd={verdad["kd"]} ka={verdad["ka"]} tag_ang={verdad["tag_ang"]}° '
            f'cam_yaw={verdad["cam_yaw_deg"]}° · arranca en E{self.dock_inicial}')

    def _estacion_inicial(self, m):
        n = int(m.data)
        quieto = abs(self.cmd[0]) < 1e-6 and abs(self.cmd[1]) < 1e-6 and abs(self.mundo.vr) < 1e-3
        if n == self.dock_inicial or n not in self.cfg.docks or not quieto:
            return
        self.dock_inicial = n
        # la odometría sigue donde estaba (es relativa); solo cambia la pose real
        self.mundo = Mundo.en_dock(self.cfg.docks[n], self.verdad, self.rng)
        self.get_logger().info(f'robot simulado reubicado en la cruz de E{n}')

    def _sentido(self, m):
        s = str(m.data).strip().lower()
        quieto = abs(self.cmd[0]) < 1e-6 and abs(self.cmd[1]) < 1e-6 and abs(self.mundo.vr) < 1e-3
        if s == self.cfg.sentido or s not in CF.SENTIDOS or not quieto:
            return
        self.cfg.sentido = s
        self.cfg.docks = CF.docks_con_sentido(self.cfg.docks_base, s)
        self.mundo = Mundo.en_dock(self.cfg.docks[self.dock_inicial], self.verdad, self.rng)
        self.get_logger().info(f'robot simulado: pista {s}, reubicado en la cruz de E{self.dock_inicial}')

    def _cmd(self, m):
        self.cmd = (float(m.linear.x), float(m.angular.z))
        self.t_cmd = self.get_clock().now()

    def _odom(self, pub, pose, frame, v, w):
        o = Odometry()
        o.header.stamp = self.get_clock().now().to_msg()
        o.header.frame_id = frame
        o.child_frame_id = 'base_footprint'
        o.pose.pose.position.x = float(pose.x)
        o.pose.pose.position.y = float(pose.y)
        qx, qy, qz, qw = quat_de_yaw(pose.th)
        o.pose.pose.orientation.x, o.pose.pose.orientation.y = qx, qy
        o.pose.pose.orientation.z, o.pose.pose.orientation.w = qz, qw
        o.twist.twist.linear.x = float(v)
        o.twist.twist.angular.z = float(w)
        pub.publish(o)

    def _paso(self):
        self.n += 1
        v, w = self.cmd
        ds_o, dth_o = self.mundo.paso(self.dt, v, w)
        # el firmware no sabe de la corrección: publica raw = odom / k
        ds_r, dth_r = ds_o / self.k_lin, dth_o / self.k_ang
        r = self.raw
        thm = r.th + dth_r / 2
        self.raw = Pose2D(r.x + ds_r * math.cos(thm), r.y + ds_r * math.sin(thm), wrap(r.th + dth_r))
        if self.n % 4 == 0:  # ~12 Hz, como la placa real (~11 Hz)
            self._odom(self.pub_raw, self.raw, 'odom', self.mundo.vr / self.k_lin, self.mundo.wr / self.k_ang)
            self._odom(self.pub_true, self.mundo.real, 'map', self.mundo.vr, self.mundo.wr)
        if self.n % 2 == 0:  # 25 Hz
            m = Imu()
            m.header.stamp = self.get_clock().now().to_msg()
            m.header.frame_id = 'imu_link'
            m.angular_velocity.z = float(self.mundo.wr * self.mundo.v['ka'] + random.gauss(0, 0.002))
            m.linear_acceleration.z = 9.81
            self.pub_imu.publish(m)
        if self.n % 3 == 0:  # ~16 Hz de "cámara"
            for dock in self.cfg.docks.values():
                o = self.mundo.obs(dock)
                if o is not None:
                    self.pub_tag.publish(String(data=json.dumps(
                        {'dock': dock.numero, 'fx': o.fx, 'fy': o.fy, 'dth': o.dth})))
        if self.n % 50 == 0:
            self.bat = max(6.8, self.bat - 0.0005)
            self.pub_bat.publish(Float32(data=float(self.bat)))


def main():
    rclpy.init()
    n = RobotSimulado()
    try:
        rclpy.spin(n)
    except KeyboardInterrupt:
        pass
    finally:
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
