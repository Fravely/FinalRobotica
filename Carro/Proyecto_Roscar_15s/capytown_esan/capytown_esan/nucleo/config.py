"""Configuración de la carrera: un solo YAML (config/carrera.yaml) sobre estos valores.

Las variables de entorno GRANPRIX_EQUIPO, GRANPRIX_BROKER y GRANPRIX_MQTT_CLAVE ganan al
YAML, como pide la arquitectura del curso (03-microros-pi5-carrito.md).

Si `dock_frames` apunta a un archivo (por ejemplo docks/dock_frames.yaml del curso), los docks
salen de ahí; si no se puede leer, se avisa y se usan los `docks:` de carrera.yaml.

`sentido` (horario | antihorario) decide hacia qué lado gira el carrito en las esquinas con el
orden oficial E1 -> E2 -> E3 -> E4. Si la geometría de los docks gira al otro lado, se refleja
(y, rumbo y tag_lateral) para que el planificador gire como se pidió; el tag sigue quedando de
frente al llegar y la regla de piezas no cambia. `cfg.docks_base` guarda los docks leídos.
"""
from __future__ import annotations

import copy
import math
import os
from types import SimpleNamespace

from .geometria import Dock, MontajeCamara, wrap

# Geometría del reto (sección 4): docks en cm D1 (40,40), D2 (240,40), D3 (240,240),
# D4 (40,240); recorrido antihorario; el carrito llega a E1 mirando al sur.
DOCKS_RETO = [
    {"numero": 1, "x": 0.40, "y": 0.40, "rumbo_deg": -90.0, "tag_id": 1, "tag_distancia": 0.40},
    {"numero": 2, "x": 2.40, "y": 0.40, "rumbo_deg": 0.0, "tag_id": 2, "tag_distancia": 0.40},
    {"numero": 3, "x": 2.40, "y": 2.40, "rumbo_deg": 90.0, "tag_id": 3, "tag_distancia": 0.40},
    {"numero": 4, "x": 0.40, "y": 2.40, "rumbo_deg": 180.0, "tag_id": 4, "tag_distancia": 0.40},
]

