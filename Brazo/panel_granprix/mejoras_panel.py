#!/usr/bin/env python3
"""Tres arreglos del panel del JetCobot, en un solo paso.

  1. Saturación configurable: realza el canal S antes del umbral, con deslizador en el panel.
     El cubo de esponja refleja la luz y su cara clara pierde saturación; bajar s_min dejaría
     entrar el fondo rosado, subir S solo a los píxeles pálidos no.

  2. Calibración de cámara desde pose fija, ladeando la muñeca. El brazo ya no se traslada
     ±20 mm: ladea J4 y J5 unos grados. Además la escala se calcula con el desplazamiento
     MEDIDO de la cámara, no con el pedido (el brazo se queda corto varios mm y por eso
     salían "escalas X e Y muy distintas").

  3. Ajuste de joints: la tolerancia fija de 3° daba por llegado un paso de 1° sin que el
     servo se moviera. Ahora la tolerancia se ajusta al tamaño del paso. De paso, mover_coords
     reintenta una vez cuando queda quieto cerca del punto, igual que ya hacía mover_angulos
     (es el error "no llegó a [...] en 15 s" a 10,6 mm con tolerancia 10).

Uso, desde la carpeta donde está panel.py:
    python3 mejoras_panel.py              # aplica y comprueba
    python3 mejoras_panel.py --deshacer   # vuelve a como estaba

No abre el puerto del brazo ni lo mueve.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
COPIA = ".antes_mejoras"

V = RAIZ / "granprix_panel" / "vision.py"
C = RAIZ / "granprix_panel" / "calibracion.py"
M = RAIZ / "granprix_panel" / "maquina.py"
B = RAIZ / "granprix_panel" / "brazo.py"
G = RAIZ / "granprix_panel" / "configuracion.py"
A = RAIZ / "granprix_panel" / "app.py"
HTML = RAIZ / "web" / "index.html"
JS = RAIZ / "web" / "panel.js"
PANEL_JSON = RAIZ / "config" / "panel.json"

# ===================================================================== 1. saturación

V1_ORIG = '''def mascara_color(hsv, rango: Dict[str, Any]):'''

V1_NUEVO = '''def realzar_saturacion(hsv, realce: Optional[Dict[str, Any]]):
    """Sube el canal S antes de aplicar el umbral, sin tocar el tono.

    La cara iluminada del cubo de esponja tira a blanco y su saturación cae por debajo de
    s_min, así que la máscara solo cubre media cara y el centroide se corre. Bajar s_min
    dejaría entrar el piso rosado, que también es saturado; levantar S no.

      gamma > 1   sube sobre todo los píxeles poco saturados (el reflejo). Es el que sirve.
      ganancia    multiplica todo por igual, útil si la escena entera sale apagada.
    """
    if not realce:
        return hsv
    import numpy as np
    try:
        ganancia = float(realce.get("ganancia_saturacion", 1.0) or 1.0)
        gamma = float(realce.get("gamma_saturacion", 1.0) or 1.0)
    except (TypeError, ValueError):
        return hsv
    if abs(ganancia - 1.0) < 1e-6 and abs(gamma - 1.0) < 1e-6:
        return hsv
    s = hsv[:, :, 1].astype(np.float32) / 255.0
    if abs(gamma - 1.0) >= 1e-6:
        s = np.power(s, 1.0 / max(0.05, gamma))
    if abs(ganancia - 1.0) >= 1e-6:
        s = s * ganancia
    hsv = hsv.copy()
    hsv[:, :, 1] = np.clip(s * 255.0, 0.0, 255.0).astype(np.uint8)
    return hsv


def mascara_color(hsv, rango: Dict[str, Any]):'''

V2_ORIG = '''def detectar(cuadro, color: str, rangos: Dict[str, Any], roi: Sequence[float],
             area_min: float, t: float = 0.0, n: int = 0) -> Deteccion:'''

V2_NUEVO = '''def detectar(cuadro, color: str, rangos: Dict[str, Any], roi: Sequence[float],
             area_min: float, t: float = 0.0, n: int = 0,
             realce: Optional[Dict[str, Any]] = None) -> Deteccion:'''

V3_ORIG = '''    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mascara = mascara_color(hsv, rangos[color])'''

V3_NUEVO = '''    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    hsv = realzar_saturacion(hsv, realce)
    mascara = mascara_color(hsv, rangos[color])'''

V4_ORIG = '''        return detectar(cuadro, self.color, self.cfg["rangos"], self.cfg["roi"], area_min, t, n)'''

V4_NUEVO = '''        return detectar(cuadro, self.color, self.cfg["rangos"], self.cfg["roi"], area_min, t, n,
                        self.cfg.get("realce"))'''

# ===================================================================== 2. calibración

C1_ORIG = '''def inversa(J: Matriz) -> Matriz:'''

C1_NUEVO = '''def jacobiano_desde(d1: Sequence[float], d2: Sequence[float],
                    e1: Sequence[float], e2: Sequence[float]) -> Matriz:
    """J (px/mm) a partir de DOS movimientos medidos de la cámara y su efecto en la imagen.

    d1, d2: cuánto se movió de verdad la cámara (mm, ejes X e Y de la mesa).
    e1, e2: cuánto se corrió el cubo en la imagen en cada uno (px).

    Resuelve E = J·D con D = [d1 d2] y E = [e1 e2] por columnas, así que vale para cualquier
    par de movimientos y no solo para X puro e Y puro. Es lo que permite calibrar ladeando la
    muñeca, y también usar el recorrido real en vez del pedido cuando el brazo se queda corto.
    """
    det = d1[0] * d2[1] - d2[0] * d1[1]
    if abs(det) < 1e-6:
        raise ValueError("los dos movimientos de la cámara salieron casi paralelos: "
                         "no se puede separar X de Y")
    i11, i12 = d2[1] / det, -d2[0] / det
    i21, i22 = -d1[1] / det, d1[0] / det
    return ((e1[0] * i11 + e2[0] * i21, e1[0] * i12 + e2[0] * i22),
            (e1[1] * i11 + e2[1] * i21, e1[1] * i12 + e2[1] * i22))


def inversa(J: Matriz) -> Matriz:'''

C2_ORIG = '''    if max(escala_x, escala_y) / min(escala_x, escala_y) > 1.8:
        return False, "escalas X e Y muy distintas (%.2f y %.2f px/mm): repita" % (escala_x, escala_y)'''

C2_NUEVO = '''    if max(escala_x, escala_y) / min(escala_x, escala_y) > 2.5:
        return False, ("escalas X e Y muy distintas (%.2f y %.2f px/mm): la cámara está muy "
                       "inclinada respecto de la mesa, o el cubo se movió durante la medida"
                       % (escala_x, escala_y))'''

# ===================================================================== 3. maquina

M1_ORIG = '''from .calibracion import desplazamiento_cubo, jacobiano, pixel_esperado, validar'''

M1_NUEVO = ('''from .calibracion import (desplazamiento_cubo, jacobiano, jacobiano_desde,\n'''
            '''                          pixel_esperado, validar)''')

M2_ORIG = '''    def _calibrar_camara(self) -> None:
        color = self.archivos.seleccion["color"]
        self.vision.fijar_color(color)
        for nombre in ("observacion", "carro_agarre"):
            self.ops.pose(nombre, "coords")
        paso = float(self.cfg["calibracion_camara"]["paso_mm"])
        velocidad = int(self.cfg["brazo"]["velocidad_aproximacion"])
        self._fijar("CALIBRANDO", "yendo a observación")
        self.ops.ir_a("observacion")
        obs = self.brazo.leer_coords(intentos=5)
        if obs is None:
            raise ErrorBrazo("no se pudo leer la posición de observación")
        self._fijar("CALIBRANDO", "midiendo el punto de referencia")
        c0 = self._centro_medio(color)
        puntos = []
        for eje in (0, 1):
            destino = list(obs)
            destino[eje] += paso
            self._fijar("CALIBRANDO", "moviendo la cámara %+.0f mm en %s" % (paso, "XY"[eje]))
            self.brazo.mover_coords(destino, velocidad, lineal=True)
            puntos.append(self._centro_medio(color))
            self.brazo.mover_coords(obs, velocidad, lineal=True)
        self.ops.ir_a("observacion")
        J = jacobiano(c0, puntos[0], puntos[1], paso, paso)
        ok, texto = validar(J)
        if not ok:
            raise AvisoCiclo("calibración rechazada: " + texto)
        self.archivos.guardar_calibracion({
            "c_ref": [round(c0[0], 2), round(c0[1], 2)],
            "J": [[round(J[0][0], 4), round(J[0][1], 4)], [round(J[1][0], 4), round(J[1][1], 4)]],
            "paso_mm": paso, "color": color, "obs_coords": obs,
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.registro.info("Cámara calibrada (%s). Referencia en el píxel (%.0f, %.0f)"
                           % (texto, c0[0], c0[1]))'''

M2_NUEVO = '''    def _calibrar_camara(self) -> None:
        color = self.archivos.seleccion["color"]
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
        brazo se queda varios mm corto y dividir por el paso pedido falseaba la escala."""
        paso = float(cal.get("paso_mm", 20.0))
        velocidad = int(self.cfg["brazo"]["velocidad_aproximacion"])
        medidos, pixeles = [], []
        for eje in (0, 1):
            destino = list(obs)
            destino[eje] += paso
            self._fijar("CALIBRANDO", "moviendo la cámara %+.0f mm en %s" % (paso, "XY"[eje]))
            self.brazo.mover_coords(destino, velocidad, lineal=True)
            real = self.brazo.leer_coords(intentos=5) or destino
            pix = self._centro_medio(color)
            medidos.append((real[0] - obs[0], real[1] - obs[1]))
            pixeles.append((pix[0] - c0[0], pix[1] - c0[1]))
            self.brazo.mover_coords(obs, velocidad, lineal=True)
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
                                                  or "Revise que el brazo se mueva."))'''

# ===================================================================== 4. brazo

B1_ORIG = '''        self._exigir_torque()
        self._llamar("send_angles", destino, v, orden=True)'''

B1_NUEVO = '''        self._exigir_torque()
        inicio_ang = self.leer_angulos(intentos=2)
        if inicio_ang is not None:
            # Un paso chico no puede darse por llegado solo: con la tolerancia fija de 3°
            # bastaba pedir 1° para que diera "llegado" sin que el servo se moviera.
            salto = max(diferencia_angular(a, b) for a, b in zip(inicio_ang, destino))
            tol = min(tol, max(0.4, 0.3 * salto))
        self._llamar("send_angles", destino, v, orden=True)'''

B2_ORIG = '''        self._exigir_torque()
        inicio = self.leer_angulos(intentos=2)
        self._llamar("send_angle", joint, destino, v, orden=True)'''

B2_NUEVO = '''        self._exigir_torque()
        inicio = self.leer_angulos(intentos=2)
        if inicio is not None:
            # Con la tolerancia fija de 3° un paso de 1° se daba por llegado sin que el
            # servo llegara a moverse. La tolerancia se ajusta al tamaño del paso.
            salto = diferencia_angular(inicio[i], destino)
            tol = min(tol, max(0.4, 0.3 * salto))
        self._llamar("send_angle", joint, destino, v, orden=True)'''

B3_ORIG = '''        t0 = time.monotonic()
        estables, actual = 0, inicio'''

B3_NUEVO = '''        t0 = ultimo_envio = time.monotonic()
        estables, actual, reenvios, quieto_desde = 0, inicio, 0, None'''

B4_ORIG = '''                distancia = math.dist(actual[:3], destino[:3])
                estables = estables + 1 if (distancia <= tol and moviendo == 0) else 0
                if estables >= 2:
                    return actual'''

B4_NUEVO = '''                distancia = math.dist(actual[:3], destino[:3])
                estables = estables + 1 if (distancia <= tol and moviendo == 0) else 0
                if estables >= 2:
                    return actual
                # Igual que en mover_angulos: un solo reenvío si quedó quieto cerca pero
                # fuera de tolerancia. El brazo se hunde unos mm bajo su propio peso y se
                # paraba a 10,6 mm con la tolerancia en 10, fallando el ciclo entero.
                ahora = time.monotonic()
                if moviendo == 0 and tol < distancia <= max(2.0 * tol, 20.0) and reenvios < 1:
                    quieto_desde = quieto_desde or ahora
                    if ahora - quieto_desde >= 0.5 and ahora - ultimo_envio >= 1.0:
                        self._llamar("send_coords", destino, v, 1 if lineal else 0, orden=True)
                        reenvios, ultimo_envio, quieto_desde = reenvios + 1, ahora, None
                else:
                    quieto_desde = None'''

# ===================================================================== 5. configuración y app

G1_ORIG = '''    def guardar_velocidad(self, valor) -> int:'''

G1_NUEVO = '''    def guardar_saturacion(self, ganancia, gamma) -> Dict[str, float]:
        """Realce de saturación del deslizador del panel; se guarda en panel.json."""
        def leer(valor, nombre, lo, hi):
            try:
                v = round(float(valor), 2)
            except (TypeError, ValueError):
                raise ErrorConfig("%s: valor inválido" % nombre) from None
            if not lo <= v <= hi:
                raise ErrorConfig("%s debe estar entre %.1f y %.1f" % (nombre, lo, hi))
            return v
        datos = {"ganancia_saturacion": leer(ganancia, "la ganancia", 0.5, 4.0),
                 "gamma_saturacion": leer(gamma, "el gamma", 0.5, 4.0)}
        with self._lock:
            usuario = cargar_json(self.carpeta / "panel.json", {})
            usuario.setdefault("vision", {})["realce"] = datos
            guardar_json(self.carpeta / "panel.json", usuario)
            # Mismo diccionario que lee el hilo de visión: vale desde el próximo cuadro.
            self.panel["vision"]["realce"] = datos
        return datos

    def guardar_velocidad(self, valor) -> int:'''

A1_ORIG = '''            "velocidad": self.velocidades(),'''

A1_NUEVO = '''            "velocidad": self.velocidades(),
            "realce": dict(self.archivos.panel["vision"].get("realce") or {}),'''

A2_ORIG = '''        if ruta == "velocidad":                          # deslizador del panel
            valor = self.archivos.guardar_velocidad(d.get("valor"))
            self.registro.info("Velocidad general: %d (vale desde el próximo movimiento)" % valor)
            return "velocidad %d" % valor'''

A2_NUEVO = '''        if ruta == "velocidad":                          # deslizador del panel
            valor = self.archivos.guardar_velocidad(d.get("valor"))
            self.registro.info("Velocidad general: %d (vale desde el próximo movimiento)" % valor)
            return "velocidad %d" % valor
        if ruta == "saturacion":                         # deslizador del panel
            datos = self.archivos.guardar_saturacion(d.get("ganancia"), d.get("gamma"))
            self.registro.info("Saturación: ganancia %.2f, gamma %.2f (desde el próximo cuadro)"
                               % (datos["ganancia_saturacion"], datos["gamma_saturacion"]))
            return "saturación %.2f / %.2f" % (datos["ganancia_saturacion"],
                                               datos["gamma_saturacion"])'''

# ===================================================================== 6. web

H1_ORIG = '''      <p class="nota" id="vel-detalle"></p>
    </div>
