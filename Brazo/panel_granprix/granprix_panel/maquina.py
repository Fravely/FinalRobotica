"""Máquina de estados del brazo.

Ciclo (Automatizar repite; Manual hace uno solo):

    observación ──► esperar cubo ──► carro en movimiento / siguiendo
                         ▲                       │ quieto 0,5 s
                         │                       ▼
                    carro se fue ◄── acción ◄── margen de 2 s ◄── (si se mueve, vuelve atrás)

Reglas del reto:
  * se recoge solo cuando el carro está frenado por completo (el cubo quieto) y después
    de un margen de 2 s; si el cubo se mueve durante el margen, la cuenta se reinicia;
  * cada cubo guardado suma 1 al stock de la estación.

Solo el hilo de esta clase mueve el brazo. PARAR actúa de inmediato desde cualquier hilo.
"""

from __future__ import annotations

import math
import queue
import statistics
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .brazo import LIMITES_ARTICULARES, Cancelado, ErrorBrazo
from .calibracion import (desplazamiento_cubo, jacobiano, jacobiano_desde,
                          pixel_esperado, validar)
from .configuracion import ACCIONES, MODOS, POSES, ErrorConfig
from .operaciones import REFERENCIAS
from .stock import AlmacenLleno, SinReposicion
from .vision import DetectorLlegada, DetectorQuietud

ESTADOS = {
    "INACTIVO": "Listo: elija la configuración y pulse Automatizar o Manual",
    "PREPARANDO": "Yendo a la pose de observación",
    "ESPERANDO_CARRO": "Esperando un cubo del color de la estación",
    "CARRO_EN_MOVIMIENTO": "Cubo a la vista: esperando que el carro frene",
    "SIGUIENDO": "Siguiendo el cubo con la cámara",
    "MARGEN_SEGURIDAD": "Carro frenado: margen de seguridad antes de bajar",
    "RECOGIENDO": "Recogiendo el cubo",
    "EJECUTANDO_ACCION": "Ejecutando la acción",
    "MANTENIENDO": "Manteniendo el cubo en el punto elevado",
    "ESPERANDO_SALIDA": "Esperando que el carro se vaya",
    "MOVIMIENTO_MANUAL": "Ejecutando una orden de Calibración o de Ajuste de joints",
    "CALIBRANDO": "Calibrando la cámara",
    "PARADO": "Revise el brazo y pulse Rearmar",
    "ERROR": "Revise el registro y pulse Rearmar",
}


# Rótulo corto para el video (sin tildes: OpenCV del Jetson no las dibuja).
ROTULO_VIDEO = {
    "INACTIVO": "Listo", "PREPARANDO": "Yendo a observacion", "ESPERANDO_CARRO": "Esperando carro",
    "CARRO_EN_MOVIMIENTO": "Carro en movimiento", "SIGUIENDO": "Siguiendo el cubo",
    "MARGEN_SEGURIDAD": "Margen de seguridad", "RECOGIENDO": "Recogiendo",
    "EJECUTANDO_ACCION": "Accion", "MANTENIENDO": "Manteniendo", "ESPERANDO_SALIDA":
    "Esperando salida del carro", "MOVIMIENTO_MANUAL": "Movimiento manual",
    "CALIBRANDO": "Calibrando camara", "PARADO": "PARADO", "ERROR": "ERROR",
}


PASO_MAX_JOINT = 30.0   # grados por clic en "Ajuste de joints"


class AvisoCiclo(Exception):
    """Problema sin movimiento a medias (falta un cubo, almacén lleno...): no exige Rearmar."""


class Ocupado(Exception):
    pass


