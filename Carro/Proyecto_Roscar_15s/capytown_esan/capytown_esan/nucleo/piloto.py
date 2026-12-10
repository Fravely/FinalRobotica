"""Máquina de estados de la carrera: tramos, pits, vueltas, intervenciones y tablero.

No sabe nada de ROS, MQTT ni cámaras: recibe odometría, muestras del tag y mensajes, y
devuelve (v, w) en cada paso. Todo lo que sale (MQTT, CSV, reset de pose) pasa por un
objeto `Salida`. Así la misma lógica corre en el carrito, en las pruebas y en el simulador.

Estados (sección 3 del reto): ESPERA, CUENTA, NAVEGANDO, ACOPLANDO, ESPERANDO,
INTERCAMBIO, SALIENDO, FALLA y FIN. Cada uno tiene tiempo límite. Las pausas congelan el
estado sin perderlo:
  * E-STOP: velocidad cero y máquina bloqueada hasta «Reset Estado» (solo se aceptan Reset
    Estado y declarar). Reset Estado resincroniza (replanifica el tramo o vuelve a medir el pit)
    y deja el carrito EN ESPERA: arranca solo con «Reanudar» (resetear nunca arranca solo).
  * Bandera roja (Race Control o la de prueba del tablero) y pérdida del broker (vigilante):
    paran al momento y siguen solas al volver la verde o el enlace.
  * Teleoperación: solo fuera de la carrera autónoma (ESPERA, FIN, FALLA o en espera).

Antes de iniciar (ESPERA) o con la tanda terminada (FIN) el tablero puede:
  * RESET A CERO: /odom_reset y pose anclada a la cruz de la estación inicial; se confirma
    cuando /odom vuelve a (0, 0, 0°). En FIN prepara además la tanda nueva.
  * Ensayos de calibración (recta o giro, con este mismo ejecutor y sin escalas) y medición
    del tag para medir_tag / calibrar_montaje (ver nucleo/calibracion.py).
  * Cambiar el sentido (horario | antihorario): refleja los docks si hace falta (config.py).

Navegación: cada tramo es un giro de ~90° y una recta de ~2,00 m. Al terminar la recta
frena y evalúa la cámara buscando el AprilTag 36h11 del dock (IDs 1 a 4):
  * Sin tag al frenar (pit.sin_tag = saltar): registra el evento, gira 90° y sigue.
  * Con tag: mide (dx, dy, dth), valida 4 cm / 6°, recalibra (escalas cd y ca; el reset
    map->odom va al salir, con la mediana de todo lo medido quieto) y espera según el modo:
      OFICIAL MQTT: solicitud -> ESPERANDO (reenvía a los 4 s) -> INTERCAMBIO (CAMBIANDO) ->
        resultado. ok=false (con o sin motivo): vuelve a medir, corrige la posición y reenvía,
        hasta estaciones.reintentos_rechazo (2) veces; al rechazo siguiente, FALLA.
      TEMPORIZADOR: espera fija (5 a 30 s, 20 s por defecto) mientras el JetCobot hace su
        rutina; al llegar a 0,0 s gira y sigue.

Un pit, en detalle:
  1. ACOPLANDO/asentar: espera a que el carrito quede quieto.
  2. ACOPLANDO/medir: junta muestras del tag y toma la mediana -> (dx, dy, dth). La primera
     medida del pit es el "error antes" y alimenta el estimador de escalas.
  3. Fuera de 4 cm o 6°: reintento de acople (máximo 2; giro + avance si el error lateral cabe,
     reaproximación si no). Si sigue fuera: FALLA.
     Dentro: ajuste fino barato de dx y dθ (no es reintento) si el pit va a tiempo; después se
     envía la pose prevista y se sigue midiendo quieto (ahorra una medición: meta pit ≤ 10 s).
  4. Modo de espera (arriba).
  5. SALIENDO: reset de pose map->odom con la mediana de lo medido quieto ("error después"),
     fila en pits.csv y planificación del siguiente tramo.
"""
from __future__ import annotations

import math
import statistics
import time
from collections import deque
from dataclasses import dataclass, field

from . import contrato as C
from .acople import plan_correccion, plan_directo, plan_reaproximacion, simular_plan
from .calibracion import EnsayoCalib, MedidorTag, estadistica_tag, montaje_desde_obs
from .config import (ESTRATEGIAS, NOMBRE_SENTIDO, SENTIDOS, T_TEMPORIZADOR_MAX, T_TEMPORIZADOR_MIN,
                     controles_dev, docks_con_sentido, docks_desde_lista, giro_salida, siguiente)
from .cronometro import Cronometro
from .ejecutor import Ejecutor, Primitiva, primitivas_reales
from .escalas import EstimadorEscalas
from .geometria import ObsTag, Pose2D, error_pose, map_a_odom, pose_desde_obs, wrap
from .intervenciones import Intervenciones

ESPERA, CUENTA, NAVEGANDO, ACOPLANDO = "ESPERA", "CUENTA", "NAVEGANDO", "ACOPLANDO"
ESPERANDO, INTERCAMBIO, SALIENDO, FALLA, FIN = "ESPERANDO", "INTERCAMBIO", "SALIENDO", "FALLA", "FIN"
EN_PIT = (ACOPLANDO, ESPERANDO, INTERCAMBIO, SALIENDO, FALLA)
NOMBRE_MODO = {"mqtt": "OFICIAL MQTT", "temporizador": "TEMPORIZADOR", "local": "LOCAL (sin brazos)"}
# con el E-STOP activo solo se aceptan estas acciones (la máquina queda bloqueada)
ACCIONES_CON_ESTOP = ("terminar_tanda", "estop", "reset_estado", "liberar_estop", "declarar", "turno_prueba",
                      "bandera_prueba", "tag_visible", "config", "calib_cancelar", "calib_medir")
CERO_POS_M, CERO_ANG_DEG, CERO_ESPERA_S = 0.005, 0.5, 2.0   # /odom "en cero" y cuánto esperarlo


class Salida:
    """Destino de todo lo que produce el piloto. Por defecto no hace nada."""

    def mqtt(self, topico: str, dic: dict, qos: int = 1, retain: bool = False) -> None: ...
    def log(self, texto: str, nivel: str = "info") -> None: ...
    def fila(self, archivo: str, dic: dict) -> None: ...
    def registro_inicio(self, pared: float) -> None: ...
    def registro_vuelta(self, n: int) -> None: ...
    def registro_fin(self) -> None: ...
    def estop(self, activo: bool) -> None: ...
    def pit_medicion(self, dic: dict) -> None: ...
    def pit_calibracion(self, dic: dict) -> None: ...
    def pose_reset(self, map_odom: Pose2D) -> None: ...
    def odom_reset(self) -> None: ...


@dataclass
class Pit:
    vuelta: int
    estacion: int
    t_llegada: float
    pared_llegada: float
    pieza_antes: str | None
    tramo: tuple | None = None          # (pose de salida medida, Acumulados del tramo)
    err_antes: Pose2D | None = None
    medido: bool = False
    err_despues: Pose2D | None = None
    reintentos: int = 0                 # reintentos de acople (fuera de 4 cm / 6°)
    ajuste: bool = False
    busquedas: int = 0
    pose_solicitud: Pose2D | None = None
    pose_prevista: Pose2D | None = None
    t_solicitud: float | None = None
    t_envio: float | None = None        # primera solicitud (o inicio del temporizador)
    reenvios: int = 0
    rechazos: int = 0                   # ok=false recibidos (o simulados)
    motivo: str | None = None
    forzar_ajuste: bool = False
    ok_tardio: tuple | None = None      # (pieza, t_cambio) de un ok=true llegado al volver a medir
    idents: list = field(default_factory=list)
    ok: bool = False
    pieza_despues: str | None = None
    t_cambio: float | None = None
    falla: str | None = None
    saltado: bool = False               # sin tag al frenar: no hubo pit
    intervenido: bool = False
    ident: str = ""
    cal: dict | None = None
    t_pit: float | None = None
    valido: bool = False
    n_muestras: int = 0
    cd_fin: float | None = None
    ca_fin: float | None = None


def _mediana_obs(muestras: list[ObsTag]) -> ObsTag | None:
    if not muestras:
        return None
    ref = muestras[0].dth
    return ObsTag(statistics.median(o.fx for o in muestras),
                  statistics.median(o.fy for o in muestras),
                  wrap(ref + statistics.median(wrap(o.dth - ref) for o in muestras)))


def _pieza(p) -> str:
    return p if p else "Vacío"


