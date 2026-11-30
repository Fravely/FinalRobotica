#!/usr/bin/env python3
"""Misión 1 · estima los parámetros del simulador a partir de las mediciones del Roscar.

Solo usa la librería estándar (Python 3.10 o superior: corre en el contenedor del robot y en
la laptop).

    python3 analizar_mision1.py analizar mision1_medidas.csv --json parametros_medidos.json
    python3 analizar_mision1.py analizar mision1_medidas.csv --llegadas mision1_llegadas.csv --sim-fuera 25
    python3 analizar_mision1.py importar-tag m3_tag.jsonl --id 1 >> mision1_medidas.csv
    python3 analizar_mision1.py sintetico > sintetico.csv
    python3 analizar_mision1.py autoprueba

Unidades del CSV (columnas: tipo, corrida, cinta_o_transportador, odom, tag_dx_cm, tag_dy_cm,
tag_dth_deg, desvio_lateral, notas):

    recta     cinta_o_transportador y odom en metros; desvio_lateral en cm (+ a la izquierda)
    giro      cinta_o_transportador (transportador) y odom en grados, ambos en valor absoluto
    tag       tag_dx_cm = x de la cámara (lateral), tag_dy_cm = z (distancia), tag_dth_deg = dth
    tag_ref   (opcional, M3b) cinta_o_transportador = distancia con cinta en cm; tag_dy_cm = z leído

Qué calcula, en las unidades de los deslizadores del simulador:

    sd   = (media de d_cinta/d_odom − 1)·100                               [%]
    sdd  = desv. estándar de d_cinta/d_odom ÷ su media × 100                [%]
    sdh  = desv. estándar de atan(desvío/d_cinta)                           [°]
    sa   = (media de θ_transportador/θ_odom − 1)·100                        [%]
    sth  = desv. estándar de θ_transportador − (1 + sa/100)·θ_odom          [°]
    tag  = promedio cuadrático de las desv. estándar de dx y dy             [cm]
    tagA = desv. estándar de dth                                            [°]

Tres diferencias con las fórmulas del enunciado de la misión, a propósito:

1. sdd usa el cociente cinta/odom y no solo la cinta. Con `ros2 topic pub --times 100` la
   distancia comandada cambia de una corrida a otra (en RC-0, /odom marcó entre 1,049 y
   1,083 m). En la carrera el carrito se detiene por odometría, así que esa variación no
   existe; la desviación estándar de la cinta sola la sumaría al ruido. Se imprimen las dos.
2. sa y sth usan θ_odom de cada corrida, no 360 fijo: calibrate_beff se detiene cuando /odom
   ya pasó el objetivo, así que θ_odom suele ser un poco mayor que 360. Si la columna odom
   está vacía se usa 360 y se avisa.
3. tag es el promedio cuadrático de los dos ejes, no el aritmético: así el simulador, que usa
   la misma desviación en x y en y, conserva la varianza total. Se imprimen los dos.

Las filas cuya columna notas contiene "SINTÉTICO" se tratan como datos inventados: el
resultado se marca como sintético y no sirve para la predicción.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import random
import statistics as st
import sys
from pathlib import Path

COLUMNAS = ["tipo", "corrida", "cinta_o_transportador", "odom", "tag_dx_cm", "tag_dy_cm",
            "tag_dth_deg", "desvio_lateral", "notas"]
COLUMNAS_LLEGADAS = ["corrida", "esquina", "err_pos_cm", "err_ang_deg", "notas"]
TOL_CM, TOL_DEG = 4.0, 6.0          # acople válido según el reto (sección 4)
MARCA_SINTETICO = "SINTÉTICO"
# t de Student al 97,5 % para intervalos de 95 % (gl 1 a 30); más allá, 1,96.
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179,
        2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064,
        2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


class ErrorDatos(Exception):
    """Error en el archivo de datos: se muestra sin traza."""


# --------------------------------------------------------------------------- lectura

def _num(texto: str | None, decimal_coma: bool) -> float | None:
    if texto is None:
        return None
    t = texto.strip()
    if not t or t.upper().startswith("[PENDIENTE"):
        return None
    if decimal_coma:
        t = t.replace(".", "").replace(",", ".") if t.count(",") == 1 and t.count(".") >= 1 else t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        raise ErrorDatos(f"no es un número: {texto!r}") from None


def leer_csv(ruta: Path, columnas: list[str]) -> tuple[list[dict], bool]:
    """Filas como diccionarios. Acepta ',' (decimal con punto) o ';' (Excel en español,
    decimal con coma). Devuelve también si alguna fila está marcada como sintética."""
    texto = ruta.read_text(encoding="utf-8-sig")
    primera = texto.splitlines()[0] if texto else ""
    delim = ";" if primera.count(";") > primera.count(",") else ","
    lector = csv.DictReader(io.StringIO(texto), delimiter=delim)
    faltan = [c for c in columnas if c not in (lector.fieldnames or [])]
    if faltan:
        raise ErrorDatos(f"{ruta.name}: faltan columnas {faltan}. Encabezado esperado: {','.join(columnas)}")
    filas, sintetico = [], False
    for n, f in enumerate(lector, start=2):
        notas = (f.get("notas") or "").strip()
        sintetico |= MARCA_SINTETICO in notas.upper()
        fila = {"_linea": n, "notas": notas}
        for c in columnas:
            if c == "notas":
                continue
            v = f.get(c)
            if c in ("tipo", "esquina"):
                fila[c] = (v or "").strip().lower()
            else:
                try:
                    fila[c] = _num(v, delim == ";")
                except ErrorDatos as e:
                    raise ErrorDatos(f"{ruta.name}, línea {n}, columna {c}: {e}") from None
        filas.append(fila)
    return filas, sintetico


# ------------------------------------------------------------------------ estadística

def media_ic(xs: list[float]) -> tuple[float, float]:
    """Media y semiancho del intervalo de 95 %."""
    m = st.mean(xs)
    if len(xs) < 2:
        return m, float("nan")
    t = T975[len(xs) - 2] if len(xs) - 1 <= len(T975) else 1.96
    return m, t * st.stdev(xs) / math.sqrt(len(xs))


def desv_combinada(grupos: list[list[float]]) -> float:
    """Desviación estándar dentro de los grupos, combinada (cada grupo aporta n−1 grados)."""
    num = sum((len(g) - 1) * st.variance(g) for g in grupos if len(g) >= 2)
    gl = sum(len(g) - 1 for g in grupos if len(g) >= 2)
    return math.sqrt(num / gl) if gl else float("nan")


def err_rel_desv(n: int) -> float:
    """Error estándar relativo aproximado de una desviación estándar con n datos."""
    return 1 / math.sqrt(2 * (n - 1)) if n > 1 else float("nan")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de 95 % de una proporción (Wilson), en %."""
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return 100 * max(0.0, c - h), 100 * min(1.0, c + h)