class Maquina:
    def __init__(self, brazo, camara, vision, ops, stock, archivos, registro) -> None:
        self.brazo = brazo
        self.camara = camara
        self.vision = vision
        self.ops = ops
        self.stock = stock
        self.archivos = archivos
        self.registro = registro
        self.estado = "INACTIVO"
        self.detalle = ""
        self.error = ""
        self.automatico = False
        self.una_vez = False
        self.ocupado = False
        self.seleccion_activa: Optional[Dict[str, Any]] = None
        self.margen_restante: Optional[float] = None
        self.delta_mm: Optional[Tuple[float, float]] = None
        self.quieto = False
        self.esperando_liberar = False
        self.ciclos = 0
        self._s = [0.0, 0.0]             # desplazamiento del brazo respecto de la observación
        self._obs_coords: Optional[List[float]] = None
        self._t_asentado = 0.0
        self._ordenes: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._detener_ciclo = threading.Event()
        self._liberar = threading.Event()
        self._fin = threading.Event()
        self._lock = threading.Lock()
        self._hilo: Optional[threading.Thread] = None

    @property
    def cfg(self) -> Dict[str, Any]:
        return self.archivos.panel

    # ================================================================== API pública
    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, name="maquina", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._fin.set()
        self._detener_ciclo.set()
        if self._hilo:
            self._hilo.join(timeout=3.0)

    def _encolar(self, orden: Dict[str, Any], automatico: bool = False,
                 una_vez: bool = False) -> None:
        with self._lock:
            if self.estado in ("PARADO", "ERROR") or self.brazo.detenido:
                raise Ocupado("pulse Rearmar primero")
            if self.ocupado:
                raise Ocupado("el brazo está ocupado (%s)" % ESTADOS[self.estado].lower())
            self.ocupado = True
            self.automatico, self.una_vez = automatico, una_vez
            self._detener_ciclo.clear()
            self._liberar.clear()
            self._ordenes.put(orden)

    def automatizar(self, seleccion: Dict[str, Any]) -> None:
        faltan = self.faltantes(seleccion)
        if faltan:
            raise AvisoCiclo("no se puede automatizar: " + "; ".join(faltan))
        self._encolar({"tipo": "ciclos", "sel": seleccion, "una_vez": False}, automatico=True)

    def manual(self, seleccion: Dict[str, Any]) -> None:
        faltan = self.faltantes(seleccion)
        if faltan:
            raise AvisoCiclo("no se puede ejecutar: " + "; ".join(faltan))
        self._encolar({"tipo": "ciclos", "sel": seleccion, "una_vez": True}, una_vez=True)

    def detener_automatico(self) -> str:
        if not self.ocupado:
            return "no había nada en curso"
        self._detener_ciclo.set()
        if self.estado in ("RECOGIENDO", "EJECUTANDO_ACCION", "MANTENIENDO"):
            return "se detendrá al terminar la acción en curso (para cortar ya, use PARAR)"
        return "detenido"

    def utilidad(self, tipo: str, datos: Dict[str, Any]) -> None:
        if tipo not in ("ir_pose", "pinza", "torque", "guardar_pose", "calibrar_camara",
                        "mover_joint", "mover_angulos"):
            raise ErrorConfig("orden desconocida: %s" % tipo)
        if tipo in ("mover_joint", "mover_angulos"):
            datos = self._validar_ajuste(tipo, datos)
        if tipo == "ir_pose":
            nombre = datos.get("nombre")
            if nombre not in REFERENCIAS and nombre not in POSES and nombre != "home":
                raise ErrorConfig("pose desconocida: %r" % nombre)
        if tipo == "guardar_pose" and datos.get("nombre") not in POSES:
            raise ErrorConfig("pose desconocida: %r" % datos.get("nombre"))
        self._encolar(dict(datos, tipo=tipo))

    def _validar_ajuste(self, tipo: str, datos: Dict[str, Any]) -> Dict[str, Any]:
        """Revisa las órdenes de "Ajuste de joints" antes de encolarlas."""
        if not self.brazo.torque:
            raise ErrorConfig("el torque está suelto: pulse 'Bloquear torque' antes de mover")
        if tipo == "mover_angulos":
            angulos = datos.get("angulos")
            if not (isinstance(angulos, list) and len(angulos) == 6):
                raise ErrorConfig("se necesitan 6 ángulos")
            try:
                angulos = [float(a) for a in angulos]
            except (TypeError, ValueError):
                raise ErrorConfig("ángulos inválidos") from None
            for i, a in enumerate(angulos):
                self._dentro_limite(i, a)
            return {"angulos": angulos}
        try:
            joint = int(datos.get("joint"))
        except (TypeError, ValueError):
            raise ErrorConfig("joint inválido") from None
        if joint not in range(1, 7):
            raise ErrorConfig("el joint debe ser 1 a 6")
        if "delta" in datos:
            try:
                delta = float(datos["delta"])
            except (TypeError, ValueError):
                raise ErrorConfig("paso inválido") from None
            if not 0 < abs(delta) <= PASO_MAX_JOINT:
                raise ErrorConfig("el paso debe estar entre 0 y %.0f°" % PASO_MAX_JOINT)
            return {"joint": joint, "delta": delta}
        try:
            angulo = float(datos.get("angulo"))
        except (TypeError, ValueError):
            raise ErrorConfig("ángulo inválido") from None
        self._dentro_limite(joint - 1, angulo)
        return {"joint": joint, "angulo": angulo}

    @staticmethod
    def _dentro_limite(i: int, angulo: float) -> None:
        lo, hi = LIMITES_ARTICULARES[i]
        if not (math.isfinite(angulo) and lo <= angulo <= hi):
            raise ErrorConfig("J%d = %.1f° fuera del límite [%.0f, %.0f]" % (i + 1, angulo, lo, hi))

    def parar(self) -> None:
        self._detener_ciclo.set()
        self.brazo.parar()
        self.automatico = False
        self._fijar("PARADO", "parada de emergencia")
        self.registro.aviso("PARAR pulsado: el brazo se detuvo. La pinza no se abre sola.")

    def rearmar(self) -> str:
        limite = time.monotonic() + 3.0
        while self.ocupado and time.monotonic() < limite:
            time.sleep(0.05)
        if self.ocupado:
            return "el brazo aún está terminando una orden: intente de nuevo"
        self.brazo.rearmar()
        self.error = ""
        self._detener_ciclo.clear()
        self._fijar("INACTIVO")
        self.registro.info("Rearmado")
        return "rearmado"

    def liberar(self) -> None:
        self._liberar.set()

    def faltantes(self, sel: Dict[str, Any]) -> List[str]:
        """Lo que falta para poder ejecutar la selección (lista vacía = listo)."""
        f: List[str] = []
        if not self.brazo.conectado:
            f.append("brazo desconectado")
        elif not self.brazo.torque:
            f.append("torque suelto (pulse Bloquear torque)")
        if not self.camara.conectada:
            f.append("la cámara no envía imagen")
        accion = sel["accion"]
        necesarias = ["observacion"]
        if accion != "nada":
            necesarias.append("carro_agarre")
        guarda = accion in ("guardar", "cambiar") or (
            accion == "mantener" and self.cfg["acciones"]["tras_mantener"] in ("almacen", "esperar"))
        if guarda:
            necesarias.append("almacen_primero")
            if int(self.cfg["almacen"]["capacidad"]) > 1:
                necesarias.append("almacen_ultimo")
        if accion == "cambiar":
            necesarias.append("reposicion_primero")
            if int(self.cfg["reposicion"]["cantidad"]) > 1:
                necesarias.append("reposicion_ultimo")
        if accion == "mantener":
            necesarias.append("punto_elevado")
        for nombre in necesarias:
            pose = self.archivos.pose(nombre)
            if not pose or not pose.get("angulos") or not pose.get("coords"):
                f.append("enseñar la pose '%s'" % nombre)
        if sel["modo"] == "seguimiento" and self._calibracion() is None:
            f.append("calibrar la cámara (el modo seguimiento la necesita)")
        if guarda and self.stock.contar(sel["estacion"]) >= self.stock.capacidad:
            f.append("almacén de la estación %d lleno" % sel["estacion"])
        if accion == "cambiar" and self.stock.resumen()["reposicion_restantes"] <= 0:
            f.append("no quedan cubos de reposición")
        return f

    def publico(self) -> Dict[str, Any]:
        return {"estado": self.estado, "descripcion": ESTADOS.get(self.estado, ""),
                "detalle": self.detalle, "error": self.error, "automatico": self.automatico,
                "una_vez": self.una_vez, "ocupado": self.ocupado,
                "margen_restante": None if self.margen_restante is None
                else round(self.margen_restante, 2),
                "margen_total": float(self.cfg["freno"]["margen_s"]),
                "quieto": self.quieto,
                "delta_mm": None if self.delta_mm is None
                else [round(self.delta_mm[0], 1), round(self.delta_mm[1], 1)],
                "esperando_liberar": self.esperando_liberar, "ciclos": self.ciclos,
                "seleccion_activa": self.seleccion_activa}

    def superposicion(self) -> Dict[str, Any]:
        """Datos que se dibujan sobre el video."""
        calib = self._calibracion()
        referencia = None
        if calib:
            try:
                referencia = pixel_esperado((0.0, 0.0), calib["c_ref"], calib["J"], self._s)
            except (ValueError, TypeError):
                referencia = None
        texto = ROTULO_VIDEO.get(self.estado, self.estado) + (
            ": " + self.detalle if self.detalle else "")
        return {"estado": texto[:80], "margen_restante": self.margen_restante,
                "margen_total": float(self.cfg["freno"]["margen_s"]),
                "referencia": referencia, "quieto": self.quieto, "delta_mm": self.delta_mm}

    # ================================================================== hilo
    def _fijar(self, estado: str, detalle: str = "") -> None:
        if estado != self.estado or detalle != self.detalle:
            self.estado, self.detalle = estado, detalle

    def _calibracion(self) -> Optional[Dict[str, Any]]:
        c = self.archivos.calibracion
        try:
            J = (tuple(c["J"][0]), tuple(c["J"][1]))
            ok, _ = validar(J)
            return {"c_ref": tuple(c["c_ref"]), "J": J} if ok else None
        except (KeyError, TypeError, IndexError, ValueError):
            return None

    def _bucle(self) -> None:
        while not self._fin.is_set():
            try:
                orden = self._ordenes.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self._atender(orden)
                self._fijar("PARADO" if self.brazo.detenido else "INACTIVO")
            except Cancelado as error:
                self._fijar("PARADO", str(error))
            except (AvisoCiclo, AlmacenLleno, SinReposicion, ErrorConfig) as error:
                self.registro.aviso(str(error))
                self._fijar("INACTIVO", str(error)[:70])
            except Exception as error:  # ErrorBrazo, PinzaVacia, FaltaPose y cualquier otra
                self.error = str(error)
                self.registro.error("%s: %s" % (type(error).__name__, error))
                try:
                    self.brazo.parar()   # detiene el movimiento; la pinza NO se abre
                except Exception:
                    pass
                self._fijar("ERROR", str(error)[:70])
            finally:
                self.automatico = False
                self.una_vez = False
                self.ocupado = False
                self.margen_restante = None
                self.quieto = False
                self.esperando_liberar = False

    def _atender(self, orden: Dict[str, Any]) -> None:
        tipo = orden["tipo"]
        if tipo == "ciclos":
            self._ciclos(orden["sel"], orden["una_vez"])
        elif tipo == "ir_pose":
            self._fijar("MOVIMIENTO_MANUAL", "ir a " + orden["nombre"])
            self.ops.ir_a(orden["nombre"])
            self.registro.info("En la pose %s" % orden["nombre"])
        elif tipo == "pinza":
            self._fijar("MOVIMIENTO_MANUAL", "pinza")
            valor = self.ops.abrir_pinza() if orden.get("abrir") else self.ops.cerrar_pinza()
            self.registro.info("Pinza %s (lectura %s)" % ("abierta" if orden.get("abrir")
                                                          else "cerrada", valor))
        elif tipo == "torque":
            if orden.get("activo"):
                self.brazo.bloquear_torque()
                self.registro.info("Torque bloqueado: el brazo se sostiene solo")
            else:
                self.brazo.soltar_torque()
                self.registro.aviso("Torque suelto: sostenga el brazo, puede caer por su peso")
        elif tipo == "guardar_pose":
            angulos = self.brazo.leer_angulos(intentos=5)
            coords = self.brazo.leer_coords(intentos=5)
            self.archivos.guardar_pose(orden["nombre"], angulos, coords)
            if orden["nombre"] in ("observacion", "carro_agarre") and self.archivos.calibracion:
                self.archivos.borrar_calibracion()
                self.registro.aviso("Se borró la calibración de la cámara: vuelva a calibrar")
            self.registro.info("Pose '%s' guardada: %s" % (orden["nombre"],
                                                           [round(c) for c in coords[:3]]))
        elif tipo == "calibrar_camara":
            self._calibrar_camara()
        elif tipo in ("mover_joint", "mover_angulos"):
            self._ajustar_joints(orden)

    def _ajustar_joints(self, orden: Dict[str, Any]) -> None:
        """Ajuste de joints. Una sola articulación va por send_angle, así que las otras cinco
        no reciben ninguna orden y se quedan exactamente donde están."""
        if orden["tipo"] == "mover_angulos":
            destino = list(orden["angulos"])
            texto = "ángulos %s" % [round(a, 1) for a in destino]
            self._fijar("MOVIMIENTO_MANUAL", texto)
            llegada = self.brazo.mover_angulos(destino)
        else:
            joint = orden["joint"]
            if "delta" in orden:
                actuales = self.brazo.leer_angulos(intentos=4)
                if actuales is None:
                    raise ErrorBrazo("no se pudo leer la pose actual del brazo")
                angulo = actuales[joint - 1] + orden["delta"]
                self._dentro_limite(joint - 1, angulo)  # ErrorConfig: aviso, sin mover el brazo
            else:
                angulo = orden["angulo"]
            texto = "J%d a %.1f°" % (joint, angulo)
            self._fijar("MOVIMIENTO_MANUAL", texto)
            llegada = self.brazo.mover_joint(joint, angulo)
        self.registro.info("Ajuste de joints: %s" % texto +
                           (" (lectura %s)" % [round(a, 1) for a in llegada] if llegada else ""))

    # ================================================================== ciclo
    def _ciclos(self, sel: Dict[str, Any], una_vez: bool) -> None:
        self.seleccion_activa = sel
        self.vision.fijar_color(sel["color"])
        self.registro.info("Inicio %s: estación %d (%s), %s, %s" % (
            "MANUAL (una vez)" if una_vez else "AUTOMÁTICO", sel["estacion"], sel["color"],
            ACCIONES[sel["accion"]].lower(), MODOS[sel["modo"]].lower()))
        while True:
            self._ir_observacion(sel)
            objetivo = self._esperar_frenado(sel, una_vez)
            if objetivo is None:
                self.registro.info("Automático detenido")
                return
            self._ejecutar_accion(sel, objetivo)
            self._ir_observacion(sel)
            if una_vez or self._detener_ciclo.is_set():
                return
            if not self._esperar_salida():
                self.registro.info("Automático detenido")
                return

    def _ir_observacion(self, sel: Dict[str, Any]) -> None:
        self._fijar("PREPARANDO")
        self.ops.ir_a("observacion")
        self._s = [0.0, 0.0]
        self._t_asentado = time.monotonic()
        if sel["modo"] == "seguimiento":
            coords = self.brazo.leer_coords(intentos=5)
            if coords is None:
                raise ErrorBrazo("no se pudo leer la posición de observación")
            self._obs_coords = coords

    def _deteccion_nueva(self, n_visto: int, desde: float):
        det = self.vision.ultima()
        if det is None or det.n == n_visto or det.t < desde:
            return None
        return det

    def _esperar_frenado(self, sel: Dict[str, Any], una_vez: bool) -> Optional[Dict[str, Any]]:
        f, seg = self.cfg["freno"], self.cfg["seguimiento"]
        calib = self._calibracion()
        seguimiento = sel["modo"] == "seguimiento"
        if seguimiento and calib is None:
            raise AvisoCiclo("el modo seguimiento necesita la cámara calibrada")
        quietud = DetectorQuietud(float(f["ventana_s"]),
                                  float(f["umbral_mm"] if calib else f["umbral_px"]),
                                  float(f["hueco_max_s"]))
        llegada = DetectorLlegada(float(f["llegada_mm"] if calib else f["llegada_px"]))
        exigir_llegada = bool(f["exigir_llegada"]) and not una_vez
        asentar = float(seg["asentar_s"] if seguimiento else f["asentar_s"])
        margen = float(f["margen_s"])
        t_inicio = time.monotonic()
        t_mov = self._t_asentado
        t_margen: Optional[float] = None
        t_visto: Optional[float] = None
        n_visto = -1
        avisado = False
        self.delta_mm, self.quieto, self.margen_restante = None, False, None
        self._fijar("ESPERANDO_CARRO")

        def reiniciar_margen(motivo: str = "") -> None:
            nonlocal t_margen
            if t_margen is not None and motivo:
                self.registro.aviso(motivo)
            t_margen, self.margen_restante, self.quieto = None, None, False

        while True:
            if self._detener_ciclo.is_set():
                return None
            self.brazo.comprobar()
            ahora = time.monotonic()
            if una_vez and t_margen is None and ahora - t_inicio > float(f["espera_manual_s"]):
                raise AvisoCiclo("no apareció un cubo %s quieto en %.0f s"
                                 % (sel["color"], float(f["espera_manual_s"])))
            det = self._deteccion_nueva(n_visto, t_mov + asentar)
            if det is None:
                time.sleep(0.02)
                continue
            n_visto = det.n
            if not det.encontrado:
                if t_visto is None or det.t - t_visto > float(f["hueco_max_s"]):
                    quietud.reiniciar()
                    llegada.reiniciar()
                    reiniciar_margen("El cubo desapareció durante el margen: se reinicia")
                    self.delta_mm = None
                    self._fijar("ESPERANDO_CARRO")
                continue
            t_visto = det.t
            if calib:
                punto = desplazamiento_cubo(det.centro, calib["c_ref"], calib["J"], self._s)
                self.delta_mm = punto
            else:
                punto = det.centro
            llegada.agregar(punto)

            if seguimiento:
                ex, ey = punto[0] - self._s[0], punto[1] - self._s[1]
                if math.hypot(ex, ey) > float(seg["banda_muerta_mm"]):
                    nuevo = self._paso_seguimiento(ex, ey, seg)
                    if nuevo is not None:
                        obs = self._obs_coords
                        self.brazo.enviar_coords([obs[0] + nuevo[0], obs[1] + nuevo[1]] + obs[2:],
                                                 int(seg["velocidad"]), z_minimo=self.ops.z_minimo())
                        self._s = nuevo
                        t_mov = time.monotonic()
                        quietud.reiniciar()
                        reiniciar_margen("El cubo se movió durante el margen: se reinicia")
                        self._fijar("SIGUIENDO")
                        continue

            quietud.agregar(det.t, punto)
            if exigir_llegada and not llegada.llego:
                if not avisado:
                    self.registro.aviso("Hay un cubo quieto que no se vio llegar: se ignora. Si el "
                                        "carro ya estaba frenado, use Manual; si es la fila de "
                                        "reposición, ajuste la ROI")
                    avisado = True
                self._fijar("ESPERANDO_CARRO", "cubo quieto que no se vio llegar: se ignora")
                continue
            if quietud.quieto(det.t):
                self.quieto = True
                if t_margen is None:
                    t_margen = ahora
                    self.registro.info("Carro frenado: margen de %.1f s antes de bajar" % margen)
                restante = margen - (ahora - t_margen)
                self.margen_restante = max(0.0, restante)
                self._fijar("MARGEN_SEGURIDAD", "%.1f s" % max(0.0, restante))
                if restante <= 0:
                    self.margen_restante = None
                    return {"punto": quietud.media(), "calibrada": calib is not None,
                            "pixel": det.centro, "s": tuple(self._s)}
            else:
                reiniciar_margen("El carro se movió durante el margen: se reinicia la espera")
                self._fijar("SIGUIENDO" if seguimiento else "CARRO_EN_MOVIMIENTO")

    def _paso_seguimiento(self, ex: float, ey: float, seg: Dict[str, Any]) -> Optional[List[float]]:
        dx, dy = float(seg["ganancia"]) * ex, float(seg["ganancia"]) * ey
        largo = math.hypot(dx, dy)
        paso_max = float(seg["paso_max_mm"])
        if largo > paso_max:
            dx, dy = dx * paso_max / largo, dy * paso_max / largo
        sx, sy = self._s[0] + dx, self._s[1] + dy
        radio, zona = math.hypot(sx, sy), float(seg["zona_mm"])
        if radio > zona:
            sx, sy = sx * zona / radio, sy * zona / radio
        if math.hypot(sx - self._s[0], sy - self._s[1]) < 1.0:
            return None                     # en el borde de la zona de seguimiento
        return [sx, sy]

    def _ejecutar_accion(self, sel: Dict[str, Any], objetivo: Dict[str, Any]) -> None:
        a = self.cfg["acciones"]
        accion, estacion = sel["accion"], sel["estacion"]
        t0 = time.monotonic()
        delta = objetivo["punto"] if objetivo["calibrada"] else (0.0, 0.0)
        fila = {"estacion": estacion, "color": sel["color"], "accion": accion,
                "modo": sel["modo"], "delta_x_mm": round(delta[0], 1),
                "delta_y_mm": round(delta[1], 1)}

        def cerrar(ok: bool, detalle: str) -> None:
            self.ciclos += 1
            self.registro.ciclo(dict(fila, ok=ok, duracion_s=round(time.monotonic() - t0, 1),
                                     stock_estacion=self.stock.contar(estacion), detalle=detalle))

        if accion == "nada":
            self.registro.info("Acción configurada: no hacer nada")
            cerrar(True, "sin acción")
            return
        if math.hypot(delta[0], delta[1]) > float(a["max_correccion_mm"]):
            texto = ("El carro frenó a %.0f mm del punto enseñado (máximo %.0f): no se recoge"
                     % (math.hypot(delta[0], delta[1]), float(a["max_correccion_mm"])))
            self.registro.aviso(texto)
            cerrar(False, texto)
            return
        # Antes de agarrar: que haya dónde dejar el cubo.
        guarda = accion in ("guardar", "cambiar") or (
            accion == "mantener" and a["tras_mantener"] in ("almacen", "esperar"))
        if guarda:
            self.stock.siguiente_hueco(estacion)
        if accion == "cambiar":
            self.stock.siguiente_reposicion()

        agarre = self.ops.punto_agarre(delta)
        self._fijar("RECOGIENDO", "corrección (%+.0f, %+.0f) mm" % (delta[0], delta[1]))
        self.registro.info("Recogiendo el cubo (corrección %+.0f, %+.0f mm)" % delta)
        self.ops.tomar(agarre, "el carro")

        if accion == "guardar":
            self._guardar(estacion)
        elif accion == "cambiar":
            self._guardar(estacion)
            i = self.stock.siguiente_reposicion()
            self._fijar("EJECUTANDO_ACCION", "tomando el cubo de reposición %d" % (i + 1))
            self.ops.ir_a("observacion")
            self.ops.tomar(self.ops.hueco("reposicion", i), "la reposición %d" % (i + 1))
            restantes = self.stock.registrar_reposicion_usada()
            self._fijar("EJECUTANDO_ACCION", "dejando el cubo nuevo en el carro")
            self.ops.ir_a("observacion")
            self.ops.dejar(agarre, "el carro")
            self.registro.info("Cubo cambiado por uno %s (quedan %d en la fila)"
                               % (self.stock.color_reposicion, restantes))
        elif accion == "mantener":
            self._fijar("EJECUTANDO_ACCION", "subiendo al punto elevado")
            self.ops.ir_a("punto_elevado")
            self._mantener(a)
            if a["tras_mantener"] in ("almacen", "esperar"):
                self._guardar(estacion)
            else:
                self._fijar("EJECUTANDO_ACCION", "devolviendo el cubo al carro")
                self.ops.ir_a("observacion")
                self.ops.dejar(agarre, "el carro")
        cerrar(True, ACCIONES[accion])
        self.registro.info("Ciclo terminado en %.1f s" % (time.monotonic() - t0))

    def _mantener(self, a: Dict[str, Any]) -> None:
        if a["tras_mantener"] == "esperar":
            self.esperando_liberar = True
            self._fijar("MANTENIENDO", "pulse Liberar para guardarlo")
            self.registro.info("Manteniendo el cubo: pulse Liberar para guardarlo")
            while not self._liberar.wait(0.1):
                self.brazo.comprobar()
            self.esperando_liberar = False
            return
        segundos = float(a["mantener_s"])
        self._fijar("MANTENIENDO", "%.0f s" % segundos)
        self.registro.info("Manteniendo el cubo %.0f s en el punto elevado" % segundos)
        self.brazo.esperar(segundos)

    def _guardar(self, estacion: int) -> int:
        i = self.stock.siguiente_hueco(estacion)
        self._fijar("EJECUTANDO_ACCION", "guardando en el hueco %d del almacén" % (i + 1))
        self.ops.ir_a("observacion")
        self.ops.dejar(self.ops.hueco("almacen", i), "el almacén %d" % (i + 1))
        n = self.stock.registrar_guardado(estacion)
        self.registro.info("Cubo guardado: stock de la estación %d = %d/%d"
                           % (estacion, n, self.stock.capacidad))
        return n

    def _esperar_salida(self) -> bool:
        f = self.cfg["freno"]
        self._fijar("ESPERANDO_SALIDA")
        t_libre: Optional[float] = None
        n_visto = -1
        while True:
            if self._detener_ciclo.is_set():
                return False
            self.brazo.comprobar()
            det = self._deteccion_nueva(n_visto, self._t_asentado + float(f["asentar_s"]))
            if det is None:
                time.sleep(0.02)
                continue
            n_visto = det.n
            if det.encontrado:
                t_libre = None
                continue
            t_libre = det.t if t_libre is None else t_libre
            if det.t - t_libre >= float(f["salida_s"]):
                self.registro.info("Zona libre: listo para el siguiente carro")
                return True

    # ================================================================== calibración
    def _centro_medio(self, color: str, muestras: int = 8, plazo: float = 6.0) -> Tuple[float, float]:
        self.brazo.esperar(0.2)
        desde = time.monotonic() + float(self.cfg["freno"]["asentar_s"])
        limite = time.monotonic() + plazo
        us, vs, n_visto = [], [], -1
        while len(us) < muestras:
            self.brazo.comprobar()
            if time.monotonic() > limite:
                raise AvisoCiclo("la cámara no ve el cubo %s: póngalo en el punto de agarre del "
                                 "carro y revise la ROI" % color)
            det = self._deteccion_nueva(n_visto, desde)
            if det is None:
                time.sleep(0.02)
                continue
            n_visto = det.n
            if det.encontrado:
                us.append(det.centro[0])
                vs.append(det.centro[1])
        return statistics.median(us), statistics.median(vs)

    def _calibrar_camara(self) -> None:
        # El color que se está viendo en el video, no el de config/seleccion.json. Ese archivo
        # solo se escribe al pulsar Automatizar o Manual, así que elegir rojo en la web y
        # darle a Calibrar seguía midiendo el verde guardado: la cámara no encontraba el cubo.
        color = self.vision.color or self.archivos.seleccion["color"]
        self.vision.fijar_color(color)
        for nombre in ("observacion", "carro_agarre"):
            self.ops.pose(nombre, "coords")
        cal = self.cfg["calibracion_camara"]
        modo = str(cal.get("modo", "cartesiano"))
        self._fijar("CALIBRANDO", "yendo a observación")
        self.ops.ir_a("observacion")
        obs = self.brazo.leer_coords(intentos=5)
        if obs is None:
            raise ErrorBrazo("no se pudo leer la posición de observación")
        self._fijar("CALIBRANDO", "midiendo el punto de referencia")
        c0 = self._centro_medio(color)
        if modo == "muneca":
            J, detalle = self._calibrar_muneca(color, c0, obs, cal)
        else:
            J, detalle = self._calibrar_cartesiano(color, c0, obs, cal)
        ok, texto = validar(J)
        if not ok:
            raise AvisoCiclo("calibración rechazada: " + texto)
        self.archivos.guardar_calibracion({
            "c_ref": [round(c0[0], 2), round(c0[1], 2)],
            "J": [[round(J[0][0], 4), round(J[0][1], 4)], [round(J[1][0], 4), round(J[1][1], 4)]],
            "paso_mm": float(cal.get("paso_mm", 20.0)), "color": color, "obs_coords": obs,
            "modo": modo, "detalle": detalle,
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.registro.info("Cámara calibrada (%s, %s). Referencia en el píxel (%.0f, %.0f)"
                           % (texto, detalle, c0[0], c0[1]))

    def _calibrar_cartesiano(self, color, c0, obs, cal):
        """Mueve la cámara en X y en Y. Divide por el recorrido MEDIDO, no por el pedido: el
        brazo se queda varios mm corto y dividir por el paso pedido falseaba la escala.

        El paso va HACIA la base. Alejarse queda fuera de alcance cuando la pose de
        observación ya está estirada sobre el carro: el movimiento vence el plazo y corta la
        calibración entera. Si ese sentido tampoco sale, se prueba el contrario.

        La llegada se exige con una tolerancia propia y holgada (calibracion_camara.
        tolerancia_mm). Quedarse corto no estropea nada, porque lo que divide es el recorrido
        medido; en cambio la tolerancia de brazo.tolerancia_mm debe seguir siendo estricta,
        que es la que decide si la pinza cae sobre el cubo.
        """
        paso = float(cal.get("paso_mm", 20.0))
        tol = float(cal.get("tolerancia_mm", 25.0))
        velocidad = int(self.cfg["brazo"]["velocidad_aproximacion"])
        medidos, pixeles = [], []
        for eje in (0, 1):
            hacia_base = -1.0 if obs[eje] > 0 else 1.0
            real = pix = None
            for signo in (hacia_base, -hacia_base):
                destino = list(obs)
                destino[eje] += signo * paso
                self._fijar("CALIBRANDO", "moviendo la cámara %+.0f mm en %s"
                            % (signo * paso, "XY"[eje]))
                try:
                    self.brazo.mover_coords(destino, velocidad, lineal=True, tolerancia_mm=tol)
                except ErrorBrazo as error:
                    self.registro.aviso("No alcanza %+.0f mm en %s (%s): pruebo el otro sentido"
                                        % (signo * paso, "XY"[eje], error))
                    self.brazo.mover_coords(obs, velocidad, lineal=True, tolerancia_mm=tol)
                    continue
                real = self.brazo.leer_coords(intentos=5)
                pix = self._centro_medio(color)
                self.brazo.mover_coords(obs, velocidad, lineal=True, tolerancia_mm=tol)
                break
            if real is None or pix is None:
                raise AvisoCiclo(
                    "calibración rechazada: el brazo no pudo moverse %.0f mm en %s en ningún "
                    "sentido, así que la pose de observación está al límite de su alcance. "
                    "Acerque el carro a la base y vuelva a enseñar observación, o baje "
                    "calibracion_camara.paso_mm" % (paso, "XY"[eje]))
            medidos.append((real[0] - obs[0], real[1] - obs[1]))
            pixeles.append((pix[0] - c0[0], pix[1] - c0[1]))
        self.ops.ir_a("observacion")
        self._exigir_recorrido(medidos, ("X", "Y"), 2.0)
        return (jacobiano_desde(medidos[0], medidos[1], pixeles[0], pixeles[1]),
                "cartesiano, recorrido real %s mm"
                % [[round(v, 1) for v in m] for m in medidos])

    def _calibrar_muneca(self, color, c0, obs, cal):
        """Igual, pero sin trasladar el brazo: ladea dos joints de la muñeca unos grados.

        Un ángulo va directo al servo, así que el movimiento sale mucho más fiel que una
        orden cartesiana, que es la que se quedaba corta y arruinaba la escala."""
        joints = [int(j) for j in cal.get("joints", [4, 5])]
        paso = float(cal.get("paso_grados", 8.0))
        velocidad = int(self.cfg["brazo"]["velocidad_aproximacion"])
        base = self.brazo.leer_angulos(intentos=5)
        if base is None:
            raise ErrorBrazo("no se pudo leer la pose de observación en ángulos")
        medidos, pixeles = [], []
        for joint in joints:
            if joint not in range(1, 7):
                raise ErrorConfig("calibracion_camara.joints debe listar joints de 1 a 6")
            objetivo = base[joint - 1] + paso
            self._dentro_limite(joint - 1, objetivo)
            self._fijar("CALIBRANDO", "ladeando J%d %+.1f°" % (joint, paso))
            self.brazo.mover_joint(joint, objetivo, velocidad)
            real = self.brazo.leer_coords(intentos=5)
            pix = self._centro_medio(color)
            self.brazo.mover_joint(joint, base[joint - 1], velocidad)
            if real is None:
                raise ErrorBrazo("no se pudo leer la posición con J%d ladeado" % joint)
            medidos.append((real[0] - obs[0], real[1] - obs[1]))
            pixeles.append((pix[0] - c0[0], pix[1] - c0[1]))
        self._exigir_recorrido(medidos, ["J%d" % j for j in joints], 2.0,
                               "Suba calibracion_camara.paso_grados o pruebe otro par en "
                               "calibracion_camara.joints (por ejemplo [1, 5]).")
        return (jacobiano_desde(medidos[0], medidos[1], pixeles[0], pixeles[1]),
                "muñeca J%d/J%d a %.1f°, recorrido real %s mm"
                % (joints[0], joints[1], paso, [[round(v, 1) for v in m] for m in medidos]))

    def _exigir_recorrido(self, medidos, nombres, minimo_mm, consejo=""):
        """Si la cámara apenas se movió, la escala sale de dividir por casi cero."""
        for (dx, dy), nombre in zip(medidos, nombres):
            recorrido = math.hypot(dx, dy)
            if recorrido < minimo_mm:
                raise AvisoCiclo("calibración rechazada: con %s la cámara se movió solo "
                                 "%.1f mm. %s" % (nombre, recorrido, consejo
                                                  or "Revise que el brazo se mueva."))
