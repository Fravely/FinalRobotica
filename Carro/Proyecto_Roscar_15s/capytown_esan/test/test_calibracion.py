"""Pestaña CALIBRACIÓN, RESET A CERO y sentido de recorrido (2.2.0).

    cd ~/yahboomcar_ws/src/capytown_esan && python3 -m pytest test/test_calibracion.py -v

Sin ROS: el Piloto real con el mundo simulado (nucleo/simulacion.py) y copias temporales de
los YAML del paquete.
"""
import json
import math
import os
import random
import shutil
import sys
import threading
import urllib.request

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, AQUI)

from capytown_esan.nucleo import config as CF  # noqa: E402
from capytown_esan.nucleo import calibracion as CAL  # noqa: E402
from capytown_esan.nucleo import yaml_editar as YE  # noqa: E402
from capytown_esan.nucleo.geometria import MontajeCamara, ObsTag, Pose2D, remontar  # noqa: E402
from capytown_esan.nucleo.piloto import Piloto, Salida  # noqa: E402
from capytown_esan.nucleo.simulacion import Mundo, VERDAD  # noqa: E402
from sim_tanda import correr  # noqa: E402

CONFIG = os.path.join(RAIZ, "config")


# ===================================================================== entorno simulado
class Entorno(Salida):
    """Piloto + mundo simulado (como demo_tablero, sin hilos ni servidor)."""

    def __init__(self, extra=None, verdad=None, reset_funciona=True, ruta=None):
        self.cfg, _ = CF.cargar(ruta, extra=extra or {}, entorno=False)
        self.rng = random.Random(3)
        self.verdad = dict(VERDAD, **(verdad or {}))
        self.mundo = Mundo.en_dock(self.cfg.docks[self.cfg.estacion_inicial], self.verdad, self.rng)
        self.reset_funciona = reset_funciona
        self.resets = 0
        self.mqtt_out = []
        self.p = Piloto(self.cfg, self, pared=lambda: 1.7e9)
        self.p.verdad = lambda: self.mundo.real
        self.t = 0.0
        self.v = self.w = 0.0
        self.p.actualizar_odom(0.0, 0.0, 0.0, 0.0)
        self.p.paso(0.0)

    # Salida
    def odom_reset(self):
        self.resets += 1
        if self.reset_funciona:
            self.mundo.odom = Pose2D()

    def mqtt(self, topico, dic, qos=1, retain=False):
        self.mqtt_out.append((topico, dic))

    def correr(self, segundos, hasta=None, dt=0.02):
        p, fin = self.p, self.t + segundos
        n = 0
        while self.t < fin:
            self.t += dt
            n += 1
            self.mundo.paso(dt, self.v, self.w)
            if n % 5 == 0:
                o = self.mundo.odom
                p.actualizar_odom(self.t, o.x, o.y, o.th, self.mundo.vr, self.mundo.wr)
            if n % 3 == 0:
                for numero, d in self.cfg.docks.items():
                    ob = self.mundo.obs(d)
                    if ob is not None:
                        p.muestra_tag(self.t, numero, ob)
            self.v, self.w = p.paso(self.t)
            if hasta is not None and hasta():
                return True
        return False


# ===================================================================== fórmulas
def test_formulas_de_rueda_recuperan_los_valores_reales():
    """Modelo de odom_corrector: ds = r*dphi, dth = r*(dphiR-dphiL)/b."""
    r_t, b_t = 0.0318, 0.2031           # verdad
    r, b = 0.0312, 0.198                 # wheel_params actual
    dphi, ddif = 31.4, 12.0              # giro de rueda en una recta y diferencia en un giro
    d_odom, d_real = r * dphi, r_t * dphi
    r1 = CAL.r_corregido(r, d_odom, d_real)
    assert r1 == pytest.approx(r_t)
    th_odom, th_real = math.degrees(r1 * ddif / b), math.degrees(r_t * ddif / b_t)
    assert CAL.b_corregido(b, th_odom, th_real) == pytest.approx(b_t)
    # lo aprendido en carrera: cd = real/odom en distancia, ca = real/odom en giro
    cd = r_t / r
    ca = (r_t / b_t) / (r / b)
    rs, bs = CAL.rueda_desde_escalas(r, b, cd, ca)
    assert (rs, bs) == pytest.approx((r_t, b_t))
    assert CAL.validar_rueda(0.0312, 0.198) is None
    assert "fuera" in CAL.validar_rueda(0.2, 0.198)
    assert "revisa la medida" in CAL.validar_rueda(0.0312 * 1.3, 0.198, 0.0312, 0.198)
    with pytest.raises(ValueError):
        CAL.r_corregido(r, 0.01, 1.0)