# --------------------------------------------------------------------------- análisis

def analizar(filas: list[dict]) -> dict:
    avisos: list[str] = []
    det: dict = {}
    par: dict[str, float | None] = {k: None for k in ("sd", "sdd", "sdh", "sa", "sth", "tag", "tagA")}

    # M1 · rectas
    rec = [f for f in filas if f["tipo"] == "recta" and f["cinta_o_transportador"] is not None and f["odom"] is not None]
    if len(rec) >= 2:
        q = [f["cinta_o_transportador"] / f["odom"] for f in rec]
        m, ic = media_ic(q)
        par["sd"] = (m - 1) * 100
        par["sdd"] = st.stdev(q) / m * 100
        cinta = [f["cinta_o_transportador"] for f in rec]
        det["recta"] = {"n": len(rec), "sd_ic95_pct": ic * 100,
                        "sdd_formula_enunciado_pct": st.stdev(cinta) / st.mean(cinta) * 100,
                        "d_odom_min_m": min(f["odom"] for f in rec), "d_odom_max_m": max(f["odom"] for f in rec),
                        "err_rel_desv": err_rel_desv(len(rec))}
        lat = [f for f in rec if f["desvio_lateral"] is not None]
        if len(lat) >= 2:
            ang = [math.degrees(math.atan2(f["desvio_lateral"] / 100, f["cinta_o_transportador"])) for f in lat]
            par["sdh"] = st.stdev(ang)
            det["recta"]["deriva_media_deg"] = st.mean(ang)
            if abs(st.mean(ang)) > st.stdev(ang):
                avisos.append(f"Deriva lateral sistemática: {st.mean(ang):+.2f}° de media contra {st.stdev(ang):.2f}° de "
                              "dispersión. El simulador solo modela ruido de media cero: corríjanla en el control "
                              "(asimetría de motores) antes de confiar en la predicción.")
        if det["recta"]["d_odom_max_m"] - det["recta"]["d_odom_min_m"] > 0.01:
            avisos.append("La distancia de /odom cambió más de 1 cm entre rectas (arranque de ros2 topic pub): por eso sdd "
                          "usa el cociente cinta/odom y no la cinta sola.")
    else:
        avisos.append("M1 (rectas): menos de 2 filas completas. sd, sdd y sdh quedan pendientes.")

    # M2 · giros
    gir = [f for f in filas if f["tipo"] == "giro" and f["cinta_o_transportador"] is not None]
    if len(gir) >= 2:
        sin_odom = [f for f in gir if f["odom"] is None]
        if sin_odom:
            avisos.append(f"M2: {len(sin_odom)} giros sin θ_odom; se usó 360°. Anoten lo que imprime calibrate_beff.")
        th_o = [abs(f["odom"]) if f["odom"] is not None else 360.0 for f in gir]
        th_r = [abs(f["cinta_o_transportador"]) for f in gir]
        q = [r / o for r, o in zip(th_r, th_o)]
        m, ic = media_ic(q)
        par["sa"] = (m - 1) * 100
        g90 = [(r, o) for r, o in zip(th_r, th_o) if o < 180]
        g360 = [(r, o) for r, o in zip(th_r, th_o) if o >= 180]
        base = g90 if len(g90) >= 5 else g360 if len(g360) >= 2 else list(zip(th_r, th_o))
        par["sth"] = st.stdev([r - m * o for r, o in base])
        det["giro"] = {"n": len(gir), "n_90": len(g90), "n_360": len(g360), "sa_ic95_pct": ic * 100,
                       "sth_desde": "giros de 90°" if base is g90 else "giros de 360° (cota alta: el error de 90° suele ser menor)",
                       "sth_formula_enunciado_deg": st.stdev(th_r), "err_rel_desv": err_rel_desv(len(base))}
    else:
        avisos.append("M2 (giros): menos de 2 filas completas. sa y sth quedan pendientes.")

    # M3 · tag estático
    tg = [f for f in filas if f["tipo"] == "tag" and None not in (f["tag_dx_cm"], f["tag_dy_cm"])]
    if len(tg) >= 2:
        # Cada posición del carrito es un grupo (misma columna notas): la dispersión se calcula
        # dentro de cada grupo y se combina, para no sumar la diferencia entre posiciones.
        grupos: dict[str, list[dict]] = {}
        for f in tg:
            grupos.setdefault(f["notas"], []).append(f)
        sx = desv_combinada([[f["tag_dx_cm"] for f in g] for g in grupos.values()])
        sy = desv_combinada([[f["tag_dy_cm"] for f in g] for g in grupos.values()])
        par["tag"] = math.sqrt((sx * sx + sy * sy) / 2)
        sa_ = desv_combinada([[f["tag_dth_deg"] for f in g if f["tag_dth_deg"] is not None] for g in grupos.values()])
        if not math.isnan(sa_):
            par["tagA"] = sa_
        det["tag"] = {"n": len(tg), "posiciones": len(grupos), "desv_x_cm": sx, "desv_z_cm": sy,
                      "promedio_aritmetico_cm": (sx + sy) / 2}
        if max(sx, sy) > 2 * max(min(sx, sy), 1e-9):
            avisos.append(f"M3: la dispersión del tag difiere mucho entre ejes (x {sx:.2f} cm, z {sy:.2f} cm). El simulador "
                          "usa la misma en ambos; para una predicción conservadora pongan la mayor.")
        avisos.append("M3 se mide con el carrito quieto: es una cota baja del ruido real en el pit (luz, ángulo, vibración).")
    else:
        avisos.append("M3 (tag): menos de 2 lecturas. tag y tagA quedan pendientes.")

    # M3b · sesgo del tag contra la cinta (opcional)
    ref = [f for f in filas if f["tipo"] == "tag_ref" and None not in (f["cinta_o_transportador"], f["tag_dy_cm"])]
    if ref:
        por_pos: dict[float, list[float]] = {}
        for f in ref:
            por_pos.setdefault(f["cinta_o_transportador"], []).append(f["tag_dy_cm"] - f["cinta_o_transportador"])
        sesgo = [st.mean(v) for v in por_pos.values()]
        det["tag_ref"] = {"n": len(ref), "posiciones": len(por_pos), "sesgo_medio_cm": st.mean(sesgo),
                          "sesgo_por_distancia_cm": {f"{k:g}": round(st.mean(v), 2) for k, v in sorted(por_pos.items())}}
        if abs(st.mean(sesgo)) > 0.5:
            avisos.append(f"M3b: el tag mide {st.mean(sesgo):+.2f} cm de sesgo en distancia. Con --fov-h la cámara está "
                          "aproximada; calibren fx, fy, cx, cy (ver protocolo) antes de usarlo en el pit.")
    return {"parametros": par, "detalle": det, "avisos": avisos}


