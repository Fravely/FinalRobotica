"""Máquina de estados de la carrera: tramos, pits, vueltas, intervenciones y tablero.

No sabe nada de ROS, MQTT ni cámaras: recibe odometría, muestras del tag y mensajes, y
devuelve (v, w) en cada paso. Todo lo que sale (MQTT, CSV, reset de pose) pasa por un
objeto `Salida`. Así la misma lógica corre en el carrito y en las pruebas.

Estados (sección 3 del reto): ESPERA, CUENTA, NAVEGANDO, ACOPLANDO, ESPERANDO,
INTERCAMBIO, SALIENDO, FALLA y FIN. Cada uno tiene tiempo límite. Las pausas (E-stop,
pérdida del broker, bandera roja, teleoperación) congelan el estado sin perderlo.

Un pit, como pide la sección 7:
  1. ACOPLANDO/asentar: espera a que el carrito quede quieto.
  2. ACOPLANDO/medir: junta muestras del tag y toma la mediana -> (dx, dy, dth).
     La primera medida del pit es el "error antes" y alimenta el estimador de escalas.
  3. Si está fuera de 4 cm o 6°: reintento (máximo 2). Si sigue fuera: FALLA.
     Si está dentro pero se puede mejorar barato: un ajuste fino (no cuenta como reintento).
  4. ESPERANDO: publica la solicitud con la pose y espera a la estación.
  5. INTERCAMBIO: la estación cambia la pieza. El carrito sigue midiendo quieto.
  6. SALIENDO: reset de pose map->odom con la mediana de todo lo medido quieto
     ("error después"), fila en pits.csv y planificación del siguiente tramo.
"""
from __future__ import annotations

import math
import statistics
import time
from collections import deque
from dataclasses import dataclass

from . import contrato as C
from .acople import plan_correccion, plan_directo
from .config import siguiente
from .cronometro import Cronometro
from .ejecutor import Ejecutor, primitivas_reales
from .escalas import EstimadorEscalas
from .geometria import ObsTag, Pose2D, error_pose, map_a_odom, pose_desde_obs, wrap
from .intervenciones import Intervenciones

ESPERA, CUENTA, NAVEGANDO, ACOPLANDO = "ESPERA", "CUENTA", "NAVEGANDO", "ACOPLANDO"
ESPERANDO, INTERCAMBIO, SALIENDO, FALLA, FIN = "ESPERANDO", "INTERCAMBIO", "SALIENDO", "FALLA", "FIN"
EN_PIT = (ACOPLANDO, ESPERANDO, INTERCAMBIO, SALIENDO, FALLA)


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
    reintentos: int = 0
    ajuste: bool = False
    busquedas: int = 0
    pose_solicitud: Pose2D | None = None
    t_solicitud: float | None = None
    reenvios: int = 0
    ok: bool = False
    pieza_despues: str | None = None
    t_cambio: float | None = None
    falla: str | None = None
    intervenido: bool = False
    ident: str = ""
    cal: dict | None = None
    t_pit: float | None = None
    valido: bool = False
    n_muestras: int = 0