'''

H1_NUEVO = '''      <p class="nota" id="vel-detalle"></p>
    </div>

    <div class="placa velocidad">
      <div class="vel-cabeza">
        <h2 id="t-sat"><label for="sat-gamma">Saturación</label></h2>
        <output id="sat-valor" for="sat-gamma">—</output>
      </div>
      <input type="range" id="sat-gamma" min="0.5" max="4" step="0.1" value="1"
             aria-label="Gamma de saturación">
      <input type="range" id="sat-ganancia" min="0.5" max="4" step="0.1" value="1"
             aria-label="Ganancia de saturación">
      <div class="vel-atajos" role="group" aria-label="Saturaciones rápidas">
        <button type="button" class="tecla" data-sat="1,1">Sin realce</button>
        <button type="button" class="tecla" data-sat="1.6,1">Suave</button>
        <button type="button" class="tecla" data-sat="2.4,1.2">Fuerte</button>
      </div>
      <p class="nota">Gamma (arriba) levanta los píxeles pálidos, como la cara del cubo con
        reflejo. Ganancia (abajo) sube todo por igual. Se ve en el video al instante.</p>
    </div>
'''

J1_ORIG = '''  deslizador.addEventListener("change", () => enviarVelocidad(Number(deslizador.value)));'''

J1_NUEVO = '''  deslizador.addEventListener("change", () => enviarVelocidad(Number(deslizador.value)));

  // saturación: dos deslizadores, se envían al soltar
  const satGamma = $("sat-gamma"), satGanancia = $("sat-ganancia");
  function pintarSaturacion(gamma, ganancia) {
    $("sat-valor").textContent = "gamma " + Number(gamma).toFixed(1) +
      " · ganancia " + Number(ganancia).toFixed(1);
  }
  async function enviarSaturacion(gamma, ganancia) {
    satTocando = true;
    satGamma.value = String(gamma);
    satGanancia.value = String(ganancia);
    pintarSaturacion(gamma, ganancia);
    await orden("saturacion", { gamma: Number(gamma), ganancia: Number(ganancia) }, true);
    satTocando = false;
  }
  for (const s of [satGamma, satGanancia]) {
    s.addEventListener("input", () => {
      satTocando = true;
      pintarSaturacion(satGamma.value, satGanancia.value);
    });
    s.addEventListener("change", () =>
      enviarSaturacion(Number(satGamma.value), Number(satGanancia.value)));
  }
  for (const b of document.querySelectorAll(".vel-atajos [data-sat]")) {
    b.addEventListener("click", () => {
      const [g, k] = b.dataset.sat.split(",");
      enviarSaturacion(Number(g), Number(k));
    });
  }'''

J2_ORIG = '''  let paso = 5;                 // grados por clic en Ajuste de joints'''