POR_DEFECTO = {
    "equipo": 10,
    "modo": "ensayo",            # ensayo | carrera
    "estrategia": "recal",       # recal | reset | abierta (las tres del simulador)
    "vueltas": 4,
    "tiempo_max_s": 720.0,
    "cuenta_regresiva_s": 3.0,
    "estacion_inicial": 1,       # E1..E4: dónde arranca (el reto: E1; el tablero lo cambia antes de iniciar)
    # hacia dónde gira en las esquinas (visto desde arriba): antihorario = a la izquierda (+90°),
    # como los docks del reto; horario = a la derecha (-90°). El tablero lo cambia antes de iniciar
    "sentido": "antihorario",
    "dock_frames": None,         # ruta a dock_frames.yaml (relativa a la carpeta de este YAML)
    "red": {
        "broker": "192.168.50.10",
        "puerto": 1883,
        "usuario": None,          # None -> carritoNN
        "requiere_broker": False,
        "requiere_turno": False,
        "timeout_enlace_s": 1.5,
        "intervalo_ping_s": 0.5,
        # vigilante: auto = detiene el carrito al perder el broker si las estaciones son MQTT
        # (o si requiere_broker); siempre | nunca (en modo carrera siempre está activo)
        "vigilante": "auto",
        "ntp": "192.168.50.10",
        "ntp_max_ms": 50.0,       # alerta del tablero si el desfase pasa de esto
        "ntp_periodo_s": 15.0,
        "telemetria_hz": 5.0,
    },
    "estaciones": {
        # mqtt = OFICIAL MQTT (solicitud/resultado) | temporizador = espera fija mientras el
        # JetCobot hace su rutina | local = sin brazos (el carrito "hace" el cambio)
        "modo": "mqtt",
        "t_temporizador_s": 20.0,    # TEMPORIZADOR: de 5 a 30 s (se ajusta en el tablero)
        "t_cambio_local_s": 3.0,
        "t_max_respuesta_s": 4.0,
        "t_max_cambio_s": 15.0,
        # ok=false de la estación (con o sin motivo): vuelve a medir, corrige y reenvía hasta
        # este número de veces; al rechazo siguiente, FALLA
        "reintentos_rechazo": 2,
        # pieza que trae el carrito -> pieza con la que sale
        "piezas": {1: [None, "A"], 2: ["A", "B"], 3: ["B", "C"], 4: ["C", None]},
    },
    "movimiento": {
        "v_lineal": 0.10,
        "v_angular": 0.50,
        "v_lenta": 0.04,
        "w_lenta": 0.20,
        "zona_lenta_m": 0.10,
        "zona_lenta_deg": 15.0,
        "anticipo_m": 0.004,
        "anticipo_deg": 1.0,
        # el anticipo se escala con la velocidad comandada al frenar: igual que antes a v_lenta,
        # pero las correcciones de pocos mm o grados ya no se dan por hechas antes de empezar
        "anticipo_escalado": True,
        "acel_lineal": 0.40,
        "acel_angular": 2.0,
        "kp_rumbo": 1.5,
        "w_max_rumbo": 0.25,
        "fuente_giro": "odom",    # odom | imu
        "pausa_entre_s": 0.30,
        # en el final de cada tramo apunta al centro del tag del dock siguiente
        "servo_tag": True,
        "servo_desde_m": 0.70,
        "kp_servo": 1.2,
        "max_lineal": 0.20,       # límite del reto
        "max_angular": 0.80,
    },
    "pit": {
        "tol_pos_m": 0.04,
        "tol_ang_deg": 6.0,
        "margen_pos_m": 0.005,       # se acepta el acople con 3,5 cm y 5° (el juez mira el video)
        "margen_ang_deg": 1.0,
        "max_reintentos": 2,
        "ajuste_fino": True,
        # ajuste fino (no es reintento): corrige dx y dθ si pasan de esto, con tiempo suficiente
        "fino_dx_m": 0.003,
        "fino_ang_deg": 0.5,
        "fino_hasta_s": 2.5,         # solo si el pit lleva menos de esto (meta: pit ≤ 10 s)
        "fino_remedir": False,       # False: tras el ajuste fino envía la pose prevista y sigue midiendo quieto
        # reintento de acople: giro + avance si el error lateral cabe; si no, reaproximación
        "lateral_directo_m": 0.030,
        "retroceso_m": 0.08,
        "reaproximacion": {"zona_lenta_m": 0.04, "zona_lenta_deg": 8.0, "pausa_s": 0.12},
        "asentar_s": 0.25,
        "muestras_min": 8,
        "t_medicion_max_s": 1.5,
        "t_pit_max_s": 10.0,
        # sin tag al frenar: saltar = registra, gira 90° y sigue a la siguiente estación (regla
        # del tablero) | buscar = gira ±busqueda_deg (cuenta como reintento) y luego FALLA
        "sin_tag": "saltar",
        "busqueda_deg": 10.0,
        # fusión del rumbo del tag con el de la odometría (ver nucleo/piloto.py)
        "fusion_rumbo": True,
        "sigma_tag_deg": 2.0,        # ruido de dth por imagen [PENDIENTE: M3 -> tagA]
        "muestras_indep": 15,        # tope de imágenes que cuentan como independientes
        "sigma_giro_deg": 2.0,       # error de rumbo por giro de 90° [PENDIENTE: M2 -> sth]
        "sigma_avance_deg_m": 0.5,   # deriva de rumbo por metro recto [PENDIENTE: M1 -> sdh]
        "sigma_inicial_deg": 3.0,    # carrito puesto a mano en E1
    },
    "calibracion": {
        "alpha": 0.35,
        "paso_max": 0.02,
        "cd_inicial": 1.0,
        "ca_inicial": 1.0,
        "giro_min_deg": 45.0,
        "limite_inf": 0.85,
        "limite_sup": 1.15,
    },
    "camara": {
        "backend": "camara",      # camara | ros | sim | ninguno
        "dispositivo": 0,
        "topico_imagen": "/image_raw",
        "ancho": 640,
        "alto": 480,
        "fps": 15,
        "archivo_intrinsecos": "camara.yaml",
        "fov_h_deg": 70.0,
        "tag_tamano_m": 0.060,
        "familia": "tag36h11",
        "detector": "auto",       # auto | pupil | aruco
        # dónde va la cámara en el carrito [PENDIENTE: medir; yaw_deg con calibrar_montaje]
        "montaje": {"x": 0.12, "y": 0.0, "yaw_deg": 0.0, "pitch_deg": 0.0},
        "servo_s1": None,
        "servo_s2": None,
    },
    "docks": copy.deepcopy(DOCKS_RETO),
    "registro": {
        "carpeta": "/root/yahboomcar_ws/evidencia",
        "video": True,
        "bag": True,
        "sensores_hz": 10.0,
        "topicos_bag": ["/odom", "/odom_raw", "/cmd_vel", "/cmd_vel_auto", "/tf", "/tf_static",
                        "/imu", "/battery", "/battery_state", "/pit/medicion",
                        "/pit/calibracion", "/scan"],
        # la predicción firmada; se copia a la carpeta de cada tanda (ver nucleo/prediccion.py)
        "prediccion": "/root/yahboomcar_ws/prediccion.json",
    },
    "tablero": {
        "puerto": 8080,
        "video_solo_con_turno": True,
        "fps_video": 8,
        "requiere_verificacion": False,   # «Bloque verificado sobre el Roscar» obligatorio para iniciar
        "controles_dev": "auto",          # auto = solo en modo ensayo | si | no
    },
}

