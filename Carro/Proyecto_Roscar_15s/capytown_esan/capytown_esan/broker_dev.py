#!/usr/bin/env python3
"""Broker MQTT de desarrollo (para ensayar sin Race Control ni Mosquitto).

    ros2 run capytown_esan broker_dev                 # escucha en 0.0.0.0:1883
    python -m capytown_esan.broker_dev --puerto 1884  # en la laptop, sin ROS

No valida usuarios ni guarda nada. En la carrera se usa el Mosquitto de Race Control.
"""
import argparse
import asyncio

from capytown_esan.nucleo.broker_min import Broker


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--host', default='0.0.0.0')
    ap.add_argument('--puerto', type=int, default=1883)
    ap.add_argument('--silencio', action='store_true')
    a, _ = ap.parse_known_args()
    b = Broker(a.host, a.puerto, log=(lambda *x: None) if a.silencio else print)
    try:
        asyncio.run(b.servir())
    except KeyboardInterrupt:
        pass
    except OSError as e:
        raise SystemExit(f'no se pudo abrir {a.host}:{a.puerto}: {e} (¿ya hay un broker corriendo?)')


if __name__ == '__main__':
    main()