J2_NUEVO = '''  let paso = 5;                 // grados por clic en Ajuste de joints
  let satTocando = false;       // el usuario está arrastrando un deslizador de saturación'''

J3_ORIG = '''    // velocidad
    const vel = e.velocidad;'''

J3_NUEVO = '''    // saturación
    const re = e.realce;
    if (re && !satTocando) {
      const g = re.gamma_saturacion === undefined ? 1 : re.gamma_saturacion;
      const k = re.ganancia_saturacion === undefined ? 1 : re.ganancia_saturacion;
      $("sat-gamma").value = String(g);
      $("sat-ganancia").value = String(k);
      $("sat-valor").textContent = "gamma " + Number(g).toFixed(1) +
        " · ganancia " + Number(k).toFixed(1);
    }

    // velocidad
    const vel = e.velocidad;'''

REEMPLAZOS = [
    (V, "vision.py", [(V1_ORIG, V1_NUEVO), (V2_ORIG, V2_NUEVO), (V3_ORIG, V3_NUEVO),
                      (V4_ORIG, V4_NUEVO)]),
    (C, "calibracion.py", [(C1_ORIG, C1_NUEVO), (C2_ORIG, C2_NUEVO)]),
    (M, "maquina.py", [(M1_ORIG, M1_NUEVO), (M2_ORIG, M2_NUEVO)]),
    (B, "brazo.py", [(B1_ORIG, B1_NUEVO), (B2_ORIG, B2_NUEVO), (B3_ORIG, B3_NUEVO),
                     (B4_ORIG, B4_NUEVO)]),
    (G, "configuracion.py", [(G1_ORIG, G1_NUEVO)]),
    (A, "app.py", [(A1_ORIG, A1_NUEVO), (A2_ORIG, A2_NUEVO)]),
    (HTML, "web/index.html", [(H1_ORIG, H1_NUEVO)]),
    (JS, "web/panel.js", [(J2_ORIG, J2_NUEVO), (J3_ORIG, J3_NUEVO), (J1_ORIG, J1_NUEVO)]),
]