ESTRATEGIAS = ("recal", "reset", "abierta")
SENTIDOS = ("antihorario", "horario")
NOMBRE_SENTIDO = {"antihorario": "Antihorario", "horario": "Horario"}
MODOS_ESTACION = ("mqtt", "temporizador", "local")
T_TEMPORIZADOR_MIN, T_TEMPORIZADOR_MAX = 5.0, 30.0


class ErrorConfig(ValueError):
    pass


def _mezclar(base: dict, encima: dict, ruta: str = "", avisos: list | None = None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (encima or {}).items():
        clave = f"{ruta}{k}"
        if k not in base:
            if avisos is not None:
                avisos.append(f"clave desconocida en la configuración: {clave}")
            out[k] = v
        elif isinstance(base[k], dict) and isinstance(v, dict) and k != "piezas":
            out[k] = _mezclar(base[k], v, clave + ".", avisos)
        else:
            out[k] = v
    return out


def _ns(d):
    if isinstance(d, dict):
        return SimpleNamespace(**{str(k): _ns(v) for k, v in d.items()})
    return d


def cargar(ruta: str | None = None, extra: dict | None = None, entorno: bool = True):
    """Devuelve (cfg, avisos). `cfg` tiene atributos por sección y `cfg.dock(n)`."""
    avisos: list[str] = []
    datos: dict = {}
    if ruta:
        import yaml  # viene con ROS 2 (python3-yaml)
        with open(ruta, encoding="utf-8") as f:
            datos = yaml.safe_load(f) or {}
        if "/**" in datos:  # admite el formato de parámetros de ROS 2
            datos = datos["/**"].get("ros__parameters", {})
    crudo = _mezclar(POR_DEFECTO, datos, "", avisos)
    if extra:
        crudo = _mezclar(crudo, extra, "", avisos)
    if entorno:
        if os.environ.get("GRANPRIX_EQUIPO"):
            crudo["equipo"] = int(os.environ["GRANPRIX_EQUIPO"])
        if os.environ.get("GRANPRIX_BROKER"):
            crudo["red"]["broker"] = os.environ["GRANPRIX_BROKER"]
    carpeta = os.path.dirname(os.path.abspath(ruta)) if ruta else os.getcwd()
    origen_docks, ruta_df = "carrera.yaml" if ruta else "por defecto", None
    if crudo.get("dock_frames"):
        ruta_df = str(crudo["dock_frames"])
        if not os.path.isabs(ruta_df):
            ruta_df = os.path.join(carpeta, ruta_df)
        try:
            from .docks import leer_dock_frames
            crudo["docks"] = leer_dock_frames(ruta_df)
            origen_docks = os.path.basename(ruta_df)
        except Exception as e:  # noqa: BLE001  (un archivo raro no deja al carrito sin docks)
            avisos.append(f"dock_frames: {e} (se usan los docks de carrera.yaml)")
    cfg = _validar(crudo, avisos)
    cfg.ruta = ruta
    cfg.carpeta_config = carpeta
    cfg.docks_origen = origen_docks
    cfg.ruta_dock_frames = ruta_df
    return cfg, avisos


def docks_desde_lista(lista: list) -> dict:
    """{numero: Dock} desde dicts con numero, x, y (m), rumbo_deg, tag_id, tag_distancia."""
    docks = []
    for d in lista:
        docks.append(Dock(numero=int(d["numero"]), x=float(d["x"]), y=float(d["y"]),
                          rumbo=math.radians(float(d["rumbo_deg"])),
                          tag_id=int(d.get("tag_id", d["numero"])),
                          tag_distancia=float(d.get("tag_distancia", 0.40)),
                          tag_lateral=float(d.get("tag_lateral", 0.0))))
    numeros = sorted(d.numero for d in docks)
    if numeros != [1, 2, 3, 4]:
        raise ErrorConfig(f"se esperaban los docks 1 a 4 (hay {numeros})")
    return {d.numero: d for d in docks}


def _validar(crudo: dict, avisos: list) -> SimpleNamespace:
    eq = int(crudo["equipo"])
    if not 1 <= eq <= 99:
        raise ErrorConfig(f"equipo debe ir de 1 a 99 (es {eq})")
    if crudo["estrategia"] not in ESTRATEGIAS:
        raise ErrorConfig(f"estrategia debe ser una de {ESTRATEGIAS}")
    if crudo["modo"] not in ("ensayo", "carrera"):
        raise ErrorConfig("modo debe ser ensayo o carrera")
    if int(crudo["estacion_inicial"]) not in (1, 2, 3, 4):
        raise ErrorConfig("estacion_inicial debe ser 1, 2, 3 o 4")
    crudo["sentido"] = str(crudo["sentido"]).strip().lower()
    if crudo["sentido"] not in SENTIDOS:
        raise ErrorConfig(f"sentido debe ser uno de {SENTIDOS}")
    crudo["estacion_inicial"] = int(crudo["estacion_inicial"])
    est = crudo["estaciones"]
    if est["modo"] not in MODOS_ESTACION:
        raise ErrorConfig(f"estaciones.modo debe ser uno de {MODOS_ESTACION}")
    t_tem = float(est["t_temporizador_s"])
    if not T_TEMPORIZADOR_MIN <= t_tem <= T_TEMPORIZADOR_MAX:
        avisos.append(f"estaciones.t_temporizador_s={t_tem:g} fuera de 5 a 30 s: se recorta")
        est["t_temporizador_s"] = min(T_TEMPORIZADOR_MAX, max(T_TEMPORIZADOR_MIN, t_tem))
    if int(est["reintentos_rechazo"]) < 0:
        raise ErrorConfig("estaciones.reintentos_rechazo no puede ser negativo")
    if crudo["red"]["vigilante"] not in ("auto", "siempre", "nunca"):
        raise ErrorConfig("red.vigilante debe ser auto, siempre o nunca")
    if crudo["pit"]["sin_tag"] not in ("saltar", "buscar"):
        raise ErrorConfig("pit.sin_tag debe ser saltar o buscar")
    if str(crudo["tablero"]["controles_dev"]) not in ("auto", "si", "no", "True", "False"):
        raise ErrorConfig("tablero.controles_dev debe ser auto, si o no")
    if crudo["modo"] == "carrera":
        if not crudo["red"]["requiere_broker"] or not crudo["red"]["requiere_turno"]:
            avisos.append("modo carrera: se fuerzan requiere_broker y requiere_turno")
        crudo["red"]["requiere_broker"] = True
        crudo["red"]["requiere_turno"] = True
        if est["modo"] == "local":
            avisos.append("modo carrera: estaciones.modo pasa de local a mqtt")
            est["modo"] = "mqtt"
    mov = crudo["movimiento"]
    if mov["v_lineal"] > mov["max_lineal"] + 1e-9 or mov["v_angular"] > mov["max_angular"] + 1e-9:
        raise ErrorConfig("v_lineal / v_angular superan el máximo del reto (0,20 m/s y 0,8 rad/s)")
    if mov["fuente_giro"] not in ("odom", "imu"):
        raise ErrorConfig("movimiento.fuente_giro debe ser odom o imu")
    cal = crudo["calibracion"]
    if not 0.0 < cal["alpha"] <= 1.0:
        raise ErrorConfig("calibracion.alpha debe estar en (0, 1]")
    piezas = {}
    for k, v in est["piezas"].items():
        piezas[int(k)] = (v[0], v[1])
    est["piezas"] = piezas

    cfg = _ns({k: v for k, v in crudo.items() if k not in ("docks",)})
    cfg.estaciones.piezas = piezas
    cfg.docks_base = docks_desde_lista(crudo["docks"])
    cfg.sentido_natural = sentido_de(cfg.docks_base)
    cfg.docks = docks_con_sentido(cfg.docks_base, crudo["sentido"])
    m = crudo["camara"]["montaje"]
    cfg.montaje = MontajeCamara(x=float(m["x"]), y=float(m["y"]),
                                yaw=math.radians(float(m["yaw_deg"])),
                                pitch=math.radians(float(m["pitch_deg"])))
    cfg.usuario_mqtt = crudo["red"]["usuario"] or f"carrito{eq:02d}"
    cfg.base_topico = f"granprix/eq{eq:02d}"
    cfg.crudo = crudo
    return cfg


def sentido_de(docks: dict) -> str:
    """Hacia dónde gira el recorrido E1 -> E2 -> E3 -> E4 (área con signo, x este, y norte)."""
    pts = [(docks[n].x, docks[n].y) for n in (1, 2, 3, 4)]
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    return "antihorario" if area > 0 else "horario"


def espejar_docks(docks: dict) -> dict:
    """Refleja la geometría sobre la línea media horizontal de los docks: mismas distancias y
    giros de 90°, pero al otro lado. El tag sigue de frente al carrito al llegar."""
    ys = [d.y for d in docks.values()]
    c = min(ys) + max(ys)
    return {n: Dock(numero=d.numero, x=d.x, y=round(c - d.y, 9), rumbo=wrap(-d.rumbo), tag_id=d.tag_id,
                    tag_distancia=d.tag_distancia, tag_lateral=-d.tag_lateral)
            for n, d in docks.items()}


def docks_con_sentido(base: dict, sentido: str) -> dict:
    return base if sentido_de(base) == sentido else espejar_docks(base)


def giro_salida(docks: dict, n: int) -> float:
    """Giro (rad, + izquierda) de la salida desde el dock n hacia el siguiente."""
    a, b = docks[n], docks[siguiente(n)]
    return wrap(math.atan2(b.y - a.y, b.x - a.x) - a.rumbo)


def controles_dev(cfg) -> bool:
    """Controles de prueba del tablero (tag visible, simular rechazo, bandera de prueba)."""
    v = str(cfg.tablero.controles_dev).lower()
    if v in ("si", "true"):
        return True
    if v in ("no", "false"):
        return False
    return cfg.modo == "ensayo"


def siguiente(n: int) -> int:
    return n % 4 + 1
