"""Acceso al JetCobot por pymycobot: un solo objeto dueño del puerto serie.

Reúne lo que funcionó en Logística 2 (broker.py, clase BrazoSerial):
  * antes de abrir se comprueba que ningún otro proceso use /dev/ttyUSB0
    (notebooks, sync_plan_nx, otro panel);
  * comandos espaciados al menos 50 ms y plazo de lectura de 0,5 s (pymycobot 3.4.6);
  * lecturas validadas (6 números finitos) con reintentos;
  * llegada = cerca del destino y motor detenido dos veces seguidas, con un solo reenvío;
  * después de una falla la pinza NO se abre sola: puede tener el cubo.

Límites articulares de ctrl_joints.ipynb y cartesianos de ctrl_coords.ipynb.
"""

from __future__ import annotations

import inspect
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

LIMITES_ARTICULARES = ((-168.0, 168.0), (-135.0, 90.0), (-150.0, 150.0),
                       (-145.0, 145.0), (-165.0, 165.0), (-180.0, 180.0))
LIMITES_XYZ = ((-280.0, 280.0), (-280.0, 280.0), (-70.0, 419.0))
ESPACIO_ENTRE_COMANDOS_S = 0.05
# Si el controlador no baja is_moving (brazo estirado, apoyado o forzando), basta con haber
# estado dentro de tolerancia este tiempo para dar el movimiento por terminado.
CERCA_S = 1.5


class ErrorBrazo(Exception):
    """Falla de comunicación o de movimiento."""


class ErrorAlcance(ErrorBrazo):
    """El brazo no puede ponerse en ese punto: el controlador no ejecuta la orden o el brazo
    queda quieto lejos de él. Las operaciones lo usan para probar otra altura sin esperar."""


class Cancelado(Exception):
    """Se pulsó PARAR: no se envían más órdenes hasta Rearmar."""


def seis_validos(valor: Any) -> bool:
    return (isinstance(valor, (list, tuple)) and len(valor) == 6
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in valor)
            and not all(v == -1 for v in valor))


def diferencia_angular(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def procesos_que_usan(dispositivo: str) -> List[Tuple[int, str]]:
    """Procesos (pid, comando) que tienen abierto el dispositivo. Solo ve los del mismo usuario."""
    try:
        real = os.path.realpath(dispositivo)
    except OSError:
        return []
    encontrados = []
    propio = os.getpid()
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit() and int(p) != propio]
    except OSError:
        return []
    for pid in pids:
        carpeta = "/proc/%s/fd" % pid
        try:
            descriptores = os.listdir(carpeta)
        except OSError:
            continue
        for fd in descriptores:
            try:
                destino = os.readlink(os.path.join(carpeta, fd))
            except OSError:
                continue
            if destino in (dispositivo, real):
                try:
                    with open("/proc/%s/cmdline" % pid, "rb") as archivo:
                        comando = archivo.read().replace(b"\0", b" ").decode(errors="replace")
                except OSError:
                    comando = "?"
                encontrados.append((int(pid), comando.strip()[:140]))
                break
    return encontrados


def abrir_mycobot(puerto: str, baudios: int):
    """Abre el brazo como los notebooks (pymycobot.mycobot.MyCobot)."""
    try:
        from pymycobot.mycobot import MyCobot
    except ImportError:
        try:
            from pymycobot import MyCobot280 as MyCobot
        except ImportError as error:
            raise ErrorBrazo("falta pymycobot (en el Jetson ya viene instalado)") from error
    clase = MyCobot
    try:
        parametros = list(inspect.signature(MyCobot._read).parameters)
    except (AttributeError, TypeError, ValueError):
        parametros = []
    if parametros == ["self", "genre", "method", "command", "_class", "timeout"]:
        class MyCobotPlazo(MyCobot):
            # pymycobot 3.4.6: el analizador tiene un plazo propio; 0,5 s como en Logística 2.
            def _read(self, genre, method=None, command=None, _class=None, timeout=None):
                return super()._read(genre, method=method, command=command, _class=_class,
                                     timeout=0.5 if timeout is None else timeout)
        clase = MyCobotPlazo
    robot = clase(puerto, baudios, timeout=0.1)
    try:
        robot._serial_port.exclusive = True  # exclusividad POSIX, como en Logística 2
    except Exception:
        pass
    return robot


