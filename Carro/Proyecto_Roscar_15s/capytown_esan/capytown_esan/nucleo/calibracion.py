"""Calibraciones desde el tablero (pestaña CALIBRACIÓN): lo que antes estaba repartido entre
ensayo_recta, ensayo_giro, calibrate_beff, calibrar_camara, calibrar_montaje, medir_tag y
los YAML, hecho con el nodo carrito corriendo (sin soltar la cámara ni /cmd_vel).

  * Odometría (wheel_params.yaml, la lee odom_corrector):
      recta:  r_nuevo = r * d_real / d_odom
      giro:   b_nuevo = b * ang_odom / ang_real        (primero r, después b: k_ang = r/r0 * b0/b)
      desde las escalas aprendidas en carrera: r' = r * cd ; b' = b * cd / ca
    Se guarda en el archivo (sin perder comentarios) y se aplica en vivo con el servicio
    /odom_corrector/set_parameters (odom_corrector ya acepta el cambio sin relanzar).
  * Cámara: estado de camara.yaml, captura del tablero de ajedrez (como calibrar_camara) y
    cálculo de intrínsecos con OpenCV.
  * Montaje (camara.montaje de carrera.yaml): con el carrito en la cruz mirando al tag, la
    misma cuenta de calibrar_montaje, pero a partir de las lecturas del tag que ya llegan.
  * Tag en vivo (medir_tag): media y dispersión de N lecturas.
  * Escalas cd y ca (escalas.py): ver, volver a la base y guardar la base.

`PanelCalibracion` junta todo para /api/calibracion; lo usan carrito.py y demo_tablero.py, que
solo aportan cómo aplicar los parámetros de rueda en vivo y la cámara.
"""
from __future__ import annotations

import math
import os
import statistics as st
import threading
import time

from .geometria import MontajeCamara, ObsTag, Pose2D, pose_desde_obs, remontar, wrap
from . import yaml_editar as YE

R_MIN, R_MAX = 0.015, 0.080      # wheel_radius razonable [m]
B_MIN, B_MAX = 0.080, 0.400      # wheel_separation razonable [m]
CAMBIO_MAX = 0.15                # más de 15 % en un paso es casi seguro una medida mal tomada


# ===================================================================== fórmulas
def r_corregido(r: float, d_odom: float, d_real: float) -> float:
    """Radio de rueda corregido con una recta: lo que dijo /odom contra la cinta."""
    if abs(d_odom) < 0.05:
        raise ValueError("la odometría recorrió menos de 5 cm: repite la recta")
    if d_real <= 0:
        raise ValueError("la distancia real debe ser positiva")
    return r * d_real / abs(d_odom)


def b_corregido(b: float, ang_odom_deg: float, ang_real_deg: float) -> float:
    """Separación efectiva corregida con un giro: ángulo de /odom contra el real."""
    if abs(ang_odom_deg) < 30:
        raise ValueError("el giro de la odometría fue menor de 30°: repite el giro")
    if abs(ang_real_deg) < 1:
        raise ValueError("el ángulo real debe ser mayor que 0")
    return b * abs(ang_odom_deg) / abs(ang_real_deg)


def rueda_desde_escalas(r: float, b: float, cd: float, ca: float) -> tuple[float, float]:
    """Pasa las escalas aprendidas en carrera (real / odometría) a wheel_params.

    cd = d_real/d_odom -> r' = r*cd. El giro de /odom escala con r/b, así que al cambiar r ya
    cambia por cd; lo que falta lo pone b: b' = b * cd / ca. Después cd y ca vuelven a 1."""
    return r * cd, b * cd / ca


def validar_rueda(r: float, b: float, r_ref: float | None = None, b_ref: float | None = None) -> str | None:
    if not (R_MIN <= r <= R_MAX):
        return f"wheel_radius {r:.4f} m fuera de {R_MIN}–{R_MAX} m"
    if not (B_MIN <= b <= B_MAX):
        return f"wheel_separation {b:.4f} m fuera de {B_MIN}–{B_MAX} m"
    for nuevo, ref, nombre in ((r, r_ref, "wheel_radius"), (b, b_ref, "wheel_separation")):
        if ref and abs(nuevo / ref - 1.0) > CAMBIO_MAX:
            return (f"{nombre} cambiaría {100 * (nuevo / ref - 1):+.1f} % de una vez: revisa la medida "
                    f"(máximo ±{CAMBIO_MAX * 100:.0f} % por paso)")
    return None