def test_montaje_desde_lecturas_recupera_la_camara_girada():
    dock = CF.cargar(None, entorno=False)[0].docks[1]
    verdad = MontajeCamara(0.108, 0.0, math.radians(1.6), 0.0)
    m0 = MontajeCamara(0.12, 0.0, 0.0, 0.0)
    rng = random.Random(1)
    obs = []
    for _ in range(40):  # carrito en la cruz: el tag está en (D, 0); la cámara real lo ve girado
        o = remontar(ObsTag(dock.tag_distancia, dock.tag_lateral, 0.0), verdad, m0)
        obs.append(ObsTag(o.fx + rng.gauss(0, 0.0005), o.fy + rng.gauss(0, 0.0005), o.dth + rng.gauss(0, 0.01)))
    r = CAL.montaje_desde_obs(obs, dock, m0)
    assert r["montaje"]["yaw_deg"] == pytest.approx(1.6, abs=0.1)
    assert r["montaje"]["x"] == pytest.approx(0.108, abs=0.003)
    assert abs(r["pose_con_nuevo"]["dy_cm"]) < 0.1 and abs(r["pose_con_nuevo"]["dth_deg"]) < 0.3
    assert abs(r["pose_con_actual"]["dth_deg"]) > 1.0    # con el montaje viejo, el rumbo se corre
    assert r["aviso"] is None
    with pytest.raises(ValueError):
        CAL.montaje_desde_obs(obs[:5], dock, m0)


# ===================================================================== YAML sin perder comentarios
def test_yaml_editar_conserva_comentarios_crlf_y_escribe_bak(tmp_path):
    ruta = tmp_path / "wheel_params.yaml"
    shutil.copy(os.path.join(CONFIG, "wheel_params.yaml"), ruta)
    original = ruta.read_bytes()
    assert b"\r\n" in original
    rueda = CAL.leer_rueda(str(ruta))
    assert rueda["r"] == pytest.approx(0.0312) and rueda["prefijo"] == ["/**", "ros__parameters"]
    YE.editar_archivo(str(ruta), [(("/**", "ros__parameters", "wheel_radius"), 0.031515)], decimales=5)
    nuevo = ruta.read_bytes()
    assert b"wheel_radius: 0.03152               # r [m]" in nuevo     # misma columna de comentario
    assert nuevo.count(b"\r\n") == original.count(b"\r\n")              # CRLF intacto
    assert (tmp_path / "wheel_params.yaml.bak").read_bytes() == original
    assert CAL.leer_rueda(str(ruta))["r"] == pytest.approx(0.03152)
    # claves nuevas con comentario y mapas en una línea
    car = tmp_path / "carrera.yaml"
    shutil.copy(os.path.join(CONFIG, "carrera.yaml"), car)
    texto = car.read_text(encoding="utf-8")
    texto = "\n".join(ln for ln in texto.splitlines() if not ln.startswith("sentido:")) + "\n"
    car.write_text(texto, encoding="utf-8")
    YE.editar_archivo(str(car), [(("sentido",), "horario"), (("camara", "montaje"),
                                  {"x": 0.11, "y": 0.0, "yaw_deg": 1.5, "pitch_deg": 0.0})],
                      despues_de="estacion_inicial", decimales=4, comentarios={("sentido",): "horario | antihorario"})
    t2 = car.read_text(encoding="utf-8")
    lineas = t2.splitlines()
    i = next(k for k, ln in enumerate(lineas) if ln.startswith("estacion_inicial:"))
    assert lineas[i + 1].startswith("sentido: horario") and "# horario | antihorario" in lineas[i + 1]
    assert "montaje: {x: 0.1100, y: 0.0000, yaw_deg: 1.5000, pitch_deg: 0.0000}" in t2
    assert "# [PENDIENTE: calibrar_montaje]" in t2                      # comentario conservado
    c, _ = CF.cargar(str(car), entorno=False)
    assert c.sentido == "horario" and math.degrees(c.montaje.yaw) == pytest.approx(1.5)
    # una sección que no existe no se inventa
    with pytest.raises(YE.ErrorYaml):
        YE.editar_archivo(str(car), [(("no_existe", "clave"), 1)])