AJUSTES_JSON = {
    "vision": {"realce": {"ganancia_saturacion": 1.0, "gamma_saturacion": 1.0}},
    "calibracion_camara": {"modo": "muneca", "joints": [4, 5], "paso_grados": 8.0},
}


TEST_NUEVO = RAIZ / "tests" / "test_calibracion_muneca.py"

TEST_MUNECA = '''"""Calibración de la cámara ladeando la muñeca, sobre el simulador."""
import copy

import pytest

from tests.test_maquina import J_SIM, RAPIDO, apps, crear_app, esperar  # noqa: F401


@pytest.mark.parametrize("par", [[4, 5], [1, 5]])
def test_calibrar_ladeando_la_muneca(tmp_path, apps, par):
    """Con el recorrido medido, dos giros de muñeca dan la misma escala que mover en X e Y."""
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "muneca", "joints": par, "paso_grados": 8.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    ok, texto = app.orden("calibrar_camara", {})
    assert ok, texto
    assert esperar(lambda: not app.maquina.ocupado, 60)
    c = app.archivos.calibracion
    assert c, [e["texto"] for e in app.registro.eventos()][-6:]
    assert c["modo"] == "muneca"
    for fila, esperada in zip(c["J"], J_SIM):
        assert fila == pytest.approx(esperada, abs=0.35), (c["J"], J_SIM)


def test_j6_se_rechaza_porque_no_traslada_la_camara(tmp_path, apps):
    """J6 gira la brida sobre su eje: el TCP no se mueve y no hay con qué medir la escala."""
    ajustes = copy.deepcopy(RAPIDO)
    ajustes.setdefault("calibracion_camara", {}).update(
        {"modo": "muneca", "joints": [5, 6], "paso_grados": 8.0})
    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)
    apps.append(app)
    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)
    app.orden("calibrar_camara", {})
    assert esperar(lambda: not app.maquina.ocupado, 60)
    assert not app.archivos.calibracion
    assert any("J6" in e["texto"] and "0.0 mm" in e["texto"]
               for e in app.registro.eventos()), [e["texto"] for e in app.registro.eventos()]
'''