# ===================================================================== archivos
def leer_rueda(ruta: str | None) -> dict:
    """wheel_params.yaml -> {r, b, r0, b0, prefijo (ruta de claves), ruta, error}."""
    out = {"ruta": ruta, "existe": bool(ruta and os.path.exists(ruta)), "error": None,
           "r": None, "b": None, "r0": None, "b0": None, "prefijo": None, "mtime": None}
    if not out["existe"]:
        out["error"] = "no se encontró wheel_params.yaml"
        return out
    try:
        import yaml
        with open(ruta, encoding="utf-8") as f:
            datos = yaml.safe_load(f) or {}
        params, prefijo = None, None
        for clave in ("/**", "odom_corrector", "/odom_corrector"):
            v = datos.get(clave)
            if isinstance(v, dict) and isinstance(v.get("ros__parameters"), dict):
                params, prefijo = v["ros__parameters"], (clave, "ros__parameters")
                break
        if params is None:
            for clave, v in datos.items():
                if isinstance(v, dict) and isinstance(v.get("ros__parameters"), dict):
                    params, prefijo = v["ros__parameters"], (clave, "ros__parameters")
                    break
        if params is None and "wheel_radius" in datos:
            params, prefijo = datos, ()
        if params is None:
            raise ValueError("no tiene ros__parameters con wheel_radius")
        out.update(r=float(params["wheel_radius"]), b=float(params["wheel_separation"]),
                   r0=float(params.get("firmware_wheel_radius", 0.0325)),
                   b0=float(params.get("firmware_wheel_separation", 0.24)),
                   prefijo=list(prefijo), mtime=os.path.getmtime(ruta))
    except Exception as e:  # noqa: BLE001
        out["error"] = f"wheel_params.yaml: {e}"
    return out


def estado_camara_yaml(ruta: str | None) -> dict:
    out = {"ruta": ruta, "existe": bool(ruta and os.path.exists(ruta)), "calibrada": False}
    if not out["existe"]:
        return out
    try:
        import yaml
        with open(ruta, encoding="utf-8") as f:
            texto = f.read()
        d = yaml.safe_load(texto) or {}
        out["calibrada"] = all(k in d for k in ("fx", "fy", "cx", "cy"))
        for k in ("fx", "fy", "cx", "cy", "ancho", "alto", "rms_px", "fov_h_deg"):
            if k in d:
                out[k] = d[k]
        out["dist"] = d.get("dist")
        primera = texto.splitlines()[0] if texto else ""
        out["nota"] = primera.lstrip("# ").strip()[:120]
        out["mtime"] = os.path.getmtime(ruta)
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)
    return out


# ===================================================================== tag y montaje
def estadistica_tag(obs: list[ObsTag], dock) -> dict:
    """Media y dispersión de N lecturas (lo que imprimía medir_tag)."""
    if not obs:
        return {"n": 0}
    dist = [math.hypot(o.fx, o.fy) for o in obs]
    rumbo = [math.degrees(math.atan2(o.fy, o.fx)) for o in obs]
    giro = [math.degrees(o.dth) for o in obs]
    poses = [pose_desde_obs(o, o.dth, dock) for o in obs]

    def ms(xs, k=1.0, nd=2):
        return {"media": round(st.mean(xs) * k, nd), "sigma": round((st.pstdev(xs) if len(xs) > 1 else 0.0) * k, nd)}
    return {"n": len(obs), "tag_id": dock.tag_id, "dock": dock.numero,
            "distancia_cm": ms(dist, 100), "rumbo_deg": ms(rumbo, 1, 3), "giro_tag_deg": ms(giro),
            "dx_cm": ms([p.x for p in poses], 100), "dy_cm": ms([p.y for p in poses], 100),
            "dth_deg": ms([math.degrees(p.th) for p in poses])}


def montaje_desde_obs(obs: list[ObsTag], dock, m0: MontajeCamara) -> dict:
    """calibrar_montaje con lecturas ya pasadas al marco base con el montaje m0.

    Con el carrito en la cruz, el centro del tag está en (D, L) del carrito. Se deshace m0
    (marco de la cámara nivelada), y el rumbo al centro del tag da el giro de la cámara y la
    distancia da cuánto adelante del eje está; y se conserva (no se puede medir así)."""
    if len(obs) < 10:
        raise ValueError(f"solo {len(obs)} lecturas del tag: hacen falta 10 o más")
    c0, s0 = math.cos(m0.yaw), math.sin(m0.yaw)
    rumbos, dist, giros = [], [], []
    for o in obs:
        u, v = o.fx - m0.x, o.fy - m0.y
        cx_, cy_ = c0 * u + s0 * v, -s0 * u + c0 * v
        rumbos.append(math.atan2(cy_, cx_))
        dist.append(math.hypot(cx_, cy_))
        giros.append(wrap(o.dth + m0.yaw))
    b = st.median(rumbos)
    dcam = st.median(dist)
    gt = st.median(giros)
    D, L = dock.tag_distancia, dock.tag_lateral
    cy = m0.y
    cx = D - math.sqrt(max(0.0, dcam ** 2 - (L - cy) ** 2))
    psi = math.atan2(L - cy, D - cx) - b
    nuevo = MontajeCamara(cx, cy, psi, m0.pitch)
    p_nuevo = [pose_desde_obs(q, q.dth, dock) for q in (remontar(o, m0, nuevo) for o in obs)]
    p_viejo = [pose_desde_obs(o, o.dth, dock) for o in obs]

    def media(ps):
        return {"dx_cm": round(st.mean(p.x for p in ps) * 100, 2), "dy_cm": round(st.mean(p.y for p in ps) * 100, 2),
                "dth_deg": round(math.degrees(st.mean(p.th for p in ps)), 2)}
    dif = math.degrees(wrap(gt - psi))
    return {"n": len(obs), "dock": dock.numero, "tag_id": dock.tag_id,
            "montaje": {"x": round(cx, 4), "y": round(cy, 4), "yaw_deg": round(math.degrees(psi), 3),
                        "pitch_deg": round(math.degrees(m0.pitch), 2)},
            "actual": {"x": round(m0.x, 4), "y": round(m0.y, 4), "yaw_deg": round(math.degrees(m0.yaw), 3),
                       "pitch_deg": round(math.degrees(m0.pitch), 2)},
            "rumbo_tag_deg": round(math.degrees(b), 3),
            "rumbo_sigma_deg": round(math.degrees(st.pstdev(rumbos)), 3),
            "distancia_cm": round(dcam * 100, 2), "distancia_sigma_cm": round(st.pstdev(dist) * 100, 3),
            "giro_perspectiva_deg": round(math.degrees(gt), 2),
            "diferencia_deg": round(dif, 2),
            "aviso": (f"la perspectiva del tag da {math.degrees(gt):+.2f}° y el rumbo pide "
                      f"{math.degrees(psi):+.2f}° (difieren {dif:+.2f}°): calibren la cámara o midan "
                      "el tag impreso" if abs(dif) > 1.0 else None),
            "pose_con_nuevo": media(p_nuevo), "pose_con_actual": media(p_viejo)}


