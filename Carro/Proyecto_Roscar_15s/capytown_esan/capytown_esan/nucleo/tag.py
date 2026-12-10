"""Detección del AprilTag 36h11 del dock y pose del carrito en el marco del dock.

Dos detectores, el primero que funcione:
  * ArUco de OpenCV (cv2.aruco con DICT_APRILTAG_36h11): viene con OpenCV, no hace falta
    instalar nada en el robot. Soporta la API vieja (OpenCV <= 4.6) y la nueva (>= 4.7).
    La pose sale de solvePnP con los coeficientes de distorsión de la calibración.
  * pupil_apriltags, si está instalado (es el que usa herramienta_apriltag.py del curso).

Ambigüedad de la pose. Un tag pequeño visto casi de frente tiene dos soluciones de PnP
con casi el mismo error de reproyección y el giro con signo opuesto. Se devuelven las dos
y se elige la más cercana al rumbo que cree la odometría, salvo que una tenga claramente
menos error.

Convención de la rotación devuelta: la de pupil_apriltags (x a la derecha, y hacia abajo,
z hacia dentro del tag). Con ella `dth = atan2(R[0,2], R[2,2])` es el mismo número que
imprime herramienta_apriltag.py, y el JSON de medir_tag lo lee analizar_mision1.py.
"""
from __future__ import annotations

import math
import os

try:
    import cv2
    import numpy as np
except ImportError:  # el carrito sigue andando sin cámara
    cv2 = None
    np = None

from .geometria import ObsTag, Pose2D, obs_desde_tag, pose_desde_obs, wrap


class Intrinsecos:
    def __init__(self, fx, fy, cx, cy, dist=None, ancho=640, alto=480, origen=""):
        self.fx, self.fy, self.cx, self.cy = float(fx), float(fy), float(cx), float(cy)
        self.dist = [float(d) for d in (dist or [])]
        self.ancho, self.alto = int(ancho), int(alto)
        self.origen = origen

    @classmethod
    def desde_fov(cls, ancho, alto, fov_h_deg):
        f = (ancho / 2.0) / math.tan(math.radians(fov_h_deg) / 2.0)
        return cls(f, f, ancho / 2.0, alto / 2.0, None, ancho, alto,
                   f"aproximado con fov_h={fov_h_deg:g}° (sin distorsión)")

    @classmethod
    def cargar(cls, ruta, ancho, alto, fov_h_deg):
        """Lee camara.yaml (de calibrar_camara). Si no existe, usa el FOV."""
        if ruta and os.path.exists(ruta):
            import yaml
            with open(ruta, encoding="utf-8") as f:
                d = yaml.safe_load(f) or {}
            if all(k in d for k in ("fx", "fy", "cx", "cy")):
                k = cls(d["fx"], d["fy"], d["cx"], d["cy"], d.get("dist"),
                        d.get("ancho", ancho), d.get("alto", alto), f"calibrado ({ruta})")
                return k.a_resolucion(ancho, alto)
        return cls.desde_fov(ancho, alto, fov_h_deg)

    def a_resolucion(self, ancho, alto):
        if (ancho, alto) == (self.ancho, self.alto):
            return self
        sx, sy = ancho / self.ancho, alto / self.alto
        return Intrinsecos(self.fx * sx, self.fy * sy, self.cx * sx, self.cy * sy, self.dist,
                           ancho, alto, self.origen + f" escalado a {ancho}x{alto}")

    def matriz(self):
        return np.array([[self.fx, 0, self.cx], [0, self.fy, self.cy], [0, 0, 1]], dtype=np.float64)

    def coef(self):
        return np.array(self.dist if self.dist else [0, 0, 0, 0, 0], dtype=np.float64)

    def como_dict(self):
        return {"fx": self.fx, "fy": self.fy, "cx": self.cx, "cy": self.cy, "dist": self.dist,
                "ancho": self.ancho, "alto": self.alto, "origen": self.origen}


_FAMILIAS_ARUCO = {"tag36h11": "DICT_APRILTAG_36h11", "tag25h9": "DICT_APRILTAG_25h9",
                   "tag16h5": "DICT_APRILTAG_16h5"}


