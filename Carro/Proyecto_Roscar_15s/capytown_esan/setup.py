import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'capytown_esan'

setup(
    name=package_name,
    version='2.2.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', 'README.md']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
        (os.path.join('share', package_name, 'herramientas', 'mision1'), glob('herramientas/mision1/*')),
        (os.path.join('share', package_name, 'herramientas'), glob('herramientas/*.sh') + glob('herramientas/*.ps1')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Equipo CapyTown (Robótica ESAN 2026-II)',
    maintainer_email='profesor@esan.edu.pe',
    description='CapyTown para el GranPrix Delivery Semiautónomo: odometría, pits con AprilTag, '
                'recalibración, MQTT, tablero web y evidencia.',
    license='MIT',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            # RC-0 (sin cambios)
            'odom_corrector = capytown_esan.odom_corrector:main',
            'teleop_key = capytown_esan.teleop_key:main',
            'calibrate_beff = capytown_esan.calibrate_beff:main',
            'error_odom = capytown_esan.error_odom:main',
            'fake_robot = capytown_esan.fake_robot:main',
            'run_square = capytown_esan.run_square:main',
            # carrera
            'carrito = capytown_esan.carrito:main',
            'guardia_cmd = capytown_esan.guardia_cmd:main',
            'robot_simulado = capytown_esan.robot_simulado:main',
            # Misión 1 y calibración
            'ensayo_giro = capytown_esan.ensayo_giro:main',
            'ensayo_recta = capytown_esan.ensayo_recta:main',
            'medir_tag = capytown_esan.medir_tag:main',
            'calibrar_montaje = capytown_esan.calibrar_montaje:main',
            'calibrar_camara = capytown_esan.calibrar_camara:main',
            'diagnostico = capytown_esan.diagnostico:main',
            # sin brazos ni Race Control
            'broker_dev = capytown_esan.broker_dev:main',
            'estacion_simulada = capytown_esan.estacion_simulada:main',
            # después de la tanda
            'analizar_tanda = capytown_esan.analizar_tanda:main',
            # tablero sin ROS ni robot (para ensayar la interfaz en la laptop)
            'demo_tablero = capytown_esan.demo_tablero:main',
        ],
    },
)