# ===================================================================== ensayos
class EnsayoCalib:
    """Una recta o un giro de calibración. Lo mueve el Piloto con su ejecutor (en ESPERA o FIN)
    y aquí se acumula lo que midió /odom (y la IMU y la verdad del simulador, si hay)."""

    def __init__(self, tipo: str, objetivo: float, t: float, odom: Pose2D, r: float | None,
                 b: float | None, imu_yaw: float | None = None, real: Pose2D | None = None):
        self.tipo = tipo                 # 'recta' (m) | 'giro' (rad)
        self.objetivo = objetivo
        self.estado = "moviendo"         # moviendo | asentando | listo | cancelado | error
        self.t0 = t
        self.t_fin = None
        self.t_quieto = None
        self._t_asentar = None
        self.odom0 = odom
        self.odom_fin = None
        self._odom_ultimo = odom
        self.th_acum = 0.0
        self._th_prev = odom.th
        self.imu0 = imu_yaw
        self.imu_fin = None
        self.real0 = real
        self.real_fin = None
        self.r, self.b = r, b            # parámetros de rueda con los que se hizo
        self.mensaje = ""
        self.medida = None               # lo que midió el operador
        self.propuesta = None            # valor nuevo calculado
        self.aplicado = False

    @property
    def activo(self) -> bool:
        return self.estado in ("moviendo", "asentando")

    def odom(self, pose: Pose2D) -> None:
        if self.activo:
            self.th_acum += wrap(pose.th - self._th_prev)
            self._odom_ultimo = pose
        self._th_prev = pose.th

    def cerrar(self, t: float, odom: Pose2D, imu_yaw=None, real: Pose2D | None = None) -> None:
        self.t_fin = t
        self.odom_fin = odom
        self.imu_fin = imu_yaw
        self.real_fin = real
        self.estado = "listo"

    def resultado(self) -> dict:
        o0, o1 = self.odom0, self.odom_fin or self._odom_ultimo
        dx, dy = o1.x - o0.x, o1.y - o0.y
        c, s = math.cos(o0.th), math.sin(o0.th)
        out = {"d_odom_m": round(c * dx + s * dy, 4), "lateral_cm": round((-s * dx + c * dy) * 100, 2),
               "ang_odom_deg": round(math.degrees(self.th_acum), 2)}
        if self.imu0 is not None and self.imu_fin is not None:
            out["ang_imu_deg"] = round(math.degrees(self.imu_fin - self.imu0), 2)
        if self.real0 is not None and self.real_fin is not None:
            r0, r1 = self.real0, self.real_fin
            cr, sr = math.cos(r0.th), math.sin(r0.th)
            out["d_real_sim_m"] = round(cr * (r1.x - r0.x) + sr * (r1.y - r0.y), 4)
            # ángulo real: el del simulador acumulado ~ odom * ka; con un giro de 360° el envuelto no sirve
            out["ang_real_sim_deg"] = round(math.degrees(self.th_acum) + math.degrees(wrap(
                (r1.th - r0.th) - self.th_acum)), 2)
        return out

    def como_dict(self, t: float) -> dict:
        d = {"tipo": self.tipo, "estado": self.estado, "mensaje": self.mensaje,
             "objetivo": round(self.objetivo if self.tipo == "recta" else math.degrees(self.objetivo), 3),
             "unidad": "m" if self.tipo == "recta" else "°",
             "t": round((self.t_fin or t) - self.t0, 1), "r": self.r, "b": self.b,
             "medida": self.medida, "propuesta": self.propuesta, "aplicado": self.aplicado}
        d.update(self.resultado())
        return d


