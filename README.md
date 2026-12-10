# FinalRobotica

Repositorio del equipo para el proyecto de Robótica. Incluye dos componentes que trabajan en paralelo: el carrito Yahboom RosCar y el panel de control del brazo JetCobot para Gran Prix.

## Estructura

```text
Robótica/
├── Brazo/
│   └── panel_granprix/                 Panel web y lógica del JetCobot
└── Carro/
    └── Proyecto_Roscar_15s/
        └── capytown_esan/              Paquete ROS 2 del RosCar
```

Cada componente mantiene sus propias instrucciones detalladas:

- Brazo: [`Brazo/panel_granprix/LEEME.md`](Brazo/panel_granprix/LEEME.md)
- Carro: [`Carro/Proyecto_Roscar_15s/capytown_esan/README.md`](Carro/Proyecto_Roscar_15s/capytown_esan/README.md)

## Brazo JetCobot Gran Prix

El panel del brazo controla una cámara y el puerto serie del JetCobot desde un único proceso Python. Incluye modos manual y automático, detección por color, calibración de poses, registro de ciclos y una parada de emergencia desde la interfaz.

El entorno de trabajo actual del brazo usa ROS 2 Humble con `ROS_DOMAIN_ID=72`. La Jetson se alcanzó en la red local por `172.32.1.23`.

### Cargar el panel en la Jetson

Desde PowerShell:

```powershell
scp "C:\Users\Jesus\Downloads\panel_granprix_20261207_1822.tar" jetson@172.32.1.23:/home/jetson/
ssh jetson@172.32.1.23
```

Dentro de la Jetson:

```bash
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=72
mkdir -p ~/panel_granprix
tar -xf ~/panel_granprix_20261207_1822.tar -C ~/panel_granprix
cd ~/panel_granprix/panel_granprix
python3 panel.py
```

Antes de iniciar el panel, cerrar notebooks u otros programas que tengan abiertos la cámara o el puerto `/dev/ttyUSB0`. Para probar sin hardware:

```bash
python3 panel.py --simulado
```

Las pruebas del panel se ejecutan desde la misma carpeta:

```bash
python3 -m pytest tests
```

## Carrito RosCar

`capytown_esan` es un paquete ROS 2 Humble para el Yahboom MicroROS-Pi5. Contiene las herramientas de RC-0, la odometría corregida y los nodos de carrera Gran Prix, visión de tags, acople, evidencia y tablero local.

La instalación, compilación y ejecución en el RosCar están documentadas en el README del paquete. Como referencia, el entorno se inicia dentro de `ros2_dev`:

```bash
source /opt/ros/humble/setup.bash
source /root/yahboomcar_ws/install/setup.bash
export ROS_DOMAIN_ID=20
```

## Seguridad

- Supervisar físicamente cualquier movimiento del carrito o del brazo.
- Mantener accesible la parada física del equipo.
- No ejecutar dos procesos que controlen el mismo actuador o cámara.
- Confirmar los parámetros y el dominio ROS antes de iniciar una prueba.

## Estado del repositorio

El repositorio contiene código, configuraciones, pruebas y registros de los dos equipos. Los archivos generados durante pruebas reales deben revisarse antes de hacer `git add -A`, especialmente bags de ROS, videos, archivos TAR y respaldos grandes.