def analizar_llegadas(filas: list[dict], sim_fuera: float | None) -> dict:
    ll = [f for f in filas if f["err_pos_cm"] is not None and f["err_ang_deg"] is not None]
    k = sum(1 for f in ll if f["err_pos_cm"] > TOL_CM or abs(f["err_ang_deg"]) > TOL_DEG)
    lo, hi = wilson(k, len(ll))
    out = {"n": len(ll), "fuera": k, "fuera_pct": 100 * k / len(ll) if ll else None, "ic95_pct": [lo, hi]}
    if sim_fuera is not None and ll:
        if sim_fuera < lo:
            out["veredicto"] = (f"El simulador predice {sim_fuera:.0f} % y lo medido está entre {lo:.0f} y {hi:.0f} %: "
                                "el modelo es optimista. Causas probables: error sistemático (deriva, sesgo del tag) o colas "
                                "más pesadas que una normal.")
        elif sim_fuera > hi:
            out["veredicto"] = (f"El simulador predice {sim_fuera:.0f} % y lo medido está entre {lo:.0f} y {hi:.0f} %: "
                                "el modelo es pesimista. Revisen si sth o sdh salieron de giros de 360° o con mala colocación.")
        else:
            out["veredicto"] = f"Coinciden: {sim_fuera:.0f} % está dentro del intervalo medido ({lo:.0f}–{hi:.0f} %)."
    return out


