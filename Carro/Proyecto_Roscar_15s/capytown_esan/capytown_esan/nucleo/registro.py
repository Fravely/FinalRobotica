"""Evidencia de la tanda (sección 9 del reto), en una carpeta por tanda:

    evidencia/tanda_AAAAMMDD_HHMMSS_eqNN/
        videos/lap01.mp4 ...     (los escribe camara.py)
        bags/tanda/              (ros2 bag record, lo lanza el nodo carrito)
        sensores.csv vueltas.csv pits.csv intervenciones.csv mensajes.csv
        config_usada.yaml resumen.json

Cada fila se escribe y se vacía al disco al momento: si el carrito se apaga, lo grabado
hasta ahí queda. Las primeras columnas de cada CSV son las que pide el enunciado; las que
siguen son extra para el informe. [PENDIENTE] confirmar los nombres exactos con
evaluacion/validador_evidencia.py cuando el curso lo publique.
"""
from __future__ import annotations

import csv
import json
import os
import threading
import time

ESQUEMAS = {
    "sensores": ["t", "x", "y", "theta", "v", "omega", "ax", "ay", "az", "gx", "gy", "gz",
                 "bateria", "x_map", "y_map", "theta_map", "v_cmd", "w_cmd", "estado"],
    "vueltas": ["vuelta", "inicio", "fin", "tiempo", "s1", "s2", "s3", "s4",
                "intervenciones", "valida", "limpia"],
    "pits": ["vuelta", "estacion", "llegada", "t_pit", "err_pos_antes_cm", "err_ang_antes_deg",
             "err_pos_despues_cm", "err_ang_despues_deg", "reintentos", "cd", "ca", "pieza",
             "pieza_antes", "dx_antes", "dy_antes", "dth_antes_deg", "dx_despues", "dy_despues",
             "dth_despues_deg", "medido", "ajuste_fino", "ok", "valido", "t_cambio",
             "mas_de_10s", "intervenido", "falla", "muestras", "cd_medido", "ca_medido",
             # agregadas al final (las anteriores no cambian): rechazos de la estación,
             # su último motivo, el modo de espera y si se saltó la estación por no ver el tag
             "rechazos", "motivo", "modo_espera", "saltado"],
    "intervenciones": ["tiempo", "tipo", "origen", "descripcion", "episodio", "nueva",
                       "vuelta", "estacion", "estado"],
    "mensajes": ["t", "direccion", "topico", "qos", "retenido", "contenido"],
}


class Registro:
    def __init__(self, carpeta_base: str, equipo: int, log=None):
        self.base = carpeta_base
        self.equipo = equipo
        self.log = log or (lambda *a: None)
        self.carpeta: str | None = None
        self._archivos: dict = {}
        self._lock = threading.Lock()

    @property
    def activo(self) -> bool:
        return bool(self._archivos)

    @property
    def csv_abiertos(self) -> list[str]:
        return sorted(self._archivos)

    def iniciar(self, pared: float | None = None, config: dict | None = None) -> str:
        with self._lock:
            self._cerrar_sin_lock()
            sello = time.strftime("%Y%m%d_%H%M%S", time.localtime(pared or time.time()))
            carpeta = os.path.join(self.base, f"tanda_{sello}_eq{self.equipo:02d}")
            os.makedirs(os.path.join(carpeta, "videos"), exist_ok=True)
            os.makedirs(os.path.join(carpeta, "bags"), exist_ok=True)
            for nombre, cols in ESQUEMAS.items():
                f = open(os.path.join(carpeta, f"{nombre}.csv"), "w", newline="", encoding="utf-8")
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                f.flush()
                self._archivos[nombre] = (f, w)
            self.carpeta = carpeta
        if config is not None:
            try:
                import yaml
                with open(os.path.join(carpeta, "config_usada.yaml"), "w", encoding="utf-8") as f:
                    yaml.safe_dump(_serializable(config), f, allow_unicode=True, sort_keys=False)
            except Exception as e:  # noqa: BLE001
                self.log(f"no se pudo guardar config_usada.yaml: {e}")
        self.log(f"evidencia en {carpeta}")
        return carpeta

    def fila(self, nombre: str, dic: dict) -> None:
        with self._lock:
            par = self._archivos.get(nombre)
            if par is None:
                return
            f, w = par
            w.writerow({k: ("" if v is None else v) for k, v in dic.items()})
            f.flush()

    def mensaje(self, direccion: str, topico: str, qos: int, retain: bool, datos: bytes) -> None:
        if not self.activo:
            return
        try:
            texto = datos.decode("utf-8")
        except UnicodeDecodeError:
            texto = datos.hex()
        self.fila("mensajes", {"t": round(time.time(), 3), "direccion": direccion,
                               "topico": topico, "qos": qos, "retenido": int(bool(retain)),
                               "contenido": texto})

    def resumen(self, dic: dict) -> None:
        if self.carpeta:
            with open(os.path.join(self.carpeta, "resumen.json"), "w", encoding="utf-8") as f:
                json.dump(_serializable(dic), f, ensure_ascii=False, indent=2)

    def ruta(self, *partes) -> str | None:
        return os.path.join(self.carpeta, *partes) if self.carpeta else None

    def cerrar(self) -> None:
        with self._lock:
            self._cerrar_sin_lock()

    def _cerrar_sin_lock(self) -> None:
        for f, _ in self._archivos.values():
            try:
                f.close()
            except OSError:
                pass
        self._archivos = {}


def _serializable(x):
    if isinstance(x, dict):
        return {str(k): _serializable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_serializable(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)
