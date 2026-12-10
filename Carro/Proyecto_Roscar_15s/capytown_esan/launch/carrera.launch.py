#!/usr/bin/env python3
"""Carrera en el robot: odom_corrector + guardia_cmd + carrito (piloto, cámara, MQTT, web).

    ros2 launch capytown_esan carrera.launch.py
    ros2 launch capytown_esan carrera.launch.py modo:=carrera equipo:=10 broker:=192.168.50.10
    ros2 launch capytown_esan carrera.launch.py estaciones:=local broker:=127.0.0.1   # sin brazos
    ros2 launch capytown_esan carrera.launch.py estaciones:=temporizador              # JetCobot autónomo

El agente micro-ROS ya corre en su contenedor. Tablero: http://<IP del carrito>:8080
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
    args = [
        DeclareLaunchArgument('wheel_params', default_value=wheel),
        DeclareLaunchArgument('config', default_value=carrera),
        DeclareLaunchArgument('equipo', default_value='0', description='0 = el de carrera.yaml; yaml en los demás = usar carrera.yaml'),
        DeclareLaunchArgument('modo', default_value='yaml', description='ensayo | carrera'),
        DeclareLaunchArgument('estrategia', default_value='yaml', description='recal | reset | abierta'),
        DeclareLaunchArgument('broker', default_value='yaml'),
        DeclareLaunchArgument('estaciones', default_value='yaml', description='mqtt | temporizador | local'),
        DeclareLaunchArgument('backend_camara', default_value='yaml', description='camara | ros | ninguno'),
        DeclareLaunchArgument('requiere_enlace', default_value='true',
                              description='la guardia frena si el carrito no avisa que hay enlace'),
    ]
    c = LaunchConfiguration
    return LaunchDescription(args + [
        Node(package='capytown_esan', executable='odom_corrector', name='odom_corrector',
             output='screen', parameters=[c('wheel_params')]),
        Node(package='capytown_esan', executable='guardia_cmd', name='guardia_cmd', output='screen',
             parameters=[{'requiere_enlace': c('requiere_enlace')}]),
        Node(package='capytown_esan', executable='carrito', name='carrito', output='screen',
             parameters=[{'config': c('config'), 'equipo': c('equipo'), 'modo': c('modo'),
                          'estrategia': c('estrategia'), 'broker': c('broker'),
                          'estaciones': c('estaciones'), 'backend_camara': c('backend_camara'),
                          'wheel_params': c('wheel_params')}]),
    ])