class MedidorTag:
    """Junta N lecturas del tag de un dock (medir_tag / calibrar_montaje)."""

    def __init__(self, modo: str, dock: int, n: int, t: float, t_max: float = 8.0):
        self.modo = modo                 # 'medir' | 'montaje'
        self.dock = dock
        self.n = int(n)
        self.t0 = t
        self.t_max = t_max
        self.muestras: list[ObsTag] = []
        self.estado = "midiendo"         # midiendo | listo | sin_tag
        self.resultado = None
        self.error = None

    def muestra(self, t: float, dock: int, obs: ObsTag) -> None:
        if self.estado == "midiendo" and dock == self.dock:
            self.muestras.append(obs)
            if len(self.muestras) >= self.n:
                self.estado = "listo"

    def paso(self, t: float) -> bool:
        """True si acaba de terminar."""
        if self.estado == "midiendo" and t - self.t0 > self.t_max:
            self.estado = "listo" if len(self.muestras) >= 10 else "sin_tag"
            return True
        return False

    def como_dict(self, t: float) -> dict:
        return {"modo": self.modo, "dock": self.dock, "n": self.n, "lecturas": len(self.muestras),
                "estado": self.estado, "t": round(t - self.t0, 1), "resultado": self.resultado,
                "error": self.error}