def _mediana_obs(muestras: list[ObsTag]) -> ObsTag | None:
    if not muestras:
        return None
    ref = muestras[0].dth
    return ObsTag(statistics.median(o.fx for o in muestras),
                  statistics.median(o.fy for o in muestras),
                  wrap(ref + statistics.median(wrap(o.dth - ref) for o in muestras)))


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
        self.pausas = {"estop": False, "enlace": False, "roja": False, "teleop": False}
        self._pausado = False
        self._t_pausa = None
        self.enlace = not cfg.red.requiere_broker
        if cfg.red.requiere_broker:
            self.pausas["enlace"] = False  # antes de iniciar no importa; ver _pausas
        self.turno = False
        self.fase_rc = None
        self.bandera_rc = None
        self.estaciones = {n: {"mqtt": None, "ultimo": None} for n in (1, 2, 3, 4)}
        self.estacion = 1
        self.pieza = None
        self.pit: Pit | None = None
        self.pits: list[Pit] = []
        self.pose_salida: Pose2D | None = None
        self.falla: str | None = None
        self.t_cuenta = None
        self.t_local_fin = None
        self.registrando = False
        self.tag_disponible = cfg.camara.backend != "ninguno"
        self.eventos: deque = deque(maxlen=60)
        self._t_tele = -1e9
        self._t_sens = -1e9
        self._interv_vuelta = 0
        self._n_solicitud = 0
        self.motivo_fin = None
        self.ultimo_tag = None       # (t, dock, Pose2D) para el tablero

    # ================================================================ entradas
    @property
    def eq(self) -> int:
        return self.cfg.equipo

    def pared(self) -> float:
        return self._pared()

    def actualizar_odom(self, t: float, x: float, y: float, th: float,
                        v: float = 0.0, w: float = 0.0) -> None:
        self.odom = Pose2D(x, y, th)
        self.odom_recibida = True
        self.v_med, self.w_med = v, w
        self.ej.actualizar_odom(t, x, y, th)

    def actualizar_imu(self, t: float, ax, ay, az, gx, gy, gz, yaw_acumulado=None) -> None:
        self.imu = (ax, ay, az, gx, gy, gz)
        if yaw_acumulado is not None:
            self.ej.actualizar_giro_imu(t, yaw_acumulado)

    def actualizar_bateria(self, voltaje: float) -> None:
        self.bateria = voltaje

    def set_enlace(self, ok: bool, latencia: float | None = None) -> None:
        if latencia is not None:
            self.latencia = latencia
        if not self.cfg.red.requiere_broker:
            self.enlace = ok
            return
        if ok != self.enlace:
            self._log("enlace con el broker recuperado" if ok else
                      "se perdió el broker: carrito detenido (vigilante)", "info" if ok else "aviso")
        self.enlace = ok

    def prior_dth(self) -> float | None:
        """Rumbo que cree la odometría en el marco del dock actual (para el detector)."""
        if self.estado not in EN_PIT:
            return None
        return self.dock.pose_en_dock(self.pose_creida()).th

    def muestra_tag(self, t: float, dock: int, obs: ObsTag) -> None:
        if dock not in self.cfg.docks:
            return
        p = pose_desde_obs(obs, obs.dth, self.cfg.docks[dock])
        self.ultimo_tag = (t, dock, p)
        if self.estado == NAVEGANDO and dock == self.estacion and obs.fx > 0.05:
            self.ej.rumbo_tag = (t, math.atan2(obs.fy, obs.fx))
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
                self.turno = bool(dato["autorizado"])
                self._log("turno concedido por Race Control" if self.turno else "sin turno")
        elif len(partes) == 4 and partes[1] == "estacion" and partes[2].isdigit():
            n = int(partes[2])
            if n not in self.estaciones:
                return
            if partes[3] == "estado":
                e = C.estado_estacion(dato)
                self.estaciones[n]["mqtt"] = e
                if self.pit and n == self.estacion:
                    if e == "intercambiando" and self.estado == ESPERANDO:
                        self._a(INTERCAMBIO)
                    elif e in ("falla", "offline") and self.estado in (ESPERANDO, INTERCAMBIO):
                        self._log(f"E{n} informa {e}", "aviso")
            elif partes[3] == "resultado":
                r = C.resultado(dato)
                if (r is None or not self.pit or n != self.estacion
                        or self.estado not in (ESPERANDO, INTERCAMBIO)):
                    return
                if r["equipo"] is not None and r["equipo"] != self.eq:
                    return
                if r["ok"]:
                    self._resultado_ok(r["pieza"], r["t_cambio"])
                else:
                    self._log(f"E{n} devolvió ok=false; se espera otro resultado", "aviso")
                    if self.estado == ESPERANDO:
                        self._a(INTERCAMBIO)

    def _fase_rc(self, f: str) -> None:
        if f == self.fase_rc:
            return
        self.fase_rc = f
        self._log(f"Race Control: fase {f}")
        if f == "roja":
            self.pausas["roja"] = True
        elif f in ("carrera", "calentamiento") and self.bandera_rc != "roja":
            self.pausas["roja"] = False
        elif f == "fin" and self.estado not in (ESPERA, FIN):
            self._fin(self.t, "Race Control terminó la tanda")

    def _bandera_rc(self, b: str) -> None:
        self.bandera_rc = b
        if b == "roja":
            self.pausas["roja"] = True
            self._log("bandera roja de Race Control: carrito detenido", "aviso")
        elif b == "verde":
            if self.pausas["roja"]:
                self._log("bandera verde: se reanuda")
            self.pausas["roja"] = False
        elif b == "cuadros" and self.estado not in (ESPERA, FIN):
            self._fin(self.t, "bandera a cuadros")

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
        if self.cfg.red.requiere_broker:
            self.pausas["enlace"] = not self.enlace and self.estado not in (ESPERA, FIN)
        pausado = any(self.pausas.values())
        if pausado and not self._pausado:
            self._t_pausa = t
            if self.pausas["roja"]:
                self.crono.pausar(t)
        elif not pausado and self._pausado:
            self._reanudado(t, t - (self._t_pausa or t))
        self._pausado = pausado
        if self.pausas["roja"]:
            self.crono.pausar(t)
        else:
            self.crono.reanudar(t)

        if self.estado == CUENTA and t - self.t_cuenta >= self.cfg.cuenta_regresiva_s:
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
        if pausado:
            v = w = 0.0
        self._periodicos(t, v, w)
        return v, w

    def _despachar(self, t: float) -> None:
        if self.estado == NAVEGANDO:
            if self.ej.ultimo_timeout is not None:
                self._a_falla("el carrito no completó el tramo a tiempo (¿atascado o sin odometría?)")
            elif not self.ej.ocupado:
                self._llegada(t)
        elif self.estado == ACOPLANDO:
            self._paso_acople(t)
        elif self.estado == ESPERANDO:
            if t - self.pit.t_solicitud > self.cfg.estaciones.t_max_respuesta_s:
                if self.pit.reenvios < 1:
                    self.pit.reenvios += 1
                    self._log(f"E{self.estacion} no respondió: se reenvía la solicitud", "aviso")
                    self._enviar_solicitud(t)
                else:
                    self._a_falla(f"la estación E{self.estacion} no responde")
        elif self.estado == INTERCAMBIO:
            if self.t_local_fin is not None:
                if t >= self.t_local_fin:
                    self.t_local_fin = None
                    self._resultado_ok(None, self.cfg.estaciones.t_cambio_local_s)
            elif t - self.t_estado > self.cfg.estaciones.t_max_cambio_s:
                self._a_falla(f"la estación E{self.estacion} no terminó el cambio")

    def _reanudado(self, t: float, dt: float) -> None:
        self.t_estado += dt
        self.t_sub += dt
        if self.pit and self.pit.t_solicitud is not None:
            self.pit.t_solicitud += dt
        if self.t_local_fin is not None:
            self.t_local_fin += dt
        if self.t_cuenta is not None and self.estado == CUENTA:
            self.t_cuenta += dt
        if self.estado == ACOPLANDO and self.sub in ("medir", "asentar"):
            self._sub("asentar")

    # ================================================================ tramos
    def _mover(self, movs, etiqueta: str, servo: bool = False) -> None:
        self.ej.cargar(primitivas_reales(movs, self.esc.cd, self.esc.ca, etiqueta, servo=servo))
        self.ej.rumbo_tag = None
        self.t_quieto = None
        P = self.cfg.pit
        for tipo, valor in movs:  # cada movimiento agranda la duda sobre el rumbo
            if tipo == "giro":
                self.var_rumbo += (math.radians(P.sigma_giro_deg) * abs(valor) / (math.pi / 2)) ** 2
            elif tipo == "avance":
                self.var_rumbo += (math.radians(P.sigma_avance_deg_m) * abs(valor)) ** 2

    def _planificar_tramo(self) -> None:
        destino = self.cfg.docks[self.estacion]
        p = self.pose_creida()
        dx, dy = destino.x - p.x, destino.y - p.y
        phi = wrap(math.atan2(dy, dx) - p.th)
        largo = math.hypot(dx, dy)
        self._mover([("giro", phi), ("avance", largo)], f"tramo a E{self.estacion}",
                    servo=self._mide())

    def _llegada(self, t: float) -> None:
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
        self._nuevo_pit(t, tramo)

    def _nuevo_pit(self, t: float, tramo) -> None:
        self.pit = Pit(vuelta=self.crono.vuelta.numero, estacion=self.estacion, t_llegada=t,
                       pared_llegada=self.pared(), pieza_antes=self.pieza, tramo=tramo)
        self.muestras = []
        self.falla = None
        self._a(ACOPLANDO, "asentar")

    # ================================================================ pit
    def _mide(self) -> bool:
        return self.cfg.estrategia != "abierta" and self.tag_disponible

    def _paso_acople(self, t: float) -> None:
        P = self.cfg.pit
        if self.sub == "asentar":
            if t - self.t_sub >= P.asentar_s:
                self.t_quieto = t
                self.muestras = []
                self._sub("medir")
            return
        if self.sub == "corrigiendo":
            if self.ej.ultimo_timeout is not None:
                self._a_falla("una corrección de acople no terminó a tiempo")
            elif not self.ej.ocupado:
                self._sub("asentar")
            return
        # medir
        if not self._mide():
            self._sin_medicion(t)
            return
        if len(self.muestras) < P.muestras_min and t - self.t_sub < P.t_medicion_max_s:
            return
        m, solo_tag, sig = self._estimar()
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
        if pit.reintentos >= P.max_reintentos:
            self._a_falla(f"no se ve el tag {self.dock.tag_id} del dock E{self.estacion}")
            return
        pit.reintentos += 1
        pit.busquedas += 1
        self._evento_reintento("búsqueda del tag")
        b = math.radians(P.busqueda_deg)
        self._mover([("giro", b if pit.busquedas == 1 else -2.0 * b)], "búsqueda del tag")
        self._sub("corrigiendo")

    def _medicion(self, t: float, m: Pose2D, solo_tag: Pose2D | None = None) -> None:
        pit, P = self.pit, self.cfg.pit
        pos, ang = error_pose(m)
        pit.n_muestras = len(self.muestras)
        if not pit.medido:
            pit.err_antes = m
            pit.medido = True
            self.s.pit_medicion(self._dic_medicion("llegada", m, solo_tag))
            self._calibrar(m)
        # se decide con un margen: la medida tiene ruido y el juez mira el video
        dentro = (pos <= P.tol_pos_m - P.margen_pos_m
                  and ang <= math.radians(P.tol_ang_deg - P.margen_ang_deg))
        if not dentro:
            if pit.reintentos < P.max_reintentos:
                pit.reintentos += 1
                self._evento_reintento(f"{pos * 100:.1f} cm, {math.degrees(ang):.1f}°")
                self._mover(plan_correccion(m, P), "acople")
                self._sub("corrigiendo")
                return
            self._a_falla(f"acople fuera de tolerancia tras {P.max_reintentos} reintentos "
                          f"({pos * 100:.1f} cm, {math.degrees(ang):.1f}°)")
            return
        if (P.ajuste_fino and not pit.ajuste
                and (pos > P.fino_pos_m or ang > math.radians(P.fino_ang_deg))
                and abs(m.y) <= P.lateral_directo_m and t - pit.t_llegada < P.fino_hasta_s):
            pit.ajuste = True
            self._mover(plan_directo(m), "ajuste fino")
            self._sub("corrigiendo")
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
        self._log(f"E{self.estacion}: reintento {self.pit.reintentos} ({detalle})", "aviso")
        self.s.mqtt(C.t_carrito(self.eq, "evento"),
                    C.evento(self.pared(), self.eq, "reintento", estacion=self.estacion,
                             origen="auto", detalle=detalle, vuelta=self.pit.vuelta,
                             reintento=self.pit.reintentos), 1)

    def _enviar_solicitud(self, t: float) -> None:
        pit = self.pit
        if pit.t_solicitud is None or not pit.ident:
            self._n_solicitud += 1
            pit.ident = f"eq{self.eq:02d}-v{pit.vuelta}-e{pit.estacion}-{self._n_solicitud}"
        pit.t_solicitud = t
        if self.cfg.estaciones.modo == "local":
            self.t_local_fin = t + self.cfg.estaciones.t_cambio_local_s
            self._a(INTERCAMBIO)
            return
        m = pit.pose_solicitud or Pose2D()
        self.s.mqtt(C.t_estacion(pit.estacion, "solicitud"),
                    C.solicitud(self.pared(), self.eq, pit.estacion, pit.vuelta, pit.ident,
                                m.x, m.y, m.th, self.pieza), 1)
        self._a(ESPERANDO)

    def _resultado_ok(self, pieza, t_cambio) -> None:
        pit = self.pit
        pit.ok = True
        pit.t_cambio = t_cambio
        esperado = self.cfg.estaciones.piezas[pit.estacion][1]
        if isinstance(pieza, str) and pieza.strip().upper() in ("A", "B", "C"):
            pieza = pieza.strip().upper()
            if pieza != esperado:
                self._log(f"E{pit.estacion} dice que dejó {pieza} (se esperaba {esperado})", "aviso")
        else:
            pieza = esperado
        pit.pieza_despues = pieza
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
        self.s.pit_medicion(self._dic_medicion("salida", final, solo_tag))
        self.s.fila("pits", self._fila_pit(pit))
        if pit.ok:
            self.s.mqtt(C.t_carrito(self.eq, "evento"),
                        C.evento(self.pared(), self.eq, "pit_ok", estacion=pit.estacion,
                                 origen="auto", detalle=f"t_pit {pit.t_pit:.1f} s",
                                 vuelta=pit.vuelta, t_pit=round(pit.t_pit, 2),
                                 reintentos=pit.reintentos), 1)
        if pit.t_pit > P.t_pit_max_s:
            self._log(f"pit en E{pit.estacion} de {pit.t_pit:.1f} s (máximo {P.t_pit_max_s:g} s)", "aviso")
        self.crono.vuelta.pits_ok.append((pit.estacion, pit.valido))
        self.estaciones[pit.estacion]["ultimo"] = pit
        self.pits.append(pit)
        self.pit = None
        self.muestras = []
        self.t_quieto = None
        self.estacion = siguiente(self.estacion)
        self.ej.reiniciar_acumulados()
        self._planificar_tramo()
        self._a(NAVEGANDO)

    def _a_falla(self, motivo: str) -> None:
        self.ej.cancelar()
        self.falla = motivo
        if self.pit:
            self.pit.falla = motivo
        self._a(FALLA)
        self._log(f"FALLA: {motivo}. Hace falta un humano (Reset carrito o Saltar estación).",
                  "error")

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
        self._log(f"vuelta {v.numero} {'válida' if v.valida else 'NO válida'}: {v.tiempo:.1f} s")

    def _arrancar(self, t: float) -> None:
        pared = self.pared()
        self.crono.iniciar(t, pared)
        self.estacion = 1
        self.pieza = None
        self.map_odom = map_a_odom(self.cfg.docks[1].pose, self.odom)
        self.var_rumbo = math.radians(self.cfg.pit.sigma_inicial_deg) ** 2
        self.pose_salida = None
        self.registrando = True
        self.s.registro_inicio(pared)
        self.s.registro_vuelta(1)
        self._log(f"¡carrera iniciada! estrategia {self.cfg.estrategia}")
        self._nuevo_pit(t, None)

    def _fin(self, t: float, motivo: str) -> None:
        if self.estado == FIN:
            return
        self.ej.cancelar()
        self.crono.terminar(t)
        self.motivo_fin = motivo
        self._a(FIN)
        self._log(f"fin de la tanda: {motivo}")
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
            self._log(f"{descripcion}: antes del inicio, no cuenta")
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
                  "aviso")

    def accion(self, nombre: str, **kw) -> tuple[bool, str]:
        """Acciones del tablero. Devuelve (ok, mensaje)."""
        t = self.t
        if nombre == "iniciar":
            if self.estado != ESPERA:
                return False, "la tanda ya empezó"
            if self.cfg.red.requiere_turno and not self.turno:
                return False, "sin turno de Race Control"
            if self.cfg.red.requiere_broker and not self.enlace:
                return False, "sin conexión con el broker"
            if not self.odom_recibida:
                return False, "no llega /odom: lanza el bringup"
            if self.pausas["estop"]:
                return False, "E-STOP activo: libéralo antes de iniciar"
            self.t_cuenta = t
            self._a(CUENTA)
            self._log("cuenta regresiva 3-2-1")
            return True, "cuenta regresiva"
        if nombre == "estop":
            ya = self.pausas["estop"]
            self.pausas["estop"] = True
            self.s.estop(True)
            if not ya:
                self._intervencion("web", "web", "E-STOP")
            return True, "E-STOP activo"
        if nombre == "liberar_estop":
            if not self.pausas["estop"]:
                return False, "no hay E-STOP activo"
            self.pausas["estop"] = False
            self.s.estop(False)
            self._intervencion("web", "web", "liberar E-STOP")
            return True, "E-STOP liberado"
        if nombre == "teleop_tomar":
            if self.pausas["teleop"]:
                return True, "ya tienes el control"
            self.pausas["teleop"] = True
            self._intervencion("teleoperacion", "web", "toma el control manual")
            return True, "control manual"
        if nombre == "teleop_soltar":
            if not self.pausas["teleop"]:
                return False, "no estabas teleoperando"
            self.pausas["teleop"] = False
            self._intervencion("teleoperacion", "web", "suelta el control", continuar=True)
            self._replanificar(t)
            return True, "control devuelto al piloto"
        if nombre == "declarar":
            sub = kw.get("subtipo", "fisica")
            if sub not in ("fisica", "software"):
                return False, "subtipo debe ser fisica o software"
            self._intervencion(sub, kw.get("origen", "web"), kw.get("descripcion") or f"{sub} declarada")
            return True, "intervención declarada"
        if nombre in ("reset", "reiniciar_vuelta", "reintentar_estacion", "saltar_estacion"):
            if self.estado in (ESPERA, CUENTA, FIN):
                return False, "la tanda no está en curso"
            return getattr(self, "_acc_" + nombre)(t)
        return False, f"acción desconocida: {nombre}"

    def _replanificar(self, t: float) -> None:
        if self.estado == NAVEGANDO:
            self.ej.cancelar()
            self._planificar_tramo()
        elif self.estado == ACOPLANDO:
            self.ej.cancelar()
            self._sub("asentar")

    def _acc_reset(self, t: float):
        self._intervencion("web", "web", "Reset carrito")
        self.ej.cancelar()
        if self.estado in EN_PIT:
            pit = self.pit
            pit.reintentos = 0
            pit.ajuste = False
            pit.busquedas = 0
            pit.t_solicitud = None
            pit.reenvios = 0
            pit.ok = False
            self.falla = None
            self.t_local_fin = None
            self._a(ACOPLANDO, "asentar")
            return True, f"pit de E{self.estacion} desde el principio"
        self._planificar_tramo()
        self._a(NAVEGANDO)
        return True, f"tramo a E{self.estacion} replanificado"

    def _acc_reintentar_estacion(self, t: float):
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

    def _acc_saltar_estacion(self, t: float):
        if not self.pit:
            return False, "no hay pit en curso"
        self._intervencion("web", "web", f"Saltar E{self.estacion}")
        self.ej.cancelar()
        self.pit.ok = False
        self.pieza = self.cfg.estaciones.piezas[self.estacion][1]
        self._salir(t, forzado=True)
        return True, "estación saltada: la parada no es válida"

    def _acc_reiniciar_vuelta(self, t: float):
        self._intervencion("web", "web", "Reiniciar vuelta (carrito puesto en E1)")
        self.ej.cancelar()
        self.crono.reiniciar_vuelta(t, self.pared())
        self.estacion = 1
        self.pieza = None
        self.pit = None
        self.map_odom = map_a_odom(self.cfg.docks[1].pose, self.odom)
        self.var_rumbo = math.radians(self.cfg.pit.sigma_inicial_deg) ** 2
        self.pose_salida = None
        self._nuevo_pit(t, None)
        return True, "vuelta reiniciada desde E1"

    # ================================================================ utilidades
    def _a(self, estado: str, sub: str = "") -> None:
        self.estado = estado
        self.sub = sub
        self.t_estado = self.t
        self.t_sub = self.t

    def _sub(self, sub: str) -> None:
        self.sub = sub
        self.t_sub = self.t

    def _log(self, texto: str, nivel: str = "info") -> None:
        self.eventos.append({"t": self.pared(), "crono": round(self.crono.tiempo(self.t), 1),
                             "nivel": nivel, "texto": texto})
        self.s.log(texto, nivel)

    def _dic_medicion(self, fase: str, m: Pose2D, solo_tag: Pose2D | None = None) -> dict:
        pos, ang = error_pose(m)
        d = {"t": self.pared(), "fase": fase, "vuelta": self.pit.vuelta,
             "estacion": self.pit.estacion, "dx": round(m.x, 4), "dy": round(m.y, 4),
             "dth_deg": round(math.degrees(m.th), 2), "err_pos_cm": round(pos * 100, 2),
             "err_ang_deg": round(math.degrees(ang), 2), "muestras": len(self.muestras),
             "reintentos": self.pit.reintentos,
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
        return {"vuelta": pit.vuelta, "estacion": pit.estacion,
                "llegada": round(pit.pared_llegada, 3), "t_pit": round(pit.t_pit, 2),
                "err_pos_antes_cm": round(pa * 100, 2), "err_ang_antes_deg": round(math.degrees(aa), 2),
                "err_pos_despues_cm": round(pd * 100, 2), "err_ang_despues_deg": round(math.degrees(ad), 2),
                "reintentos": pit.reintentos, "cd": round(self.esc.cd, 5), "ca": round(self.esc.ca, 5),
                "pieza": pit.pieza_despues if pit.pieza_despues is not None else "",
                "pieza_antes": pit.pieza_antes or "",
                "dx_antes": round(a.x, 4), "dy_antes": round(a.y, 4),
                "dth_antes_deg": round(math.degrees(a.th), 2),
                "dx_despues": round(d.x, 4), "dy_despues": round(d.y, 4),
                "dth_despues_deg": round(math.degrees(d.th), 2),
                "medido": int(pit.medido), "ajuste_fino": int(pit.ajuste), "ok": int(pit.ok),
                "valido": int(pit.valido), "t_cambio": pit.t_cambio if pit.t_cambio is not None else "",
                "mas_de_10s": int(pit.t_pit > self.cfg.pit.t_pit_max_s),
                "intervenido": int(pit.intervenido), "falla": pit.falla or "",
                "muestras": pit.n_muestras,
                "cd_medido": "" if not pit.cal or pit.cal["cd_medido"] is None else round(pit.cal["cd_medido"], 5),
                "ca_medido": "" if not pit.cal or pit.cal["ca_medido"] is None else round(pit.cal["ca_medido"], 5)}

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
        if self.estado == FIN:
            return "cuadros"
        sin_broker = self.cfg.red.requiere_broker and not self.enlace and self.estado != ESPERA
        if self.pausas["estop"] or self.pausas["roja"] or self.pausas["enlace"] or sin_broker:
            return "roja"
        if (self.estado == FALLA or (self.estado == ACOPLANDO and self.pit and self.pit.reintentos)
                or self.bandera_rc == "amarilla"):
            return "amarilla"
        if self.estado in (ESPERA,):
            return "espera"
        return "verde"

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
                    vista = "reintento" if pit.reintentos else "acoplando"
                elif self.estado in (ESPERANDO, INTERCAMBIO):
                    vista = "intercambiando"
                elif self.estado == FALLA:
                    vista = "falla"
            ref = pit or ult
            fila = {"estado": vista, "mqtt": self.estaciones[n]["mqtt"], "t_pit": None,
                    "antes_cm": None, "despues_cm": None, "reintentos": None}
            if ref is not None:
                fila["t_pit"] = round(t - ref.t_llegada, 1) if ref is pit else ref.t_pit
                if ref.err_antes is not None:
                    fila["antes_cm"] = round(error_pose(ref.err_antes)[0] * 100, 1)
                    fila["antes_deg"] = round(math.degrees(error_pose(ref.err_antes)[1]), 1)
                if ref.err_despues is not None:
                    fila["despues_cm"] = round(error_pose(ref.err_despues)[0] * 100, 1)
                    fila["despues_deg"] = round(math.degrees(error_pose(ref.err_despues)[1]), 1)
                fila["reintentos"] = ref.reintentos
            est[str(n)] = fila
        tag = None
        if self.ultimo_tag and t - self.ultimo_tag[0] < 1.0:
            _, d, p = self.ultimo_tag
            tag = {"dock": d, "dx_cm": round(p.x * 100, 1), "dy_cm": round(p.y * 100, 1),
                   "dth_deg": round(math.degrees(p.th), 1)}
        return {
            "equipo": self.eq, "modo": self.cfg.modo, "estrategia": self.cfg.estrategia,
            "estado": self.estado, "sub": self.sub, "falla": self.falla,
            "motivo_fin": self.motivo_fin, "bandera": self.bandera(),
            "pausas": dict(self.pausas), "turno": self.turno, "fase_rc": self.fase_rc,
            "enlace": self.enlace, "requiere_turno": self.cfg.red.requiere_turno,
            "puede_iniciar": (self.estado == ESPERA and self.odom_recibida
                              and (self.turno or not self.cfg.red.requiere_turno)
                              and (self.enlace or not self.cfg.red.requiere_broker)
                              and not self.pausas["estop"]),
            "cuenta": (max(0.0, self.cfg.cuenta_regresiva_s - (t - self.t_cuenta))
                       if self.estado == CUENTA else None),
            "vuelta": self.crono.vuelta.numero if self.crono.vuelta else 0,
            "vueltas": self.cfg.vueltas, "crono": self.crono.resumen(t),
            "tiempo_max": self.cfg.tiempo_max_s,
            "estacion": self.estacion, "estaciones": est,
            "pieza": self.pieza, "cd": round(self.esc.cd, 4), "ca": round(self.esc.ca, 4),
            "v": round(self.v_med, 3), "w": round(self.w_med, 3), "bateria": self.bateria,
            "latencia_ms": None if self.latencia is None else round(self.latencia * 1000, 1),
            "pose": pose.como_dict(), "tag": tag,
            "intervenciones": self.interv.total,
            "bitacora": [{"t": a.pared, "tipo": a.subtipo, "origen": a.origen,
                          "descripcion": a.descripcion, "episodio": a.episodio, "nueva": a.nuevo}
                         for a in self.interv.acciones[-30:]],
            "eventos": list(self.eventos)[-40:],
            "escalas_historia": [{"etiqueta": h["etiqueta"], "cd": round(h["cd"], 4),
                                  "ca": round(h["ca"], 4)} for h in self.esc.historia[-40:]],
            "teleop": self.pausas["teleop"], "registrando": self.registrando,
        }


def _r2(x):
    return "" if x is None else round(x, 2)


def _r4(x):
    return "" if x is None else round(float(x), 4)