class DetectorTags:
    def __init__(self, familia="tag36h11", preferido="auto"):
        self.familia = familia
        self.nombre = None
        self.error = ""
        self._pupil = None
        self._aruco = None
        self._aruco_dict = None
        self._aruco_param = None
        orden = {"auto": ("aruco", "pupil"), "aruco": ("aruco",), "pupil": ("pupil",)}[preferido]
        for o in orden:
            if o == "aruco" and self._iniciar_aruco():
                break
            if o == "pupil" and self._iniciar_pupil():
                break
        if self.nombre is None and not self.error:
            self.error = "no hay detector de AprilTag (falta OpenCV con aruco o pupil_apriltags)"

    @property
    def listo(self) -> bool:
        return self.nombre is not None

    def _iniciar_aruco(self) -> bool:
        if cv2 is None or not hasattr(cv2, "aruco"):
            self.error = "OpenCV sin el módulo aruco"
            return False
        a = cv2.aruco
        nombre = _FAMILIAS_ARUCO.get(self.familia)
        if nombre is None or not hasattr(a, nombre):
            self.error = f"esta versión de OpenCV no trae {nombre}"
            return False
        try:
            dic = a.getPredefinedDictionary(getattr(a, nombre))
            if hasattr(a, "DetectorParameters") and hasattr(a, "ArucoDetector"):
                par = a.DetectorParameters()
                par.cornerRefinementMethod = a.CORNER_REFINE_SUBPIX
                self._aruco = a.ArucoDetector(dic, par)
                self.nombre = f"aruco (OpenCV {cv2.__version__})"
            else:
                par = a.DetectorParameters_create()
                par.cornerRefinementMethod = a.CORNER_REFINE_SUBPIX
                self._aruco_dict, self._aruco_param = dic, par
                self.nombre = f"aruco API vieja (OpenCV {cv2.__version__})"
            return True
        except Exception as e:  # noqa: BLE001
            self.error = f"aruco no arrancó: {e}"
            return False

    def _iniciar_pupil(self) -> bool:
        try:
            from pupil_apriltags import Detector
        except ImportError:
            self.error = self.error or "pupil_apriltags no está instalado"
            return False
        self._pupil = Detector(families=self.familia, nthreads=2, quad_decimate=1.0)
        self.nombre = "pupil_apriltags"
        return True

    def detectar(self, gris, k: Intrinsecos, tamano_m: float) -> list[dict]:
        """Lista de detecciones: {'id', 'esquinas', 'margen', 'candidatos': [(t, R, err)]}."""
        if self._pupil is not None:
            return self._detectar_pupil(gris, k, tamano_m)
        if self._aruco is not None:
            esquinas, ids, _ = self._aruco.detectMarkers(gris)
        elif self._aruco_dict is not None:
            esquinas, ids, _ = cv2.aruco.detectMarkers(gris, self._aruco_dict,
                                                       parameters=self._aruco_param)
        else:
            return []
        if ids is None:
            return []
        s = tamano_m / 2.0
        obj = np.array([[-s, s, 0], [s, s, 0], [s, -s, 0], [-s, -s, 0]], dtype=np.float64)
        K, D = k.matriz(), k.coef()
        flip = np.diag([1.0, -1.0, -1.0])  # ArUco (z fuera del tag) -> pupil (z hacia dentro)
        out = []
        for c, i in zip(esquinas, ids.flatten()):
            img = c.reshape(4, 2).astype(np.float64)
            cands = []
            for rvec, tvec, err in _pnp(obj, img, K, D):
                R, _ = cv2.Rodrigues(rvec)
                cands.append((tvec.reshape(3), R @ flip, err))
            if cands:
                out.append({"id": int(i), "esquinas": img.tolist(), "margen": None,
                            "hamming": 0, "candidatos": cands})
        return out

    def _detectar_pupil(self, gris, k, tamano_m):
        dets = self._pupil.detect(gris, estimate_tag_pose=True,
                                  camera_params=(k.fx, k.fy, k.cx, k.cy), tag_size=tamano_m)
        out = []
        for d in dets:
            if d.pose_t is None:
                continue
            out.append({"id": int(d.tag_id), "esquinas": [[float(x), float(y)] for x, y in d.corners],
                        "margen": float(d.decision_margin), "hamming": int(d.hamming),
                        "candidatos": [(np.asarray(d.pose_t).reshape(3), np.asarray(d.pose_R),
                                        float(getattr(d, "pose_err", 0.0)))]})
        return out


def _reproyeccion(obj, img, K, D, rvec, tvec) -> float:
    proy, _ = cv2.projectPoints(obj, rvec, tvec, K, D)
    return float(np.sqrt(np.mean(np.sum((proy.reshape(-1, 2) - img) ** 2, axis=1))))


