"""Configuración del panel: valores por defecto, carga y guardado atómico de archivos JSON.

Archivos de la carpeta de configuración:
    panel.json        parámetros (lo edita el equipo; el panel solo lo lee)
    seleccion.json    estación, colores, acción y modo (lo guarda el botón Automatizar)
    poses.json        poses enseñadas desde el panel
    calibracion.json  calibración de la cámara (botón "Calibrar cámara")
    stock.json        stock de cada estación y cubos de reposición
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

COLORES = ("verde", "rojo", "azul", "amarillo")

ACCIONES = {
    "guardar": "Agarrar y guardar",
    "cambiar": "Agarrar y cambiar por otro color",
    "mantener": "Agarrar y mantener en un punto elevado",
    "nada": "No hacer nada",
}

MODOS = {
    "fijo": "Modo fijo (industrial)",
    "seguimiento": "Modo seguimiento",
}

# Poses que se enseñan desde el panel (sección Calibración).
POSES = {
    "observacion": "Mirar la zona donde frena el carro (como 'escaneo' en Logística 2)",
    "carro_agarre": "Pinza alrededor del cubo, con el carro en su punto de frenado",
    "almacen_primero": "Primer hueco del almacén (donde se suelta)",
    "almacen_ultimo": "Último hueco del almacén",
    "reposicion_primero": "Primer cubo de la fila de reposición",
    "reposicion_ultimo": "Último cubo de la fila de reposición",
    "punto_elevado": "Punto elevado donde se mantiene el cubo",
}

# Pose de reposo de los notebooks de Yahboom (reset_joints) y de Logística 2.
HOME = [0.0, 0.0, 0.0, 0.0, 0.0, -45.0]

POR_DEFECTO: Dict[str, Any] = {
    "servidor": {"host": "0.0.0.0", "puerto": 8080, "token": ""},
    "brazo": {
        "puerto": "/dev/ttyUSB0",
        "baudios": 1000000,
        "velocidad": 35,                 # Logística 2
        "velocidad_aproximacion": 20,    # bajada y subida en línea recta
        "velocidad_max": 60,
        # Deslizador "Velocidad" del panel. None = usar "velocidad". Las demás velocidades
        # (aproximación, seguimiento) cambian en la misma proporción. No afecta a la pinza.
        "velocidad_general": None,
        "pinza_abierta": 100,            # Logística 2 y notebooks
        "pinza_cerrada": 15,
        "velocidad_pinza": 45,
        "umbral_pinza_vacia": None,      # medir: valor con la pinza cerrada SIN cubo + margen
        "tolerancia_grados": 3.0,
        "tolerancia_mm": 6.0,
        "timeout_movimiento_s": 20.0,
        "timeout_pinza_s": 8.0,
        "z_min_mm": -70.0,               # límite de ctrl_coords.ipynb
        "margen_bajo_poses_mm": 5.0,     # nunca bajar más que la pose enseñada más baja menos esto
    },
    "camara": {"indice": 0, "ancho": 640, "alto": 480, "fps_proceso": 15, "calidad_jpeg": 70},
    "vision": {
        "area_min_px": 800,
        "roi": [0.0, 0.0, 1.0, 1.0],     # zona de la imagen donde frena el carro (0..1)
        # Rangos HSV de Logística 2 (notebook 5): bandas de H, S mínima, V mínima.
        # Azul ajustado: en las fotos de Logística 2 el cubo azul tiene S mediana 69 y con
        # S >= 110 no se veía en 4 de 11 fotos; con S >= 60 se ve en 10 de 11.
        "rangos": {
            "amarillo": {"h": [[20, 35]], "s_min": 80, "v_min": 80},
            "rojo": {"h": [[0, 10], [170, 179]], "s_min": 80, "v_min": 50},
            "verde": {"h": [[40, 80]], "s_min": 110, "v_min": 60},
            "azul": {"h": [[100, 135]], "s_min": 60, "v_min": 60},
        },
    },
    "freno": {
        "ventana_s": 0.5,        # el cubo debe estar quieto este tiempo para dar el carro por frenado
        "umbral_mm": 3.0,        # con cámara calibrada
        "umbral_px": 8.0,        # sin calibrar
        "margen_s": 2.0,         # regla del reto: esperar 2 s tras el frenado total
        "hueco_max_s": 0.4,      # si el cubo desaparece más que esto, se reinicia
        "salida_s": 1.0,         # zona vacía este tiempo = el carro se fue
        "espera_manual_s": 30.0, # botón Manual: tiempo máximo esperando un cubo
        "exigir_llegada": True,  # automático: el cubo debe haberse visto moverse antes
        "llegada_mm": 25.0,
        "llegada_px": 40.0,
        "asentar_s": 0.6,        # tras mover el brazo, ignorar imágenes este tiempo
    },
    "seguimiento": {
        "ganancia": 0.6,
        "paso_max_mm": 20.0,
        "zona_mm": 60.0,         # cuánto puede alejarse de la pose de observación
        "banda_muerta_mm": 5.0,
        "asentar_s": 0.6,
        "velocidad": 30,
    },
    "acciones": {
        "altura_aproximacion_mm": 40.0,
        "max_correccion_mm": 40.0,   # cuánto puede corregirse el punto de agarre con la cámara
        "mantener_s": 5.0,
        "tras_mantener": "almacen",  # "almacen", "carro" o "esperar" (botón Liberar)
    },
    "almacen": {"capacidad": 6},
    "reposicion": {"cantidad": 6, "color": "azul"},
    "estaciones": {"1": "verde", "2": "rojo", "3": "verde", "4": "azul"},
    "calibracion_camara": {"paso_mm": 20.0},
}

SELECCION_POR_DEFECTO = {"estacion": 1, "accion": "guardar", "modo": "fijo"}


class ErrorConfig(Exception):
    pass


def fusionar(base: Dict[str, Any], cambios: Dict[str, Any]) -> Dict[str, Any]:
    """Copia de `base` con los valores de `cambios` encima (mezcla también los subdiccionarios)."""
    resultado = copy.deepcopy(base)
    for clave, valor in (cambios or {}).items():
        if isinstance(valor, dict) and isinstance(resultado.get(clave), dict) and clave != "rangos":
            resultado[clave] = fusionar(resultado[clave], valor)
        else:
            resultado[clave] = copy.deepcopy(valor)
    return resultado


def cargar_json(ruta: Path, por_defecto: Any) -> Any:
    try:
        with open(str(ruta), encoding="utf-8") as archivo:
            return json.load(archivo)
    except FileNotFoundError:
        return copy.deepcopy(por_defecto)
    except (OSError, ValueError) as error:
        raise ErrorConfig("no se pudo leer %s: %s" % (ruta, error)) from error


def guardar_json(ruta: Path, datos: Any) -> None:
    """Escribe en un temporal y lo renombra: un corte de luz no deja el archivo a medias."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=str(ruta.parent), prefix=ruta.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as archivo:
            json.dump(datos, archivo, ensure_ascii=False, indent=2)
            archivo.write("\n")
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, str(ruta))
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise


def seis_numeros(valor: Any) -> bool:
    import math
    return (isinstance(valor, (list, tuple)) and len(valor) == 6
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in valor))


def validar_seleccion(datos: Dict[str, Any], colores_previos: Dict[str, str]) -> Dict[str, Any]:
    """Valida lo que llega del panel. Devuelve una selección completa o lanza ErrorConfig."""
    try:
        estacion = int(datos.get("estacion"))
    except (TypeError, ValueError):
        raise ErrorConfig("estación inválida") from None
    if estacion not in (1, 2, 3, 4):
        raise ErrorConfig("la estación debe ser 1, 2, 3 o 4")
    accion = datos.get("accion")
    if accion not in ACCIONES:
        raise ErrorConfig("acción desconocida: %r" % accion)
    modo = datos.get("modo")
    if modo not in MODOS:
        raise ErrorConfig("modo desconocido: %r" % modo)
    colores = dict(colores_previos)
    color = datos.get("color", colores.get(str(estacion)))
    if color not in COLORES:
        raise ErrorConfig("color desconocido: %r" % color)
    colores[str(estacion)] = color
    return {"estacion": estacion, "color": color, "accion": accion, "modo": modo,
            "colores": colores}


class Archivos:
    """Lee y guarda los archivos de configuración. Seguro para varios hilos."""

    def __init__(self, carpeta: Path) -> None:
        self.carpeta = Path(carpeta)
        self._lock = threading.RLock()
        usuario = cargar_json(self.carpeta / "panel.json", {})
        if not isinstance(usuario, dict):
            raise ErrorConfig("panel.json debe ser un objeto JSON")
        self.panel = fusionar(POR_DEFECTO, usuario)
        self._validar_panel()
        self.poses = cargar_json(self.carpeta / "poses.json", {})
        self.poses.setdefault("home", {"angulos": list(HOME), "coords": None})
        self.calibracion = cargar_json(self.carpeta / "calibracion.json", {})
        seleccion = cargar_json(self.carpeta / "seleccion.json", {})
        colores = dict(self.panel["estaciones"])
        colores.update(seleccion.get("colores", {}))
        try:
            self.seleccion = validar_seleccion(
                dict(SELECCION_POR_DEFECTO, **{k: v for k, v in seleccion.items()
                                               if k != "colores"}), colores)
        except ErrorConfig:
            self.seleccion = validar_seleccion(dict(SELECCION_POR_DEFECTO), colores)

    def _validar_panel(self) -> None:
        p = self.panel
        for estacion, color in p["estaciones"].items():
            if estacion not in ("1", "2", "3", "4") or color not in COLORES:
                raise ErrorConfig("estaciones: use '1'..'4' y colores %s" % (COLORES,))
        roi = p["vision"]["roi"]
        if not (len(roi) == 4 and 0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1):
            raise ErrorConfig("vision.roi debe ser [x0, y0, x1, y1] entre 0 y 1")
        if p["acciones"]["tras_mantener"] not in ("almacen", "carro", "esperar"):
            raise ErrorConfig("acciones.tras_mantener debe ser almacen, carro o esperar")
        if p["reposicion"]["color"] not in COLORES:
            raise ErrorConfig("reposicion.color desconocido")
        for clave in ("velocidad", "velocidad_aproximacion", "velocidad_max", "velocidad_pinza"):
            if not 1 <= int(p["brazo"][clave]) <= 100:
                raise ErrorConfig("brazo.%s debe estar entre 1 y 100" % clave)
        general = p["brazo"].get("velocidad_general")
        if general is not None and not 1 <= int(general) <= int(p["brazo"]["velocidad_max"]):
            raise ErrorConfig("brazo.velocidad_general debe estar entre 1 y velocidad_max")
        if int(p["almacen"]["capacidad"]) < 1 or int(p["reposicion"]["cantidad"]) < 0:
            raise ErrorConfig("capacidad del almacén >= 1 y cantidad de reposición >= 0")

    # ------------------------------------------------------------------ poses
    def pose(self, nombre: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            pose = self.poses.get(nombre)
            return copy.deepcopy(pose) if pose else None

    def guardar_pose(self, nombre: str, angulos, coords) -> None:
        if nombre not in POSES and nombre != "home":
            raise ErrorConfig("pose desconocida: %s" % nombre)
        if not seis_numeros(angulos) or not seis_numeros(coords):
            raise ErrorConfig("lectura del brazo incompleta: no se guardó la pose")
        with self._lock:
            self.poses[nombre] = {"angulos": [round(float(v), 2) for v in angulos],
                                  "coords": [round(float(v), 2) for v in coords],
                                  "fecha": time.strftime("%Y-%m-%d %H:%M:%S")}
            guardar_json(self.carpeta / "poses.json", self.poses)

    def borrar_calibracion(self) -> None:
        with self._lock:
            self.calibracion = {}
            guardar_json(self.carpeta / "calibracion.json", self.calibracion)

    def guardar_calibracion(self, datos: Dict[str, Any]) -> None:
        with self._lock:
            self.calibracion = copy.deepcopy(datos)
            guardar_json(self.carpeta / "calibracion.json", self.calibracion)

    def guardar_seleccion(self, seleccion: Dict[str, Any]) -> None:
        with self._lock:
            self.seleccion = copy.deepcopy(seleccion)
            guardar_json(self.carpeta / "seleccion.json", self.seleccion)

    def guardar_roi(self, roi) -> None:
        """La ROI se ajusta desde el panel y se guarda en panel.json."""
        if not (len(roi) == 4 and 0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1):
            raise ErrorConfig("la ROI debe ser [x0, y0, x1, y1] entre 0 y 1, con x0 < x1 e y0 < y1")
        with self._lock:
            usuario = cargar_json(self.carpeta / "panel.json", {})
            usuario.setdefault("vision", {})["roi"] = [round(float(v), 3) for v in roi]
            guardar_json(self.carpeta / "panel.json", usuario)
            self.panel["vision"]["roi"] = [round(float(v), 3) for v in roi]

    def guardar_saturacion(self, ganancia, gamma) -> Dict[str, float]:
        """Realce de saturación del deslizador del panel; se guarda en panel.json."""
        def leer(valor, nombre, lo, hi):
            try:
                v = round(float(valor), 2)
            except (TypeError, ValueError):
                raise ErrorConfig("%s: valor inválido" % nombre) from None
            if not lo <= v <= hi:
                raise ErrorConfig("%s debe estar entre %.1f y %.1f" % (nombre, lo, hi))
            return v
        datos = {"ganancia_saturacion": leer(ganancia, "la ganancia", 0.5, 4.0),
                 "gamma_saturacion": leer(gamma, "el gamma", 0.5, 4.0)}
        with self._lock:
            usuario = cargar_json(self.carpeta / "panel.json", {})
            usuario.setdefault("vision", {})["realce"] = datos
            guardar_json(self.carpeta / "panel.json", usuario)
            # Mismo diccionario que lee el hilo de visión: vale desde el próximo cuadro.
            self.panel["vision"]["realce"] = datos
        return datos

    def guardar_velocidad(self, valor) -> int:
        """Velocidad general del deslizador del panel; se guarda en panel.json."""
        try:
            valor = int(round(float(valor)))
        except (TypeError, ValueError):
            raise ErrorConfig("velocidad inválida") from None
        maximo = int(self.panel["brazo"]["velocidad_max"])
        if not 1 <= valor <= maximo:
            raise ErrorConfig("la velocidad debe estar entre 1 y %d" % maximo)
        with self._lock:
            usuario = cargar_json(self.carpeta / "panel.json", {})
            usuario.setdefault("brazo", {})["velocidad_general"] = valor
            guardar_json(self.carpeta / "panel.json", usuario)
            # Se cambia en el mismo diccionario que usa el brazo: vale desde la próxima orden.
            self.panel["brazo"]["velocidad_general"] = valor
        return valor
