"""Tópicos y mensajes MQTT del contrato (docs/arquitectura/00-contrato-mqtt.md y
pc-race/contrato/modelos.py), con los campos que agrega el enunciado del reto como
opcionales: el contrato dice que un campo nuevo se agrega como opcional y no sube `v`,
y Race Control ignora los campos extra.

Al leer se acepta el vocabulario de los dos documentos (por ejemplo, estados de estación
LIBRE/ESPERANDO/CAMBIANDO/LISTA/OFFLINE del contrato y libre/acoplando/intercambiando/falla
del enunciado).
"""
from __future__ import annotations

import json
import math

V = 1
RAIZ = "granprix"

T_ESTADO_CARRERA = f"{RAIZ}/carrera/estado"
T_BANDERA = f"{RAIZ}/carrera/bandera"


def t_turno(eq: int) -> str:
    return f"{RAIZ}/eq{eq:02d}/turno"


def t_carrito(eq: int, canal: str) -> str:
    return f"{RAIZ}/eq{eq:02d}/{canal}"


def t_estacion(n: int, canal: str) -> str:
    return f"{RAIZ}/estacion/{n}/{canal}"


def suscripciones(eq: int) -> list[tuple[str, int]]:
    """Lo que el ACL del contrato deja leer al carrito NN."""
    return [(T_ESTADO_CARRERA, 1), (T_BANDERA, 1), (t_turno(eq), 1),
            (f"{RAIZ}/estacion/+/estado", 1), (f"{RAIZ}/estacion/+/resultado", 1)]


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def solicitud(ts, eq, dock, vuelta, ident, dx, dy, dth_rad, pieza):
    return {"v": V, "ts": ts, "equipo": eq, "dock": dock, "vuelta": vuelta, "id": ident,
            "pose": {"dx": _r(dx), "dy": _r(dy), "dth": _r(math.degrees(dth_rad), 2)},
            "pieza_trae": pieza}


def evento(ts, eq, tipo, subtipo=None, declarada=True, estacion=None, origen=None,
           detalle="", episodio=None, **extra):
    m = {"v": V, "ts": ts, "t": ts, "equipo": eq, "tipo": tipo, "declarada": declarada,
         "origen": origen, "detalle": detalle}
    if subtipo is not None:
        m["subtipo"] = subtipo
    if estacion is not None:
        m["estacion"] = estacion
    if episodio is not None:
        m["episodio"] = episodio
    m.update(extra)
    return m


def vuelta(ts, eq, v, intervenciones):
    return {"v": V, "ts": ts, "equipo": eq, "numero": v.numero,
            "t_inicio": v.t_inicio_pared, "t_fin": v.t_fin_pared,
            "tiempo": _r(v.tiempo, 2), "sectores": [_r(s, 2) for s in v.sectores],
            "valida": v.valida, "limpia": v.limpia, "intervenciones": intervenciones,
            "estaciones": [e for e, _ in v.pits_ok]}


def telemetria(ts, eq, pose, vel, omega, bateria, vuelta_n, estado, pieza, cd, ca):
    return {"v": V, "ts": ts, "t": ts, "equipo": eq,
            "pose": {"x": _r(pose.x), "y": _r(pose.y), "th": _r(math.degrees(pose.th), 2)},
            "x": _r(pose.x), "y": _r(pose.y), "th": _r(math.degrees(pose.th), 2),
            "velocidad": _r(vel, 3), "omega": _r(omega, 3), "bateria": _r(bateria, 2),
            "vuelta": vuelta_n, "estado": estado, "pieza": pieza,
            "escalas": {"cd": _r(cd), "ca": _r(ca)}}


def estado_carrito(ts, eq, en_linea: bool):
    return {"v": V, "ts": ts, "equipo": eq, "estado": "ONLINE" if en_linea else "OFFLINE"}


# ------------------------------------------------------------------------ lectura

def leer_json(payload: bytes | str):
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", "replace")
    payload = payload.strip()
    if not payload:
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return payload  # texto plano, por ejemplo "LIBRE"


_ESTADOS_ESTACION = {
    "libre": "libre", "lista": "libre", "esperando": "acoplando", "acoplando": "acoplando",
    "cambiando": "intercambiando", "intercambiando": "intercambiando",
    "intercambio": "intercambiando", "falla": "falla", "error": "falla", "offline": "offline",
}


def estado_estacion(dato) -> str | None:
    if isinstance(dato, dict):
        dato = dato.get("estado")
    if not isinstance(dato, str):
        return None
    return _ESTADOS_ESTACION.get(dato.strip().lower(), dato.strip().lower())


def _texto(x) -> str | None:
    if x is None:
        return None
    x = str(x).strip()
    return x or None


def resultado(dato) -> dict | None:
    """Normaliza un resultado de estación:
    {'equipo', 'ok', 'pieza', 't_cambio', 'id', 'motivo', 'error'}.

    `motivo` y `error` se conservan tal cual: la estación del JetCobot manda `motivo` cuando
    rechaza ("pose fuera de tolerancia", "bandera roja", "requiere rearme", ...) y `error`
    cuando el cambio falló. Con ok=false el piloto vuelve a medir, corrige y reenvía
    (Piloto._rechazo) hasta estaciones.reintentos_rechazo veces.
    """
    if not isinstance(dato, dict) or "ok" not in dato:
        return None
    pieza = None
    for k in ("pieza_dejo", "pieza_entregada", "pieza_recibida_carrito", "pieza"):
        if k in dato:
            pieza = dato[k]
            break
    eq = dato.get("equipo")
    try:
        eq = int(str(eq).replace("eq", "")) if eq is not None else None
    except ValueError:
        eq = None
    ok = dato["ok"]
    if isinstance(ok, str):  # "false" en texto no debe contar como verdadero
        ok = ok.strip().lower() in ("true", "1", "si", "sí", "ok")
    return {"equipo": eq, "ok": bool(ok), "pieza": pieza,
            "t_cambio": dato.get("t_cambio", dato.get("t_pit")), "id": dato.get("id"),
            "motivo": _texto(dato.get("motivo", dato.get("razon", dato.get("reason")))),
            "error": _texto(dato.get("error"))}


def turno_de_estado_carrera(dato, eq: int) -> bool | None:
    """True/False si el estado de carrera dice quién tiene el turno; None si no lo dice."""
    if not isinstance(dato, dict):
        return None
    for k in ("turno", "equipo_turno", "equipo"):
        if k in dato and dato[k] is not None:
            val = str(dato[k]).lower().replace("eq", "")
            try:
                return int(val) == eq
            except ValueError:
                return None
    eqs = dato.get("equipos")
    if isinstance(eqs, list) and dato.get("fase") in ("calentamiento", "carrera"):
        return eq in [int(e) for e in eqs if str(e).isdigit()]
    return None


def fase(dato) -> str | None:
    if isinstance(dato, dict):
        f = dato.get("fase")
        return str(f).lower() if f else None
    return None


def bandera(dato) -> str | None:
    if isinstance(dato, dict):
        dato = dato.get("bandera")
    if isinstance(dato, str):
        return dato.strip().lower()
    return None