def _refinar(obj, img, K, D, rvec, tvec):
    if hasattr(cv2, "solvePnPRefineLM"):
        return cv2.solvePnPRefineLM(obj, img, K, D, rvec.copy(), tvec.copy())
    ok, r, t = cv2.solvePnP(obj, img, K, D, rvec.copy(), tvec.copy(), True, cv2.SOLVEPNP_ITERATIVE)
    return (r, t) if ok else (rvec, tvec)


def _pnp(obj, img, K, D):
    """Soluciones de PnP refinadas, con su error de reproyección (px), sin duplicados.

    IPPE_SQUARE da las dos soluciones de la ambigüedad, pero en algunas versiones de
    OpenCV sale sesgada y ruidosa (en las pruebas: 3x más ruido en el giro). Por eso cada
    candidata se refina con Levenberg-Marquardt y se suma la solución iterativa clásica.
    """
    semillas = []
    flag = getattr(cv2, "SOLVEPNP_IPPE_SQUARE", None)
    if flag is not None and hasattr(cv2, "solvePnPGeneric"):
        try:
            n, rvecs, tvecs, _ = cv2.solvePnPGeneric(obj, img, K, D, flags=flag)
            semillas += [(rvecs[j], tvecs[j]) for j in range(n)]
        except cv2.error:
            pass
    try:
        ok, r, t = cv2.solvePnP(obj, img, K, D, flags=cv2.SOLVEPNP_ITERATIVE)
        if ok:
            semillas.append((r, t))
    except cv2.error:
        pass
    out = []
    for r, t in semillas:
        try:
            r2, t2 = _refinar(obj, img, K, D, r, t)
        except cv2.error:
            r2, t2 = r, t
        if not (np.all(np.isfinite(r2)) and np.all(np.isfinite(t2))) or float(t2.ravel()[2]) <= 0:
            continue
        e = _reproyeccion(obj, img, K, D, r2, t2)
        R2, _ = cv2.Rodrigues(r2)
        if any(np.linalg.norm(R2 - cv2.Rodrigues(o[0])[0]) < 1e-3 for o in out):
            continue
        out.append((r2, t2, e))
    out.sort(key=lambda x: x[2])
    return out[:2]


def dth_herramienta(R) -> float:
    """dth en grados como lo imprime herramienta_apriltag.py del curso."""
    return math.degrees(math.atan2(float(R[0][2]), float(R[2][2])))


def elegir_obs(det: dict, montaje, prior_th: float | None = None,
               ratio_claro: float = 2.0) -> tuple[ObsTag, tuple]:
    """Observación de una detección; resuelve la ambigüedad con el rumbo creído."""
    obs = [(obs_desde_tag(t, R, montaje), (t, R, e)) for t, R, e in det["candidatos"]]
    if len(obs) == 1:
        return obs[0]
    obs.sort(key=lambda p: p[1][2])
    e0, e1 = obs[0][1][2], obs[1][1][2]
    if e1 > ratio_claro * max(e0, 1e-3) or prior_th is None:
        return obs[0]
    return min(obs, key=lambda p: abs(wrap(p[0].dth - prior_th)))


def elegir(det: dict, montaje, dock, prior_th: float | None = None,
           ratio_claro: float = 2.0) -> tuple[Pose2D, tuple]:
    """Pose en el dock (solo con el tag) de una detección."""
    o, sol = elegir_obs(det, montaje, prior_th, ratio_claro)
    return pose_desde_obs(o, o.dth, dock), sol


def json_herramienta(det: dict, t, R, ts: float | None = None) -> dict:
    """Una línea como la de `herramienta_apriltag.py detectar` (la lee analizar_mision1.py)."""
    xs = [p[0] for p in det["esquinas"]]
    ys = [p[1] for p in det["esquinas"]]
    d = {"id": det["id"], "centro": [round(sum(xs) / 4, 2), round(sum(ys) / 4, 2)],
         "esquinas": [[round(x, 2), round(y, 2)] for x, y in det["esquinas"]],
         "margen": det.get("margen"), "hamming": det.get("hamming", 0),
         "pose": {"x": round(float(t[0]), 4), "y": round(float(t[1]), 4),
                  "z": round(float(t[2]), 4), "dth": round(dth_herramienta(R), 2)}}
    if ts is not None:
        d["t"] = round(ts, 3)
    return d