def test_yaml_editar_escribe_tambien_src_si_se_lanzo_una_copia_de_install(tmp_path):
    ws = tmp_path / "ws"
    inst = ws / "install" / "capytown_esan" / "share" / "capytown_esan" / "config"
    src = ws / "src" / "capytown_esan" / "config"
    inst.mkdir(parents=True)
    src.mkdir(parents=True)
    for d in (inst, src):
        shutil.copy(os.path.join(CONFIG, "carrera.yaml"), d / "carrera.yaml")
    escritos = YE.editar_archivo(str(inst / "carrera.yaml"), [(("calibracion", "cd_inicial"), 1.0123)], decimales=4)
    assert len(escritos) == 2
    for d in (inst, src):
        assert CF.cargar(str(d / "carrera.yaml"), entorno=False)[0].calibracion.cd_inicial == pytest.approx(1.0123)
    # con --symlink-install share/ es un enlace a src/: se escribe una sola vez, en src/
    os.remove(inst / "carrera.yaml")
    os.symlink(src / "carrera.yaml", inst / "carrera.yaml")
    escritos = YE.editar_archivo(str(inst / "carrera.yaml"), [(("calibracion", "ca_inicial"), 0.99)], decimales=4)
    assert escritos == [os.path.realpath(src / "carrera.yaml")] and os.path.islink(inst / "carrera.yaml")


# ===================================================================== ensayos y reset a cero
def test_ensayo_de_recta_calcula_r_y_pide_reset_a_cero():
    en = Entorno()
    p = en.p
    ok, msg = p.accion("calib_recta", distancia=1.0, r=0.0312, b=0.198)
    assert ok, msg
    assert not p.accion("iniciar")[0] and not p.teleop_permitido()[0]
    assert p.tablero()["nav"]["fase"] == "calibracion"
    assert en.correr(30, hasta=lambda: p.ensayo.estado == "listo")
    r = p.ensayo.resultado()
    assert r["d_odom_m"] == pytest.approx(1.0, abs=0.01)
    assert r["d_real_sim_m"] == pytest.approx(r["d_odom_m"] * en.verdad["kd"], rel=0.02)
    r_new = CAL.r_corregido(0.0312, r["d_odom_m"], r["d_real_sim_m"])
    assert r_new == pytest.approx(0.0312 * en.verdad["kd"], rel=0.02)
    motivo = p._motivo_no_inicia()
    assert "RESET A CERO" in motivo
    # reset a cero: /odom vuelve a (0, 0, 0) y se confirma
    ok, msg = p.accion("reset_cero")
    assert ok and en.resets == 1 and p.cero["estado"] == "pendiente"
    en.correr(0.5)
    assert p.cero["estado"] == "ok" and p.tablero()["cero"]["en_cero"]
    assert not p.requiere_cero
    d = p.cfg.docks[1]
    assert p.pose_creida().x == pytest.approx(d.x) and p.pose_creida().y == pytest.approx(d.y)
    assert any("cero aplicado" in e["texto"] for e in p.eventos)


def test_ensayo_de_giro_sigue_el_sentido_y_se_cancela_con_estop():
    en = Entorno({"sentido": "horario"})
    p = en.p
    assert p.accion("calib_giro", angulo_deg=360, r=0.0312, b=0.198)[0]
    assert p.ensayo.objetivo < 0                         # horario: gira a la derecha
    assert en.correr(40, hasta=lambda: p.ensayo.estado == "listo")
    r = p.ensayo.resultado()
    assert r["ang_odom_deg"] == pytest.approx(-360, abs=3)
    assert r["ang_real_sim_deg"] == pytest.approx(r["ang_odom_deg"] * en.verdad["ka"], abs=2)
    b_new = CAL.b_corregido(0.198, r["ang_odom_deg"], r["ang_real_sim_deg"])
    assert b_new == pytest.approx(0.198 / en.verdad["ka"], rel=0.01)
    # otro ensayo, cortado por el E-STOP
    assert p.accion("calib_recta", distancia=1.0)[0]
    en.correr(2.0)
    assert p.accion("estop")[0]
    assert p.ensayo.estado == "cancelado"
    _, v, w = en.t, *p.paso(en.t + 0.05)
    assert (v, w) == (0.0, 0.0)
    assert not p.accion("calib_recta", distancia=1.0)[0]   # con E-STOP no se mueve


