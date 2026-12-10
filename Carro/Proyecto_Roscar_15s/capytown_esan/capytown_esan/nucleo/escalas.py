"""Estimador de calibración (sección 7 del reto): escala real = medido / comandado.

    cd <- cd + recorte(alpha * (d_real / d_odom - cd), paso_max)
    ca <- ca + recorte(alpha * (a_real / a_odom - ca), paso_max)

`d_odom` y `a_odom` son lo que acumuló la odometría en el tramo; `d_real` y `a_real` salen
de las dos poses medidas con el tag (salida del pit anterior y llegada a este). Es la misma
fórmula del simulador parcheado de la Misión 1.
"""
from __future__ import annotations

import math


class EstimadorEscalas:
    def __init__(self, cal):
        self.alpha = float(cal.alpha)
        self.paso_max = float(cal.paso_max)
        self.cd = float(cal.cd_inicial)
        self.ca = float(cal.ca_inicial)
        self.giro_min = math.radians(float(cal.giro_min_deg))
        self.lim = (float(cal.limite_inf), float(cal.limite_sup))
        self.historia: list[dict] = []

    def _paso(self, actual: float, medido: float) -> float:
        d = self.alpha * (medido - actual)
        d = max(-self.paso_max, min(self.paso_max, d))
        return max(self.lim[0], min(self.lim[1], actual + d))

    def actualizar(self, d_real: float, d_odom: float, a_real: float, a_odom: float,
                   etiqueta: str = "") -> dict:
        r = {"etiqueta": etiqueta, "cd_antes": self.cd, "ca_antes": self.ca,
             "cd_medido": None, "ca_medido": None, "d_real": d_real, "d_odom": d_odom,
             "a_real_deg": math.degrees(a_real), "a_odom_deg": math.degrees(a_odom)}
        if abs(d_odom) > 0.2:
            m = d_real / abs(d_odom)
            if 0.5 < m < 1.5:  # una medida absurda (tag equivocado) no entra
                r["cd_medido"] = m
                self.cd = self._paso(self.cd, m)
        if abs(a_odom) >= self.giro_min:
            m = a_real / a_odom
            if 0.5 < m < 1.5:
                r["ca_medido"] = m
                self.ca = self._paso(self.ca, m)
        r["cd"], r["ca"] = self.cd, self.ca
        self.historia.append(r)
        return r