# ===================================================================== cámara (ajedrez)
class CapturaTablero:
    """calibrar_camara dentro del nodo: toma cuadros de la cámara que ya está abierta, guarda
    los que muestran el tablero entero en una posición nueva y calcula los intrínsecos."""

    def __init__(self, columnas: int = 9, filas: int = 6, cuadro_mm: float = 25.0, fotos: int = 20,
                 carpeta: str | None = None):
        self.columnas, self.filas = int(columnas), int(filas)
        self.cuadro_mm = float(cuadro_mm)
        self.fotos = int(fotos)
        self.carpeta = carpeta
        self.pts_img: list = []
        self.tam = None
        self.estado = "inactiva"          # inactiva | capturando | calculando | calculada | error
        self.mensaje = ""
        self.ultimo_visto = None          # t del último cuadro con tablero
        self.resultado = None
        self._firmas: list = []
        self._t_ult = 0.0
        self._hilo = None
        self._parar = threading.Event()

    def _buscar(self, img):
        import cv2
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        ok, esq = cv2.findChessboardCorners(gris, (self.columnas, self.filas),
                                            cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE
                                            + cv2.CALIB_CB_FAST_CHECK)
        if not ok:
            return None, gris
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
        return cv2.cornerSubPix(gris, esq, (11, 11), (-1, -1), crit), gris

    def procesar(self, img, t: float | None = None) -> bool:
        """Un cuadro: True si se guardó como foto nueva."""
        import numpy as np
        t = time.monotonic() if t is None else t
        esq, gris = self._buscar(img)
        self.tam = gris.shape[::-1]
        if esq is None:
            return False
        self.ultimo_visto = t
        c = esq.reshape(-1, 2)
        firma = np.array([c[:, 0].mean(), c[:, 1].mean(), np.ptp(c[:, 0]), np.ptp(c[:, 1])])
        if any(np.abs(firma - f).max() < 25 for f in self._firmas) or t - self._t_ult < 1.0:
            return False
        self._firmas.append(firma)
        self._t_ult = t
        self.pts_img.append(esq)
        if self.carpeta:
            try:
                import cv2
                os.makedirs(self.carpeta, exist_ok=True)
                cv2.imwrite(os.path.join(self.carpeta, f"tablero_{len(self.pts_img):02d}.png"), img)
            except Exception:  # noqa: BLE001
                pass
        self.mensaje = f"foto {len(self.pts_img)}/{self.fotos}"
        return True

    def iniciar(self, proveedor, periodo: float = 0.4) -> None:
        """Captura en un hilo aparte: `proveedor()` devuelve el último cuadro BGR (o None)."""
        self.detener()
        self.estado = "capturando"
        self._parar.clear()

        def bucle():
            while not self._parar.is_set() and len(self.pts_img) < self.fotos:
                img = proveedor()
                if img is not None:
                    try:
                        self.procesar(img)
                    except Exception as e:  # noqa: BLE001
                        self.mensaje = f"error de OpenCV: {e}"
                self._parar.wait(periodo)
            if self.estado == "capturando":
                self.estado = "inactiva"
                self.mensaje = f"{len(self.pts_img)} fotos: listo para calcular" if self.pts_img else "sin fotos"
        self._hilo = threading.Thread(target=bucle, name="captura_tablero", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo is not None and self._hilo is not threading.current_thread():
            self._hilo.join(timeout=1.5)
        self._hilo = None
        if self.estado == "capturando":
            self.estado = "inactiva"

    def calcular(self) -> dict:
        import cv2
        import numpy as np
        if len(self.pts_img) < 8:
            raise ValueError(f"solo {len(self.pts_img)} fotos con el tablero: hacen falta 8 (mejor 15–20)")
        obj = np.zeros((self.columnas * self.filas, 3), np.float32)
        obj[:, :2] = np.mgrid[0:self.columnas, 0:self.filas].T.reshape(-1, 2) * (self.cuadro_mm / 1000.0)
        self.estado = "calculando"
        rms, K, dist, _, _ = cv2.calibrateCamera([obj] * len(self.pts_img), self.pts_img, self.tam, None, None)
        ancho, alto = self.tam
        fov = 2 * math.degrees(math.atan(ancho / (2 * K[0, 0])))
        self.resultado = {"fx": float(K[0, 0]), "fy": float(K[1, 1]), "cx": float(K[0, 2]), "cy": float(K[1, 2]),
                          "dist": [float(x) for x in dist.ravel()], "rms_px": float(rms), "fov_h_deg": float(fov),
                          "ancho": int(ancho), "alto": int(alto), "fotos": len(self.pts_img)}
        self.estado = "calculada"
        self.mensaje = f"rms {rms:.3f} px · FOV {fov:.1f}°"
        return self.resultado

    def texto_yaml(self) -> str:
        """Mismo formato que escribe calibrar_camara."""
        r = self.resultado
        return ("# Intrínsecos de la cámara del carrito (tablero CALIBRACIÓN, "
                f"{time.strftime('%Y-%m-%d %H:%M')}, {r['fotos']} fotos, rms {r['rms_px']:.3f} px)\n"
                f"ancho: {r['ancho']}\nalto: {r['alto']}\n"
                f"fx: {r['fx']:.4f}\nfy: {r['fy']:.4f}\ncx: {r['cx']:.4f}\ncy: {r['cy']:.4f}\n"
                "dist: [" + ", ".join(f"{d:.6f}" for d in r["dist"]) + "]\n"
                f"fov_h_deg: {r['fov_h_deg']:.2f}\nrms_px: {r['rms_px']:.4f}\n")

    def como_dict(self, t: float | None = None) -> dict:
        t = time.monotonic() if t is None else t
        return {"estado": self.estado, "fotos": len(self.pts_img), "objetivo": self.fotos,
                "columnas": self.columnas, "filas": self.filas, "cuadro_mm": self.cuadro_mm,
                "mensaje": self.mensaje, "resultado": self.resultado,
                "viendo": bool(self.ultimo_visto and t - self.ultimo_visto < 1.0)}


# ===================================================================== panel
def _n(x, nd=4):
    return None if x is None else round(float(x), nd)


class PanelCalibracion:
    """GET/POST /api/calibracion. El nodo (o la demo) da:
      aplicar_rueda(r, b) -> (ok, mensaje)   cambia los parámetros de odom_corrector en vivo
      rueda_vivo() -> dict | None            lo último que respondió odom_corrector
      camara: objeto con ultimo_cuadro(), k, montaje, recargar_intrinsecos(ruta) (o None)
      al_montaje(MontajeCamara)              montaje nuevo en vivo (cámara real o simulada)
    """

    def __init__(self, piloto, lock, ruta_rueda: str | None, aplicar_rueda=None, rueda_vivo=None,
                 camara=None, al_montaje=None, log=None):
        self.p = piloto
        self.lock = lock
        self.ruta_rueda = ruta_rueda
        self.aplicar_rueda = aplicar_rueda
        self.rueda_vivo = rueda_vivo or (lambda: None)
        self.camara = camara
        self.al_montaje = al_montaje or (lambda m: None)
        self.log = log or (lambda *a: None)
        self._rueda = None
        self._rueda_mtime = None
        self.captura: CapturaTablero | None = None
        self.ultimo_guardado: dict = {}

    # ------------------------------------------------------------------ rutas
    @property
    def cfg(self):
        return self.p.cfg

    def ruta_config(self) -> str | None:
        return getattr(self.cfg, "ruta", None)

    def ruta_camara(self) -> str | None:
        r = self.cfg.camara.archivo_intrinsecos
        if r and not os.path.isabs(r):
            r = os.path.join(self.cfg.carpeta_config, r)
        return r

    def rueda(self) -> dict:
        m = os.path.getmtime(self.ruta_rueda) if self.ruta_rueda and os.path.exists(self.ruta_rueda) else None
        if self._rueda is None or m != self._rueda_mtime:
            self._rueda = leer_rueda(self.ruta_rueda)
            self._rueda_mtime = m
        return self._rueda

    def rueda_actual(self) -> tuple[float | None, float | None]:
        """r y b con los que está corriendo la odometría (en vivo si se sabe; si no, el archivo)."""
        v = self.rueda_vivo() or {}
        f = self.rueda()
        return (v.get("r") if v.get("r") else f.get("r"), v.get("b") if v.get("b") else f.get("b"))

    # ------------------------------------------------------------------ estado
    def estado(self) -> dict:
        t = time.monotonic()
        with self.lock:
            p = self.p
            pil = p.calib_estado()
            cal = self.cfg.calibracion
            m = self.cfg.montaje
            docks = p._docks_info()
            escalas = {"cd": round(p.esc.cd, 4), "ca": round(p.esc.ca, 4),
                       "cd_base": float(cal.cd_inicial), "ca_base": float(cal.ca_inicial),
                       "alpha": float(cal.alpha), "paso_max": float(cal.paso_max),
                       "limite_inf": float(cal.limite_inf), "limite_sup": float(cal.limite_sup),
                       "historia": [{"etiqueta": h["etiqueta"], "cd": round(h["cd"], 4), "ca": round(h["ca"], 4),
                                     "cd_medido": _n(h.get("cd_medido")), "ca_medido": _n(h.get("ca_medido"))}
                                    for h in p.esc.historia[-40:]],
                       "estabilidad": p._metricas().get("estabilidad")}
            editable = p.estado in ("ESPERA", "FIN")
            estado_p = p.estado
        f = self.rueda()
        r_act, b_act = self.rueda_actual()
        vivo = self.rueda_vivo()
        sug = None
        if r_act and b_act:
            rs, bs = rueda_desde_escalas(r_act, b_act, escalas["cd"], escalas["ca"])
            sug = {"r": round(rs, 5), "b": round(bs, 5),
                   "cambia": abs(escalas["cd"] - 1) > 5e-4 or abs(escalas["ca"] - 1) > 5e-4}
        cam = {"backend": self.cfg.camara.backend, "archivo": estado_camara_yaml(self.ruta_camara()),
               "fov_h_deg": float(self.cfg.camara.fov_h_deg), "tag_mm": float(self.cfg.camara.tag_tamano_m) * 1000,
               "familia": self.cfg.camara.familia, "ancho": int(self.cfg.camara.ancho), "alto": int(self.cfg.camara.alto),
               "captura_posible": bool(self.camara is not None and hasattr(self.camara, "ultimo_cuadro")),
               "intrinsecos_en_uso": None}
        k = getattr(self.camara, "k", None) if self.camara is not None else None
        if k is not None:
            cam["intrinsecos_en_uso"] = {"fx": round(k.fx, 2), "fy": round(k.fy, 2), "cx": round(k.cx, 2),
                                         "cy": round(k.cy, 2), "origen": k.origen}
        if self.captura is not None:
            cam["captura"] = self.captura.como_dict(t)
        return {
            "estado": estado_p, "editable": editable,
            "rueda": {"archivo": f.get("ruta"), "error": f.get("error"),
                      "r": f.get("r"), "b": f.get("b"), "r0": f.get("r0"), "b0": f.get("b0"),
                      "vivo": vivo, "r_actual": r_act, "b_actual": b_act,
                      "k_lin": round(r_act / f["r0"], 5) if r_act and f.get("r0") else None,
                      "k_ang": round((r_act / f["r0"]) * (f["b0"] / b_act), 5) if r_act and b_act and f.get("r0") else None,
                      "limites": {"r": [R_MIN, R_MAX], "b": [B_MIN, B_MAX], "cambio_max": CAMBIO_MAX}},
            "sugerencia_escalas": sug,
            "ensayo": pil["ensayo"], "medidor": pil["medidor"], "requiere_cero": pil["requiere_cero"],
            "camara": cam,
            "montaje": {"x": round(m.x, 4), "y": round(m.y, 4), "yaw_deg": round(math.degrees(m.yaw), 3),
                        "pitch_deg": round(math.degrees(m.pitch), 2)},
            "docks": docks, "docks_origen": getattr(self.cfg, "docks_origen", "carrera.yaml"),
            "dock_frames": getattr(self.cfg, "ruta_dock_frames", None),
            "sentido": self.cfg.sentido, "sentido_natural": getattr(self.cfg, "sentido_natural", None),
            "escalas": escalas,
            "archivos": {"carrera": self.ruta_config(), "wheel_params": self.ruta_rueda,
                         "camara": self.ruta_camara(),
                         "destinos_carrera": YE.destinos(self.ruta_config()) if self.ruta_config() else []},
            "ultimo_guardado": self.ultimo_guardado,
        }

    # ------------------------------------------------------------------ acciones
    def accion(self, nombre: str, datos: dict | None) -> tuple[bool, str]:
        datos = dict(datos or {})
        f = getattr(self, "_c_" + str(nombre), None)
        if f is None:
            return False, f"acción de calibración desconocida: {nombre}"
        try:
            return f(**datos)
        except (TypeError, ValueError, YE.ErrorYaml) as e:
            return False, str(e)

    def _editable(self) -> str | None:
        if self.p.estado not in ("ESPERA", "FIN"):
            return "en carrera: la calibración se usa antes de iniciar o con la tanda terminada"
        return None

    def _guardado(self, que: str, archivos: list[str]) -> None:
        self.ultimo_guardado = {"que": que, "archivos": archivos, "hora": time.strftime("%H:%M:%S")}
        with self.lock:
            self.p._log(f"calibración guardada: {que} → {', '.join(os.path.basename(a) for a in archivos)}",
                        tipo="calib", ros=False)

    def _p(self, accion: str, **kw) -> tuple[bool, str]:
        with self.lock:
            return self.p.accion(accion, **kw)

    # ---- odometría
    def _c_rueda_guardar(self, r=None, b=None, reset_escalas=False, origen="manual", **_):
        if (m := self._editable()):
            return False, m
        f = self.rueda()
        if f.get("error"):
            return False, f["error"]
        r_act, b_act = self.rueda_actual()
        r = float(r) if r not in (None, "") else r_act
        b = float(b) if b not in (None, "") else b_act
        err = validar_rueda(r, b, r_act, b_act)
        if err:
            return False, err
        pref = tuple(f["prefijo"])
        archivos = YE.editar_archivo(self.ruta_rueda, [(pref + ("wheel_radius",), r),
                                                       (pref + ("wheel_separation",), b)], decimales=5)
        self._rueda = None
        msg_vivo = "se aplica al relanzar odom_corrector"
        if self.aplicar_rueda is not None:
            ok, msg_vivo = self.aplicar_rueda(r, b)
        self._guardado(f"wheel_radius={r:.5f} m, wheel_separation={b:.5f} m ({origen})", archivos)
        if reset_escalas:
            self._p("escalas_fijar", cd=1.0, ca=1.0, motivo="pasadas a wheel_params")
            cal = self.cfg.calibracion
            if abs(float(cal.cd_inicial) - 1) > 1e-9 or abs(float(cal.ca_inicial) - 1) > 1e-9:
                self._c_escalas_guardar_base(cd=1.0, ca=1.0)
        return True, f"guardado r={r:.5f} m, b={b:.5f} m · {msg_vivo}"

    def _c_ensayo_recta(self, distancia=1.0, **_):
        if (m := self._editable()):
            return False, m
        r, b = self.rueda_actual()
        return self._p("calib_recta", distancia=float(distancia), r=r, b=b)

    def _c_ensayo_giro(self, angulo=360.0, **_):
        if (m := self._editable()):
            return False, m
        r, b = self.rueda_actual()
        return self._p("calib_giro", angulo_deg=float(angulo), r=r, b=b)

    def _c_ensayo_cancelar(self, **_):
        return self._p("calib_cancelar")

    def _c_ensayo_aplicar(self, real=None, **_):
        """real = metros (recta) o grados (giro) medidos a mano: calcula y guarda."""
        if (m := self._editable()):
            return False, m
        with self.lock:
            e = self.p.ensayo
            if e is None or e.estado != "listo":
                return False, "primero corre un ensayo y espera a que termine"
            res = e.resultado()
            tipo, r_e, b_e = e.tipo, e.r, e.b
        if real in (None, ""):
            return False, "escribe la medida real"
        real = float(real)
        r_act, b_act = self.rueda_actual()
        if tipo == "recta":
            if real > 5:  # vino en cm
                real /= 100.0
            r_new = r_corregido(r_e or r_act, res["d_odom_m"], real)
            ok, msg = self._c_rueda_guardar(r=r_new, b=b_act, origen=f"recta: cinta {real:.3f} m / odom {res['d_odom_m']:.3f} m")
            prop = round(r_new, 5)
        else:
            b_new = b_corregido(b_e or b_act, res["ang_odom_deg"], real)
            ok, msg = self._c_rueda_guardar(r=r_act, b=b_new, origen=f"giro: real {real:.1f}° / odom {res['ang_odom_deg']:.1f}°")
            prop = round(b_new, 5)
        with self.lock:
            if self.p.ensayo is e:
                e.medida, e.propuesta, e.aplicado = real, prop, ok
        return ok, msg

    def _c_rueda_desde_escalas(self, **_):
        r, b = self.rueda_actual()
        if not (r and b):
            return False, "no se conocen r y b"
        with self.lock:
            cd, ca = self.p.esc.cd, self.p.esc.ca
        rs, bs = rueda_desde_escalas(r, b, cd, ca)
        return True, f"propuesta r={rs:.5f} m, b={bs:.5f} m (cd {cd:.4f}, ca {ca:.4f})"

    # ---- escalas
    def _c_escalas_reset(self, **_):
        if (m := self._editable()):
            return False, m
        return self._p("escalas_reset")

    def _c_escalas_guardar_base(self, cd=None, ca=None, **_):
        if (m := self._editable()):
            return False, m
        with self.lock:
            cd = float(self.p.esc.cd if cd is None else cd)
            ca = float(self.p.esc.ca if ca is None else ca)
        cal = self.cfg.calibracion
        if not (cal.limite_inf <= cd <= cal.limite_sup and cal.limite_inf <= ca <= cal.limite_sup):
            return False, "cd o ca fuera de los límites de calibracion"
        archivos = YE.editar_archivo(self.ruta_config(), [(("calibracion", "cd_inicial"), cd),
                                                          (("calibracion", "ca_inicial"), ca)], decimales=4)
        with self.lock:
            cal.cd_inicial, cal.ca_inicial = cd, ca
            self.cfg.crudo["calibracion"]["cd_inicial"] = cd
            self.cfg.crudo["calibracion"]["ca_inicial"] = ca
        self._guardado(f"base cd={cd:.4f}, ca={ca:.4f}", archivos)
        return True, f"base guardada: cd {cd:.4f}, ca {ca:.4f}"

    # ---- tag y montaje
    def _c_medir_tag(self, dock=None, n=40, **_):
        return self._p("calib_medir", modo="medir", dock=dock, n=int(n))

    def _c_montaje_medir(self, dock=None, n=60, **_):
        if (m := self._editable()):
            return False, m
        return self._p("calib_medir", modo="montaje", dock=dock, n=int(n))

    def _c_montaje_guardar(self, x=None, yaw_deg=None, **_):
        if (m := self._editable()):
            return False, m
        with self.lock:
            md = self.p.medidor
            res = md.resultado if md is not None and md.modo == "montaje" else None
        if res is None or "montaje" not in res:
            return False, "primero mide el montaje con el carrito en la cruz"
        nuevo = dict(res["montaje"])
        if x is not None:
            nuevo["x"] = float(x)
        if yaw_deg is not None:
            nuevo["yaw_deg"] = float(yaw_deg)
        if not (-0.10 <= nuevo["x"] <= 0.40) or abs(nuevo["yaw_deg"]) > 20:
            return False, f"montaje sospechoso (x {nuevo['x']:.3f} m, yaw {nuevo['yaw_deg']:.2f}°): revisa la posición del carrito"
        return self._guardar_montaje(nuevo)

    def _guardar_montaje(self, nuevo: dict):
        valor = {"x": float(nuevo["x"]), "y": float(nuevo["y"]), "yaw_deg": float(nuevo["yaw_deg"]),
                 "pitch_deg": float(nuevo["pitch_deg"])}
        archivos = YE.editar_archivo(self.ruta_config(), [(("camara", "montaje"), valor)], decimales=4)
        m = MontajeCamara(valor["x"], valor["y"], math.radians(valor["yaw_deg"]), math.radians(valor["pitch_deg"]))
        with self.lock:
            self.cfg.montaje = m
            self.cfg.crudo["camara"]["montaje"] = dict(valor)
        self.al_montaje(m)
        self._guardado(f"montaje x={valor['x']:.4f} m, yaw={valor['yaw_deg']:.3f}°", archivos)
        return True, f"montaje guardado y aplicado: x {valor['x']:.4f} m · yaw {valor['yaw_deg']:+.3f}°"

    def _c_montaje_manual(self, x, y, yaw_deg, pitch_deg, **_):
        if (m := self._editable()):
            return False, m
        return self._guardar_montaje({"x": float(x), "y": float(y), "yaw_deg": float(yaw_deg),
                                      "pitch_deg": float(pitch_deg)})

    # ---- cámara
    def _c_camara_captura(self, activa=True, columnas=9, filas=6, cuadro_mm=25.0, fotos=20, **_):
        if self.camara is None or not hasattr(self.camara, "ultimo_cuadro"):
            return False, "sin cámara real en este nodo (backend sim o ninguno): usa calibrar_camara"
        if not activa:
            if self.captura is not None:
                self.captura.detener()
            return True, "captura detenida"
        if (m := self._editable()):
            return False, m
        carpeta = os.path.join(self.cfg.registro.carpeta, "calib_fotos", time.strftime("%Y%m%d_%H%M%S"))
        self.captura = CapturaTablero(columnas, filas, cuadro_mm, fotos, carpeta)
        self.captura.iniciar(self.camara.ultimo_cuadro)
        return True, f"captura del tablero {int(columnas)}x{int(filas)} esquinas: muévelo despacio"

    def _c_camara_calcular(self, **_):
        if self.captura is None:
            return False, "primero captura el tablero"
        self.captura.detener()
        res = self.captura.calcular()
        if res["rms_px"] > 1.0:
            return False, f"rms {res['rms_px']:.2f} px (malo): repite la captura con el tablero plano y bien iluminado"
        ruta = self.ruta_camara()
        archivos = YE.escribir_texto(ruta, self.captura.texto_yaml())
        self._recargar_camara()
        self._guardado(f"camara.yaml (rms {res['rms_px']:.3f} px, FOV {res['fov_h_deg']:.1f}°)", archivos)
        return True, f"intrínsecos guardados: rms {res['rms_px']:.3f} px · FOV {res['fov_h_deg']:.1f}°"

    def _recargar_camara(self) -> str:
        if self.camara is None or not hasattr(self.camara, "recargar_intrinsecos"):
            return "sin cámara en este nodo"
        return self.camara.recargar_intrinsecos(self.ruta_camara(), self.cfg.camara)

    def _c_camara_recargar(self, **_):
        return True, self._recargar_camara()

    # ---- carrera
    def _c_carrera_guardar(self, **_):
        if self.p.estado != "ESPERA":
            return False, "se guarda antes de iniciar (PREVIO A SALIDA)"
        E = self.cfg.estaciones
        cambios = [(("estacion_inicial",), int(self.p.estacion_inicial)), (("sentido",), str(self.cfg.sentido)),
                   (("estaciones", "modo"), str(E.modo)), (("estaciones", "t_temporizador_s"), float(E.t_temporizador_s))]
        archivos = YE.editar_archivo(self.ruta_config(), cambios, despues_de="estacion_inicial", decimales=1,
                                     comentarios={("sentido",): "horario (giros a la derecha) | antihorario (izquierda)"})
        self._guardado(f"carrera: E{self.p.estacion_inicial}, {self.cfg.sentido}, espera {E.modo}"
                       f"{f' {E.t_temporizador_s:g} s' if E.modo == 'temporizador' else ''}", archivos)
        return True, "guardado como predeterminado en carrera.yaml"
