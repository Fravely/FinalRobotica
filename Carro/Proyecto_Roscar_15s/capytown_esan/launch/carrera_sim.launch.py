#!/usr/bin/env python3
"""Ensayo completo sin hardware: robot_simulado + odom_corrector + guardia + carrito, con
cámara simulada. Para las estaciones, en otra terminal:

    ros2 run capytown_esan broker_dev
    ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 10 --race-control
    ros2 launch capytown_esan carrera_sim.launch.py
    (o, sin broker: ros2 launch capytown_esan carrera_sim.launch.py estaciones:=local)

Tablero en http://localhost:8080. Para probar robustez: kd:=1.03 cam_yaw_deg:=1.5 tag_ang:=3.0
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    share = get_package_share_directory('capytown_esan')
    wheel = os.path.join(share, 'config', 'wheel_params.yaml')
    carrera = os.path.join(share, 'config', 'carrera.yaml')
    c = LaunchConfiguration
    args = [DeclareLaunchArgument('wheel_params', default_value=wheel),
            DeclareLaunchArgument('config', default_value=carrera),
            DeclareLaunchArgument('broker', default_value='127.0.0.1'),
            DeclareLaunchArgument('estaciones', default_value='mqtt'),
            DeclareLaunchArgument('estrategia', default_value='yaml'),
            DeclareLaunchArgument('carpeta_evidencia', default_value='/tmp/capytown_evidencia'),
            DeclareLaunchArgument('semilla', default_value='1')]
    verdad = {'kd': '1.01', 'ka': '0.988', 'tag_ang': '2.0', 'cam_yaw_deg': '0.0'}
    for k, v in verdad.items():
        args.append(DeclareLaunchArgument(k, default_value=v))
    return LaunchDescription(args + [
        Node(package='capytown_esan', executable='robot_simulado', name='robot_simulado',
             output='screen',
             parameters=[c('wheel_params'), {'config': c('config'), 'semilla': c('semilla'),
                                             **{k: c(k) for k in verdad}}]),
        Node(package='capytown_esan', executable='odom_corrector', name='odom_corrector',
             output='screen', parameters=[c('wheel_params')]),
        Node(package='capytown_esan', executable='guardia_cmd', name='guardia_cmd', output='screen'),
        Node(package='capytown_esan', executable='carrito', name='carrito', output='screen',
             parameters=[{'config': c('config'), 'broker': c('broker'), 'estaciones': c('estaciones'),
                          'estrategia': c('estrategia'), 'backend_camara': 'sim',
                          'carpeta_evidencia': c('carpeta_evidencia'),
                          'wheel_params': c('wheel_params')}]),
    ])