class BrazoJetCobot:
    """Envoltura segura para hilos. Todas las llamadas al robot pasan por `_llamar`."""

    def __init__(self, cfg: Dict[str, Any], robot=None, simulado: bool = False) -> None:
        self.cfg = cfg
        self.robot = robot
        self.simulado = simulado
        self.conectado = False
        self.error_conexion = ""
        self.torque = True
        self._lock = threading.RLock()
        self._ultimo_envio = 0.0
        self._cancelar = threading.Event()
        self._tele_lock = threading.Lock()
        self._tele: Dict[str, Any] = {"angulos": None, "coords": None, "pinza": None,
                                      "t_angulos": 0.0, "t_coords": 0.0, "t_pinza": 0.0}
        self._fin_tele = threading.Event()
        self._hilo_tele: Optional[threading.Thread] = None
        self._cerrojo = None

    # ------------------------------------------------------------------ conexión
    def conectar(self) -> None:
        with self._lock:
            if self.conectado:
                return
            try:
                if self.robot is None:
                    self._tomar_cerrojo()
                    puerto = self.cfg["puerto"]
                    if not os.path.exists(puerto):
                        raise ErrorBrazo("no existe %s: revise el cable USB del brazo" % puerto)
                    ocupado = procesos_que_usan(puerto)
                    if ocupado:
                        lista = "; ".join("pid %d: %s" % p for p in ocupado)
                        raise ErrorBrazo("%s ya está abierto por otro programa (%s). Cierre el "
                                         "kernel del notebook (Kernel > Shut Down Kernel) o el "
                                         "otro panel." % (puerto, lista))
                    self.robot = abrir_mycobot(puerto, int(self.cfg["baudios"]))
                    time.sleep(0.5)
                if self.leer_angulos(intentos=4) is None:
                    raise ErrorBrazo("el brazo no responde: revise que esté encendido y los "
                                     "baudios (1000000 en el JetCobot 03)")
                self.conectado = True
                self.error_conexion = ""
            except ErrorBrazo as error:
                self.error_conexion = str(error)
                if not self.simulado:
                    self._cerrar_robot()
                raise
            except Exception as error:
                self.error_conexion = "no se pudo abrir el brazo: %s" % error
                if not self.simulado:
                    self._cerrar_robot()
                raise ErrorBrazo(self.error_conexion) from error

    def _tomar_cerrojo(self) -> None:
        """Impide que se abran dos paneles a la vez en el mismo Jetson."""
        if self._cerrojo is not None:
            return
        import fcntl
        nombre = "/tmp/panel_granprix_%s.lock" % os.path.basename(self.cfg["puerto"])
        archivo = open(nombre, "a")
        try:
            fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            archivo.close()
            raise ErrorBrazo("ya hay otro panel abierto en este Jetson") from None
        self._cerrojo = archivo

    def _cerrar_robot(self) -> None:
        robot, self.robot = self.robot, None
        try:
            if robot is not None and hasattr(robot, "_serial_port"):
                robot._serial_port.close()
        except Exception:
            pass

    def cerrar(self) -> None:
        self._fin_tele.set()
        with self._lock:
            self.conectado = False
            if not self.simulado:
                self._cerrar_robot()
            if self._cerrojo is not None:
                try:
                    self._cerrojo.close()
                finally:
                    self._cerrojo = None

    # ------------------------------------------------------------------ bajo nivel
    def _llamar(self, nombre: str, *args, orden: bool = False):
        if self.robot is None:
            raise ErrorBrazo("brazo desconectado")
        with self._lock:
            if orden and self._cancelar.is_set():
                raise Cancelado("brazo detenido: pulse Rearmar")
            espera = ESPACIO_ENTRE_COMANDOS_S - (time.monotonic() - self._ultimo_envio)
            if espera > 0:
                time.sleep(espera)
            try:
                return getattr(self.robot, nombre)(*args)
            except Cancelado:
                raise
            except Exception as error:
                raise ErrorBrazo("%s falló: %s" % (nombre, error)) from error
            finally:
                self._ultimo_envio = time.monotonic()

    def comprobar(self) -> None:
        if self._cancelar.is_set():
            raise Cancelado("brazo detenido: pulse Rearmar")

    def esperar(self, segundos: float) -> None:
        """Pausa que se interrumpe con PARAR."""
        if self._cancelar.wait(max(0.0, segundos)):
            raise Cancelado("brazo detenido: pulse Rearmar")

    @property
    def detenido(self) -> bool:
        return self._cancelar.is_set()

    def _anotar(self, clave: str, valor) -> None:
        with self._tele_lock:
            self._tele[clave] = valor
            self._tele["t_" + clave] = time.monotonic()

    # ------------------------------------------------------------------ lecturas
    def leer_angulos(self, intentos: int = 3) -> Optional[List[float]]:
        for i in range(intentos):
            valor = self._llamar("get_angles")
            if seis_validos(valor):
                angulos = [float(v) for v in valor]
                self._anotar("angulos", angulos)
                return angulos
            if i < intentos - 1:
                time.sleep(0.1)
        return None

    def leer_coords(self, intentos: int = 3) -> Optional[List[float]]:
        for i in range(intentos):
            valor = self._llamar("get_coords")
            if seis_validos(valor):
                coords = [float(v) for v in valor]
                self._anotar("coords", coords)
                return coords
            if i < intentos - 1:
                time.sleep(0.1)
        return None

    def leer_pinza(self) -> Optional[int]:
        valor = self._llamar("get_gripper_value")
        if isinstance(valor, (int, float)) and 0 <= valor <= 100:
            self._anotar("pinza", int(valor))
            return int(valor)
        return None

    def moviendo(self) -> Optional[int]:
        valor = self._llamar("is_moving")
        return valor if valor in (0, 1) else None

    def telemetria(self) -> Dict[str, Any]:
        ahora = time.monotonic()
        with self._tele_lock:
            t = dict(self._tele)
        return {"angulos": t["angulos"], "coords": t["coords"], "pinza": t["pinza"],
                "edad_s": round(ahora - max(t["t_angulos"], t["t_coords"]), 2)
                if t["t_angulos"] else None}

    def iniciar_telemetria(self, periodo: float = 0.25) -> None:
        """Lee ángulos, coordenadas y pinza en segundo plano (si nadie lo hizo hace poco)."""
        def bucle() -> None:
            vuelta = 0
            while not self._fin_tele.wait(periodo):
                if not self.conectado:
                    continue
                try:
                    with self._tele_lock:
                        t_a, t_c = self._tele["t_angulos"], self._tele["t_coords"]
                    ahora = time.monotonic()
                    if ahora - t_a > periodo:
                        self.leer_angulos(intentos=1)
                    if ahora - t_c > periodo:
                        self.leer_coords(intentos=1)
                    if vuelta % 4 == 0:
                        self.leer_pinza()
                except ErrorBrazo:
                    pass
                vuelta += 1
        self._hilo_tele = threading.Thread(target=bucle, name="telemetria", daemon=True)
        self._hilo_tele.start()

    # ------------------------------------------------------------------ validación
    def validar_angulos(self, angulos: Sequence[float]) -> List[float]:
        if not seis_validos(angulos):
            raise ErrorBrazo("se necesitan 6 ángulos válidos")
        for i, (valor, (lo, hi)) in enumerate(zip(angulos, LIMITES_ARTICULARES)):
            if not lo <= valor <= hi:
                raise ErrorBrazo("J%d = %.1f° fuera del límite [%.0f, %.0f]" % (i + 1, valor, lo, hi))
        return [float(v) for v in angulos]

    def validar_coords(self, coords: Sequence[float], z_minimo: Optional[float] = None
                       ) -> List[float]:
        if not seis_validos(coords):
            raise ErrorBrazo("se necesitan 6 coordenadas válidas")
        for eje, valor, (lo, hi) in zip("xyz", coords[:3], LIMITES_XYZ):
            if not lo <= valor <= hi:
                raise ErrorBrazo("%s = %.0f mm fuera del límite [%.0f, %.0f]" % (eje, valor, lo, hi))
        piso = max(float(self.cfg["z_min_mm"]), z_minimo if z_minimo is not None else -1e9)
        if coords[2] < piso:
            raise ErrorBrazo("z = %.0f mm por debajo del mínimo seguro (%.0f mm)" % (coords[2], piso))
        return [float(v) for v in coords]

    def factor_velocidad(self) -> float:
        """Proporción del deslizador "Velocidad" del panel respecto de brazo.velocidad.
        Ej.: velocidad 35 y deslizador en 50 -> todo va 50/35 = 1,43 veces más rápido."""
        base = float(self.cfg["velocidad"])
        general = self.cfg.get("velocidad_general")
        if general is None or base <= 0:
            return 1.0
        return float(general) / base

    def _velocidad(self, velocidad: Optional[int], escalar: bool = True) -> int:
        v = float(velocidad if velocidad is not None else self.cfg["velocidad"])
        if escalar:
            v *= self.factor_velocidad()
        return max(1, min(int(round(v)), int(self.cfg["velocidad_max"])))

    def _exigir_torque(self) -> None:
        if not self.torque:
            raise ErrorBrazo("el torque está suelto: pulse 'Bloquear torque' antes de mover")

    # ------------------------------------------------------------------ movimientos
    def mover_angulos(self, angulos: Sequence[float], velocidad: Optional[int] = None,
                      tolerancia: Optional[float] = None, timeout: Optional[float] = None
                      ) -> List[float]:
        destino = self.validar_angulos(angulos)
        v = self._velocidad(velocidad)
        tol = float(tolerancia or self.cfg["tolerancia_grados"])
        plazo = float(timeout or self.cfg["timeout_movimiento_s"])
        self._exigir_torque()
        self._llamar("send_angles", destino, v, orden=True)
        limite = time.monotonic() + plazo
        ultimo_envio = time.monotonic()
        reenvios, estables, quieto_desde, actual = 0, 0, None, None
        cerca_desde = None
        self.esperar(0.1)
        while True:
            self.comprobar()
            lectura = self.leer_angulos(intentos=1)
            moviendo = self.moviendo()
            if lectura is not None:
                actual = lectura
                error = max(diferencia_angular(a, b) for a, b in zip(actual, destino))
                ahora = time.monotonic()
                if error <= tol:
                    cerca_desde = cerca_desde or ahora
                    if moviendo == 0:
                        estables += 1
                    if estables >= 2 or ahora - cerca_desde >= CERCA_S:
                        return actual
                else:
                    estables, cerca_desde = 0, None
                # Logística 2: un solo reenvío si quedó quieto cerca pero fuera de tolerancia.
                if moviendo == 0 and tol < error <= max(2 * tol, 3.0) and reenvios < 1:
                    quieto_desde = quieto_desde or ahora
                    if ahora - quieto_desde >= 0.5 and ahora - ultimo_envio >= 1.0:
                        self._llamar("send_angles", destino, v, orden=True)
                        reenvios, ultimo_envio, quieto_desde = reenvios + 1, ahora, None
                else:
                    quieto_desde = None
            if time.monotonic() > limite:
                raise ErrorBrazo("no llegó a %s en %.0f s (última lectura %s)"
                                 % ([round(a, 1) for a in destino], plazo,
                                    [round(a, 1) for a in actual] if actual else None))
            self.esperar(0.1)

    def _compensar(self, destino: List[float], actual: List[float],
                   z_minimo: Optional[float]) -> List[float]:
        """Punto para un reenvío: el pedido MÁS lo que faltó (hasta `compensacion_max_mm`).

        Reenviar el mismo punto no sirve cuando el brazo queda siempre a unos mm del mismo
        lado (en el registro de las 15:43 quedó 11 mm por debajo, con X e Y casi exactos).
        Las lecturas son las mismas que se usaron al enseñar las poses, así que pedir el punto
        corrido en lo que faltó hace que la LECTURA caiga en el punto enseñado."""
        tope = float(self.cfg.get("compensacion_max_mm", 15.0))
        falta = [d - a for d, a in zip(destino[:3], actual[:3])]
        norma = math.sqrt(sum(f * f for f in falta))
        if norma < 1e-6:
            return list(destino)
        k = min(1.0, tope / norma)
        nuevo = [destino[i] + falta[i] * k for i in range(3)] + list(destino[3:])
        try:
            return self.validar_coords(nuevo, z_minimo)
        except ErrorBrazo:
            return list(destino)

    def mover_coords(self, coords: Sequence[float], velocidad: Optional[int] = None,
                     lineal: bool = False, z_minimo: Optional[float] = None,
                     tolerancia_mm: Optional[float] = None, timeout: Optional[float] = None,
                     tolerancia_quieto_mm: Optional[float] = None, precisa: bool = False
                     ) -> List[float]:
        """Mueve a un punto y espera la llegada.

        Llegada normal: a `tolerancia_mm` o menos y con el motor detenido dos lecturas seguidas.
        Además, si el brazo queda QUIETO (la lectura no cambia más de 1 mm en 0,6 s):
          * a `tolerancia_quieto_mm` o menos se da por llegado. En un punto de paso no importa
            quedar unos mm corto. Con `precisa=True` eso vale solo después de un reenvío;
          * más lejos se reenvía UNA vez pidiendo el punto más lo que faltó (`_compensar`) y,
            si sigue lejos, se avisa con ErrorAlcance a los 2 o 3 s, sin esperar el plazo."""
        destino = self.validar_coords(coords, z_minimo)
        v = self._velocidad(velocidad)
        tol = float(tolerancia_mm or self.cfg["tolerancia_mm"])
        tol_quieto = max(tol, float(tolerancia_quieto_mm)) if tolerancia_quieto_mm else tol
        limite_reenvio = max(2.0 * tol, 20.0, 2.0 * tol_quieto)
        plazo = float(timeout or min(15.0, self.cfg["timeout_movimiento_s"]))
        self._exigir_torque()
        inicio = self.leer_coords(intentos=2)
        self._llamar("send_coords", destino, v, 1 if lineal else 0, orden=True)
        t0 = ultimo_envio = time.monotonic()
        estables, actual, reenvios = 0, inicio, 0
        ref, ref_t = None, t0
        self.esperar(0.1)
        while True:
            self.comprobar()
            lectura = self.leer_coords(intentos=1)
            moviendo = self.moviendo()
            if lectura is not None:
                actual = lectura
                distancia = math.dist(actual[:3], destino[:3])
                ahora = time.monotonic()
                estables = estables + 1 if (distancia <= tol and moviendo == 0) else 0
                if estables >= 2:
                    return actual
                # Quieto = la lectura no cambió más de 1 mm en 0,6 s. No depende de is_moving,
                # que con el brazo estirado a veces no baja.
                if ref is None or math.dist(actual[:3], ref[:3]) > 1.0:
                    ref, ref_t = actual, ahora
                parado = ahora - ref_t >= 0.6 and ahora - ultimo_envio >= 0.8
                # Si el controlador no se movió nada en 2,5 s, el punto es inalcanzable.
                if (inicio is not None and ahora - t0 > 2.5 and moviendo == 0
                        and math.dist(actual[:3], inicio[:3]) < 2.0 and distancia > tol
                        and (not parado or distancia > tol_quieto)):
                    raise ErrorAlcance("el controlador no ejecutó el movimiento a %s "
                                       "(¿punto inalcanzable?)" % [round(c) for c in destino[:3]])
                if parado:
                    if distancia <= tol or (distancia <= tol_quieto
                                            and (reenvios >= 1 or not precisa)):
                        return actual
                    if reenvios < 1 and distancia <= limite_reenvio:
                        self._llamar("send_coords", self._compensar(destino, actual, z_minimo),
                                     v, 1 if lineal else 0, orden=True)
                        reenvios, ultimo_envio, ref = 1, ahora, None
                    elif (distancia > tol_quieto and ahora - ultimo_envio >= 1.5
                          and (reenvios >= 1 or ahora - t0 >= 2.5)):
                        raise ErrorAlcance("quedó quieto a %.0f mm de %s (última lectura %s): "
                                           "fuera de alcance o forzando contra algo"
                                           % (distancia, [round(c) for c in destino[:3]],
                                              [round(c) for c in actual[:3]]))
            if time.monotonic() - t0 > plazo:
                raise ErrorBrazo("no llegó a %s en %.0f s (última lectura %s)"
                                 % ([round(c) for c in destino[:3]], plazo,
                                    [round(c) for c in actual[:3]] if actual else None))
            self.esperar(0.1)

    def mover_joint(self, joint: int, angulo: float, velocidad: Optional[int] = None,
                    tolerancia: Optional[float] = None, timeout: Optional[float] = None
                    ) -> List[float]:
        """Mueve UNA articulación con send_angle; a las otras cinco no se les manda nada.

        Con send_angles habría que repetir la posición de las demás y, como la lectura nunca
        coincide con donde están de verdad (holgura y peso del brazo), todas se corregirían
        de golpe. Es el mismo send_angle que usa control_articular.py del equipo.
        """
        if joint not in range(1, 7):
            raise ErrorBrazo("el joint debe ser 1 a 6 (el brazo tiene 6 articulaciones)")
        i = joint - 1
        lo, hi = LIMITES_ARTICULARES[i]
        if not (isinstance(angulo, (int, float)) and math.isfinite(angulo) and lo <= angulo <= hi):
            raise ErrorBrazo("J%d = %s° fuera del límite [%.0f, %.0f]" % (joint, angulo, lo, hi))
        destino = float(angulo)
        v = self._velocidad(velocidad)
        tol = float(tolerancia or self.cfg["tolerancia_grados"])
        plazo = float(timeout or self.cfg["timeout_movimiento_s"])
        self._exigir_torque()
        inicio = self.leer_angulos(intentos=2)
        salto = diferencia_angular(inicio[i], destino) if inicio is not None else 0.0
        self._llamar("send_angle", joint, destino, v, orden=True)
        t_inicio = t_envio = time.monotonic()
        estables, reenvios, actual, cerca_desde = 0, 0, inicio, None
        self.esperar(0.1)
        while True:
            self.comprobar()
            lectura = self.leer_angulos(intentos=1)
            moviendo = self.moviendo()
            ahora = time.monotonic()
            if lectura is not None:
                actual = lectura
                error = diferencia_angular(actual[i], destino)
                # Un paso menor que la tolerancia (1° con tolerancia 3°) caía dentro de ella
                # desde el primer instante y se daba por llegado sin que el servo se moviera.
                # Por eso se exige, además, haberse despegado del punto de partida.
                arranco = (inicio is None or salto < 0.5
                           or diferencia_angular(actual[i], inicio[i]) >= min(0.5, 0.5 * salto))
                if error <= tol and arranco:
                    cerca_desde = cerca_desde or ahora
                    if moviendo == 0:
                        estables += 1
                    if estables >= 2 or ahora - cerca_desde >= CERCA_S:
                        return actual
                else:
                    estables, cerca_desde = 0, None
                if moviendo == 0 and error > tol and reenvios < 1 and ahora - t_envio >= 1.0:
                    self._llamar("send_angle", joint, destino, v, orden=True)
                    reenvios, t_envio = reenvios + 1, ahora
                elif (reenvios >= 1 and moviendo == 0 and ahora - t_envio > 2.5
                      and inicio is not None
                      and diferencia_angular(actual[i], inicio[i]) < 0.5):
                    raise ErrorBrazo("J%d no se movió: sigue en %.1f° y se le pidió %.1f°. "
                                     "Revise ese servo (cable, tope mecánico o pide un paso "
                                     "tan chico que no lo ejecuta)." % (joint, actual[i], destino))
            if ahora - t_inicio > plazo:
                raise ErrorBrazo("J%d no llegó a %.1f° en %.0f s (quedó en %s)"
                                 % (joint, destino, plazo,
                                    "%.1f°" % actual[i] if actual else "sin lectura"))
            self.esperar(0.1)

    def enviar_coords(self, coords: Sequence[float], velocidad: Optional[int] = None,
                      z_minimo: Optional[float] = None) -> None:
        """Sin esperar la llegada: lo usa el modo seguimiento."""
        destino = self.validar_coords(coords, z_minimo)
        self._exigir_torque()
        self._llamar("send_coords", destino, self._velocidad(velocidad), 0, orden=True)

    def pinza(self, valor: int, velocidad: Optional[int] = None) -> Optional[int]:
        """Mueve la pinza y espera a que termine. Devuelve la lectura final."""
        valor = int(max(0, min(100, valor)))
        self._llamar("set_gripper_value", valor, int(velocidad or self.cfg["velocidad_pinza"]),
                     orden=True)
        self.esperar(0.5)
        limite = time.monotonic() + float(self.cfg["timeout_pinza_s"])
        while True:
            estado = self._llamar("is_gripper_moving")
            if estado == 0:
                break
            if time.monotonic() > limite:
                raise ErrorBrazo("la pinza no terminó su movimiento")
            self.esperar(0.1)
        return self.leer_pinza()

    # ------------------------------------------------------------------ seguridad
    def parar(self) -> None:
        """PARAR: corta toda orden nueva y detiene el movimiento. No abre la pinza."""
        self._cancelar.set()
        if self.robot is None:
            return
        with self._lock:
            try:
                self.robot.stop()
            except Exception:
                pass
            self._ultimo_envio = time.monotonic()

    def rearmar(self) -> None:
        self._cancelar.clear()

    def soltar_torque(self) -> None:
        """El brazo queda libre para moverlo a mano. OJO: puede caer por su peso."""
        self._llamar("release_all_servos")
        self.torque = False

    def bloquear_torque(self) -> None:
        """Energiza el brazo fijando la pose en la que quedó (sin saltos)."""
        angulos = self.leer_angulos()           # 1. pose actual, con reintentos
        if angulos is None:
            raise ErrorBrazo("no se pudo leer la pose: el torque sigue suelto")
        self._llamar("power_on")                # 2. energizar los servos
        self.torque = True
        # 3. fijar esa misma pose como objetivo, a velocidad baja
        self._llamar("send_angles", angulos, self._velocidad(15, escalar=False), orden=True)