def imprimir(res: dict, sintetico: bool, ruta: str) -> None:
    p, d = res["parametros"], res["detalle"]
    if sintetico:
        print("=" * 78 + "\n DATOS SINTÉTICOS: el resultado NO es una medición del Roscar.\n" + "=" * 78)
    print(f"Archivo: {ruta}\n")
    def fmt(v: float | None, u: str) -> str:
        return "[PENDIENTE]" if v is None else f"{v:.2f} {u}"
    filas = [
        ("sd", "Error de escala, distancia", p["sd"], "%", "M1", f"IC95 ±{d['recta']['sd_ic95_pct']:.2f} %" if "recta" in d else ""),
        ("sdd", "Ruido por tramo", p["sdd"], "%", "M1",
         f"fórmula del enunciado: {d['recta']['sdd_formula_enunciado_pct']:.2f} %" if "recta" in d else ""),
        ("sdh", "Deriva de rumbo en la recta", p["sdh"], "°", "M1", "cota alta: incluye la colocación"),
        ("sa", "Error de escala, giro", p["sa"], "%", "M2", f"IC95 ±{d['giro']['sa_ic95_pct']:.2f} %" if "giro" in d else ""),
        ("sth", "Ruido por giro", p["sth"], "°", "M2", d["giro"]["sth_desde"] if "giro" in d else ""),
        ("tag", "Ruido de la medición con tag", p["tag"], "cm", "M3",
         f"x {d['tag']['desv_x_cm']:.2f} · z {d['tag']['desv_z_cm']:.2f} cm" if "tag" in d else ""),
        ("tagA", "Ruido angular del tag", p["tagA"], "°", "M3", ""),
    ]
    print(f"{'clave':6} {'parámetro':30} {'valor':>12}  {'origen':6} nota")
    for k, nombre, v, u, src, nota in filas:
        print(f"{k:6} {nombre:30} {fmt(v, u):>12}  {src:6} {nota}")
    for k in ("recta", "giro"):
        if k in d:
            print(f"\n{k}: n = {d[k]['n']}; error relativo de cada desviación estándar ≈ ±{100 * d[k]['err_rel_desv']:.0f} %")
    if "tag_ref" in d:
        print(f"tag_ref: sesgo de distancia por posición (cm): {d['tag_ref']['sesgo_por_distancia_cm']}")
    print("\nPendientes hasta M4 (maquina_pit): tswap, tretry, rdk, rdkA. thum es un supuesto.")
    if res["avisos"]:
        print("\nAvisos:")
        for a in res["avisos"]:
            print(" - " + a)
    if "llegadas" in res:
        ll = res["llegadas"]
        print(f"\nLlegadas medidas (M5): {ll['fuera']} de {ll['n']} fuera de 4 cm o 6°"
              + (f" = {ll['fuera_pct']:.0f} % (IC95 {ll['ic95_pct'][0]:.0f}–{ll['ic95_pct'][1]:.0f} %)" if ll["n"] else ""))
        if "veredicto" in ll:
            print(" " + ll["veredicto"])


