"""Operaciones del brazo con las poses enseñadas: ir a una pose, tomar y dejar un cubo.

Secuencias como en Logística 2 (abrir pinza → bajar → cerrar → subir), con dos cambios:
la bajada y la subida son tramos rectos cortos sobre el punto (send_coords en modo
lineal) y, entre zonas, el brazo pasa por la pose de observación, que está en alto.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from .brazo import BrazoJetCobot, ErrorAlcance, ErrorBrazo
from .configuracion import POSES, Archivos

# Poses de referencia de los archivos del equipo (se pueden visitar desde el panel).
REFERENCIAS: Dict[str, List[float]] = {
    # ctrl_poses.ipynb (Yahboom)
    "yahboom_1": [-2.72, 49.39, -128.67, 76.72, 3.16, -44.2],
    "yahboom_2": [-84.63, -85.78, -0.61, 93.07, 86.22, -44.2],
    "yahboom_3": [93.69, -85.78, -0.61, 85.78, -86.13, -44.29],
    "yahboom_4": [0.26, -40.42, -50.62, 92.98, -0.79, -44.2],
    "yahboom_5": [0.35, 63.1, -143.26, 73.82, 10.81, -44.73],
    "yahboom_6": [0.0, 15.0, -135.0, 123.0, 25.0, -45.0],
    "yahboom_7": [0.43, -0.96, -3.69, 88.76, 10.81, -47.63],
    "yahboom_8": [97.55, 59.85, -130.25, 70.22, -88.5, -42.01],
    "yahboom_9": [0.43, 89.0, -93.95, -36.73, 10.45, -46.23],
    "yahboom_10": [108.19, -92.1, 125.85, -79.71, 9.74, -43.95],
    # Logística 2 (config/poses.json)
    "l2_escaneo": [25.0, 8.0, -38.0, -49.0, -1.0, -34.0],
    "l2_deposito": [105.0, -126.0, 144.0, -98.0, 2.0, -30.0],
    "l2_superior_izquierda": [30.0, -117.0, 85.0, -46.0, 3.0, -27.0],
    "l2_superior_derecha": [2.0, -118.0, 85.0, -46.0, 3.0, -51.0],
    "l2_inferior_izquierda": [41.0, -125.0, 133.0, -91.0, 3.0, -16.0],
    "l2_inferior_derecha": [2.0, -126.0, 129.0, -91.0, 3.0, -51.0],
}

POSES_BAJAS = ("carro_agarre", "almacen_primero", "almacen_ultimo",
               "reposicion_primero", "reposicion_ultimo")


class FaltaPose(Exception):
    pass


class PinzaVacia(Exception):
    pass


class Operaciones:
    def __init__(self, brazo: BrazoJetCobot, archivos: Archivos) -> None:
        self.brazo = brazo
        self.archivos = archivos

    @property
    def cfg(self) -> Dict[str, Any]:
        return self.archivos.panel

    # ------------------------------------------------------------------ poses
    def pose(self, nombre: str, campo: Optional[str] = None) -> Dict[str, Any]:
        pose = self.archivos.pose(nombre)
        if not pose:
            raise FaltaPose("falta enseñar la pose '%s' (%s)" % (nombre, POSES.get(nombre, "")))
        if campo and not pose.get(campo):
            raise FaltaPose("la pose '%s' no tiene %s: vuelva a enseñarla" % (nombre, campo))
        return pose

    def coords(self, nombre: str) -> List[float]:
        return list(self.pose(nombre, "coords")["coords"])

    def z_minimo(self) -> Optional[float]:
        """Nunca bajar más que la pose baja enseñada más baja (menos un margen)."""
        alturas = [self.archivos.pose(n)["coords"][2] for n in POSES_BAJAS
                   if self.archivos.pose(n) and self.archivos.pose(n).get("coords")]
        if not alturas:
            return None
        return min(alturas) - float(self.cfg["brazo"]["margen_bajo_poses_mm"])

    def hueco(self, fila: str, indice: int) -> List[float]:
        """Coordenadas del hueco `indice` de una fila (almacen o reposicion), interpoladas."""
        total = int(self.cfg["almacen"]["capacidad"] if fila == "almacen"
                    else self.cfg["reposicion"]["cantidad"])
        primero = self.coords(fila + "_primero")
        if total <= 1 or indice == 0:
            return primero
        ultimo = self.coords(fila + "_ultimo")
        f = indice / float(total - 1)
        return [primero[i] + f * (ultimo[i] - primero[i]) for i in range(3)] + primero[3:]

    def punto_agarre(self, delta) -> List[float]:
        base = self.coords("carro_agarre")
        return [base[0] + delta[0], base[1] + delta[1]] + base[2:]

    @staticmethod
    def sobre(coords: List[float], altura: float) -> List[float]:
        return [coords[0], coords[1], coords[2] + altura] + list(coords[3:])

    # ------------------------------------------------------------------ movimientos
    def ir_a(self, nombre: str, velocidad: Optional[int] = None) -> List[float]:
        if nombre in REFERENCIAS:
            angulos = REFERENCIAS[nombre]
        else:
            angulos = self.pose(nombre, "angulos")["angulos"]
        return self.brazo.mover_angulos(angulos, velocidad)

    def abrir_pinza(self) -> Optional[int]:
        return self.brazo.pinza(int(self.cfg["brazo"]["pinza_abierta"]))

    def cerrar_pinza(self) -> Optional[int]:
        return self.brazo.pinza(int(self.cfg["brazo"]["pinza_cerrada"]))

    def piso_para(self, coords: List[float]) -> Optional[float]:
        """Piso de z para un agarre o una suelta: el de las poses bajas y, además, no más de
        `margen_bajo_punto_mm` por debajo del propio punto. Las poses bajas son las del almacén
        (z cerca de 119); sin esto el agarre en el carro (z cerca de 228) no tenía más piso
        que ese, y un reenvío compensado podía bajar de más."""
        base = self.z_minimo()
        margen = float(self.cfg["brazo"].get("margen_bajo_punto_mm", 12.0))
        propio = coords[2] - margen
        return propio if base is None else max(base, propio)

    def tomar(self, coords: List[float], nombre: str) -> Optional[int]:
        b = self.cfg["brazo"]
        piso = self.piso_para(coords)
        self.abrir_pinza()
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso, agarre=True)
        valor = self.cerrar_pinza()
        umbral = b.get("umbral_pinza_vacia")
        self.recta(arriba, nombre, piso)
        if umbral is not None and valor is not None and valor <= int(umbral):
            raise PinzaVacia("la pinza cerró vacía en %s (lectura %d, umbral %d)"
                             % (nombre, valor, int(umbral)))
        return valor

    def dejar(self, coords: List[float], nombre: str) -> None:
        piso = self.piso_para(coords)
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso, agarre=True)
        self.abrir_pinza()
        self.recta(arriba, nombre, piso)

    def ir_encima(self, coords: List[float], nombre: str, piso) -> float:
        """Coloca la pinza sobre `coords` y devuelve la altura usada. Es un punto de paso:
        se da por llegado si el brazo queda quieto a `tolerancia_paso_mm` o menos. Si el
        controlador no ejecuta la orden o el brazo queda quieto lejos, prueba más abajo."""
        b = self.cfg["brazo"]
        maxima = float(self.cfg["acciones"]["altura_aproximacion_mm"])
        tol = float(b.get("tolerancia_paso_mm", 18.0))
        # Recuerda la altura que funcionó: cada escalón fallido cuesta unos 2,5 s y el cambio
        # completo tiene 13 s. Se parte de ella en los ciclos siguientes.
        recordada = self.__dict__.setdefault("_parte_aproximacion", {})
        for parte in [p for p in (1.0, 0.6, 0.3) if p <= recordada.get(nombre, 1.0)]:
            try:
                self.brazo.mover_coords(self.sobre(coords, maxima * parte), b["velocidad"],
                                        z_minimo=piso, tolerancia_quieto_mm=tol)
                recordada[nombre] = parte
                return maxima * parte
            except ErrorAlcance:
                pass
        raise ErrorAlcance("fuera de alcance sobre %s %s (a %.0f mm de la base): revise la "
                           "pose enseñada o la parada del carro"
                           % (nombre, [round(c) for c in coords[:3]],
                              math.hypot(coords[0], coords[1])))

    def recta(self, coords: List[float], nombre: str, piso, agarre: bool = False) -> None:
        """Tramo corto de bajada o subida: en línea recta y, si no se ejecuta, articular.
        La bajada al cubo (`agarre`) es precisa: reenvía compensado antes de dar por llegado
        a `tolerancia_agarre_mm`; la subida es un punto de paso (`tolerancia_paso_mm`)."""
        b = self.cfg["brazo"]
        tol = float(b.get("tolerancia_agarre_mm", 15.0) if agarre
                    else b.get("tolerancia_paso_mm", 18.0))
        for lineal in (True, False):
            try:
                self.brazo.mover_coords(coords, b["velocidad_aproximacion"], lineal=lineal,
                                        z_minimo=piso, tolerancia_quieto_mm=tol, precisa=agarre)
                return
            except ErrorAlcance:
                pass
        raise ErrorAlcance("fuera de alcance en %s %s (a %.0f mm de la base): revise la "
                           "pose enseñada o la parada del carro"
                           % (nombre, [round(c) for c in coords[:3]],
                              math.hypot(coords[0], coords[1])))

    def comprobar_distancia(self, delta, maximo: float) -> None:
        if math.hypot(delta[0], delta[1]) > maximo:
            raise ErrorBrazo("corrección de %.0f mm mayor que el máximo (%.0f mm)"
                             % (math.hypot(delta[0], delta[1]), maximo))
