"""Une las piezas: brazo, cámara, visión, stock, máquina de estados y servidor web."""

from __future__ import annotations

import secrets
import time
from pathlib import Path
from typing import Any, Dict, Tuple

from . import VERSION
from .brazo import LIMITES_ARTICULARES, BrazoJetCobot, Cancelado, ErrorBrazo
from .camara import Camara
from .configuracion import (
    ACCIONES,
    COLORES,
    MODOS,
    POSES,
    Archivos,
    ErrorConfig,
    guardar_json,
    validar_seleccion,
)
from .maquina import AvisoCiclo, Maquina, Ocupado
from .operaciones import REFERENCIAS, Operaciones
from .registro import Registro
from .stock import Stock
from .vision import ProcesadorVision


def preparar_simulacion(carpeta: Path) -> None:
    """La primera vez en modo simulado crea poses y calibración que cuadran con el simulador."""
    from .simulador import C_REF, J_SIM, poses_simuladas
    carpeta.mkdir(parents=True, exist_ok=True)
    if not (carpeta / "poses.json").exists():
        guardar_json(carpeta / "poses.json", poses_simuladas())
    if not (carpeta / "calibracion.json").exists():
        guardar_json(carpeta / "calibracion.json", {
            "c_ref": list(C_REF), "J": [list(J_SIM[0]), list(J_SIM[1])], "paso_mm": 20.0,
            "color": "verde", "fecha": "simulador"})