# ------------------------------------------------------------------------ importar M3

def importar_tag(ruta: Path, tag_id: int | None, primera: int, nota: str,
                 ref_cm: float | None = None) -> list[list[str]]:
    """Convierte la salida JSONL de herramienta_apriltag.py en filas tipo=tag (o tag_ref si se da
    la distancia medida con cinta). Todas las filas de un archivo llevan la misma nota: así el
    análisis las trata como una sola posición."""
    nota = nota or f"posición {ruta.stem}"
    filas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if not linea.strip().startswith("{"):
            continue
        d = json.loads(linea)
        if tag_id is not None and d.get("id") != tag_id:
            continue
        pose = d.get("pose")
        if not pose:
            raise ErrorDatos("la línea no trae pose: corran detectar con --tamano-mm y --fov-h (o --fx ...)")
        n = primera + len(filas)
        filas.append(["tag_ref" if ref_cm is not None else "tag", str(n), "" if ref_cm is None else f"{ref_cm:g}", "",
                      f"{pose['x'] * 100:.3f}", f"{pose['z'] * 100:.3f}", f"{pose['dth']:.3f}", "", nota])
    if not filas:
        raise ErrorDatos("no hay detecciones con pose en el archivo (¿id equivocado?)")
    return filas


# ---------------------------------------------------------------------- datos sintéticos

VERDAD = {"sd": 1.5, "sdd": 0.6, "sdh": 0.4, "sa": -0.9, "sth": 0.5, "tag_x": 0.3, "tag_z": 0.6, "tagA": 0.4}