def test_reset_a_cero_protegido_y_en_fin_prepara_tanda_nueva():
    en = Entorno({"estaciones": {"modo": "local"}})
    p = en.p
    assert p.accion("iniciar")[0]
    en.correr(5)
    assert p.estado not in ("ESPERA", "FIN")
    ok, msg = p.accion("reset_cero")
    assert not ok and "en carrera" in msg and en.resets == 0
    assert not p.tablero()["cero"]["permitido"]
    p._fin(en.t, "prueba")
    ok, msg = p.accion("reset_cero")
    assert ok and "tanda nueva" in msg and p.estado == "ESPERA" and p.crono.vuelta is None
    assert p.accion("estop")[0]
    assert not p.accion("reset_cero")[0]


def test_reset_a_cero_avisa_si_odom_no_vuelve_a_cero():
    en = Entorno(reset_funciona=False)
    p = en.p
    p.v_med = 0
    en.mundo.odom = Pose2D(0.30, 0.02, 0.4)                # el carro quedó lejos del cero
    en.correr(0.3)
    assert p.accion("reset_cero")[0]
    en.correr(2.5)
    assert p.cero["estado"] == "falla"
    assert any("no volvió a cero" in e["texto"] for e in p.eventos)


# ===================================================================== sentido
def test_sentido_horario_gira_a_la_derecha_y_completa_la_tanda():
    p = Entorno({"sentido": "horario"}).p
    ruta = p.tablero()["ruta"]
    assert ruta["sentido"] == "horario" and ruta["salida"]["lado"] == "derecha"
    assert ruta["salida"]["giro_deg"] == pytest.approx(-90) and ruta["orden"] == [1, 2, 3, 4]
    assert ruta["reflejado"] and ruta["natural"] == "antihorario"
    d = {x["n"]: x for x in p.tablero()["docks"]}
    assert (d[1]["x_cfg"], d[1]["y_cfg"]) == (0.4, 0.4)    # el tablero rotula las coordenadas del archivo
    r = correr(1, {"sentido": "horario"})
    assert r["validas"] == 4 and r["estado"] == "FIN"
    assert r["t_pit_max"] <= 10.0
    a = correr(1, {"sentido": "antihorario"})
    assert a["validas"] == 4


def test_cambiar_el_sentido_desde_el_tablero_ancla_y_se_bloquea_en_carrera():
    en = Entorno({"estaciones": {"modo": "local"}})
    p = en.p
    assert p.tablero()["ruta"]["salida"]["lado"] == "izquierda"
    ok, msg = p.accion("config", sentido="horario")
    assert ok and "derecha" in msg
    d1 = p.cfg.docks[1]
    assert math.degrees(d1.rumbo) == pytest.approx(90) and p.pose_creida().y == pytest.approx(d1.y)
    assert not p.accion("config", sentido="diagonal")[0]
    assert p.accion("iniciar")[0]
    en.correr(4)
    ok, msg = p.accion("config", sentido="antihorario")
    assert not ok and p.cfg.sentido == "horario"


# ===================================================================== tag y montaje en vivo
def test_medir_tag_y_montaje_con_la_camara_girada_del_simulador():
    en = Entorno(verdad={"cam_yaw_deg": 1.5, "pos_inicial": 0.0, "deriva_inicial_deg": 0.0})
    p = en.p
    assert p.accion("calib_medir", modo="medir", n=30)[0]
    en.correr(5, hasta=lambda: p.medidor.resultado is not None)
    r = p.medidor.resultado
    assert r["n"] == 30 and r["distancia_cm"]["media"] == pytest.approx(40, abs=1.0)
    assert p.accion("calib_medir", modo="montaje", n=60)[0]
    en.correr(10, hasta=lambda: p.medidor.resultado is not None)
    m = p.medidor.resultado
    assert m["montaje"]["yaw_deg"] == pytest.approx(1.5, abs=0.4)
    assert m["montaje"]["x"] == pytest.approx(0.12, abs=0.01)
    # sin tag a la vista: avisa
    en.mundo.real = Pose2D(1.4, 1.4, 0.7)
    assert p.accion("calib_medir", modo="medir", n=20)[0]
    en.correr(8)
    assert p.medidor.estado == "sin_tag" and "no se vio" in p.medidor.error


