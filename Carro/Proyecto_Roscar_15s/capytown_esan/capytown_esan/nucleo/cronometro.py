"""Cronometraje: vueltas, sectores y colores de F1.

Sector k de la vuelta n = desde la llegada a E_k hasta la llegada a E_(k+1), con el pit de
E_k incluido (S1 = E1->E2, ..., S4 = E4->E1). La vuelta 1 empieza al terminar la cuenta
regresiva, con el carrito en la estación inicial (E1 en el reto); cada vuelta termina al volver
a la estación inicial. Si se arranca en E3, la vuelta recorre S3, S4, S1 y S2.

El reloj de carrera se detiene con la bandera roja de Race Control (es lo que hace pc-race)
y sigue corriendo con el E-stop del equipo.

Colores (sección 8): morado = mejor tiempo de ese sector en la tanda; verde = mejor que el
mismo sector de la vuelta anterior; amarillo = más lento que la vuelta anterior.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Vuelta:
    numero: int
    t_inicio: float                 # tiempo de carrera [s]
    t_inicio_pared: float           # hora común (epoch)
    sectores: list = field(default_factory=lambda: [None, None, None, None])
    t_fin: float | None = None
    t_fin_pared: float | None = None
    pits_ok: list = field(default_factory=list)      # (estacion, ok)
    intervenciones: int = 0

    @property
    def tiempo(self) -> float | None:
        return None if self.t_fin is None else self.t_fin - self.t_inicio

    @property
    def valida(self) -> bool:
        return (self.t_fin is not None and len(self.pits_ok) == 4
                and all(ok for _, ok in self.pits_ok))

    @property
    def limpia(self) -> bool:
        return self.valida and self.intervenciones == 0


class Cronometro:
    def __init__(self):
        self.t0 = None          # monotónico al iniciar
        self.pausa_desde = None
        self.pausado_total = 0.0
        self.vueltas: list[Vuelta] = []
        self.sector = 1         # sector en curso (1..4)
        self.t_hito = 0.0       # tiempo de carrera del último hito
        self.t_fin = None
        self.inicial = 1        # estación donde empieza y termina cada vuelta

    @property
    def iniciado(self) -> bool:
        return self.t0 is not None

    def iniciar(self, t: float, pared: float, inicial: int = 1) -> None:
        self.t0 = t
        self.pausa_desde = None
        self.pausado_total = 0.0
        self.vueltas = [Vuelta(1, 0.0, pared)]
        self.inicial = int(inicial)
        self.sector = self.inicial
        self.t_hito = 0.0
        self.t_fin = None

    def tiempo(self, t: float) -> float:
        if self.t0 is None:
            return 0.0
        if self.t_fin is not None:
            return self.t_fin
        pausa = self.pausado_total + ((t - self.pausa_desde) if self.pausa_desde is not None else 0.0)
        return max(0.0, t - self.t0 - pausa)

    def pausar(self, t: float) -> None:
        if self.t0 is not None and self.pausa_desde is None and self.t_fin is None:
            self.pausa_desde = t

    def reanudar(self, t: float) -> None:
        if self.pausa_desde is not None:
            self.pausado_total += t - self.pausa_desde
            self.pausa_desde = None

    def terminar(self, t: float) -> None:
        if self.t0 is not None and self.t_fin is None:
            self.t_fin = self.tiempo(t)

    @property
    def vuelta(self) -> Vuelta | None:
        return self.vueltas[-1] if self.vueltas else None

    def llegada(self, t: float, pared: float, estacion: int):
        """Cierra el sector en curso. Devuelve la vuelta cerrada, si se cerró una."""
        tc = self.tiempo(t)
        v = self.vuelta
        idx = (estacion - 2) % 4  # llegar a E2 cierra S1, ..., llegar a E1 cierra S4
        v.sectores[idx] = tc - self.t_hito
        self.t_hito = tc
        self.sector = estacion    # llegar a E_k abre el sector S_k
        if estacion == self.inicial:
            v.t_fin = tc
            v.t_fin_pared = pared
            self.vueltas.append(Vuelta(v.numero + 1, tc, pared))
            return v
        return None

    def reiniciar_vuelta(self, t: float, pared: float) -> None:
        """Botón «Reiniciar vuelta»: descarta los sectores de la vuelta en curso."""
        v = self.vuelta
        tc = self.tiempo(t)
        v.sectores = [None, None, None, None]
        v.pits_ok = []
        v.t_inicio = tc
        v.t_inicio_pared = pared
        self.t_hito = tc
        self.sector = self.inicial

    # ------------------------------------------------------------------ tablero
    def cerradas(self) -> list[Vuelta]:
        return [v for v in self.vueltas if v.t_fin is not None]

    def resumen(self, t: float) -> dict:
        cerr = self.cerradas()
        tiempos = [v.tiempo for v in cerr]
        ultima = tiempos[-1] if tiempos else None
        mejor = min(tiempos) if tiempos else None
        filas = []
        for v in self.vueltas:
            if all(s is None for s in v.sectores) and v.t_fin is None and (
                    v is not self.vuelta or self.t_fin is not None):
                continue
            filas.append({"vuelta": v.numero, "sectores": [None if s is None else round(s, 2)
                                                           for s in v.sectores],
                          "total": None if v.tiempo is None else round(v.tiempo, 2),
                          "valida": v.valida, "limpia": v.limpia,
                          "colores": [None] * 4})
        for k in range(4):
            vals = [f["sectores"][k] for f in filas if f["sectores"][k] is not None]
            mejor_k = min(vals) if vals else None
            prev = None
            for f in filas:
                s = f["sectores"][k]
                if s is None:
                    prev = None
                    continue
                if s == mejor_k:
                    f["colores"][k] = "morado"
                elif prev is not None and s < prev:
                    f["colores"][k] = "verde"
                else:
                    f["colores"][k] = "amarillo"
                prev = s
        return {"tiempo": round(self.tiempo(t), 2), "ultima": ultima, "mejor": mejor,
                "delta": None if ultima is None else round(ultima - mejor, 2),
                "vueltas": filas, "sector": self.sector,
                "sector_t": round(self.tiempo(t) - self.t_hito, 2) if self.iniciado else 0.0}