def generar_sintetico(semilla: int, n: int = 10, n_tag: int = 50) -> list[list[str]]:
    """Datos inventados con parámetros conocidos (VERDAD), marcados como SINTÉTICO."""
    r = random.Random(semilla)
    marca = f"{MARCA_SINTETICO}: no es una medición"
    v = VERDAD
    filas = []
    for i in range(1, n + 1):
        d_odom = 1.0 + r.uniform(0.04, 0.09)              # arranque variable de ros2 topic pub
        d_cinta = d_odom * (1 + v["sd"] / 100) * (1 + r.gauss(0, v["sdd"] / 100))
        lat = d_cinta * math.tan(math.radians(r.gauss(0, v["sdh"]))) * 100
        filas.append(["recta", str(i), f"{d_cinta:.4f}", f"{d_odom:.4f}", "", "", "", f"{lat:.2f}", marca])
    for nominal in (360, 90):
        for i in range(1, n + 1):
            th_o = nominal + r.uniform(0, 3)               # calibrate_beff se pasa un poco
            th_r = th_o * (1 + v["sa"] / 100) + r.gauss(0, v["sth"])
            filas.append(["giro", str(i), f"{th_r:.2f}", f"{th_o:.2f}", "", "", "", "", f"{marca} · {nominal}°"])
    for i in range(1, n_tag + 1):
        filas.append(["tag", str(i), "", "", f"{-0.8 + r.gauss(0, v['tag_x']):.3f}", f"{28.0 + r.gauss(0, v['tag_z']):.3f}",
                      f"{1.2 + r.gauss(0, v['tagA']):.3f}", "", marca])
    return filas


def cmd_autoprueba(_: argparse.Namespace) -> int:
    """Recupera los parámetros conocidos de datos sintéticos grandes y revisa casos borde."""
    fallas = []
    filas_txt = generar_sintetico(1, n=2000, n_tag=4000)
    filas = [dict(zip(COLUMNAS, f)) for f in filas_txt]
    for f in filas:
        for c in COLUMNAS[2:8]:
            f[c] = float(f[c]) if f[c] else None
    p = analizar(filas)["parametros"]
    v = VERDAD
    esperado = {"sd": (v["sd"], 0.05), "sdd": (v["sdd"], 0.05), "sdh": (v["sdh"], 0.03), "sa": (v["sa"], 0.02),
                "sth": (v["sth"], 0.03), "tag": (math.sqrt((v["tag_x"] ** 2 + v["tag_z"] ** 2) / 2), 0.02),
                "tagA": (v["tagA"], 0.02)}
    for k, (real, tol) in esperado.items():
        if abs(p[k] - real) > tol:
            fallas.append(f"{k}: estimado {p[k]:.3f}, real {real:.3f}")
    # La fórmula del enunciado infla sdd con la variación de /odom: debe salir mayor.
    q = analizar(filas)["detalle"]["recta"]["sdd_formula_enunciado_pct"]
    if not q > p["sdd"] * 1.5:
        fallas.append(f"la fórmula del enunciado debería inflar sdd ({q:.2f} contra {p['sdd']:.2f})")
    # Archivo con punto y coma y coma decimal (Excel en español).
    tmp = Path(sys.argv[0]).with_name("_autoprueba_tmp.csv")
    try:
        tmp.write_text("tipo;corrida;cinta_o_transportador;odom;tag_dx_cm;tag_dy_cm;tag_dth_deg;desvio_lateral;notas\n"
                       "recta;1;1,0123;1,0000;;;;0,5;\nrecta;2;1,0201;1,0050;;;;-0,3;\ngiro;1;[PENDIENTE];;;;;;\n",
                       encoding="utf-8")
        fl, _ = leer_csv(tmp, COLUMNAS)
        res = analizar(fl)
        if res["parametros"]["sd"] is None or abs(res["parametros"]["sd"] - 1.36) > 0.05:
            fallas.append(f"CSV con ';' mal leído: sd = {res['parametros']['sd']}")
        if res["parametros"]["sa"] is not None:
            fallas.append("una fila [PENDIENTE] no debería contar")
    finally:
        tmp.unlink(missing_ok=True)
    # Dos posiciones del tag separadas 5 cm: la dispersión debe seguir siendo la de cada una.
    r = random.Random(2)
    pos = [{"tipo": "tag", "notas": f"pos{j}", "tag_dx_cm": 5.0 * j + r.gauss(0, 0.3), "tag_dy_cm": 28 + 5.0 * j + r.gauss(0, 0.3),
            "tag_dth_deg": r.gauss(0, 0.4), "cinta_o_transportador": None, "odom": None, "desvio_lateral": None}
           for j in (0, 1) for _ in range(500)]
    tp = analizar(pos)["parametros"]
    if abs(tp["tag"] - 0.3) > 0.03 or abs(tp["tagA"] - 0.4) > 0.04:
        fallas.append(f"tag con dos posiciones: {tp['tag']:.3f} cm, {tp['tagA']:.3f}° (esperado 0,3 y 0,4)")
    # Llegadas: proporción e intervalo.
    ll = analizar_llegadas([{"err_pos_cm": e, "err_ang_deg": 0.0} for e in (1, 2, 5, 3, 4.5, 1, 2, 2, 3, 1)], 20.0)
    if ll["fuera"] != 2 or "Coinciden" not in ll.get("veredicto", ""):
        fallas.append(f"llegadas: {ll}")
    if fallas:
        print("FALLA:\n - " + "\n - ".join(fallas), file=sys.stderr)
        return 1
    print("OK: recupera los 7 parámetros de datos sintéticos, lee CSV de Excel en español, ignora [PENDIENTE] "
          "y calcula el intervalo de las llegadas.")
    return 0