# ===================================================================== panel /api/calibracion
def _panel(tmp_path, en_vivo=None):
    for n in ("carrera.yaml", "wheel_params.yaml", "camara.yaml", "dock_frames.yaml"):
        shutil.copy(os.path.join(CONFIG, n), tmp_path / n)
    en = Entorno(ruta=str(tmp_path / "carrera.yaml"),
                 extra={"camara": {"backend": "sim"}, "estaciones": {"modo": "local"}})
    aplicados = []

    def aplicar(r, b):
        aplicados.append((r, b))
        return True, "aplicado en vivo"
    montajes = []
    panel = CAL.PanelCalibracion(en.p, threading.RLock(), str(tmp_path / "wheel_params.yaml"),
                                 aplicar_rueda=aplicar, rueda_vivo=lambda: en_vivo,
                                 al_montaje=montajes.append)
    return en, panel, aplicados, montajes


def test_panel_guarda_rueda_en_vivo_y_en_el_archivo(tmp_path):
    en, panel, aplicados, _ = _panel(tmp_path)
    est = panel.estado()
    json.dumps(est)
    assert est["rueda"]["r"] == pytest.approx(0.0312) and est["rueda"]["k_lin"] == pytest.approx(0.0312 / 0.0325, abs=1e-4)
    ok, msg = panel.accion("rueda_guardar", {"r": 0.0315, "b": 0.2})
    assert ok, msg
    assert aplicados == [(0.0315, 0.2)]
    texto = (tmp_path / "wheel_params.yaml").read_text(encoding="utf-8")
    assert "wheel_radius: 0.03150" in texto and "wheel_separation: 0.20000" in texto and "r0 [m]" in texto
    assert not panel.accion("rueda_guardar", {"r": 0.05, "b": 0.2})[0]       # +59 %: medida sospechosa
    # flujo completo de la recta desde el panel
    assert panel.accion("ensayo_recta", {"distancia": 1.0})[0]
    en.correr(30, hasta=lambda: en.p.ensayo.estado == "listo")
    real = en.p.ensayo.resultado()["d_real_sim_m"]
    ok, msg = panel.accion("ensayo_aplicar", {"real": real * 100})          # en cm
    assert ok, msg
    assert aplicados[-1][0] == pytest.approx(0.0315 * en.verdad["kd"], rel=0.02)
    assert panel.estado()["ensayo"]["aplicado"]
    # en carrera no se toca nada
    en.p.requiere_cero = False
    assert en.p.accion("config", bloque_verificado=True)[0]
    assert en.p.accion("iniciar")[0]
    en.correr(3)
    for nombre, datos in (("rueda_guardar", {"r": 0.0312}), ("ensayo_recta", {}), ("escalas_reset", {}),
                          ("montaje_medir", {}), ("escalas_guardar_base", {})):
        ok, msg = panel.accion(nombre, datos)
        assert not ok and "en carrera" in msg, nombre


def test_panel_escalas_base_montaje_y_predeterminados(tmp_path):
    en, panel, aplicados, montajes = _panel(tmp_path)
    p = en.p
    p.esc.cd, p.esc.ca = 1.02, 0.99
    assert panel.accion("escalas_guardar_base", {})[0]
    c, _ = CF.cargar(str(tmp_path / "carrera.yaml"), entorno=False)
    assert (c.calibracion.cd_inicial, c.calibracion.ca_inicial) == (1.02, 0.99)
    p.esc.cd = 1.05
    assert panel.accion("escalas_reset", {})[0] and p.esc.cd == pytest.approx(1.02)
    # pasar las escalas a wheel_params: cd y ca vuelven a 1 (también la base)
    p.esc.cd, p.esc.ca = 1.01, 0.995
    est = panel.estado()
    assert est["sugerencia_escalas"]["cambia"]
    sug = est["sugerencia_escalas"]
    assert panel.accion("rueda_guardar", {"r": sug["r"], "b": sug["b"], "reset_escalas": True})[0]
    assert (p.esc.cd, p.esc.ca) == (1.0, 1.0)
    c, _ = CF.cargar(str(tmp_path / "carrera.yaml"), entorno=False)
    assert (c.calibracion.cd_inicial, c.calibracion.ca_inicial) == (1.0, 1.0)
    # montaje medido y guardado
    assert panel.accion("montaje_medir", {"n": 30})[0]
    en.correr(6, hasta=lambda: p.medidor.resultado is not None)
    ok, msg = panel.accion("montaje_guardar", {})
    assert ok, msg
    assert len(montajes) == 1 and "montaje: {x:" in (tmp_path / "carrera.yaml").read_text(encoding="utf-8")
    # predeterminados de carrera
    assert p.accion("config", sentido="horario", estacion_inicial=3)[0]
    assert panel.accion("carrera_guardar", {})[0]
    c, _ = CF.cargar(str(tmp_path / "carrera.yaml"), entorno=False)
    assert c.sentido == "horario" and c.estacion_inicial == 3 and c.estaciones.modo == "local"
    assert (tmp_path / "carrera.yaml.bak").exists()
    # sin cámara real no hay captura del tablero de ajedrez
    ok, msg = panel.accion("camara_captura", {"activa": True})
    assert not ok and "calibrar_camara" in msg


