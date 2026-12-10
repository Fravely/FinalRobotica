#!/usr/bin/env python3
"""Panel de control del JetCobot para el GranPrix.

    python3 panel.py                 # robot real (en el Jetson)
    python3 panel.py --simulado      # sin robot: brazo, cámara y carro simulados
    python3 panel.py --puerto 8090   # otro puerto web

Al iniciar imprime el enlace del panel con su código de acceso. Ctrl+C detiene el brazo,
cierra el puerto serie y libera la cámara.
"""

from __future__ import annotations

import argparse
import signal
import socket
import sys
import threading
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from granprix_panel.app import App  # noqa: E402
from granprix_panel.configuracion import ErrorConfig  # noqa: E402
from granprix_panel.servidor import Servidor  # noqa: E402


def ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))   # no envía nada: solo elige la interfaz
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Panel de control del JetCobot (GranPrix)")
    p.add_argument("--simulado", action="store_true", help="sin robot ni cámara reales")
    p.add_argument("--config", help="carpeta de configuración (por defecto config/ o config_simulado/)")
    p.add_argument("--puerto", type=int, help="puerto web (por defecto 8080)")
    args = p.parse_args(argv)

    carpeta = Path(args.config) if args.config else AQUI / ("config_simulado" if args.simulado
                                                            else "config")
    try:
        app = App(carpeta, simulado=args.simulado)
    except ErrorConfig as error:
        print("ERROR de configuración: %s" % error)
        return 1
    cfg = app.archivos.panel["servidor"]
    try:
        servidor = Servidor(app, cfg["host"], args.puerto or int(cfg["puerto"]), AQUI / "web")
    except OSError as error:
        print("ERROR: no se pudo abrir el puerto web (%s). ¿Hay otro panel abierto?" % error)
        return 1
    app.iniciar()
    servidor.iniciar()
    enlace = "http://%s:%d/?t=%s" % (ip_local(), servidor.puerto, app.token)
    print("\n  Panel listo. Ábralo en el navegador:\n\n      %s\n" % enlace)
    print("  El código de acceso (t=%s) es necesario para mover el brazo.\n" % app.token)

    fin = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: fin.set())
    signal.signal(signal.SIGTERM, lambda *_: fin.set())
    fin.wait()
    print("\nCerrando: se detiene el brazo y se libera la cámara...")
    servidor.detener()
    app.detener()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