class Piloto:
    def __init__(self, cfg, salida: Salida | None = None, pared=None):
        self.cfg = cfg
        self.s = salida or Salida()
        self._pared = pared or time.time
        self.ej = Ejecutor(cfg.movimiento)
        self.esc = EstimadorEscalas(cfg.calibracion)
        self.crono = Cronometro()
        self.interv = Intervenciones()
        self.estado = ESPERA
        self.sub = ""
        self.t = 0.0
        self.t_estado = 0.0
        self.t_sub = 0.0
        self.odom = Pose2D()
        self.odom_recibida = False
        self.v_med = 0.0
        self.w_med = 0.0
        self.imu = (0.0,) * 6
        self.bateria = None
        self.latencia = None
        self.map_odom = Pose2D()
        self.muestras: list[ObsTag] = []
        self.var_rumbo = math.radians(cfg.pit.sigma_inicial_deg) ** 2
        self.sigma_ultima = None     # incertidumbre del rumbo tras la última medida [rad]
        self.t_quieto = None
        self.pausas = {"estop": False, "enlace": False, "roja": False, "teleop": False,
                       "hold": False}
        self._pausado = False
        self._t_pausa = None
        self.enlace = not cfg.red.requiere_broker
        self._enlace_visto = False
        self.turno = False
        self.turno_manual = True     # switch «Turno del equipo activo» cuando no lo da Race Control
        self.fase_rc = None
        self.bandera_rc = None
        self._roja_rc = False
        self.bandera_prueba = False  # BANDERA ROJA de prueba (controles dev)
        self.tag_visible = True      # dev: «Tag visible al frenar»
        self.rechazos_armados = 0    # dev: «SIMULAR RECHAZO» pendientes
        self.t_rechazo_sim = None
        self.estaciones = {n: {"mqtt": None, "ultimo": None} for n in (1, 2, 3, 4)}
        self.estacion_inicial = int(cfg.estacion_inicial)
        self.estacion = self.estacion_inicial
        self._estacion_previa = None
        self.pieza = cfg.estaciones.piezas[self.estacion_inicial][0]
        self.bloque_verificado = False
        self.pit: Pit | None = None
        self.pits: list[Pit] = []
        self.ultimo_pit: dict | None = None
        self.pose_salida: Pose2D | None = None
        self.tramo_info: dict | None = None
        self._aproximacion_local = None
        self._lecturas_centradas = 0
        self._tag_tramo_visto = False
        self.falla: str | None = None
        self.t_cuenta = None
        self.t_local_fin = None
        self.registrando = False
        self.tag_disponible = cfg.camara.backend != "ninguno"
        self.eventos: deque = deque(maxlen=400)
        self._seq = 0
        self._t_tele = -1e9
        self._t_sens = -1e9
        self._interv_vuelta = 0
        self._n_solicitud = 0
        self._anclar_hasta = None
        self.motivo_fin = None
        self.ultimo_tag = None       # (t, dock, Pose2D) para el tablero
        self._tag_hist: deque = deque(maxlen=9)   # últimas lecturas (overlay suavizado)
        # calibración y reset a cero (tablero)
        self.ensayo: EnsayoCalib | None = None
        self.medidor: MedidorTag | None = None
        self.cero: dict | None = None        # {"estado": pendiente|ok|falla, ...}
        self.requiere_cero = False           # tras un ensayo: volver a la cruz y RESET A CERO
        self.imu_yaw = None                  # yaw acumulado de la IMU (si llega)
        self.verdad = None                   # simulación: () -> Pose2D real (para los ensayos)

    # ================================================================ entradas
    @property
    def eq(self) -> int:
        return self.cfg.equipo

    @property
    def dev(self) -> bool:
        return controles_dev(self.cfg)

    def pared(self) -> float:
        return self._pared()

    def actualizar_odom(self, t: float, x: float, y: float, th: float,
                        v: float = 0.0, w: float = 0.0) -> None:
        anclando = self._anclar_hasta is not None and t <= self._anclar_hasta
        if anclando:
            self.ej.odom_prev = None  # el salto del reset de /odom no cuenta como movimiento
        elif self._anclar_hasta is not None:
            self._anclar_hasta = None
        primera = not self.odom_recibida
        self.odom = Pose2D(x, y, th)
        self.odom_recibida = True
        self.v_med, self.w_med = v, w
        self.ej.actualizar_odom(t, x, y, th)
        if self.ensayo is not None:
            self.ensayo.odom(self.odom)
        c = self.cero
        if c is not None and c["estado"] == "pendiente" and t >= c["t"]:
            if (abs(x) < CERO_POS_M and abs(y) < CERO_POS_M
                    and abs(math.degrees(wrap(th))) < CERO_ANG_DEG):
                c.update(estado="ok", t_ok=t, hora=time.strftime("%H:%M:%S"), x=round(x, 4),
                         y=round(y, 4), yaw_deg=round(math.degrees(th), 2))
                self._anclar_inicio()
                self._log(f"✓ cero aplicado: /odom x={x:+.3f} y={y:+.3f} yaw={math.degrees(th):+.1f}° · "
                          f"pose anclada a la cruz de E{self.estacion_inicial}", tipo="sistema", ros=False)
        if self.estado == ESPERA and (primera or anclando):
            self._anclar_inicio()

    def actualizar_imu(self, t: float, ax, ay, az, gx, gy, gz, yaw_acumulado=None) -> None:
        self.imu = (ax, ay, az, gx, gy, gz)
        if yaw_acumulado is not None:
            self.imu_yaw = yaw_acumulado
            self.ej.actualizar_giro_imu(t, yaw_acumulado)

    def actualizar_bateria(self, voltaje: float) -> None:
        self.bateria = voltaje

    def vigilante_activo(self) -> bool:
        """El vigilante detiene el carrito si se pierde el broker más de 1,5 s.

        auto: activo si el broker es obligatorio, si las estaciones son MQTT o si el broker ya
        respondió alguna vez en esta sesión (la bandera roja llega por MQTT: sin broker el
        carrito no la vería). Sin broker visto nunca (ensayo en casa con TEMPORIZADOR) no frena.
        """
        r = self.cfg.red
        if r.requiere_broker or r.vigilante == "siempre":
            return True
        if r.vigilante == "nunca":
            return False
        return self.cfg.estaciones.modo == "mqtt" or self._enlace_visto

    def turno_efectivo(self) -> bool:
        """En carrera lo da Race Control; en ensayo, el switch del tablero."""
        return bool(self.turno) if self.cfg.red.requiere_turno else bool(self.turno_manual)

    def set_enlace(self, ok: bool, latencia: float | None = None) -> None:
        if latencia is not None:
            self.latencia = latencia
        if ok and not self._enlace_visto:
            self._enlace_visto = True
            lat = f" · latencia {latencia * 1000:.0f} ms" if latencia else ""
            self._log(f"Watchdog MQTT armado{lat}", tipo="seguridad")
        elif ok != self.enlace and self._enlace_visto:
            if ok:
                self._log("enlace con el broker recuperado: el vigilante libera el carrito", tipo="seguridad")
            elif self.vigilante_activo():
                self._log("Watchdog: broker perdido más de 1,5 s: carrito detenido (vigilante)",
                          "aviso", tipo="seguridad")
            else:
                self._log("broker perdido (vigilante inactivo en este modo)", "aviso", tipo="seguridad")
        self.enlace = ok

    def evento(self, texto: str, nivel: str = "info", tipo: str = "sistema") -> None:
        """Para que el nodo agregue líneas a la consola del tablero (NTP, sistema...)."""
        self._log(texto, nivel, tipo=tipo, ros=False)

    def prior_dth(self) -> float | None:
        """Rumbo que cree la odometría en el marco del dock actual (para el detector)."""
        if self.estado not in EN_PIT:
            return None
        return self.dock.pose_en_dock(self.pose_creida()).th

    def muestra_tag(self, t: float, dock: int, obs: ObsTag) -> None:
        if dock not in self.cfg.docks:
            return
        if self.medidor is not None:
            self.medidor.muestra(t, dock, obs)
        if not self.tag_visible and self.estado in EN_PIT:
            return  # dev: «Tag visible al frenar: NO» -> como si la cámara no lo viera
        p = pose_desde_obs(obs, obs.dth, self.cfg.docks[dock])
        self.ultimo_tag = (t, dock, p)
        self._tag_hist.append((t, dock, p))
        if self.estado == NAVEGANDO and dock == self.estacion and obs.fx > 0.05:
            self.ej.rumbo_tag = (t, math.atan2(obs.fy, obs.fx))
            prim = self.ej.actual
            if (self.cfg.estaciones.modo == "local" and prim is not None
                    and prim.tipo == "avance" and prim.objetivo > 0):
                distancia = math.hypot(obs.fx, obs.fy)
                objetivo = math.hypot(self.dock.tag_distancia, self.dock.tag_lateral)
                previa = self._aproximacion_local
                self._aproximacion_local = (t, distancia - objetivo)
                centrado = abs(math.atan2(obs.fy, obs.fx) - math.atan2(
                    self.dock.tag_lateral, self.dock.tag_distancia)) <= math.radians(6)
                if distancia <= objetivo + self.cfg.pit.tol_pos_m and centrado:
                    if previa is None or t - previa[0] > 0.25:
                        self._lecturas_centradas = 0
                    if previa is None or t > previa[0]:
                        self._lecturas_centradas += 1
                else:
                    self._lecturas_centradas = 0
            if not self._tag_tramo_visto:
                self._tag_tramo_visto = True
                self._log(f"AprilTag ID {self.dock.tag_id} a la vista a {obs.fx:.2f} m: apunta al centro del tag",
                          tipo="tag", ros=False)
            return
        if self.estado not in EN_PIT or dock != self.estacion:
            return
        if self.t_quieto is None or t < self.t_quieto or self.ej.ocupado:
            return
        if abs(p.th) > math.radians(45) or math.hypot(p.x, p.y) > 0.5:
            return  # no puede ser este dock
        self.muestras.append(obs)

    def _estimar(self):
        """(pose fusionada, pose solo con el tag, sigma del rumbo) con las muestras quietas."""
        o = _mediana_obs(self.muestras)
        if o is None:
            return None, None, None
        P = self.cfg.pit
        solo_tag = pose_desde_obs(o, o.dth, self.dock)
        n = min(len(self.muestras), max(1, int(P.muestras_indep)))
        var_t = (math.radians(P.sigma_tag_deg) ** 2) / n
        if not P.fusion_rumbo:
            return solo_tag, solo_tag, math.sqrt(var_t)
        prior = self.dock.pose_en_dock(self.pose_creida()).th
        var_b = max(self.var_rumbo, 1e-8)
        th = wrap(prior + (var_b / (var_b + var_t)) * wrap(o.dth - prior))
        return pose_desde_obs(o, th, self.dock), solo_tag, math.sqrt(var_b * var_t / (var_b + var_t))

    def mqtt_entrante(self, topico: str, dato) -> None:
        partes = topico.split("/")
        if topico == C.T_ESTADO_CARRERA:
            f = C.fase(dato)
            if f:
                self._fase_rc(f)
            tu = C.turno_de_estado_carrera(dato, self.eq)
            if tu is not None:
                self.turno = tu
        elif topico == C.T_BANDERA:
            b = C.bandera(dato)
            if b:
                self._bandera_rc(b)
        elif topico == C.t_turno(self.eq):
            if isinstance(dato, dict) and "autorizado" in dato:
                previo = self.turno
                self.turno = bool(dato["autorizado"])
                if self.turno != previo:
                    self._log("turno concedido por Race Control" if self.turno else "sin turno de Race Control",
                              tipo="sistema")
        elif len(partes) == 4 and partes[1] == "estacion" and partes[2].isdigit():
            n = int(partes[2])
            if n not in self.estaciones:
                return
            if partes[3] == "estado":
                e = C.estado_estacion(dato)
                self.estaciones[n]["mqtt"] = e
                if self.pit and n == self.estacion:
                    if e == "intercambiando" and self.estado == ESPERANDO:
                        self._a(INTERCAMBIO, "CAMBIANDO")
                    elif e in ("falla", "offline") and self.estado in (ESPERANDO, INTERCAMBIO):
                        self._log(f"E{n} informa {e}", "aviso", tipo="pit")
            elif partes[3] == "resultado":
                self._resultado_entrante(n, C.resultado(dato))

    def _resultado_entrante(self, n: int, r: dict | None) -> None:
        pit = self.pit
        if r is None or pit is None or n != self.estacion:
            return
        if r["equipo"] is not None and r["equipo"] != self.eq:
            return
        if r["id"] and pit.idents and r["id"] not in pit.idents:
            return  # respuesta a otra solicitud
        esperando = self.estado in (ESPERANDO, INTERCAMBIO)
        if r["ok"]:
            if esperando:
                self._resultado_ok(r["pieza"], r["t_cambio"])
            elif self.estado == ACOPLANDO and pit.rechazos and pit.idents and pit.ok_tardio is None:
                # la estación terminó el cambio después de rechazar (simulador con reintento propio):
                # se acepta al terminar la corrección en curso, sin pedir otro cambio
                pit.ok_tardio = (r["pieza"], r["t_cambio"])
                self._log(f"E{n} confirmó el cambio tras el rechazo: se acepta al terminar de medir",
                          tipo="pit")
        elif esperando:
            self._rechazo(r["motivo"] or r["error"], origen="estacion")

    def _fase_rc(self, f: str) -> None:
        if f == self.fase_rc:
            return
        self.fase_rc = f
        self._log(f"Race Control: fase {f}", tipo="sistema")
        if f == "roja":
            self._roja_rc = True
        elif f in ("carrera", "calentamiento") and self.bandera_rc != "roja":
            self._roja_rc = False
        elif f == "fin" and self.estado not in (ESPERA, FIN):
            self._fin(self.t, "Race Control terminó la tanda")
        self._actualizar_roja()

    def _bandera_rc(self, b: str) -> None:
        self.bandera_rc = b
        if b == "roja":
            if not self._roja_rc:
                self._log("BANDERA ROJA de Race Control: carrito detenido", "aviso", tipo="seguridad")
            self._roja_rc = True
        elif b == "verde":
            if self._roja_rc:
                self._log("bandera verde: se reanuda", tipo="seguridad")
            self._roja_rc = False
        elif b == "cuadros" and self.estado not in (ESPERA, FIN):
            self._fin(self.t, "bandera a cuadros")
        self._actualizar_roja()

    def _actualizar_roja(self) -> None:
        self.pausas["roja"] = bool(self._roja_rc or self.bandera_prueba)
        if self.pausas["roja"]:
            self.teleop_soltar(silencioso=True)

    # ================================================================ paso
    def pose_creida(self) -> Pose2D:
        return self.map_odom.componer(self.odom)

    @property
    def dock(self):
        return self.cfg.docks[self.estacion]

    @property
    def contando(self) -> bool:
        return self.estado not in (ESPERA, FIN)

    def paso(self, t: float) -> tuple[float, float]:
        self.t = t
        self._calib_siempre(t)
        self.pausas["enlace"] = (self.vigilante_activo() and not self.enlace
                                 and self.estado not in (ESPERA, FIN))
        pausado = any(self.pausas.values())
        if pausado and not self._pausado:
            self._t_pausa = t
        elif not pausado and self._pausado:
            self._reanudado(t, t - (self._t_pausa or t))
        self._pausado = pausado
        if self.pausas["roja"]:
            self.crono.pausar(t)
        else:
            self.crono.reanudar(t)

        if self.estado == CUENTA and not pausado and t - self.t_cuenta >= self.cfg.cuenta_regresiva_s:
            self._arrancar(t)
        if (self.estado not in (ESPERA, CUENTA, FIN)
                and self.crono.tiempo(t) >= self.cfg.tiempo_max_s):
            self._fin(t, "tiempo máximo de la tanda")

        if pausado:
            self.ej.pausar()
        else:
            self.ej.reanudar()
            self._despachar(t)
        v, w = self.ej.comando(t)
        if (self.estado == NAVEGANDO and self._aproximacion_local and v > 0
                and t - self._aproximacion_local[0] <= 0.25
                and self._aproximacion_local[1] <= self.cfg.movimiento.zona_lenta_m):
            v = self.ej.v_cmd = min(v, self.cfg.movimiento.v_lenta)
        if pausado:
            v = w = 0.0
        self._periodicos(t, v, w)
        return v, w

    def _despachar(self, t: float) -> None:
        E = self.cfg.estaciones
        if self.estado in (ESPERA, FIN):
            self._paso_ensayo(t)
        elif self.estado == NAVEGANDO:
            if self.ej.ultimo_timeout is not None:
                self._a_falla("el carrito no completó el tramo a tiempo (¿atascado o sin odometría?)")
            elif self._aproximacion_local and self.ej.ocupado:
                visto, restante = self._aproximacion_local
                if t - visto <= 0.25 and self._lecturas_centradas >= 3:
                    self.ej.cancelar()
                    self._llegada(t, visual=True)
            elif not self.ej.ocupado:
                self._llegada(t)
        elif self.estado == ACOPLANDO:
            self._paso_acople(t)
        elif self.estado == ESPERANDO:
            if self._rechazo_simulado(t):
                return
            if t - self.pit.t_solicitud > E.t_max_respuesta_s:
                if self.pit.reenvios < 1:
                    self.pit.reenvios += 1
                    self._log(f"E{self.estacion} no respondió en {E.t_max_respuesta_s:g} s: se reenvía la solicitud",
                              "aviso", tipo="reintento")
                    self._enviar_solicitud(t)
                else:
                    self._a_falla(f"la estación E{self.estacion} no responde")
        elif self.estado == INTERCAMBIO:
            if self._rechazo_simulado(t):
                return
            if self.t_local_fin is not None:
                if t >= self.t_local_fin:
                    self.t_local_fin = None
                    self._resultado_ok(None, self._duracion_espera())
            elif t - self.t_estado > E.t_max_cambio_s:
                self._a_falla(f"la estación E{self.estacion} no terminó el cambio en {E.t_max_cambio_s:g} s")

    def _reanudado(self, t: float, dt: float) -> None:
        self.t_estado += dt
        self.t_sub += dt
        if self.pit and self.pit.t_solicitud is not None:
            self.pit.t_solicitud += dt
        if self.t_local_fin is not None:
            self.t_local_fin += dt
        if self.t_rechazo_sim is not None:
            self.t_rechazo_sim += dt
        if self.t_cuenta is not None and self.estado == CUENTA:
            self.t_cuenta += dt
        if self.estado == ACOPLANDO and self.sub in ("medir", "asentar", "asentar_envio"):
            self._sub("asentar" if self.sub != "asentar_envio" else "asentar_envio")

    # ================================================================ tramos
    def _mover(self, movs, etiqueta: str, servo: bool = False, perfil: dict | None = None) -> None:
        self.ej.cargar(primitivas_reales(movs, self.esc.cd, self.esc.ca, etiqueta, servo=servo,
                                         perfil=perfil))
        self.ej.rumbo_tag = None
        self.t_quieto = None
        P = self.cfg.pit
        for tipo, valor in movs:  # cada movimiento agranda la duda sobre el rumbo
            if tipo == "giro":
                self.var_rumbo += (math.radians(P.sigma_giro_deg) * abs(valor) / (math.pi / 2)) ** 2
            elif tipo == "avance":
                self.var_rumbo += (math.radians(P.sigma_avance_deg_m) * abs(valor)) ** 2

    def _perfil_reaproximacion(self) -> dict:
        r = self.cfg.pit.reaproximacion
        return dict(vars(r)) if not isinstance(r, dict) else dict(r)

    def _circuito_local(self):
        return self.cfg.modo == "ensayo" and self.cfg.estaciones.modo == "local"

    def _planificar_tramo(self, primera_recta=False) -> None:
        destino = self.cfg.docks[self.estacion]
        p = self.pose_creida()
        dx, dy = destino.x - p.x, destino.y - p.y
        phi = wrap(math.atan2(dy, dx) - p.th)
        largo = math.hypot(dx, dy)
        if self._circuito_local():
            largo = 2.0
            signo = 1 if self.cfg.sentido == "antihorario" else -1
            phi = 0.0 if primera_recta else signo * math.pi / 2
        self.tramo_info = {"desde": self._estacion_previa, "hacia": self.estacion,
                           "largo": largo, "giro_deg": math.degrees(phi)}
        self._aproximacion_local = None
        self._lecturas_centradas = 0
        self._tag_tramo_visto = False
        movimientos = [("giro", phi)]
        if self._circuito_local() and not primera_recta:
            movimientos.append(("espera", 15.0))
        movimientos.append(("avance", largo))
        self._mover(movimientos, f"tramo a E{self.estacion}",
                    servo=self._mide())
        desde = f"E{self._estacion_previa}" if self._estacion_previa else "aquí"
        self._log(f"tramo {desde}→E{self.estacion}: giro {math.degrees(phi):+.0f}° y recta de {largo:.2f} m",
                  tipo="nav", ros=False)

    def _llegada(self, t: float, visual=False) -> None:
        pared = self.pared()
        acum = self.ej.reiniciar_acumulados()
        tramo = (self.pose_salida, acum) if self.pose_salida is not None else None
        cerrada = self.crono.llegada(t, pared, self.estacion)
        if cerrada is not None:
            self._cerrar_vuelta(cerrada)
            if cerrada.numero >= self.cfg.vueltas:
                self._fin(t, f"{self.cfg.vueltas} vueltas completas")
                return
            self.s.registro_vuelta(self.crono.vuelta.numero)
        if self._circuito_local():
            motivo = "tag centrado en la marca" if visual else "recta de 2 m por odometría"
            self._log(f"E{self.estacion}: {motivo}; pausa antes del giro", tipo="nav")
            self._nuevo_pit(t, tramo)
            self._sub("espera_giro")
            return
        largo = self.tramo_info["largo"] if self.tramo_info else 0.0
        self._log(f"recta de {largo:.2f} m completada: frena en E{self.estacion} y busca el AprilTag "
                  f"ID {self.dock.tag_id}", tipo="nav", ros=False)
        self._nuevo_pit(t, tramo)

    def _nuevo_pit(self, t: float, tramo) -> None:
        self.pit = Pit(vuelta=self.crono.vuelta.numero, estacion=self.estacion, t_llegada=t,
                       pared_llegada=self.pared(), pieza_antes=self.pieza, tramo=tramo)
        self.muestras = []
        self.falla = None
        self.t_local_fin = None
        self.t_rechazo_sim = None
        self._a(ACOPLANDO, "asentar")

    # ================================================================ pit
    def _mide(self) -> bool:
        return self.cfg.estrategia != "abierta" and self.tag_disponible

    def _paso_acople(self, t: float) -> None:
        P = self.cfg.pit
        if self.sub == "espera_giro":
            if t - self.t_sub >= self.cfg.estaciones.t_cambio_local_s:
                self._salir(t, forzado=True)
            return
        if self.sub == "asentar":
            if t - self.t_sub >= P.asentar_s:
                self.t_quieto = t
                self.muestras = []
                self._sub("medir")
            return
        if self.sub in ("corrigiendo", "fino"):
            if self.ej.ultimo_timeout is not None:
                self._a_falla("una corrección de acople no terminó a tiempo")
            elif not self.ej.ocupado:
                self._sub("asentar" if self.sub == "corrigiendo" else "asentar_envio")
            return
        if self.sub == "asentar_envio":
            # tras el ajuste fino: se envía la pose prevista y se sigue midiendo quieto (la
            # pose final para el reset sale de todas las imágenes mientras la estación trabaja)
            if t - self.t_sub >= P.asentar_s:
                self.t_quieto = t
                self.muestras = []
                self.pit.pose_solicitud = self.pit.pose_prevista or self.pit.pose_solicitud
                self._enviar_solicitud(t)
            return
        # medir
        if not self._mide():
            if self.cfg.estaciones.modo == "local":
                self._a_falla("el acople local necesita la cámara y una estrategia con medición")
                return
            self._sin_medicion(t)
            return
        if len(self.muestras) < P.muestras_min and t - self.t_sub < P.t_medicion_max_s:
            return
        if self.cfg.estaciones.modo == "local" and len(self.muestras) < P.muestras_min:
            self._a_falla(f"E{self.estacion}: faltan lecturas del tag para confirmar el acople")
            return
        m, solo_tag, sig = self._estimar()
        if self.cfg.estaciones.modo == "local":
            m = solo_tag
        if m is None:
            self._sin_tag(t)
        else:
            self.sigma_ultima = sig
            self._medicion(t, m, solo_tag)

    def _sin_medicion(self, t: float) -> None:
        pit = self.pit
        e = self.dock.pose_en_dock(self.pose_creida())
        pit.err_antes = e
        pit.pose_solicitud = e
        pit.medido = False
        self._enviar_solicitud(t)

    def _sin_tag(self, t: float) -> None:
        pit, P = self.pit, self.cfg.pit
        if pit.medido:
            # ya se midió en este pit (se perdió el tag al volver a medir): sigue con la última
            self._log(f"E{self.estacion}: no se ve el tag al volver a medir; se usa la última medida",
                      "aviso", tipo="tag")
            pit.pose_solicitud = pit.pose_solicitud or pit.err_antes
            self._enviar_solicitud(t)
            return
        if P.sin_tag == "buscar":
            if pit.reintentos >= P.max_reintentos:
                self._a_falla(f"no se ve el tag {self.dock.tag_id} del dock E{self.estacion}")
                return
            pit.reintentos += 1
            pit.busquedas += 1
            self._evento_reintento("búsqueda del tag")
            b = math.radians(P.busqueda_deg)
            self._mover([("giro", b if pit.busquedas == 1 else -2.0 * b)], "búsqueda del tag")
            self._sub("corrigiendo")
            return
        # regla del tablero: sin tag al frenar -> registra, gira 90° y pasa a la siguiente
        sig = siguiente(self.estacion)
        self._log(f"E{self.estacion}: sin AprilTag ID {self.dock.tag_id} al frenar → se registra, "
                  f"gira 90° y sigue a E{sig}", "aviso", tipo="tag")
        pit.saltado = True
        pit.falla = "sin tag al frenar"
        self._salir(t, forzado=True)

    def _medicion(self, t: float, m: Pose2D, solo_tag: Pose2D | None = None) -> None:
        pit, P = self.pit, self.cfg.pit
        pos, ang = error_pose(m)
        pit.n_muestras = len(self.muestras)
        if not pit.medido:
            pit.err_antes = m
            pit.medido = True
            self.s.pit_medicion(self._dic_medicion("llegada", m, solo_tag))
            self._calibrar(m)
            ok = pos <= P.tol_pos_m and ang <= math.radians(P.tol_ang_deg)
            self._log(f"AprilTag ID {self.dock.tag_id} en E{self.estacion}: dx {m.x * 100:+.1f} cm · "
                      f"dy {m.y * 100:+.1f} cm · dθ {math.degrees(m.th):+.1f}° "
                      f"({'dentro' if ok else 'FUERA'} de 4 cm / 6°, {len(self.muestras)} imágenes)",
                      "info" if ok else "aviso", tipo="tag")
        # se decide con un margen: la medida tiene ruido y el juez mira el video
        dentro = (pos <= P.tol_pos_m - P.margen_pos_m
                  and ang <= math.radians(P.tol_ang_deg - P.margen_ang_deg))
        if not dentro:
            if pit.reintentos < P.max_reintentos:
                pit.reintentos += 1
                pit.forzar_ajuste = False
                self._evento_reintento(f"{pos * 100:.1f} cm, {math.degrees(ang):.1f}°")
                lateral = abs(m.y) > P.lateral_directo_m
                self._mover(plan_correccion(m, P), "acople",
                            perfil=self._perfil_reaproximacion() if lateral else None)
                self._sub("corrigiendo")
                return
            self._a_falla(f"acople fuera de tolerancia tras {P.max_reintentos} reintentos "
                          f"({pos * 100:.1f} cm, {math.degrees(ang):.1f}°)")
            return
        if pit.forzar_ajuste:
            # después de un rechazo: corregir la posición antes de reenviar (sin mirar el reloj)
            pit.forzar_ajuste = False
            if pos > 0.002 or ang > math.radians(0.3):
                lateral = abs(m.y) > 0.010 and "toler" in (pit.motivo or "").lower()
                plan = plan_reaproximacion(m, P.retroceso_m) if lateral else plan_correccion(m, P)
                pit.ajuste = True
                self._log(f"E{self.estacion}: corrige {pos * 100:.1f} cm / {math.degrees(ang):.1f}° "
                          f"antes de reenviar", tipo="rechazo")
                self._mover(plan, "corrección por rechazo",
                            perfil=self._perfil_reaproximacion() if lateral else None)
                self._sub("corrigiendo")
                return
        elif (P.ajuste_fino and not pit.ajuste
                and (abs(m.x) > P.fino_dx_m or ang > math.radians(P.fino_ang_deg))
                and t - pit.t_llegada < P.fino_hasta_s):
            pit.ajuste = True
            plan = plan_directo(m)
            if plan:
                self._mover(plan, "ajuste fino")
                if self.ej.ocupado:
                    if P.fino_remedir or self.cfg.estaciones.modo == "local":
                        self._sub("corrigiendo")
                    else:
                        pit.pose_prevista = simular_plan(m, plan)
                        self._sub("fino")
                    return
        pit.pose_solicitud = m
        self._enviar_solicitud(t)

    def _calibrar(self, m: Pose2D) -> None:
        pit = self.pit
        if self.cfg.estrategia != "recal" or pit.tramo is None:
            return
        p_dep, acum = pit.tramo
        p_arr = self.dock.pose_en_mapa(m)
        r = self.esc.actualizar(p_dep.distancia(p_arr), acum.distancia,
                                wrap(p_arr.th - p_dep.th), acum.angulo,
                                etiqueta=f"V{pit.vuelta}E{pit.estacion}")
        pit.cal = r
        self.s.pit_calibracion({"t": self.pared(), "vuelta": pit.vuelta,
                                "estacion": pit.estacion, **{k: (round(v, 5) if isinstance(v, float) else v)
                                                             for k, v in r.items()}})

    def _evento_reintento(self, detalle: str) -> None:
        self._log(f"E{self.estacion}: reintento de acople {self.pit.reintentos} ({detalle})", "aviso",
                  tipo="reintento")
        self.s.mqtt(C.t_carrito(self.eq, "evento"),
                    C.evento(self.pared(), self.eq, "reintento", estacion=self.estacion,
                             origen="auto", detalle=detalle, vuelta=self.pit.vuelta,
                             reintento=self.pit.reintentos), 1)

    def _duracion_espera(self) -> float:
        E = self.cfg.estaciones
        return float(E.t_temporizador_s if E.modo == "temporizador" else E.t_cambio_local_s)

    def _enviar_solicitud(self, t: float) -> None:
        pit = self.pit
        if pit.ok_tardio is not None:  # la estación ya confirmó el cambio
            pieza, tc = pit.ok_tardio
            pit.ok_tardio = None
            self._resultado_ok(pieza, tc)
            return
        if pit.t_solicitud is None or not pit.ident:
            self._n_solicitud += 1
            pit.ident = f"eq{self.eq:02d}-v{pit.vuelta}-e{pit.estacion}-{self._n_solicitud}"
            pit.idents.append(pit.ident)
        pit.t_solicitud = t
        if pit.t_envio is None:
            pit.t_envio = t
        modo = self.cfg.estaciones.modo
        if modo in ("local", "temporizador"):
            dur = self._duracion_espera()
            self.t_local_fin = t + dur
            self._a(INTERCAMBIO, modo)
            if modo == "temporizador":
                self._log(f"E{self.estacion}: TEMPORIZADOR {dur:.0f} s · el JetCobot hace su rutina "
                          f"({_pieza(self.pieza)} → {_pieza(self.cfg.estaciones.piezas[pit.estacion][1])})",
                          tipo="pit", ros=False)
            self._programar_rechazo_simulado(t)
            return
        m = pit.pose_solicitud or Pose2D()
        self.s.mqtt(C.t_estacion(pit.estacion, "solicitud"),
                    C.solicitud(self.pared(), self.eq, pit.estacion, pit.vuelta, pit.ident,
                                m.x, m.y, m.th, self.pieza), 1)
        self._log(f"E{pit.estacion}: solicitud {pit.ident} (dx {m.x * 100:+.1f} cm, dy {m.y * 100:+.1f} cm, "
                  f"dθ {math.degrees(m.th):+.1f}°) · espera CAMBIANDO", tipo="pit", ros=False)
        self._a(ESPERANDO)
        self._programar_rechazo_simulado(t)

    def _programar_rechazo_simulado(self, t: float) -> None:
        if self.rechazos_armados > 0:
            self.rechazos_armados -= 1
            self.t_rechazo_sim = t + 0.8

    def _rechazo_simulado(self, t: float) -> bool:
        if self.t_rechazo_sim is not None and t >= self.t_rechazo_sim:
            self.t_rechazo_sim = None
            self._rechazo("rechazo simulado desde el tablero (dev)", origen="dev")
            return True
        return False

    def _rechazo(self, motivo: str | None, origen: str = "estacion") -> None:
        """ok=false: vuelve a medir, corrige la posición y reenvía (máx. reintentos_rechazo)."""
        pit, E = self.pit, self.cfg.estaciones
        n = self.estacion
        pit.rechazos += 1
        pit.motivo = motivo or "sin motivo"
        self.t_local_fin = None
        self.t_rechazo_sim = None
        self.s.mqtt(C.t_carrito(self.eq, "evento"),
                    C.evento(self.pared(), self.eq, "reintento", estacion=n, origen=origen,
                             detalle=f"rechazo de la estación: {pit.motivo}", vuelta=pit.vuelta,
                             reintento=pit.rechazos, motivo=pit.motivo), 1)
        if pit.rechazos > int(E.reintentos_rechazo):
            self._a_falla(f"E{n} rechazó la solicitud {pit.rechazos} veces (último motivo: {pit.motivo})")
            return
        self._log(f"E{n} rechazó la solicitud ({pit.motivo}): reintento {pit.rechazos}/{E.reintentos_rechazo} "
                  "→ vuelve a medir, corrige y reenvía", "aviso", tipo="rechazo")
        pit.forzar_ajuste = True
        pit.ajuste = False
        pit.t_solicitud = None
        pit.reenvios = 0
        pit.pose_prevista = None
        self.ej.cancelar()
        self.muestras = []
        self.t_quieto = None
        self._a(ACOPLANDO, "asentar")

    def _resultado_ok(self, pieza, t_cambio) -> None:
        pit = self.pit
        pit.ok = True
        pit.t_cambio = t_cambio
        esperado = self.cfg.estaciones.piezas[pit.estacion][1]
        if isinstance(pieza, str) and pieza.strip().upper() in ("A", "B", "C"):
            pieza = pieza.strip().upper()
            if pieza != esperado:
                self._log(f"E{pit.estacion} dice que dejó {pieza} (se esperaba {esperado})", "aviso",
                          tipo="pit")
        else:
            pieza = esperado
        pit.pieza_despues = pieza
        self._log(f"E{pit.estacion}: intercambio listo ({_pieza(pit.pieza_antes)} → {_pieza(pieza)})"
                  + (f" en {float(t_cambio):.1f} s" if isinstance(t_cambio, (int, float)) else ""), tipo="pit")
        self.pieza = pieza
        self._salir(self.t)

    def _salir(self, t: float, forzado: bool = False) -> None:
        pit, P = self.pit, self.cfg.pit
        self._a(SALIENDO)
        final, solo_tag, sig = self._estimar() if (self._mide() and self.muestras) else (None, None, None)
        if final is None:
            final = pit.pose_solicitud or self.dock.pose_en_dock(self.pose_creida())
        else:
            self.var_rumbo = sig ** 2
            self.sigma_ultima = sig
        pit.err_despues = final
        if self._mide() and pit.medido and self.cfg.estrategia in ("recal", "reset"):
            p_map = self.dock.pose_en_mapa(final)
            self.map_odom = map_a_odom(p_map, self.odom)
            self.s.pose_reset(self.map_odom)
            self.pose_salida = p_map
        else:
            self.pose_salida = self.pose_creida()
        pos, ang = error_pose(final)
        pit.t_pit = t - pit.t_llegada
        pit.valido = (pit.ok and not forzado and pos <= P.tol_pos_m
                      and ang <= math.radians(P.tol_ang_deg))
        pit.cd_fin, pit.ca_fin = self.esc.cd, self.esc.ca
        if pit.medido:
            self.s.pit_medicion(self._dic_medicion("salida", final, solo_tag))
        self.s.fila("pits", self._fila_pit(pit))
        if pit.ok:
            self.s.mqtt(C.t_carrito(self.eq, "evento"),
                        C.evento(self.pared(), self.eq, "pit_ok", estacion=pit.estacion,
                                 origen="auto", detalle=f"t_pit {pit.t_pit:.1f} s",
                                 vuelta=pit.vuelta, t_pit=round(pit.t_pit, 2),
                                 reintentos=pit.reintentos, rechazos=pit.rechazos,
                                 modo=self.cfg.estaciones.modo), 1)
        if pit.saltado:
            pass  # ya se registró el evento "sin tag"
        elif pit.t_pit > P.t_pit_max_s and self.cfg.estaciones.modo == "mqtt":
            self._log(f"pit en E{pit.estacion} de {pit.t_pit:.1f} s (meta {P.t_pit_max_s:g} s)", "aviso",
                      tipo="pit")
        ea = error_pose(pit.err_antes)[0] * 100 if pit.err_antes is not None else None
        ed = pos * 100
        if not pit.saltado:
            self._log(f"E{pit.estacion}: pit {pit.t_pit:.1f} s {'válido' if pit.valido else 'NO válido'}"
                      + (f" · error {ea:.1f} → {ed:.1f} cm" if (ea is not None and pit.medido) else "")
                      + (f" · {pit.rechazos} rechazo(s)" if pit.rechazos else ""), tipo="pit")
        self.ultimo_pit = {"vuelta": pit.vuelta, "estacion": pit.estacion, "t_pit": round(pit.t_pit, 1),
                           "valido": pit.valido, "saltado": pit.saltado, "rechazos": pit.rechazos,
                           "reintentos": pit.reintentos, "modo": self.cfg.estaciones.modo,
                           "antes_cm": None if ea is None else round(ea, 1),
                           "despues_cm": round(ed, 1) if pit.medido else None}
        self.crono.vuelta.pits_ok.append((pit.estacion, pit.valido))
        self.estaciones[pit.estacion]["ultimo"] = pit
        self.pits.append(pit)
        self.pit = None
        self.muestras = []
        self.t_quieto = None
        self.t_local_fin = None
        self.t_rechazo_sim = None
        self._estacion_previa = self.estacion
        self.estacion = siguiente(self.estacion)
        self.ej.reiniciar_acumulados()
        self._planificar_tramo()
        self._a(NAVEGANDO)

    def _a_falla(self, motivo: str) -> None:
        self.ej.cancelar()
        self.falla = motivo
        if self.pit:
            self.pit.falla = motivo
        self.t_local_fin = None
        self.t_rechazo_sim = None
        self._a(FALLA)
        self._log(f"FALLA: {motivo}. Hace falta un humano (Reset Estado y REANUDAR).", "error",
                  tipo="seguridad")

    # ================================================================ vueltas y fin
    def _cerrar_vuelta(self, v) -> None:
        v.intervenciones = self._interv_vuelta
        self._interv_vuelta = 0
        self.s.mqtt(C.t_carrito(self.eq, "vuelta"),
                    C.vuelta(self.pared(), self.eq, v, v.intervenciones), 1)
        self.s.fila("vueltas", {"vuelta": v.numero, "inicio": round(v.t_inicio_pared, 3),
                                "fin": round(v.t_fin_pared, 3), "tiempo": round(v.tiempo, 2),
                                "s1": _r2(v.sectores[0]), "s2": _r2(v.sectores[1]),
                                "s3": _r2(v.sectores[2]), "s4": _r2(v.sectores[3]),
                                "intervenciones": v.intervenciones, "valida": int(v.valida),
                                "limpia": int(v.limpia)})
        self._log(f"vuelta {v.numero} {'válida' if v.valida else 'NO válida'}: {v.tiempo:.1f} s", tipo="vuelta")

    def _anclar_inicio(self) -> None:
        """En ESPERA el carrito está (o debe estar) en la cruz de la estación inicial."""
        self.map_odom = map_a_odom(self.cfg.docks[self.estacion_inicial].pose, self.odom)

    def _arrancar(self, t: float) -> None:
        pared = self.pared()
        ini = self.estacion_inicial
        self.crono.iniciar(t, pared, ini)
        self.estacion = ini
        self._estacion_previa = None
        self.pieza = self.cfg.estaciones.piezas[ini][0]
        self.map_odom = map_a_odom(self.cfg.docks[ini].pose, self.odom)
        self.var_rumbo = math.radians(self.cfg.pit.sigma_inicial_deg) ** 2
        self.pose_salida = None
        self.registrando = True
        self.s.registro_inicio(pared)
        self.s.registro_vuelta(1)
        self._log(f"¡GRAND PRIX iniciado! arranque en E{ini} · espera {NOMBRE_MODO[self.cfg.estaciones.modo]}"
                  f" · estrategia {self.cfg.estrategia}", tipo="estado")
        if self.cfg.modo == "ensayo" and self.cfg.estaciones.modo == "local":
            # El operador ya alineó el chasis con la primera recta.
            destino = siguiente(ini)
            origen, meta = self.cfg.docks[ini], self.cfg.docks[destino]
            rumbo = math.atan2(meta.y - origen.y, meta.x - origen.x)
            self.pose_salida = Pose2D(origen.x, origen.y, rumbo)
            self.map_odom = map_a_odom(self.pose_salida, self.odom)
            self._estacion_previa = ini
            self.estacion = destino
            self.ej.reiniciar_acumulados()
            self._log(f"Salida directa E{ini} → E{destino}: buscando tag {meta.tag_id}", tipo="nav")
            self._planificar_tramo(primera_recta=True)
            self._a(NAVEGANDO)
            return
        self._nuevo_pit(t, None)

    def _fin(self, t: float, motivo: str) -> None:
        if self.estado == FIN:
            return
        self.ej.cancelar()
        self.crono.terminar(t)
        self.motivo_fin = motivo
        self.pausas["hold"] = False
        self.teleop_soltar(silencioso=True)
        self._a(FIN)
        self.bloque_verificado = False
        self._log(f"fin de la tanda: {motivo}", tipo="estado")
        if self.registrando:
            self.registrando = False
            self.s.registro_fin()

    # ================================================================ acciones humanas
    def _contexto(self) -> str:
        v = self.crono.vuelta.numero if self.crono.vuelta else 0
        return f"v{v}e{self.estacion}{'pit' if self.estado in EN_PIT else 'tramo'}"

    def _intervencion(self, subtipo: str, origen: str, descripcion: str,
                      continuar: bool = False) -> None:
        if not self.contando:
            self._log(f"{descripcion}: antes del inicio, no cuenta", tipo="info", ros=False)
            return
        clave = self._contexto()
        a = self.interv.registrar(self.t, self.pared(), subtipo, origen, descripcion,
                                  clave if not continuar else "teleop")
        if continuar and a.nuevo:  # soltar el control nunca abre un episodio nuevo
            self.interv.episodios -= 1
            a.nuevo = False
            a.episodio = self.interv.episodios
        if a.nuevo:
            self._interv_vuelta += 1
        if self.pit:
            self.pit.intervenido = True
        self.s.mqtt(C.t_carrito(self.eq, "evento"),
                    C.evento(self.pared(), self.eq, "intervencion", subtipo=subtipo,
                             declarada=True, estacion=self.estacion, origen=origen,
                             detalle=descripcion, episodio=a.episodio, agrupada=not a.nuevo,
                             vuelta=self.crono.vuelta.numero if self.crono.vuelta else None), 1)
        self.s.fila("intervenciones", {"tiempo": round(a.pared, 3), "tipo": subtipo,
                                       "origen": origen, "descripcion": descripcion,
                                       "episodio": a.episodio, "nueva": int(a.nuevo),
                                       "vuelta": self.crono.vuelta.numero if self.crono.vuelta else "",
                                       "estacion": self.estacion, "estado": self.estado})
        self._log(f"intervención {subtipo} ({origen}): {descripcion}"
                  f"{' · nueva' if a.nuevo else ' · mismo episodio'} · total {self.interv.total}",
                  "aviso", tipo="intervencion")

    def accion(self, nombre: str, **kw) -> tuple[bool, str]:
        """Acciones del tablero. Devuelve (ok, mensaje)."""
        if self.pausas["estop"] and nombre not in ACCIONES_CON_ESTOP:
            return False, "E-STOP activo: pulsa «Reset Estado» primero"
        f = getattr(self, "_acc_" + str(nombre), None)
        if f is None:
            return False, f"acción desconocida: {nombre}"
        try:
            return f(self.t, **kw)
        except (TypeError, ValueError) as e:
            return False, f"datos inválidos para {nombre}: {e}"

    def _motivo_no_inicia(self) -> str | None:
        if self.estado == FIN:
            return "tanda terminada: usa NUEVA TANDA"
        if self.estado != ESPERA:
            return "la tanda ya empezó"
        if self.pausas["estop"]:
            return "E-STOP activo: pulsa Reset Estado"
        if self.pausas["roja"]:
            return "bandera roja: no se puede iniciar"
        if self.cfg.red.requiere_turno and not self.turno:
            return "sin turno de Race Control"
        if self.vigilante_activo() and not self.enlace:
            return "sin conexión con el broker (vigilante)"
        if not self.odom_recibida:
            return "no llega /odom: lanza el bringup"
        if self.ensayo is not None and self.ensayo.activo:
            return "ensayo de calibración en curso"
        if self.requiere_cero:
            return f"tras el ensayo: pon el carro en la cruz de E{self.estacion_inicial} y pulsa RESET A CERO"
        if self.cfg.tablero.requiere_verificacion and not self.bloque_verificado:
            return "marca «Bloque verificado sobre el Roscar»"
        return None

    def _acc_iniciar(self, t: float, **kw):
        motivo = self._motivo_no_inicia()
        if motivo:
            return False, motivo
        self.teleop_soltar(silencioso=True)
        self.pausas["hold"] = False
        self.t_cuenta = t
        self._a(CUENTA)
        return True, "cuenta regresiva"

    def _acc_estop(self, t: float, **kw):
        ya = self.pausas["estop"]
        self.pausas["estop"] = True
        self.pausas["hold"] = False
        self.teleop_soltar(silencioso=True)
        self._cancelar_ensayo("E-STOP")
        self.s.estop(True)
        if not ya:
            self._log("E-STOP: velocidad cero y máquina de estados bloqueada hasta «Reset Estado»",
                      "error", tipo="seguridad")
            self._intervencion("web", "web", "E-STOP")
        return True, "E-STOP activo"

    def _acc_reset_estado(self, t: float, **kw):
        estop = self.pausas["estop"]
        if not estop and self.estado != FALLA and not self.pausas["hold"]:
            return False, "no hay E-STOP ni FALLA que resetear"
        if estop:
            self.pausas["estop"] = False
            self.s.estop(False)
        self.teleop_soltar(silencioso=True)
        if self.estado in (ESPERA, FIN):
            self._log("Reset Estado: E-STOP liberado", tipo="seguridad")
            return True, "E-STOP liberado"
        self._intervencion("web", "web", "Reset Estado")
        self._resincronizar(t)
        self.pausas["hold"] = True
        self._log("Reset Estado: estado resincronizado; el carrito espera REANUDAR", "aviso",
                  tipo="seguridad")
        return True, "estado reseteado: pulsa REANUDAR para seguir"

    def _acc_reanudar(self, t: float, **kw):
        if not self.pausas["hold"]:
            return False, "no hay nada en espera"
        self.teleop_soltar(silencioso=True)
        if self.estado in (NAVEGANDO, ACOPLANDO, CUENTA):
            self._resincronizar(t)  # por si lo movieron con el pad durante la espera
        self.pausas["hold"] = False
        self._intervencion("web", "web", "Reanudar")
        self._log("REANUDAR: el piloto retoma la carrera", tipo="seguridad")
        return True, "carrera reanudada"

    def _acc_liberar_estop(self, t: float, **kw):
        """Compatibilidad (tablero viejo y pruebas): Reset Estado + Reanudar en un paso."""
        if not self.pausas["estop"]:
            return False, "no hay E-STOP activo"
        self._acc_reset_estado(t)
        if self.pausas["hold"]:
            self._acc_reanudar(t)
        return True, "E-STOP liberado"

    def _resincronizar(self, t: float) -> None:
        if self.estado == NAVEGANDO:
            self.ej.cancelar()
            self._planificar_tramo()
        elif self.estado == ACOPLANDO:
            self.ej.cancelar()
            self.muestras = []
            self.t_quieto = None
            self._sub("asentar")
        elif self.estado == FALLA:
            self._recuperar_falla(t)
        elif self.estado == CUENTA:
            self.t_cuenta = t

    def _recuperar_falla(self, t: float) -> None:
        """Pit desde el principio (o tramo replanificado si la falla fue en el tramo)."""
        self.ej.cancelar()
        self.falla = None
        self.t_local_fin = None
        self.t_rechazo_sim = None
        pit = self.pit
        if pit is not None and self.estado in EN_PIT:
            pit.reintentos = 0
            pit.ajuste = False
            pit.busquedas = 0
            pit.t_solicitud = None
            pit.reenvios = 0
            pit.rechazos = 0
            pit.forzar_ajuste = False
            pit.ok_tardio = None
            pit.ok = False
            pit.falla = None
            self.muestras = []
            self.t_quieto = None
            self._a(ACOPLANDO, "asentar")
        else:
            self._planificar_tramo()
            self._a(NAVEGANDO)

    def teleop_permitido(self) -> tuple[bool, str]:
        if self.pausas["estop"]:
            return False, "E-STOP activo: pulsa Reset Estado"
        if self.ensayo is not None and self.ensayo.activo:
            return False, "ensayo de calibración en curso (cancélalo en CALIBRACIÓN)"
        if self.pausas["roja"]:
            return False, "bandera roja: carrito detenido"
        if self.estado in (ESPERA, FIN, FALLA) or self.pausas["hold"]:
            return True, "ok"
        return False, "el pad solo funciona fuera de la carrera autónoma (espera, falla o pausa)"

    def teleop_activar(self) -> None:
        if self.pausas["teleop"]:
            return
        self.pausas["teleop"] = True
        if self.contando:
            self._intervencion("teleoperacion", "web", "teleoperación manual (pad)")
        else:
            self._log("teleoperación manual (pad)", tipo="info", ros=False)

    def teleop_soltar(self, silencioso: bool = False) -> None:
        if not self.pausas["teleop"]:
            return
        self.pausas["teleop"] = False
        if not silencioso and self.contando:
            self._intervencion("teleoperacion", "web", "suelta el control", continuar=True)

    def _acc_teleop_tomar(self, t: float, **kw):
        ok, msg = self.teleop_permitido()
        if not ok:
            return False, msg
        self.teleop_activar()
        return True, "control manual"

    def _acc_teleop_soltar(self, t: float, **kw):
        if not self.pausas["teleop"]:
            return False, "no estabas teleoperando"
        self.teleop_soltar()
        return True, "control devuelto"

    def _acc_declarar(self, t: float, subtipo: str = "fisica", origen: str = "web",
                      descripcion: str | None = None, **kw):
        if subtipo not in ("fisica", "software"):
            return False, "subtipo debe ser fisica o software"
        if not self.contando:
            return False, "antes de INICIAR no hay toques que declarar"
        self._intervencion(subtipo, origen or "web", descripcion or f"toque {subtipo} declarado")
        return True, "intervención declarada"

    def _en_curso(self) -> str | None:
        if self.estado in (ESPERA, CUENTA, FIN):
            return "la tanda no está en curso"
        return None

    def _acc_reset(self, t: float, **kw):
        """«Reintentar pit / replanificar tramo» (más acciones)."""
        if self._en_curso():
            return False, self._en_curso()
        self._intervencion("web", "web", "Reset carrito")
        self.teleop_soltar(silencioso=True)
        if self.estado in EN_PIT and self.pit is not None:
            self._recuperar_falla(t)
            return True, f"pit de E{self.estacion} desde el principio"
        self.ej.cancelar()
        self.falla = None
        self._planificar_tramo()
        self._a(NAVEGANDO)
        return True, f"tramo a E{self.estacion} replanificado"

    def _acc_reintentar_estacion(self, t: float, **kw):
        if self._en_curso():
            return False, self._en_curso()
        if self.estado not in (ESPERANDO, INTERCAMBIO, FALLA) or not self.pit:
            return False, "no hay una solicitud pendiente"
        self._intervencion("web", "web", f"Reset E{self.estacion} (reenvía la solicitud)")
        if self.pit.pose_solicitud is None:
            self.pit.pose_solicitud = self.pit.err_antes or self.dock.pose_en_dock(self.pose_creida())
        self.falla = None
        self.pit.reenvios = 0
        self.pit.t_solicitud = None
        self._enviar_solicitud(t)
        return True, f"solicitud reenviada a E{self.estacion}"

    def _acc_saltar_estacion(self, t: float, **kw):
        if self._en_curso():
            return False, self._en_curso()
        if not self.pit:
            return False, "no hay pit en curso"
        self._intervencion("web", "web", f"Saltar E{self.estacion}")
        self.ej.cancelar()
        self.pit.ok = False
        self.pieza = self.cfg.estaciones.piezas[self.estacion][1]
        self._salir(t, forzado=True)
        return True, "estación saltada: la parada no es válida"

    def _acc_reiniciar_vuelta(self, t: float, **kw):
        if self._en_curso():
            return False, self._en_curso()
        ini = self.estacion_inicial
        self._intervencion("web", "web", f"Reiniciar vuelta (carrito puesto en E{ini})")
        self.ej.cancelar()
        self.crono.reiniciar_vuelta(t, self.pared())
        self.estacion = ini
        self._estacion_previa = None
        self.pieza = self.cfg.estaciones.piezas[ini][0]
        self.pit = None
        self.map_odom = map_a_odom(self.cfg.docks[ini].pose, self.odom)
        self.var_rumbo = math.radians(self.cfg.pit.sigma_inicial_deg) ** 2
        self.pose_salida = None
        self._nuevo_pit(t, None)
        return True, f"vuelta reiniciada desde E{ini}"

    def _acc_reset_odom(self, t: float, **kw):
        """Compatibilidad: solo /odom (sin la tanda). El tablero usa reset_cero."""
        motivo = self._motivo_no_cero(permitir_fin=True)
        if motivo:
            return False, motivo
        self._pedir_cero(t)
        self._log(f"Reset /odom: odometría en cero; pose anclada a la cruz de E{self.estacion_inicial}",
                  tipo="sistema")
        return True, "odometría en cero"

    def _motivo_no_cero(self, permitir_fin: bool = True) -> str | None:
        if self.estado not in (ESPERA, FIN) or (self.estado == FIN and not permitir_fin):
            return "en carrera: el reset a cero solo antes de iniciar o con la tanda terminada"
        if self.pausas["estop"]:
            return "E-STOP activo: pulsa Reset Estado primero"
        if self.ensayo is not None and self.ensayo.activo:
            return "hay un ensayo de calibración en curso"
        if self.pausas["teleop"]:
            return "suelta el pad primero"
        return None

    def _pedir_cero(self, t: float) -> None:
        self.s.odom_reset()
        self.ej.cancelar()
        self.ej.odom_prev = None
        self._anclar_hasta = t + 0.8
        self.requiere_cero = False
        self.cero = {"estado": "pendiente", "t": t, "hora_pedido": time.strftime("%H:%M:%S")}

    def _acc_reset_cero(self, t: float, **kw):
        """RESET A CERO del tablero: /odom a cero + pose anclada a la estación inicial; con la
        tanda terminada, además prepara la tanda nueva (laps, crono e intervenciones a cero)."""
        motivo = self._motivo_no_cero()
        if motivo:
            return False, motivo
        nueva = self.estado == FIN
        if nueva:
            self._acc_nueva_tanda(t)
        self._pedir_cero(t)
        self._log(f"RESET A CERO: /odom_reset enviado{' y tanda nueva' if nueva else ''}; "
                  f"esperando /odom en (0, 0, 0°) en la cruz de E{self.estacion_inicial}", tipo="sistema")
        return True, "reset a cero enviado" + (" · tanda nueva" if nueva else "")

    def _set_cfg(self, seccion: str | None, clave: str, valor) -> None:
        if seccion:
            setattr(getattr(self.cfg, seccion), clave, valor)
            self.cfg.crudo[seccion][clave] = valor
        else:
            setattr(self.cfg, clave, valor)
            self.cfg.crudo[clave] = valor

    def _acc_config(self, t: float, **kw):
        """Configuración de carrera (solo PREVIO A SALIDA, en ESPERA)."""
        if self.estado != ESPERA:
            return False, "la configuración se cambia solo antes de iniciar (PREVIO A SALIDA)"
        cambios = []
        if "estacion_inicial" in kw:
            n = int(kw["estacion_inicial"])
            if n not in (1, 2, 3, 4):
                return False, "la estación inicial va de E1 a E4"
            if n != self.estacion_inicial:
                self.estacion_inicial = n
                self.estacion = n
                self.pieza = self.cfg.estaciones.piezas[n][0]
                self.bloque_verificado = False
                self._set_cfg(None, "estacion_inicial", n)
                self._anclar_inicio()
                antes, despues = self.cfg.estaciones.piezas[n]
                cambios.append(f"estación inicial E{n} ({_pieza(antes)} → {_pieza(despues)})")
        if "modo_espera" in kw:
            m = str(kw["modo_espera"]).strip().lower()
            permitidos = ("mqtt", "temporizador") if self.cfg.modo == "carrera" else ("mqtt", "temporizador", "local")
            if m not in permitidos:
                return False, f"modo de espera debe ser uno de {permitidos}"
            if m != self.cfg.estaciones.modo:
                self._set_cfg("estaciones", "modo", m)
                cambios.append(f"modo de espera {NOMBRE_MODO[m]}")
        if "t_temporizador" in kw:
            v = round(min(T_TEMPORIZADOR_MAX, max(T_TEMPORIZADOR_MIN, float(kw["t_temporizador"]))), 1)
            if abs(v - float(self.cfg.estaciones.t_temporizador_s)) > 1e-6:
                self._set_cfg("estaciones", "t_temporizador_s", v)
                cambios.append(f"temporizador {v:g} s")
        if "sentido" in kw:
            sn = str(kw["sentido"]).strip().lower()
            if sn not in SENTIDOS:
                return False, f"sentido debe ser uno de {SENTIDOS}"
            if sn != self.cfg.sentido:
                if self.ensayo is not None and self.ensayo.activo:
                    return False, "hay un ensayo de calibración en curso"
                self._set_cfg(None, "sentido", sn)
                self.cfg.docks = docks_con_sentido(self.cfg.docks_base, sn)
                self._anclar_inicio()
                r = self._ruta_info()
                cambios.append(f"sentido {NOMBRE_SENTIDO[sn]}: sale de E{r['salida']['desde']} hacia "
                               f"E{r['salida']['hacia']} girando a la {r['salida']['lado']} "
                               f"({r['salida']['giro_deg']:+.0f}°)")
        if "bloque_verificado" in kw:
            b = bool(kw["bloque_verificado"])
            if b != self.bloque_verificado:
                self.bloque_verificado = b
                cambios.append("bloque verificado sobre el Roscar" if b else "bloque sin verificar")
        if "estrategia" in kw:
            e = str(kw["estrategia"])
            if e not in ESTRATEGIAS:
                return False, f"estrategia debe ser una de {ESTRATEGIAS}"
            if e != self.cfg.estrategia:
                self._set_cfg(None, "estrategia", e)
                cambios.append(f"estrategia {e}")
        if "vueltas" in kw:
            nv = int(kw["vueltas"])
            if not 1 <= nv <= 10:
                return False, "vueltas de 1 a 10"
            if nv != self.cfg.vueltas:
                self._set_cfg(None, "vueltas", nv)
                cambios.append(f"{nv} vueltas")
        if cambios:
            self._log("configuración: " + "; ".join(cambios), tipo="config", ros=False)
        return True, "; ".join(cambios) or "sin cambios"

    def _acc_turno_prueba(self, t: float, activo=None, **kw):
        if self.cfg.red.requiere_turno:
            return False, "el turno lo da Race Control (granprix/eqNN/turno)"
        self.turno_manual = (not self.turno_manual) if activo is None else bool(activo)
        self._log("turno del equipo activo: video en vivo habilitado" if self.turno_manual
                  else "fuera de turno: video en vivo bloqueado", tipo="sistema", ros=False)
        return True, "turno activo" if self.turno_manual else "fuera de turno"

    def _acc_bandera_prueba(self, t: float, activa=None, **kw):
        if not self.dev:
            return False, "la bandera de prueba solo existe en modo ensayo"
        self.bandera_prueba = (not self.bandera_prueba) if activa is None else bool(activa)
        self._actualizar_roja()
        self._log("BANDERA ROJA de prueba: carrito detenido" if self.bandera_prueba
                  else "bandera de prueba retirada", "aviso" if self.bandera_prueba else "info",
                  tipo="seguridad")
        return True, "bandera roja de prueba" if self.bandera_prueba else "bandera verde"

    def _acc_tag_visible(self, t: float, visible=None, **kw):
        if not self.dev:
            return False, "solo en modo simulación o ensayo"
        self.tag_visible = (not self.tag_visible) if visible is None else bool(visible)
        self._log(f"(dev) tag visible al frenar: {'SÍ' if self.tag_visible else 'NO'}", tipo="dev",
                  ros=False)
        return True, f"tag visible: {'sí' if self.tag_visible else 'no'}"

    def _acc_simular_rechazo(self, t: float, **kw):
        if not self.dev:
            return False, "solo en modo simulación o ensayo"
        if self.pit and self.estado in (ESPERANDO, INTERCAMBIO):
            self._rechazo("rechazo simulado desde el tablero (dev)", origen="dev")
            return True, "rechazo simulado"
        self.rechazos_armados += 1
        self._log(f"(dev) rechazo armado: se aplica a la próxima solicitud ({self.rechazos_armados})",
                  tipo="dev", ros=False)
        return True, "rechazo armado para la próxima solicitud"

    def _acc_terminar_tanda(self, t: float, **kw):
        if self.estado in (ESPERA, FIN):
            return False, "no hay una tanda activa"
        self.t_cuenta = None
        self._fin(t, "tanda terminada desde el tablero")
        return True, "tanda terminada"

    def _acc_nueva_tanda(self, t: float, **kw):
        if self.estado != FIN:
            return False, "solo con la tanda terminada"
        self.crono = Cronometro()
        self.interv = Intervenciones()
        self.pits = []
        self.pit = None
        self.ultimo_pit = None
        self.falla = None
        self.motivo_fin = None
        self.estacion = self.estacion_inicial
        self._estacion_previa = None
        self.pieza = self.cfg.estaciones.piezas[self.estacion_inicial][0]
        self.pose_salida = None
        self.tramo_info = None
        self.var_rumbo = math.radians(self.cfg.pit.sigma_inicial_deg) ** 2
        self._interv_vuelta = 0
        self.bloque_verificado = False
        self.t_local_fin = None
        self.t_rechazo_sim = None
        for n in self.estaciones:
            self.estaciones[n]["ultimo"] = None
        self._a(ESPERA)
        self._anclar_inicio()
        self._log("nueva tanda preparada (las escalas cd y ca aprendidas se conservan)", tipo="estado")
        return True, "nueva tanda: verifica el bloque e INICIAR"

    def _acc_recargar_docks(self, t: float, **kw):
        if self.estado != ESPERA:
            return False, "los docks se recargan solo antes de iniciar"
        ruta = getattr(self.cfg, "ruta_dock_frames", None)
        if not ruta:
            return False, "carrera.yaml no define dock_frames"
        try:
            from .docks import leer_dock_frames
            lista = leer_dock_frames(ruta)
            docks = docks_desde_lista(lista)
        except Exception as e:  # noqa: BLE001
            return False, f"dock_frames.yaml: {e}"
        import os
        self.cfg.docks_base = docks
        self.cfg.docks = docks_con_sentido(docks, self.cfg.sentido)
        self.cfg.docks_origen = os.path.basename(ruta)
        self.cfg.crudo["docks"] = lista
        self._anclar_inicio()
        self._log(f"docks recargados de {self.cfg.docks_origen}", tipo="config", ros=False)
        return True, "docks recargados"

    # ================================================================ calibración (tablero)
    def _motivo_no_calib(self) -> str | None:
        if self.estado not in (ESPERA, FIN):
            return "en carrera: los ensayos solo antes de iniciar o con la tanda terminada"
        if self.pausas["estop"]:
            return "E-STOP activo"
        if self.pausas["roja"]:
            return "bandera roja: carrito detenido"
        if self.pausas["teleop"]:
            return "suelta el pad primero"
        if self.ensayo is not None and self.ensayo.activo:
            return "ya hay un ensayo en curso"
        if not self.odom_recibida:
            return "no llega /odom"
        return None

    def _verdad(self):
        try:
            return self.verdad() if self.verdad else None
        except Exception:  # noqa: BLE001
            return None

    def _iniciar_ensayo(self, t: float, tipo: str, objetivo: float, prim: Primitiva, r, b, texto: str):
        self.ej.cancelar()
        self.ej.reiniciar_acumulados()
        self.ej.rumbo_tag = None
        self.ej.cargar([prim])
        self.ensayo = EnsayoCalib(tipo, objetivo, t, self.odom, r, b, self.imu_yaw, self._verdad())
        self.requiere_cero = True
        self.cero = None
        self._log(f"calibración: {texto} (sin escalas; luego mide y anota el valor real)", tipo="calib",
                  ros=False)
        return True, texto

    def _acc_calib_recta(self, t: float, distancia=1.0, r=None, b=None, **kw):
        m = self._motivo_no_calib()
        if m:
            return False, m
        d = float(distancia)
        if not 0.2 <= d <= 2.5:
            return False, "la recta de calibración va de 0,20 a 2,50 m"
        return self._iniciar_ensayo(t, "recta", d, Primitiva("avance", d, "calibración: recta"), r, b,
                                    f"recta de {d:.2f} m por odometría a {self.cfg.movimiento.v_lineal:.2f} m/s")

    def _acc_calib_giro(self, t: float, angulo_deg=360.0, r=None, b=None, **kw):
        m = self._motivo_no_calib()
        if m:
            return False, m
        a = abs(float(angulo_deg))
        if not 45 <= a <= 1080:
            return False, "el giro de calibración va de 45° a 1080°"
        signo = 1.0 if self.cfg.sentido == "antihorario" else -1.0  # como giran las esquinas
        rad = math.radians(a) * signo
        return self._iniciar_ensayo(t, "giro", rad, Primitiva("giro", rad, "calibración: giro"), r, b,
                                    f"giro de {a:.0f}° {'a la izquierda' if signo > 0 else 'a la derecha'} "
                                    f"en el sitio a {self.cfg.movimiento.v_angular:.2f} rad/s")

    def _cancelar_ensayo(self, motivo: str) -> bool:
        e = self.ensayo
        if e is None or not e.activo:
            return False
        self.ej.cancelar()
        e.estado = "cancelado"
        e.mensaje = motivo
        e.t_fin = self.t
        self._log(f"calibración: ensayo cancelado ({motivo})", "aviso", tipo="calib", ros=False)
        return True

    def _acc_calib_cancelar(self, t: float, **kw):
        hubo = self._cancelar_ensayo("cancelado desde el tablero")
        if self.medidor is not None and self.medidor.estado == "midiendo":
            self.medidor.estado = "sin_tag"
            self.medidor.error = "cancelado"
            hubo = True
        return (True, "cancelado") if hubo else (False, "no hay nada en curso")

    def _acc_calib_medir(self, t: float, modo="medir", dock=None, n=40, **kw):
        if not self.tag_disponible:
            return False, "sin cámara: no hay lecturas del tag"
        if modo not in ("medir", "montaje"):
            return False, "modo debe ser medir o montaje"
        if modo == "montaje" and self.estado not in (ESPERA, FIN):
            return False, "el montaje se calibra antes de iniciar"
        dk = int(dock) if dock not in (None, "") else int(self.estacion)
        if dk not in self.cfg.docks:
            return False, f"no existe el dock {dk}"
        n = max(10, min(300, int(n)))
        self.medidor = MedidorTag(modo, dk, n, t, t_max=max(6.0, n / 8.0))
        que = "montaje de la cámara" if modo == "montaje" else "tag"
        self._log(f"calibración: midiendo {que} con {n} lecturas del AprilTag ID {self.cfg.docks[dk].tag_id} (E{dk})",
                  tipo="calib", ros=False)
        return True, f"midiendo {n} lecturas del tag de E{dk}"

    def _acc_escalas_reset(self, t: float, **kw):
        if self.estado not in (ESPERA, FIN):
            return False, "las escalas se restablecen antes de iniciar o con la tanda terminada"
        cal = self.cfg.calibracion
        antes = (self.esc.cd, self.esc.ca)
        self.esc.cd, self.esc.ca = float(cal.cd_inicial), float(cal.ca_inicial)
        self._log(f"escalas restablecidas a la base: cd {antes[0]:.4f} → {self.esc.cd:.4f}, "
                  f"ca {antes[1]:.4f} → {self.esc.ca:.4f}", tipo="calib", ros=False)
        return True, f"cd {self.esc.cd:.4f} · ca {self.esc.ca:.4f}"

    def _acc_escalas_fijar(self, t: float, cd=1.0, ca=1.0, motivo="", **kw):
        if self.estado not in (ESPERA, FIN):
            return False, "las escalas se cambian antes de iniciar o con la tanda terminada"
        cal = self.cfg.calibracion
        cd, ca = float(cd), float(ca)
        if not (cal.limite_inf <= cd <= cal.limite_sup and cal.limite_inf <= ca <= cal.limite_sup):
            return False, "cd o ca fuera de los límites"
        self.esc.cd, self.esc.ca = cd, ca
        self._log(f"escalas fijadas en cd {cd:.4f}, ca {ca:.4f}{f' ({motivo})' if motivo else ''}",
                  tipo="calib", ros=False)
        return True, f"cd {cd:.4f} · ca {ca:.4f}"

    def _paso_ensayo(self, t: float) -> None:
        e = self.ensayo
        if e is None or not e.activo:
            return
        if self.ej.ultimo_timeout is not None:
            self.ej.ultimo_timeout = None
            e.estado, e.mensaje, e.t_fin = "error", "no completó el movimiento a tiempo (¿atascado o sin odometría?)", t
            self._log(f"calibración: {e.mensaje}", "aviso", tipo="calib", ros=False)
            return
        if e.estado == "moviendo" and not self.ej.ocupado:
            e.estado, e.t_quieto = "asentando", t
            e._t_asentar = t
        if e.estado == "asentando":
            quieto = abs(self.v_med) < 0.01 and abs(self.w_med) < 0.05
            if not quieto:
                e.t_quieto = t
            if t - e.t_quieto >= 0.8 or t - e._t_asentar >= 3.0:
                e.cerrar(t, self.odom, self.imu_yaw, self._verdad())
                r = e.resultado()
                if e.tipo == "recta":
                    txt = f"recta lista: /odom {r['d_odom_m']:.3f} m (lateral {r['lateral_cm']:+.1f} cm)"
                else:
                    txt = f"giro listo: /odom {r['ang_odom_deg']:+.1f}°" + (
                        f" · IMU {r['ang_imu_deg']:+.1f}°" if "ang_imu_deg" in r else "")
                self._log(f"calibración: {txt} · anota la medida real", tipo="calib", ros=False)

    def _calib_siempre(self, t: float) -> None:
        e = self.ensayo
        if e is not None and e.activo and (self.pausas["estop"] or self.pausas["roja"]):
            self._cancelar_ensayo("E-STOP" if self.pausas["estop"] else "bandera roja")
        md = self.medidor
        if md is not None and md.resultado is None and md.error is None:
            md.paso(t)
            if md.estado == "listo":
                try:
                    dock = self.cfg.docks[md.dock]
                    if md.modo == "montaje":
                        md.resultado = montaje_desde_obs(md.muestras, dock, self.cfg.montaje)
                        m = md.resultado["montaje"]
                        self._log(f"montaje medido ({md.resultado['n']} lecturas): x {m['x']:.4f} m, "
                                  f"yaw {m['yaw_deg']:+.3f}° (actual yaw {md.resultado['actual']['yaw_deg']:+.3f}°)",
                                  tipo="calib", ros=False)
                    else:
                        md.resultado = estadistica_tag(md.muestras, dock)
                        r = md.resultado
                        self._log(f"tag ID {r['tag_id']}: {r['n']} lecturas · distancia {r['distancia_cm']['media']:.1f}"
                                  f" ± {r['distancia_cm']['sigma']:.2f} cm · giro {r['giro_tag_deg']['media']:+.2f}"
                                  f" ± {r['giro_tag_deg']['sigma']:.2f}°", tipo="calib", ros=False)
                except ValueError as ex:
                    md.error = str(ex)
            elif md.estado == "sin_tag":
                md.error = md.error or f"no se vio el tag de E{md.dock} (solo {len(md.muestras)} lecturas)"
                self._log(f"calibración: {md.error}", "aviso", tipo="calib", ros=False)
        c = self.cero
        if c is not None and c["estado"] == "pendiente" and t - c["t"] > CERO_ESPERA_S:
            o = self.odom
            c.update(estado="falla", hora=time.strftime("%H:%M:%S"), x=round(o.x, 4), y=round(o.y, 4),
                     yaw_deg=round(math.degrees(o.th), 2))
            self._log(f"✗ /odom no volvió a cero en {CERO_ESPERA_S:g} s (x={o.x:+.3f} y={o.y:+.3f} "
                      f"yaw={math.degrees(o.th):+.1f}°): ¿corre odom_corrector? ¿se movió el carro?",
                      "aviso", tipo="sistema", ros=False)

    def calib_estado(self) -> dict:
        t = self.t
        return {"ensayo": self.ensayo.como_dict(t) if self.ensayo is not None else None,
                "medidor": self.medidor.como_dict(t) if self.medidor is not None else None,
                "requiere_cero": self.requiere_cero}

    def _ruta_info(self) -> dict:
        ini = self.estacion_inicial
        orden = [ini]
        while len(orden) < 4:
            orden.append(siguiente(orden[-1]))
        giro = math.degrees(giro_salida(self.cfg.docks, ini))
        return {"sentido": self.cfg.sentido, "nombre": NOMBRE_SENTIDO[self.cfg.sentido],
                "orden": orden, "natural": getattr(self.cfg, "sentido_natural", None),
                "reflejado": self.cfg.docks is not getattr(self.cfg, "docks_base", self.cfg.docks),
                "salida": {"desde": ini, "hacia": orden[1], "giro_deg": round(giro, 1),
                           "lado": "izquierda" if giro > 0 else "derecha"}}

    def _cero_info(self) -> dict:
        motivo = self._motivo_no_cero()
        c = dict(self.cero) if self.cero else None
        if c is not None:
            c["hace_s"] = round(self.t - c.get("t_ok", c["t"]), 1)
        return {"permitido": motivo is None, "motivo": motivo, "nueva_tanda": self.estado == FIN,
                "ultimo": c, "requerido": self.requiere_cero,
                "odom": {"x": round(self.odom.x, 4), "y": round(self.odom.y, 4),
                         "yaw_deg": round(math.degrees(self.odom.th), 2)},
                "en_cero": (abs(self.odom.x) < CERO_POS_M and abs(self.odom.y) < CERO_POS_M
                            and abs(math.degrees(self.odom.th)) < CERO_ANG_DEG)}

    # ================================================================ utilidades
    def _a(self, estado: str, sub: str = "") -> None:
        previo = self.estado
        self.estado = estado
        self.sub = sub
        self.t_estado = self.t
        self.t_sub = self.t
        if estado != previo:
            self._log(f"{previo} → {estado}" + (f" ({sub})" if sub else ""),
                      "error" if estado == FALLA else "info", tipo="estado", ros=False)

    def _sub(self, sub: str) -> None:
        self.sub = sub
        self.t_sub = self.t

    def _log(self, texto: str, nivel: str = "info", tipo: str = "info", ros: bool = True) -> None:
        self._seq += 1
        self.eventos.append({"seq": self._seq, "t": self.pared(),
                             "crono": round(self.crono.tiempo(self.t), 1),
                             "nivel": nivel, "tipo": tipo, "texto": texto})
        if ros:
            self.s.log(texto, nivel)

    def _dic_medicion(self, fase: str, m: Pose2D, solo_tag: Pose2D | None = None) -> dict:
        pos, ang = error_pose(m)
        d = {"t": self.pared(), "fase": fase, "vuelta": self.pit.vuelta,
             "estacion": self.pit.estacion, "dx": round(m.x, 4), "dy": round(m.y, 4),
             "dth_deg": round(math.degrees(m.th), 2), "err_pos_cm": round(pos * 100, 2),
             "err_ang_deg": round(math.degrees(ang), 2), "muestras": len(self.muestras),
             "reintentos": self.pit.reintentos, "rechazos": self.pit.rechazos,
             "sigma_rumbo_deg": None if self.sigma_ultima is None else round(math.degrees(self.sigma_ultima), 3)}
        if solo_tag is not None:
            d.update({"tag_dx": round(solo_tag.x, 4), "tag_dy": round(solo_tag.y, 4),
                      "tag_dth_deg": round(math.degrees(solo_tag.th), 2)})
        return d

    def _fila_pit(self, pit: Pit) -> dict:
        a = pit.err_antes or Pose2D()
        d = pit.err_despues or Pose2D()
        pa, aa = error_pose(a)
        pd, ad = error_pose(d)
        sin = pit.saltado  # sin tag al frenar: no hubo medida (vacío, no 0,0 cm)

        def v(x):
            return "" if sin else x
        return {"vuelta": pit.vuelta, "estacion": pit.estacion,
                "llegada": round(pit.pared_llegada, 3), "t_pit": round(pit.t_pit, 2),
                "err_pos_antes_cm": v(round(pa * 100, 2)), "err_ang_antes_deg": v(round(math.degrees(aa), 2)),
                "err_pos_despues_cm": v(round(pd * 100, 2)), "err_ang_despues_deg": v(round(math.degrees(ad), 2)),
                "reintentos": pit.reintentos, "cd": round(self.esc.cd, 5), "ca": round(self.esc.ca, 5),
                "pieza": pit.pieza_despues if pit.pieza_despues is not None else "",
                "pieza_antes": pit.pieza_antes or "",
                "dx_antes": v(round(a.x, 4)), "dy_antes": v(round(a.y, 4)),
                "dth_antes_deg": v(round(math.degrees(a.th), 2)),
                "dx_despues": v(round(d.x, 4)), "dy_despues": v(round(d.y, 4)),
                "dth_despues_deg": v(round(math.degrees(d.th), 2)),
                "medido": int(pit.medido), "ajuste_fino": int(pit.ajuste), "ok": int(pit.ok),
                "valido": int(pit.valido), "t_cambio": pit.t_cambio if pit.t_cambio is not None else "",
                "mas_de_10s": int(pit.t_pit > self.cfg.pit.t_pit_max_s),
                "intervenido": int(pit.intervenido), "falla": pit.falla or "",
                "muestras": pit.n_muestras,
                "cd_medido": "" if not pit.cal or pit.cal["cd_medido"] is None else round(pit.cal["cd_medido"], 5),
                "ca_medido": "" if not pit.cal or pit.cal["ca_medido"] is None else round(pit.cal["ca_medido"], 5),
                "rechazos": pit.rechazos, "motivo": pit.motivo or "",
                "modo_espera": self.cfg.estaciones.modo, "saltado": int(pit.saltado)}

    def _periodicos(self, t: float, v: float, w: float) -> None:
        hz = self.cfg.red.telemetria_hz
        if hz > 0 and t - self._t_tele >= 1.0 / hz:
            self._t_tele = t
            self.s.mqtt(C.t_carrito(self.eq, "telemetria"),
                        C.telemetria(self.pared(), self.eq, self.pose_creida(), self.v_med,
                                     self.w_med, self.bateria,
                                     self.crono.vuelta.numero if self.crono.vuelta else 0,
                                     self.estado, self.pieza, self.esc.cd, self.esc.ca), 0)
        hz = self.cfg.registro.sensores_hz
        if self.registrando and hz > 0 and t - self._t_sens >= 1.0 / hz:
            self._t_sens = t
            o, pm = self.odom, self.pose_creida()
            ax, ay, az, gx, gy, gz = self.imu
            self.s.fila("sensores", {
                "t": round(self.pared(), 3), "x": round(o.x, 4), "y": round(o.y, 4),
                "theta": round(o.th, 4), "v": round(self.v_med, 4), "omega": round(self.w_med, 4),
                "ax": _r4(ax), "ay": _r4(ay), "az": _r4(az), "gx": _r4(gx), "gy": _r4(gy),
                "gz": _r4(gz), "bateria": "" if self.bateria is None else round(self.bateria, 3),
                "x_map": round(pm.x, 4), "y_map": round(pm.y, 4), "theta_map": round(pm.th, 4),
                "v_cmd": round(v, 3), "w_cmd": round(w, 3), "estado": self.estado})

    # ================================================================ tablero
    def bandera(self) -> str:
        """Resumen para /granprix/estado (compatibilidad): roja si el carrito está parado por seguridad."""
        if self.estado == FIN:
            return "cuadros"
        sin_broker = self.vigilante_activo() and not self.enlace and self.estado != ESPERA
        if self.pausas["estop"] or self.pausas["roja"] or self.pausas["enlace"] or sin_broker:
            return "roja"
        if (self.estado == FALLA or self.pausas["hold"]
                or (self.estado == ACOPLANDO and self.pit and (self.pit.reintentos or self.pit.rechazos))
                or self.bandera_rc == "amarilla"):
            return "amarilla"
        if self.estado in (ESPERA,):
            return "espera"
        return "verde"

    def bandera_pista(self) -> dict:
        """Estado de pista de la cabecera: la bandera de Race Control (o la de prueba)."""
        if self.pausas["roja"]:
            return {"color": "roja", "origen": "prueba" if (self.bandera_prueba and not self._roja_rc) else "rc"}
        if self.estado == FIN:
            return {"color": "cuadros", "origen": "fin"}
        if self.bandera_rc == "amarilla":
            return {"color": "amarilla", "origen": "rc"}
        return {"color": "verde", "origen": "rc" if self.bandera_rc else "inicio"}

    def _nav_info(self) -> dict:
        t = self.t
        ti = self.tramo_info
        sig = siguiente(self.estacion_inicial)
        nominal = self.cfg.docks[self.estacion_inicial].pose.distancia(self.cfg.docks[sig].pose)
        total = ti["largo"] if ti else nominal
        hecho, fase = 0.0, "espera"
        p = self.ej.actual
        if self.estado == NAVEGANDO:
            if p is not None and p.tipo == "avance" and p.etiqueta.startswith("tramo"):
                hecho, fase = abs(p.acumulado) * self.esc.cd, "recta"
            elif p is not None and p.tipo == "espera":
                fase = "espera_brazo"
            elif p is not None and p.tipo == "giro":
                fase = "giro"
            else:
                fase = "giro" if self.ej.cola else "recta"
        elif self.estado in EN_PIT:
            hecho, fase = total, "pit"
        elif self.estado == CUENTA:
            fase = "cuenta"
        elif self.estado == FIN:
            fase = "fin"
        if self.ensayo is not None and self.ensayo.activo:
            fase = "calibracion"
        d = self.dock
        pc = self.pose_creida()
        prim = None
        if p is not None:
            prim = {"tipo": p.tipo, "etiqueta": p.etiqueta,
                    "hecho": round(abs(p.acumulado) * (self.esc.cd if p.tipo == "avance" else math.degrees(self.esc.ca)), 3),
                    "objetivo": round(abs(p.objetivo) * (self.esc.cd if p.tipo == "avance" else math.degrees(self.esc.ca)), 3)}
        espera_s = (max(0.0, p.objetivo - (t - p.t_inicio))
                    if fase == "espera_brazo" and p.t_inicio is not None else None)
        return {"espera_brazo_s": espera_s, "desde": ti["desde"] if ti else None, "hacia": self.estacion,
                "recta_hecha_m": round(min(hecho, total), 3), "recta_total_m": round(total, 3),
                "giro_deg": round(ti["giro_deg"], 1) if ti else None, "fase": fase,
                "servo": bool(self.ej.servo_activo), "primitiva": prim,
                "dist_dock_m": round(math.hypot(d.x - pc.x, d.y - pc.y), 3),
                "buscando_tag": self.estado == ACOPLANDO and self.sub == "medir",
                "t_estado": round(t - self.t_estado, 1), "sin_tag": self.cfg.pit.sin_tag}

    def _pit_info(self) -> dict:
        t = self.t
        E, P = self.cfg.estaciones, self.cfg.pit
        modo = E.modo
        T = self._duracion_espera() if modo != "mqtt" else float(P.t_pit_max_s)
        pit = self.pit
        base = {"modo": modo, "nombre_modo": NOMBRE_MODO[modo], "t_temporizador": float(E.t_temporizador_s),
                "max_reintentos": P.max_reintentos, "max_rechazos": int(E.reintentos_rechazo),
                "meta_s": float(P.t_pit_max_s)}
        if pit is None or self.estado not in EN_PIT:
            et = "ESPERA" if modo != "mqtt" else "META PIT"
            base.update({"activo": False, "cuenta": {"restante": T, "total": T, "etiqueta": et, "detalle": ""}})
            return base
        tp = t - pit.t_llegada
        restante, total, etiqueta, detalle = max(0.0, P.t_pit_max_s - tp), float(P.t_pit_max_s), "ACOPLE", ""
        if self.estado == ACOPLANDO:
            etiqueta = {"medir": "MIDIENDO", "asentar": "FRENANDO", "corrigiendo": "CORRIGIENDO",
                        "fino": "AJUSTE FINO", "asentar_envio": "AJUSTE FINO"}.get(self.sub, "ACOPLE")
            if modo != "mqtt":
                restante, total = T, T
        elif self.estado == INTERCAMBIO and self.t_local_fin is not None:
            restante, total = max(0.0, self.t_local_fin - t), self._duracion_espera()
            etiqueta = "ESPERA" if modo == "temporizador" else "LOCAL"
            detalle = "el JetCobot hace su rutina"
        elif self.estado == ESPERANDO and pit.t_solicitud is not None:
            restante, total = max(0.0, E.t_max_respuesta_s - (t - pit.t_solicitud)), float(E.t_max_respuesta_s)
            etiqueta, detalle = "RESPUESTA", f"reenvío {pit.reenvios}/1"
        elif self.estado == INTERCAMBIO:
            restante, total = max(0.0, E.t_max_cambio_s - (t - self.t_estado)), float(E.t_max_cambio_s)
            etiqueta, detalle = "CAMBIANDO", f"falla a los {E.t_max_cambio_s:g} s"
        elif self.estado == FALLA:
            restante, etiqueta = 0.0, "FALLA"
        med = None
        if pit.err_antes is not None and pit.medido:
            a = pit.err_antes
            med = {"dx_cm": round(a.x * 100, 1), "dy_cm": round(a.y * 100, 1), "dth_deg": round(math.degrees(a.th), 1)}
        base.update({"activo": True, "estacion": pit.estacion, "vuelta": pit.vuelta,
                     "fase": self.sub or self.estado, "t_pit": round(tp, 1),
                     "reintentos": pit.reintentos, "rechazos": pit.rechazos, "motivo": pit.motivo,
                     "ajuste": pit.ajuste, "muestras": len(self.muestras), "medida": med,
                     "cuenta": {"restante": round(restante, 1), "total": total, "etiqueta": etiqueta,
                                "detalle": detalle}})
        return base

    def _metricas(self) -> dict:
        cerr = self.crono.cerradas()
        validas = sum(1 for v in cerr if v.valida)
        estado_v = []
        for i in range(1, int(self.cfg.vueltas) + 1):
            v = next((x for x in self.crono.vueltas if x.numero == i), None)
            if v is None:
                estado_v.append("pendiente")
            elif v.t_fin is not None:
                estado_v.append("ok" if v.valida else "mal")
            elif self.contando:
                estado_v.append("curso")
            else:
                estado_v.append("pendiente")
        # misma cuenta que analizar_tanda (y la rúbrica): sobre todas las paradas; una estación
        # saltada por no ver el tag cuenta como parada sin mejora
        medidos = [p for p in self.pits if p.medido and p.err_antes is not None and p.err_despues is not None]
        mejoran = sum(1 for p in medidos if error_pose(p.err_despues)[0] < error_pose(p.err_antes)[0])
        n_pits = len(self.pits)
        ult = [p for p in self.pits if p.cd_fin is not None][-4:]
        estab = {"n": len(ult), "ok": None, "delta_cd": None, "delta_ca": None, "umbral": 0.005}
        if len(ult) >= 4:
            dcd = max(p.cd_fin for p in ult) - min(p.cd_fin for p in ult)
            dca = max(p.ca_fin for p in ult) - min(p.ca_fin for p in ult)
            estab.update({"ok": dcd < 0.005 and dca < 0.005, "delta_cd": round(dcd, 4), "delta_ca": round(dca, 4)})
        ep = self.interv.total
        puntos = 3 if ep == 0 else 2 if ep <= 2 else 1 if ep <= 5 else 0
        return {"validas": validas, "vueltas": int(self.cfg.vueltas), "estado_vueltas": estado_v,
                "pits": n_pits, "pits_medidos": len(medidos), "pits_mejoran": mejoran,
                "mejora_pct": round(100.0 * mejoran / n_pits, 1) if n_pits else None,
                "meta_mejora_pct": 70.0, "estabilidad": estab, "toques": ep, "puntos_autonomia": puntos,
                "cd_inicial": float(self.cfg.calibracion.cd_inicial),
                "ca_inicial": float(self.cfg.calibracion.ca_inicial)}

    def _docks_info(self) -> list:
        out = []
        for n in (1, 2, 3, 4):
            d = self.cfg.docks[n]
            tag = d.pose_en_mapa(Pose2D(d.tag_distancia, d.tag_lateral, 0.0))
            antes, despues = self.cfg.estaciones.piezas[n]
            base = getattr(self.cfg, "docks_base", self.cfg.docks)[n]
            out.append({"n": n, "x": round(d.x, 4), "y": round(d.y, 4),
                        "x_cfg": round(base.x, 4), "y_cfg": round(base.y, 4),
                        "rumbo_cfg_deg": round(math.degrees(base.rumbo), 1),
                        "tag_distancia": round(d.tag_distancia, 4),
                        "rumbo_deg": round(math.degrees(d.rumbo), 1), "tag_id": d.tag_id,
                        "tag_x": round(tag.x, 4), "tag_y": round(tag.y, 4),
                        "trae": antes, "deja": despues})
        return out

    def _pista_info(self) -> dict:
        ds = [self.cfg.docks[n] for n in (1, 2, 3, 4)]
        per = sum(ds[i].pose.distancia(ds[(i + 1) % 4].pose) for i in range(4))
        xs, ys = [d.x for d in ds], [d.y for d in ds]
        return {"perimetro_m": round(per, 3), "ancho_m": round(max(xs) - min(xs), 3),
                "alto_m": round(max(ys) - min(ys), 3),
                "origen": getattr(self.cfg, "docks_origen", "carrera.yaml")}

    def estimado_tanda_s(self) -> float:
        """Duración estimada de la tanda con la configuración actual (antes de iniciar) o la
        proyección con las vueltas ya hechas. Modelo ajustado con sim_tanda a 0,10 m/s: cada
        tramo = recta / v + giro / w + 1,6 s; cada pit = 7,8 s en OFICIAL MQTT, T + 2,0 s con
        TEMPORIZADOR. Con 20 s de temporizador da ~12:28: no caben 4 vueltas en 12:00."""
        E, M = self.cfg.estaciones, self.cfg.movimiento
        if E.modo == "mqtt":
            t_pit = 7.8
        else:
            t_pit = self._duracion_espera() + 2.0
        por_vuelta = 0.0
        for n in (1, 2, 3, 4):
            a, b = self.cfg.docks[n].pose, self.cfg.docks[siguiente(n)].pose
            giro = abs(wrap(math.atan2(b.y - a.y, b.x - a.x) - a.th))
            por_vuelta += a.distancia(b) / max(1e-3, M.v_lineal) + giro / max(1e-3, M.v_angular) + 1.6 + t_pit
        cerr = self.crono.cerradas()
        if cerr and self.contando:  # proyección: fin de la última vuelta + vueltas que faltan
            media = statistics.mean(v.tiempo for v in cerr)
            return cerr[-1].t_fin + max(0, int(self.cfg.vueltas) - len(cerr)) * media
        return int(self.cfg.vueltas) * por_vuelta

    def _config_info(self) -> dict:
        E = self.cfg.estaciones
        est = self.estimado_tanda_s()
        return {"estimado_s": round(est, 1), "limite_s": float(self.cfg.tiempo_max_s),
                "cabe": est <= float(self.cfg.tiempo_max_s),
                "estacion_inicial": self.estacion_inicial, "modo_espera": E.modo,
                "nombre_modo": NOMBRE_MODO[E.modo], "t_temporizador": float(E.t_temporizador_s),
                "t_min": T_TEMPORIZADOR_MIN, "t_max": T_TEMPORIZADOR_MAX,
                "bloque_verificado": self.bloque_verificado,
                "requiere_verificacion": bool(self.cfg.tablero.requiere_verificacion),
                "estrategia": self.cfg.estrategia, "vueltas": int(self.cfg.vueltas),
                "editable": self.estado == ESPERA,
                "modos": ["mqtt", "temporizador"] + (["local"] if self.cfg.modo != "carrera" else []),
                "regla": {str(n): [_pieza(a), _pieza(b)] for n, (a, b) in E.piezas.items()},
                "dock_frames": bool(getattr(self.cfg, "ruta_dock_frames", None)),
                "sentido": self.cfg.sentido, "sentidos": list(SENTIDOS), "ruta": self._ruta_info()}

    def tablero(self) -> dict:
        t = self.t
        pose = self.pose_creida()
        est = {}
        for n in (1, 2, 3, 4):
            ult = self.estaciones[n]["ultimo"]
            vista = self.estaciones[n]["mqtt"] or "sin datos"
            pit = None
            if self.pit and n == self.estacion and self.estado in EN_PIT:
                pit = self.pit
                if self.estado == ACOPLANDO:
                    vista = "reintento" if (pit.reintentos or pit.rechazos) else "acoplando"
                elif self.estado in (ESPERANDO, INTERCAMBIO):
                    vista = "intercambiando"
                elif self.estado == FALLA:
                    vista = "falla"
            ref = pit or ult
            fila = {"estado": vista, "mqtt": self.estaciones[n]["mqtt"], "t_pit": None,
                    "antes_cm": None, "despues_cm": None, "reintentos": None, "rechazos": None}
            if ref is not None:
                fila["t_pit"] = round(t - ref.t_llegada, 1) if ref is pit else ref.t_pit
                if ref.err_antes is not None:
                    fila["antes_cm"] = round(error_pose(ref.err_antes)[0] * 100, 1)
                    fila["antes_deg"] = round(math.degrees(error_pose(ref.err_antes)[1]), 1)
                if ref.err_despues is not None:
                    fila["despues_cm"] = round(error_pose(ref.err_despues)[0] * 100, 1)
                    fila["despues_deg"] = round(math.degrees(error_pose(ref.err_despues)[1]), 1)
                fila["reintentos"] = ref.reintentos
                fila["rechazos"] = ref.rechazos
            est[str(n)] = fila
        tag = None
        if self.ultimo_tag and t - self.ultimo_tag[0] < 1.0:
            ts, d, _ = self.ultimo_tag
            # mediana de las lecturas del último 0,8 s del mismo dock: el overlay no salta por el
            # ruido de una sola imagen (la medida del pit usa su propia mediana de 8 o más)
            ps = [q for (tq, dq, q) in self._tag_hist if dq == d and t - tq <= 0.8] or [self.ultimo_tag[2]]
            mx = statistics.median(q.x for q in ps)
            my = statistics.median(q.y for q in ps)
            mth = statistics.median(q.th for q in ps)
            tag = {"dock": d, "id": self.cfg.docks[d].tag_id, "dx_cm": round(mx * 100, 1),
                   "dy_cm": round(my * 100, 1), "dth_deg": round(math.degrees(mth), 1),
                   "edad_s": round(t - ts, 2), "lecturas": len(ps)}
        motivo = self._motivo_no_inicia()
        P = self.cfg.pit
        return {
            "equipo": self.eq, "modo": self.cfg.modo, "estrategia": self.cfg.estrategia,
            "estado": self.estado, "sub": self.sub, "falla": self.falla,
            "motivo_fin": self.motivo_fin, "bandera": self.bandera(),
            "bandera_pista": self.bandera_pista(),
            "pausas": dict(self.pausas), "turno": self.turno, "fase_rc": self.fase_rc,
            "turno_efectivo": self.turno_efectivo(), "turno_manual": self.turno_manual,
            "turno_editable": not self.cfg.red.requiere_turno,
            "enlace": self.enlace, "vigilante": self.vigilante_activo(),
            "requiere_turno": self.cfg.red.requiere_turno,
            "puede_iniciar": motivo is None, "motivo_no_inicia": motivo,
            "cuenta": (max(0.0, self.cfg.cuenta_regresiva_s - (t - self.t_cuenta))
                       if self.estado == CUENTA else None),
            "vuelta": self.crono.vuelta.numero if self.crono.vuelta else 0,
            "vueltas": self.cfg.vueltas, "crono": self.crono.resumen(t),
            "tiempo_max": self.cfg.tiempo_max_s,
            "estacion": self.estacion, "estacion_inicial": self.estacion_inicial,
            "estaciones": est,
            "pieza": self.pieza, "cd": round(self.esc.cd, 4), "ca": round(self.esc.ca, 4),
            "v": round(self.v_med, 3), "w": round(self.w_med, 3), "bateria": self.bateria,
            "latencia_ms": None if self.latencia is None else round(self.latencia * 1000, 1),
            "pose": pose.como_dict(), "tag": tag,
            "odom": {"x": round(self.odom.x, 4), "y": round(self.odom.y, 4),
                     "th": round(math.degrees(self.odom.th), 2)},
            "cero": self._cero_info(), "ruta": self._ruta_info(),
            "calib": {"ensayo": self.ensayo.como_dict(t) if self.ensayo is not None else None,
                      "medidor_activo": bool(self.medidor is not None and self.medidor.estado == "midiendo"),
                      "requiere_cero": self.requiere_cero},
            "tol": {"pos_cm": round(P.tol_pos_m * 100, 1), "ang_deg": float(P.tol_ang_deg)},
            "intervenciones": self.interv.total,
            "bitacora": [{"t": a.pared, "tipo": a.subtipo, "origen": a.origen,
                          "descripcion": a.descripcion, "episodio": a.episodio, "nueva": a.nuevo}
                         for a in self.interv.acciones[-30:]],
            "eventos": list(self.eventos)[-80:], "seq_eventos": self._seq,
            "escalas_historia": [{"etiqueta": h["etiqueta"], "cd": round(h["cd"], 4),
                                  "ca": round(h["ca"], 4)} for h in self.esc.historia[-40:]],
            "teleop": self.pausas["teleop"], "registrando": self.registrando,
            "teleop_permitido": self.teleop_permitido()[0],
            "config": self._config_info(), "nav": self._nav_info(), "pit": self._pit_info(),
            "ultimo_pit": self.ultimo_pit, "metricas": self._metricas(),
            "docks": self._docks_info(), "pista": self._pista_info(),
            "dev": {"activo": self.dev, "tag_visible": self.tag_visible,
                    "rechazos_armados": self.rechazos_armados, "bandera_prueba": self.bandera_prueba},
        }


def _r2(x):
    return "" if x is None else round(x, 2)


def _r4(x):
    return "" if x is None else round(float(x), 4)
