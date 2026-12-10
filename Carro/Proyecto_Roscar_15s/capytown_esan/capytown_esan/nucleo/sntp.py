"""Consulta SNTP para medir el desfase del reloj contra el NTP de Race Control.

El reto pide sincronizar con el NTP de Race Control antes de cada tanda, con error
máximo de 50 ms. Esto solo mide (no cambia la hora del sistema): la sincronización real
la hace chrony/timesyncd en el Pi, fuera del contenedor.
"""
from __future__ import annotations

import socket
import struct
import time

_DELTA_1900 = 2208988800


def desfase(servidor: str, puerto: int = 123, timeout: float = 1.5):
    """(desfase_s, ida_y_vuelta_s): desfase > 0 si el reloj local va atrasado."""
    pkt = bytearray(48)
    pkt[0] = 0x23  # LI=0, VN=4, modo cliente
    t1 = time.time()
    entero = int(t1 + _DELTA_1900)
    frac = int((t1 % 1) * 2 ** 32)
    pkt[40:48] = struct.pack("!II", entero, frac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(bytes(pkt), (servidor, puerto))
        datos, _ = s.recvfrom(512)
    t4 = time.time()
    if len(datos) < 48:
        raise OSError("respuesta NTP corta")

    def ts(o):
        a, b = struct.unpack("!II", datos[o:o + 8])
        return a - _DELTA_1900 + b / 2 ** 32
    t2, t3 = ts(32), ts(40)
    return ((t2 - t1) + (t3 - t4)) / 2.0, (t4 - t1) - (t3 - t2)
