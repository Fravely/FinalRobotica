#!/usr/bin/env python3
"""Estación de prueba por MQTT (tarea M1).

    python3 ejecutar_local.py --estacion 2 --broker 192.168.50.10 --turno 20
    python3 ejecutar_local.py --estacion 2 --broker localhost --turno 20 --brazo real

La clave del broker va en la variable GRANPRIX_MQTT_CLAVE. En el teclado: r = rearmar,
q = salir. --turno fija el turno inicial porque el Race Control actual no publica
granprix/estacion/<n>/turno; si llega ese mensaje, tiene prioridad.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time

import _rutas  # noqa: F401
from app_equipo.estrategia import Estrategia
from estacion_logica import EstacionLogica
from fabrica import cargar_config, crear_brazo, opciones_brazo


def topicos(n: int):
    base = "granprix/estacion/%d" % n
    return ["granprix/carrera/estado", "granprix/carrera/bandera",
            base + "/turno", base + "/solicitud", base + "/estado"]


def despachar(logica: EstacionLogica, topico: str, payload: bytes) -> None:
    logica.contacto_broker()
    canal = topico.rsplit("/", 1)[-1]
    if topico.startswith("granprix/estacion/") and canal == "estado":
        return  # eco propio: solo sirve para saber que el broker responde
    try:
        mensaje = json.loads(payload.decode("utf-8"))
        if not isinstance(mensaje, dict):
            raise ValueError("no es un objeto")
    except (UnicodeDecodeError, ValueError) as error:
        print("mensaje inválido en %s: %s" % (topico, error))
        return
    if topico == "granprix/carrera/estado":
        logica.al_estado_carrera(mensaje)
    elif topico == "granprix/carrera/bandera":
        logica.al_bandera(mensaje.get("bandera"))
    elif canal == "turno":
        logica.al_turno(mensaje)
    elif canal == "solicitud":
        logica.al_solicitud(mensaje)


def argumentos(argv=None):
    p = argparse.ArgumentParser(description="Estación de prueba por MQTT")
    opciones_brazo(p)
    p.add_argument("--broker", default=os.environ.get("GRANPRIX_BROKER", "localhost"))
    p.add_argument("--puerto", type=int, default=1883)
    p.add_argument("--usuario", help="por defecto estacionN")
    p.add_argument("--turno", type=int, help="turno inicial (número de equipo)")
    p.add_argument("--tiempo-max", type=float, default=13.0, help="segundos por cambio")
    return p.parse_args(argv)


def _leer_teclado(cola: "queue.Queue") -> None:
    for linea in sys.stdin:
        cola.put(("teclado", linea.strip().lower()))


def main(argv=None) -> None:
    args = argumentos(argv)
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        raise SystemExit("Falta paho-mqtt: pip install paho-mqtt") from None

    config = cargar_config(args)
    brazo = crear_brazo(args, config)
    estrategia = Estrategia(brazo, args.estacion, config)

    nombre = "estacion%d" % args.estacion
    if hasattr(mqtt, "CallbackAPIVersion"):  # paho 2.x
        cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=nombre)
    else:
        cliente = mqtt.Client(client_id=nombre)
    cliente.username_pw_set(args.usuario or nombre, os.environ.get("GRANPRIX_MQTT_CLAVE"))
    base = "granprix/estacion/%d/" % args.estacion

    def offline() -> str:
        return json.dumps({"v": 1, "ts": 0, "estado": "OFFLINE"})

    cliente.will_set(base + "estado", offline(), qos=1, retain=True)

    def publicar(canal: str, mensaje: dict, retener: bool) -> None:
        if canal == "estado" and not cliente.is_connected():
            return
        cliente.publish(base + canal, json.dumps(mensaje), qos=1, retain=retener)
        if canal == "resultado":
            print("resultado:", json.dumps(mensaje, ensure_ascii=False))

    logica = EstacionLogica(estrategia, brazo, publicar, turno=args.turno,
                            tiempo_max_s=args.tiempo_max)
    cola: "queue.Queue" = queue.Queue()

    def al_conectar(c, userdata, flags, rc):
        if rc == 0:
            c.subscribe([(t, 1) for t in topicos(args.estacion)])
            print("conectado al broker %s:%d" % (args.broker, args.puerto))
        else:
            print("el broker rechazó la conexión (código %s)" % rc)

    cliente.on_connect = al_conectar
    cliente.on_message = lambda c, u, m: cola.put((m.topic, m.payload))
    cliente.connect_async(args.broker, args.puerto, keepalive=5)
    cliente.loop_start()
    threading.Thread(target=_leer_teclado, args=(cola,), daemon=True).start()

    anterior = None
    try:
        while True:
            try:
                topico, dato = cola.get(timeout=0.05)
            except queue.Empty:
                pass
            else:
                if topico != "teclado":
                    despachar(logica, topico, dato)
                elif dato == "r":
                    print(logica.rearmar()[1])
                elif dato == "q":
                    break
            logica.tick()
            if logica.estado != anterior:
                anterior = logica.estado
                print("estado:", anterior)
    except KeyboardInterrupt:
        pass
    finally:
        logica.cerrar()
        brazo.congelar()
        if cliente.is_connected():
            cliente.publish(base + "estado", offline(), qos=1, retain=True)
            time.sleep(0.5)  # deja salir el último mensaje (vale para paho 1.x y 2.x)
        cliente.disconnect()
        cliente.loop_stop()


if __name__ == "__main__":
    main()
