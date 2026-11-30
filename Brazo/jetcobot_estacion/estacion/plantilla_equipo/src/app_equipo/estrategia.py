"""Estrategia de cambio de pieza (tarea A3).

    Estación   trae    el brazo                    sale con
    E1         nada    coloca A                    A
    E2         A       retira A y coloca B         B
    E3         B       retira B y coloca C         C
    E4         C       retira C                    nada

Contrato con el supervisor:
  * Devuelve ok=False SOLO si no movió el brazo (pieza inesperada, pose fuera de
    tolerancia, punto fuera de la zona segura, brazo real sin calibrar). El carrito puede
    reintentar.
  * Cualquier falla durante el movimiento sube como excepción: el supervisor congela el brazo.
"""

from __future__ import annotations

import os
import time
from typing import Optional

from .config import Config, cargar, ruta_poses
from .geometria_pit import pose_en_tolerancia
from .interfaz import BrazoJetCobot, ResultadoCambio
from .movimientos import FueraDeZona, Manipulador

PIEZA_ENTRADA = {1: None, 2: "A", 3: "B", 4: "C"}
PIEZA_SALIDA = {1: "A", 2: "B", 3: "C", 4: None}


class Estrategia:
    """Implementa `cambiar(pose, pieza_trae) -> ResultadoCambio`.

    La arquitectura no dice cómo recibe la app el número de estación; se acepta como
    argumento, por la variable GRANPRIX_ESTACION o por `estacion:` en poses.yaml.
    """

    def __init__(
        self,
        brazo: BrazoJetCobot,
        estacion: Optional[int] = None,
        config: Optional[Config] = None,
    ) -> None:
        if estacion is None and os.environ.get("GRANPRIX_ESTACION"):
            estacion = int(os.environ["GRANPRIX_ESTACION"])
        if config is None:
            config = cargar(ruta_poses(estacion))
        if estacion is None:
            estacion = config.estacion
        if estacion not in PIEZA_SALIDA:
            raise ValueError("falta el número de estación (1 a 4); se recibió %r" % estacion)
        self.estacion = estacion
        self.brazo = brazo
        self.config = config
        self.manipulador = Manipulador(brazo, config)

    def cambiar(self, pose, pieza_trae: Optional[str]) -> ResultadoCambio:
        t0 = time.monotonic()

        def rechazar(motivo: str) -> ResultadoCambio:
            return ResultadoCambio(False, None, time.monotonic() - t0, motivo)

        esperada = PIEZA_ENTRADA[self.estacion]
        if pieza_trae != esperada:
            return rechazar("pieza inesperada en E%d: trae %s y se esperaba %s"
                            % (self.estacion, pieza_trae or "nada", esperada or "nada"))
        if not pose_en_tolerancia(pose, self.config.max_posicion_m, self.config.max_angulo_deg):
            return rechazar("pose fuera de tolerancia")
        if not self.config.calibrado and not getattr(self.brazo, "es_simulado", False):
            return rechazar("poses sin calibrar: no se mueve el brazo real")

        nueva = PIEZA_SALIDA[self.estacion]
        m = self.manipulador
        # Todos los puntos se calculan y validan ANTES del primer movimiento.
        try:
            carrito = m.resolver("carrito", pose)
            deposito = m.resolver("deposito_%s" % pieza_trae) if pieza_trae else None
            almacen = m.resolver("almacen_%s" % nueva) if nueva else None
        except FueraDeZona as error:
            return rechazar(str(error))

        m.iniciar()
        if deposito is not None:  # retirar la pieza que llega
            m.tomar("carrito", carrito)
            m.dejar(deposito)
        if almacen is not None:  # colocar la pieza nueva
            m.tomar("almacen_%s" % nueva, almacen)
            m.dejar(carrito)
        m.reposo()
        return ResultadoCambio(True, nueva, time.monotonic() - t0)