class App:
    def __init__(self, carpeta_config: Path, simulado: bool = False,
                 escala_simulacion: float = 1.0, imprimir: bool = True) -> None:
        self.simulado = simulado
        if simulado:
            preparar_simulacion(carpeta_config)
        self.archivos = Archivos(carpeta_config)
        cfg = self.archivos.panel
        self.registro = Registro(carpeta_config.parent / "registros", imprimir=imprimir)
        self.token = str(cfg["servidor"].get("token") or secrets.token_hex(3))
        self.t_inicio = time.time()

        robot, fuente = None, None
        if simulado:
            from .simulador import Mundo, RobotSimulado
            self.mundo = Mundo(color_carro=self.archivos.seleccion["color"],
                               color_reposicion=cfg["reposicion"]["color"],
                               cantidad_reposicion=int(cfg["reposicion"]["cantidad"]),
                               escala=escala_simulacion)
            robot = RobotSimulado(self.mundo, escala=escala_simulacion)
            fuente = self.mundo.imagen
        self.brazo = BrazoJetCobot(cfg["brazo"], robot=robot, simulado=simulado)
        c = cfg["camara"]
        self.camara = Camara(int(c["indice"]), int(c["ancho"]), int(c["alto"]), fuente=fuente,
                             fps_simulado=float(c["fps_proceso"]))
        self.vision = ProcesadorVision(self.camara, cfg["vision"], c)
        self.stock = Stock(carpeta_config / "stock.json", int(cfg["almacen"]["capacidad"]),
                           int(cfg["reposicion"]["cantidad"]), cfg["reposicion"]["color"])
        self.ops = Operaciones(self.brazo, self.archivos)
        self.maquina = Maquina(self.brazo, self.camara, self.vision, self.ops, self.stock,
                               self.archivos, self.registro)
        self.vision.superposicion = self.maquina.superposicion
        self.vision.fijar_color(self.archivos.seleccion["color"])

    # ------------------------------------------------------------------ arranque
    def iniciar(self) -> None:
        self.camara.iniciar()
        self.vision.iniciar()
        self.maquina.iniciar()
        self.conectar_brazo()
        self.brazo.iniciar_telemetria()
        self.registro.info("Panel %s listo%s" % (VERSION, " (SIMULADO)" if self.simulado else ""))

    def conectar_brazo(self) -> Tuple[bool, str]:
        try:
            self.brazo.conectar()
            self.registro.info("Brazo simulado conectado" if self.simulado else
                               "Brazo conectado en %s" % self.archivos.panel["brazo"]["puerto"])
            return True, "brazo conectado"
        except ErrorBrazo as error:
            self.registro.error(str(error))
            return False, str(error)

    def detener(self) -> None:
        """Primero se detiene el brazo; después se cierran los hilos y el puerto."""
        try:
            if self.brazo.conectado:
                self.brazo.parar()
        finally:
            self.maquina.detener()
            self.vision.detener()
            self.camara.detener()
            self.brazo.cerrar()

    # ------------------------------------------------------------------ estado
    def estado(self, desde_evento: int = 0) -> Dict[str, Any]:
        sel = self.archivos.seleccion
        poses = {n: bool(self.archivos.pose(n) and self.archivos.pose(n).get("coords"))
                 for n in POSES}
        calib = self.archivos.calibracion
        return {
            "version": VERSION,
            "t": time.time(),
            "simulado": self.simulado,
            "brazo": dict(self.brazo.telemetria(), conectado=self.brazo.conectado,
                          torque=self.brazo.torque, detenido=self.brazo.detenido,
                          error=self.brazo.error_conexion),
            "camara": {"conectada": self.camara.conectada, "error": self.camara.error,
                       "fps": round(self.camara.fps, 1),
                       "vision_ms": round(self.vision.tiempo_ms, 1),
                       "color": self.vision.color},
            "maquina": self.maquina.publico(),
            "seleccion": sel,
            "faltantes": self.maquina.faltantes(sel),
            "stock": self.stock.resumen(),
            "poses": poses,
            "calibracion": {"lista": self.maquina._calibracion() is not None,
                            "fecha": calib.get("fecha"), "color": calib.get("color")},
            "roi": self.archivos.panel["vision"]["roi"],
            "velocidad": self.velocidades(),
            "realce": dict(self.archivos.panel["vision"].get("realce") or {}),
            "eventos": self.registro.eventos(desde_evento),
        }

    def velocidades(self) -> Dict[str, Any]:
        """Velocidad del deslizador y lo que resulta para cada tipo de movimiento."""
        b = self.archivos.panel["brazo"]
        seg = self.archivos.panel["seguimiento"]
        general = b.get("velocidad_general")
        return {"general": int(general) if general is not None else int(b["velocidad"]),
                "base": int(b["velocidad"]), "max": int(b["velocidad_max"]),
                "movimientos": self.brazo._velocidad(None),
                "aproximacion": self.brazo._velocidad(int(b["velocidad_aproximacion"])),
                "seguimiento": self.brazo._velocidad(int(seg["velocidad"])),
                "aproximacion_base": int(b["velocidad_aproximacion"]),
                "seguimiento_base": int(seg["velocidad"]),
                "pinza": int(b["velocidad_pinza"])}

    def opciones(self) -> Dict[str, Any]:
        """Lo que el panel necesita para dibujar los selectores."""
        cfg = self.archivos.panel
        return {"colores": list(COLORES), "acciones": ACCIONES, "modos": MODOS,
                "poses": POSES, "referencias": list(REFERENCIAS),
                "estaciones_por_defecto": cfg["estaciones"],
                "tras_mantener": cfg["acciones"]["tras_mantener"],
                "margen_s": cfg["freno"]["margen_s"], "simulado": self.simulado,
                "limites": [list(l) for l in LIMITES_ARTICULARES]}

    # ------------------------------------------------------------------ órdenes
    def orden(self, ruta: str, datos: Dict[str, Any]) -> Tuple[bool, str]:
        """Atiende un POST del panel. Devuelve (ok, mensaje)."""
        try:
            return True, self._orden(ruta, datos)
        except (AvisoCiclo, Ocupado, ErrorConfig, ErrorBrazo, Cancelado) as error:
            return False, str(error)

    def _orden(self, ruta: str, d: Dict[str, Any]) -> str:
        m = self.maquina
        if ruta == "parar":
            m.parar()
            return "brazo detenido"
        if ruta == "rearmar":
            return m.rearmar()
        if ruta == "automatizar":
            if not d.get("activar", True):
                return m.detener_automatico()
            sel = validar_seleccion(d, self.archivos.seleccion["colores"])
            m.automatizar(sel)
            self.archivos.guardar_seleccion(sel)        # el botón guarda la configuración
            self.vision.fijar_color(sel["color"])
            return "automático activado y configuración guardada"
        if ruta == "manual":
            sel = validar_seleccion(d, self.archivos.seleccion["colores"])
            m.manual(sel)
            self.vision.fijar_color(sel["color"])
            return "ejecutando una vez"
        if ruta == "vista":                              # cambia el color que se ve en el video
            color = d.get("color")
            if color not in COLORES:
                raise ErrorConfig("color desconocido")
            if not m.ocupado:
                self.vision.fijar_color(color)
            return "vista: " + color
        if ruta == "liberar":
            m.liberar()
            return "liberando"
        if ruta == "reconectar":
            if self.brazo.conectado:
                return "el brazo ya está conectado"
            ok, texto = self.conectar_brazo()
            if not ok:
                raise ErrorBrazo(texto)
            return texto
        if ruta == "stock":
            if m.ocupado:
                raise Ocupado("detenga el automático antes de cambiar el stock")
            if d.get("accion") == "vaciar":
                estacion = int(d.get("estacion", self.archivos.seleccion["estacion"]))
                if estacion not in (1, 2, 3, 4):
                    raise ErrorConfig("estación inválida")
                self.stock.vaciar(estacion)
                self.registro.info("Almacén de la estación %d vaciado" % estacion)
                return "almacén vaciado"
            if d.get("accion") == "reponer":
                self.stock.reponer()
                self.registro.info("Fila de reposición completa")
                return "reposición completa"
            raise ErrorConfig("acción de stock desconocida")
        if ruta == "roi":
            if m.ocupado:
                raise Ocupado("detenga el automático antes de cambiar la ROI")
            self.archivos.guardar_roi([float(v) for v in d.get("roi", [])])
            return "ROI guardada"
        if ruta == "velocidad":                          # deslizador del panel
            valor = self.archivos.guardar_velocidad(d.get("valor"))
            self.registro.info("Velocidad general: %d (vale desde el próximo movimiento)" % valor)
            return "velocidad %d" % valor
        if ruta == "saturacion":                         # deslizador del panel
            datos = self.archivos.guardar_saturacion(d.get("ganancia"), d.get("gamma"))
            self.registro.info("Saturación: ganancia %.2f, gamma %.2f (desde el próximo cuadro)"
                               % (datos["ganancia_saturacion"], datos["gamma_saturacion"]))
            return "saturación %.2f / %.2f" % (datos["ganancia_saturacion"],
                                               datos["gamma_saturacion"])
        if ruta in ("ir_pose", "pinza", "torque", "guardar_pose", "calibrar_camara",
                    "mover_joint", "mover_angulos"):
            m.utilidad(ruta, d)
            return "orden enviada"
        raise ErrorConfig("orden desconocida: %s" % ruta)