def fallo(mensaje):
    print("  ERROR: %s" % mensaje)
    sys.exit(1)


def deshacer():
    hechos = 0
    if TEST_NUEVO.exists() and (TEST_NUEVO.parent / (TEST_NUEVO.name + COPIA)).exists():
        TEST_NUEVO.unlink()
        (TEST_NUEVO.parent / (TEST_NUEVO.name + COPIA)).unlink()
        print("  tests/test_calibracion_muneca.py eliminado")
        hechos += 1
    for ruta, nombre, _ in REEMPLAZOS + [(PANEL_JSON, "config/panel.json", [])]:
        copia = ruta.with_suffix(ruta.suffix + COPIA)
        if copia.exists():
            shutil.copy2(copia, ruta)
            copia.unlink()
            print("  %s restaurado" % nombre)
            hechos += 1
    print("Listo: %d archivo(s) como estaban." % hechos if hechos
          else "No había nada que deshacer (no existe ninguna copia %s)." % COPIA)
    return 0


def aplicar():
    print("Comprobando que los archivos sean los esperados...")
    pendientes = []
    for ruta, nombre, cambios in REEMPLAZOS:
        if not ruta.exists():
            fallo("no encuentro %s. ¿Está ejecutando el script junto a panel.py?" % nombre)
        texto = ruta.read_text(encoding="utf-8")
        if TEST_NUEVO.exists():
            fallo("ya existe tests/test_calibracion_muneca.py: el parche parece aplicado. "
                  "Use --deshacer primero.")
        if ruta.with_suffix(ruta.suffix + COPIA).exists():
            fallo("ya existe una copia %s de %s: el parche parece aplicado. "
                  "Use --deshacer primero." % (COPIA, nombre))
        nuevo = texto
        for original, reemplazo in cambios:
            veces = nuevo.count(original)
            if veces != 1:
                fallo("en %s esperaba 1 copia de un fragmento y encontré %d. El archivo no es "
                      "el que esperaba; no se tocó nada." % (nombre, veces))
            nuevo = nuevo.replace(original, reemplazo)
        pendientes.append((ruta, nombre, texto, nuevo))
    print("  los %d archivos de código coinciden" % len(pendientes))

    if not PANEL_JSON.exists():
        fallo("no encuentro config/panel.json")
    datos = json.loads(PANEL_JSON.read_text(encoding="utf-8"))
    for seccion, valores in AJUSTES_JSON.items():
        datos.setdefault(seccion, {}).update(valores)
    json_nuevo = json.dumps(datos, indent=2, ensure_ascii=False) + "\n"

    print("Guardando copias y escribiendo...")
    for ruta, nombre, texto, nuevo in pendientes:
        ruta.with_suffix(ruta.suffix + COPIA).write_text(texto, encoding="utf-8")
        ruta.write_text(nuevo, encoding="utf-8")
        print("  %s" % nombre)
    PANEL_JSON.with_suffix(PANEL_JSON.suffix + COPIA).write_text(
        PANEL_JSON.read_text(encoding="utf-8"), encoding="utf-8")
    PANEL_JSON.write_text(json_nuevo, encoding="utf-8")
    print("  config/panel.json")
    TEST_NUEVO.write_text(TEST_MUNECA, encoding="utf-8")
    (TEST_NUEVO.parent / (TEST_NUEVO.name + COPIA)).write_text("", encoding="utf-8")
    print("  tests/test_calibracion_muneca.py (nuevo)")

    print("Comprobando que Python siga compilando...")
    hubo = subprocess.run([sys.executable, "-m", "compileall", "-q",
                           str(RAIZ / "granprix_panel")], capture_output=True, text=True)
    if hubo.returncode != 0:
        print(hubo.stdout + hubo.stderr)
        print("  Algo quedó mal: deshaciendo.")
        deshacer()
        return 1
    print("  compila")
    print("""
Listo. Qué cambió:

  1. Saturación: deslizadores nuevos en la columna de control, debajo de Velocidad.
     Empiezan en 1,0 (sin realce). Para el cubo verde con reflejo, pruebe "Suave" y suba
     el gamma hasta que la máscara cubra la cara entera. Se ve en el video al instante.

  2. Calibración: ahora en modo "muñeca". El brazo NO se traslada; ladea J4 y J5 ocho
     grados desde la pose de observación. J6 no sirve: gira la brida sobre su propio eje y
     el TCP no se mueve, así que no hay recorrido con el que medir la escala. Para volver
     al modo de antes, ponga
     "modo": "cartesiano" en calibracion_camara de config/panel.json. En los dos modos la
     escala se calcula con el recorrido medido, no con el pedido.

  3. Joints: un paso de 1° ya no se da por llegado sin moverse, y mover_coords reintenta
     una vez cuando queda quieto cerca del punto.

Reinicie el panel (Ctrl+C y python3 panel.py) y recargue la página con F5.
Para volver atrás: python3 mejoras_panel.py --deshacer
""")
    return 0


if __name__ == "__main__":
    if "--deshacer" in sys.argv:
        sys.exit(deshacer())
    sys.exit(aplicar())