# ------------------------------------------------------------------------------ main

def cmd_analizar(a: argparse.Namespace) -> int:
    filas, sintetico = leer_csv(Path(a.csv), COLUMNAS)
    res = analizar(filas)
    if a.llegadas:
        fl, s2 = leer_csv(Path(a.llegadas), COLUMNAS_LLEGADAS)
        sintetico |= s2
        res["llegadas"] = analizar_llegadas(fl, a.sim_fuera)
    imprimir(res, sintetico, a.csv)
    if a.json:
        salida = {"origen": "analizar_mision1.py", "archivo": a.csv, "sintetico": sintetico,
                  "parametros": {k: (round(v, 2) if v is not None else None) for k, v in res["parametros"].items()},
                  "pendientes_M4": ["tswap", "tretry", "rdk", "rdkA"], "detalle": res["detalle"],
                  "avisos": res["avisos"], "llegadas": res.get("llegadas")}
        Path(a.json).write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON escrito en {a.json}: péguenlo en el simulador («Aplicar parámetros del JSON»)."
              + (" OJO: es sintético." if sintetico else ""))
    return 0


def cmd_importar(a: argparse.Namespace) -> int:
    w = csv.writer(sys.stdout, lineterminator="\n")
    for f in importar_tag(Path(a.jsonl), a.id, a.primera, a.nota, a.ref_cm):
        w.writerow(f)
    return 0


def cmd_sintetico(a: argparse.Namespace) -> int:
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(COLUMNAS)
    for f in generar_sintetico(a.semilla):
        w.writerow(f)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Misión 1: parámetros del simulador desde las mediciones del Roscar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("analizar", help="estima los parámetros de un CSV de mediciones")
    s.add_argument("csv")
    s.add_argument("--json", help="escribe los parámetros en JSON para el simulador")
    s.add_argument("--llegadas", help="CSV de llegadas medidas (M5, opcional)")
    s.add_argument("--sim-fuera", type=float, help="%% de llegadas fuera de tolerancia que predice el simulador")
    s.set_defaults(f=cmd_analizar)
    s = sub.add_parser("importar-tag", help="convierte la salida de herramienta_apriltag.py en filas tipo=tag")
    s.add_argument("jsonl")
    s.add_argument("--id", type=int, help="solo este id de tag")
    s.add_argument("--primera", type=int, default=1, help="número de la primera corrida")
    s.add_argument("--nota", default="", help="texto para la columna notas (por defecto, el nombre del archivo)")
    s.add_argument("--ref-cm", type=float, help="M3b: distancia lente-tag medida con cinta (cm); escribe filas tag_ref")
    s.set_defaults(f=cmd_importar)
    s = sub.add_parser("sintetico", help="escribe un CSV de datos inventados (marcados SINTÉTICO)")
    s.add_argument("--semilla", type=int, default=1)
    s.set_defaults(f=cmd_sintetico)
    s = sub.add_parser("autoprueba", help="comprueba el script con datos sintéticos")
    s.set_defaults(f=cmd_autoprueba)
    a = ap.parse_args()
    try:
        return a.f(a)
    except (ErrorDatos, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