def test_captura_del_tablero_de_ajedrez_calcula_los_intrinsecos():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    col, fil, cuadro = 7, 5, 0.03
    K = np.array([[520.0, 0, 322.0], [0, 518.0, 238.0], [0, 0, 1]])
    tablero = np.full(((fil + 1) * 60 + 80, (col + 1) * 60 + 80), 255, np.uint8)
    for i in range(fil + 1):
        for j in range(col + 1):
            if (i + j) % 2 == 0:
                tablero[40 + i * 60:40 + (i + 1) * 60, 40 + j * 60:40 + (j + 1) * 60] = 0
    esq_img = np.float32([[40, 40], [40 + (col + 1) * 60, 40], [40 + (col + 1) * 60, 40 + (fil + 1) * 60],
                          [40, 40 + (fil + 1) * 60]])
    lado_x, lado_y = (col + 1) * cuadro, (fil + 1) * cuadro
    obj = np.float32([[0, 0, 0], [lado_x, 0, 0], [lado_x, lado_y, 0], [0, lado_y, 0]])
    cap = CAL.CapturaTablero(col, fil, cuadro * 1000, fotos=12)
    rng = np.random.default_rng(2)
    t = 0.0
    for k in range(40):
        rvec = rng.normal(0, 0.25, 3)
        tvec = np.array([rng.uniform(-0.08, 0.02), rng.uniform(-0.06, 0.0), rng.uniform(0.35, 0.6)])
        pts, _ = cv2.projectPoints(obj, rvec, tvec, K, None)
        H = cv2.getPerspectiveTransform(esq_img, pts.reshape(-1, 2).astype(np.float32))
        img = cv2.warpPerspective(tablero, H, (640, 480), borderValue=200)
        t += 1.5
        cap.procesar(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), t)
        if len(cap.pts_img) >= 12:
            break
    assert len(cap.pts_img) >= 10
    res = cap.calcular()
    assert res["fx"] == pytest.approx(520, rel=0.05) and res["cx"] == pytest.approx(322, abs=15)
    assert res["rms_px"] < 1.0
    import yaml
    d = yaml.safe_load(cap.texto_yaml())
    assert d["fx"] == pytest.approx(res["fx"], abs=1e-3) and len(d["dist"]) == 5


def test_tablero_http_sirve_api_calibracion():
    from capytown_esan.nucleo.tablero import Tablero
    llamadas = []
    tb = Tablero(0, lambda: {"ok": 1}, lambda n, d: (True, n), host="127.0.0.1",
                 calib_estado=lambda: {"rueda": {"r": 0.0312}},
                 calib_accion=lambda n, d: (llamadas.append((n, d)) or (True, "hecho")))
    tb.iniciar()
    try:
        base = f"http://127.0.0.1:{tb.puerto}"
        with urllib.request.urlopen(base + "/api/calibracion", timeout=3) as r:
            assert json.loads(r.read())["rueda"]["r"] == 0.0312
        req = urllib.request.Request(base + "/api/calibracion", data=json.dumps(
            {"accion": "rueda_guardar", "r": 0.0315}).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            assert json.loads(r.read()) == {"ok": True, "mensaje": "hecho"}
        assert llamadas == [("rueda_guardar", {"r": 0.0315})]
    finally:
        tb.detener()


def test_tablero_html_tiene_calibracion_cero_y_sentido():
    from capytown_esan.nucleo.tablero_html import PAGINA
    for texto in ("CALIBRACIÓN", "RESET A CERO", "Reset /odom", "Horario", "Antihorario", "wheel_params.yaml",
                  "wheel_radius", "wheel_separation", "camara.yaml", "Montaje", "/api/calibracion",
                  "escalas", "Mantén pulsado"):
        assert texto in PAGINA, texto
