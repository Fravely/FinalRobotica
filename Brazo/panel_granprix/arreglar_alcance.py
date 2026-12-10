#!/usr/bin/env python3
"""arreglar_alcance.py: el brazo se queda unos mm corto del punto y el ciclo se corta.

Qué pasó (registro del 07-12 15:43): pidió [-61, 224, 253] y el brazo quedó quieto en
[-60, 226, 242], a 11,2 mm con tolerancia_mm = 10. Se movió y quedó con X e Y casi exactos y
11 mm más abajo; no es un punto inalcanzable (esos no se mueven). El reenvío mandaba el mismo
punto, así que repetía el mismo desvío, y mover_coords esperaba 15 s hasta fallar. El carro
declara FALLA a los 15 s: el ciclo moría antes de que el brazo se rindiera.

Qué cambia (3 archivos; copia de cada .py en *.antes_alcance):
  granprix_panel/brazo.py
    * ErrorAlcance (hija de ErrorBrazo): el punto no se alcanza o el brazo quedó quieto lejos.
    * mover_coords: si el brazo queda quieto (lectura sin cambiar más de 1 mm en 0,6 s):
        - a tolerancia_quieto_mm o menos se da por llegado (punto de paso);
        - más lejos reenvía UNA vez pidiendo el punto más lo que faltó (hasta 15 mm);
        - si sigue lejos falla en 2 o 3 s con ErrorAlcance, no a los 15 s.
  granprix_panel/operaciones.py
    * ir_encima / recta: puntos de paso a 18 mm; la bajada al cubo es precisa (reenvía
      compensado y acepta hasta 15 mm). Tres alturas de aproximación (100 %, 60 %, 30 %).
    * piso_para: el agarre no baja más de 12 mm bajo su propio punto (hasta ahora el único
      piso era el del almacén, z cerca de 119, y el agarre del carro está en z cerca de 228).
  config/panel.json (brazo): tolerancia_paso_mm, tolerancia_agarre_mm, compensacion_max_mm,
    margen_bajo_punto_mm. Si faltan, el código usa esos mismos valores.

Uso (desde la carpeta panel_granprix, junto a panel.py; luego reiniciar el panel):
    python3 arreglar_alcance.py            aplica
    python3 arreglar_alcance.py --deshacer vuelve a los archivos de antes
Si algún bloque no coincide, no cambia nada y lo dice: esa copia difiere de la revisada.
"""
import argparse
import os
import py_compile
import shutil
import sys
import tempfile

SUFIJO = ".antes_alcance"
PY = ("granprix_panel/brazo.py", "granprix_panel/operaciones.py")
JSON = "config/panel.json"
ANCLA_JSON = '    "margen_bajo_poses_mm": 5.0,\n'
LINEAS_JSON = ('    "margen_bajo_punto_mm": 12.0,\n'
               '    "tolerancia_paso_mm": 18.0,\n'
               '    "tolerancia_agarre_mm": 15.0,\n'
               '    "compensacion_max_mm": 15.0,\n')
MARCAS = {"granprix_panel/brazo.py": "class ErrorAlcance(ErrorBrazo)",
          "granprix_panel/operaciones.py": "def piso_para("}

CAMBIOS = {
    "granprix_panel/brazo.py": [
        ("la clase ErrorBrazo", r'''class ErrorBrazo(Exception):
    """Falla de comunicación o de movimiento."""
''', r'''class ErrorBrazo(Exception):
    """Falla de comunicación o de movimiento."""


class ErrorAlcance(ErrorBrazo):
    """El brazo no puede ponerse en ese punto: el controlador no ejecuta la orden o el brazo
    queda quieto lejos de él. Las operaciones lo usan para probar otra altura sin esperar."""
'''),
        ("mover_coords", r'''    def mover_coords(self, coords: Sequence[float], velocidad: Optional[int] = None,
                     lineal: bool = False, z_minimo: Optional[float] = None,
                     tolerancia_mm: Optional[float] = None, timeout: Optional[float] = None
                     ) -> List[float]:
        destino = self.validar_coords(coords, z_minimo)
        v = self._velocidad(velocidad)
        tol = float(tolerancia_mm or self.cfg["tolerancia_mm"])
        plazo = float(timeout or min(15.0, self.cfg["timeout_movimiento_s"]))
        self._exigir_torque()
        inicio = self.leer_coords(intentos=2)
        self._llamar("send_coords", destino, v, 1 if lineal else 0, orden=True)
        t0 = ultimo_envio = time.monotonic()
        estables, actual, reenvios, quieto_desde = 0, inicio, 0, None
        self.esperar(0.1)
        while True:
            self.comprobar()
            lectura = self.leer_coords(intentos=1)
            moviendo = self.moviendo()
            if lectura is not None:
                actual = lectura
                distancia = math.dist(actual[:3], destino[:3])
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
                    quieto_desde = None
                # Si el controlador no se movió nada en 2,5 s, el punto es inalcanzable.
                if (inicio is not None and time.monotonic() - t0 > 2.5 and moviendo == 0
                        and math.dist(actual[:3], inicio[:3]) < 2.0 and distancia > tol):
                    raise ErrorBrazo("el controlador no ejecutó el movimiento a %s "
                                     "(¿punto inalcanzable?)" % [round(c) for c in destino[:3]])
            if time.monotonic() - t0 > plazo:
                raise ErrorBrazo("no llegó a %s en %.0f s (última lectura %s)"
                                 % ([round(c) for c in destino[:3]], plazo,
                                    [round(c) for c in actual[:3]] if actual else None))
            self.esperar(0.1)
''', r'''    def _compensar(self, destino: List[float], actual: List[float],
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
'''),
    ],
    "granprix_panel/operaciones.py": [
        ("el import de brazo", r'''from .brazo import BrazoJetCobot, ErrorBrazo
''', r'''from .brazo import BrazoJetCobot, ErrorAlcance, ErrorBrazo
'''),
        ("tomar, dejar, ir_encima y recta", r'''    def tomar(self, coords: List[float], nombre: str) -> Optional[int]:
        b = self.cfg["brazo"]
        piso = self.z_minimo()
        self.abrir_pinza()
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso)
        valor = self.cerrar_pinza()
        umbral = b.get("umbral_pinza_vacia")
        self.recta(arriba, nombre, piso)
        if umbral is not None and valor is not None and valor <= int(umbral):
            raise PinzaVacia("la pinza cerró vacía en %s (lectura %d, umbral %d)"
                             % (nombre, valor, int(umbral)))
        return valor

    def dejar(self, coords: List[float], nombre: str) -> None:
        piso = self.z_minimo()
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso)
        self.abrir_pinza()
        self.recta(arriba, nombre, piso)

    def ir_encima(self, coords: List[float], nombre: str, piso) -> float:
        """Coloca la pinza sobre `coords` y devuelve la altura usada. Lejos de la base el codo
        queda estirado y el controlador no ejecuta la orden: entonces prueba más abajo."""
        maxima = float(self.cfg["acciones"]["altura_aproximacion_mm"])
        for parte in (1.0, 0.6):
            try:
                self.brazo.mover_coords(self.sobre(coords, maxima * parte),
                                        self.cfg["brazo"]["velocidad"], z_minimo=piso)
                return maxima * parte
            except ErrorBrazo as error:
                if "no ejecutó" not in str(error):
                    raise
        raise ErrorBrazo("fuera de alcance sobre %s %s: acérquelo a la base"
                         % (nombre, [round(c) for c in coords[:3]]))

    def recta(self, coords: List[float], nombre: str, piso) -> None:
        """Tramo corto de bajada o subida: en línea recta y, si no se ejecuta, articular."""
        for lineal in (True, False):
            try:
                self.brazo.mover_coords(coords, self.cfg["brazo"]["velocidad_aproximacion"],
                                        lineal=lineal, z_minimo=piso)
                return
            except ErrorBrazo as error:
                if "no ejecutó" not in str(error):
                    raise
        raise ErrorBrazo("fuera de alcance en %s %s: acérquelo a la base"
                         % (nombre, [round(c) for c in coords[:3]]))
''', r'''    def piso_para(self, coords: List[float]) -> Optional[float]:
        """Piso de z para un agarre o una suelta: el de las poses bajas y, además, no más de
        `margen_bajo_punto_mm` por debajo del propio punto. Las poses bajas son las del almacén
        (z cerca de 119); sin esto el agarre en el carro (z cerca de 228) no tenía más piso
        que ese, y un reenvío compensado podía bajar de más."""
        base = self.z_minimo()
        margen = float(self.cfg["brazo"].get("margen_bajo_punto_mm", 12.0))
        propio = coords[2] - margen
        return propio if base is None else max(base, propio)

    def tomar(self, coords: List[float], nombre: str) -> Optional[int]:
        b = self.cfg["brazo"]
        piso = self.piso_para(coords)
        self.abrir_pinza()
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso, agarre=True)
        valor = self.cerrar_pinza()
        umbral = b.get("umbral_pinza_vacia")
        self.recta(arriba, nombre, piso)
        if umbral is not None and valor is not None and valor <= int(umbral):
            raise PinzaVacia("la pinza cerró vacía en %s (lectura %d, umbral %d)"
                             % (nombre, valor, int(umbral)))
        return valor

    def dejar(self, coords: List[float], nombre: str) -> None:
        piso = self.piso_para(coords)
        arriba = self.sobre(coords, self.ir_encima(coords, nombre, piso))
        self.recta(coords, nombre, piso, agarre=True)
        self.abrir_pinza()
        self.recta(arriba, nombre, piso)

    def ir_encima(self, coords: List[float], nombre: str, piso) -> float:
        """Coloca la pinza sobre `coords` y devuelve la altura usada. Es un punto de paso:
        se da por llegado si el brazo queda quieto a `tolerancia_paso_mm` o menos. Si el
        controlador no ejecuta la orden o el brazo queda quieto lejos, prueba más abajo."""
        b = self.cfg["brazo"]
        maxima = float(self.cfg["acciones"]["altura_aproximacion_mm"])
        tol = float(b.get("tolerancia_paso_mm", 18.0))
        # Recuerda la altura que funcionó: cada escalón fallido cuesta unos 2,5 s y el cambio
        # completo tiene 13 s. Se parte de ella en los ciclos siguientes.
        recordada = self.__dict__.setdefault("_parte_aproximacion", {})
        for parte in [p for p in (1.0, 0.6, 0.3) if p <= recordada.get(nombre, 1.0)]:
            try:
                self.brazo.mover_coords(self.sobre(coords, maxima * parte), b["velocidad"],
                                        z_minimo=piso, tolerancia_quieto_mm=tol)
                recordada[nombre] = parte
                return maxima * parte
            except ErrorAlcance:
                pass
        raise ErrorAlcance("fuera de alcance sobre %s %s (a %.0f mm de la base): revise la "
                           "pose enseñada o la parada del carro"
                           % (nombre, [round(c) for c in coords[:3]],
                              math.hypot(coords[0], coords[1])))

    def recta(self, coords: List[float], nombre: str, piso, agarre: bool = False) -> None:
        """Tramo corto de bajada o subida: en línea recta y, si no se ejecuta, articular.
        La bajada al cubo (`agarre`) es precisa: reenvía compensado antes de dar por llegado
        a `tolerancia_agarre_mm`; la subida es un punto de paso (`tolerancia_paso_mm`)."""
        b = self.cfg["brazo"]
        tol = float(b.get("tolerancia_agarre_mm", 15.0) if agarre
                    else b.get("tolerancia_paso_mm", 18.0))
        for lineal in (True, False):
            try:
                self.brazo.mover_coords(coords, b["velocidad_aproximacion"], lineal=lineal,
                                        z_minimo=piso, tolerancia_quieto_mm=tol, precisa=agarre)
                return
            except ErrorAlcance:
                pass
        raise ErrorAlcance("fuera de alcance en %s %s (a %.0f mm de la base): revise la "
                           "pose enseñada o la parada del carro"
                           % (nombre, [round(c) for c in coords[:3]],
                              math.hypot(coords[0], coords[1])))
'''),
    ],
}


def salir(mensaje, codigo=1):
    print(mensaje)
    sys.exit(codigo)


def leer(ruta):
    with open(ruta, encoding="utf-8", newline="") as f:
        return f.read()


def escribir(ruta, texto):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False,
                                     dir=os.path.dirname(ruta)) as f:
        f.write(texto)
    os.replace(f.name, ruta)


def deshacer(raiz):
    hecho = False
    for rel in PY:
        ruta = os.path.join(raiz, rel)
        copia = ruta + SUFIJO
        if os.path.exists(copia):
            shutil.copy2(copia, ruta)
            os.remove(copia)
            print("restaurado  ", rel)
            hecho = True
        else:
            print("sin copia   ", rel, "(nada que restaurar)")
    ruta = os.path.join(raiz, JSON)
    texto = leer(ruta)
    if LINEAS_JSON in texto:
        escribir(ruta, texto.replace(LINEAS_JSON, ""))
        print("quitadas las 4 líneas de", JSON, "(el resto de panel.json no se toca)")
        hecho = True
    print("Listo: reinicie el panel." if hecho else "No había nada que deshacer.")


def aplicar(raiz):
    nuevos, ya = {}, []
    for rel in PY:
        texto = leer(os.path.join(raiz, rel))
        if MARCAS[rel] in texto:
            ya.append(rel)
            continue
        for que, viejo, nuevo in CAMBIOS[rel]:
            n = texto.count(viejo)
            if n != 1:
                salir("%s: no encuentro el bloque «%s» (%d veces). Esta copia difiere de la que "
                      "revisé (¿se aplicó arreglar_almacen.py u otro cambio?). No se cambió "
                      "nada: mándeme ese archivo." % (rel, que, n))
            texto = texto.replace(viejo, nuevo)
        nuevos[rel] = texto
    if ya and nuevos:
        salir("Solo uno de los dos .py tiene el parche (%s). No se cambió nada: "
              "ejecute --deshacer y vuelva a aplicar." % ", ".join(ya))
    if ya:
        print("El parche ya estaba aplicado en los .py.")
    # Comprobar que compilan antes de escribir nada.
    with tempfile.TemporaryDirectory() as tmp:
        for rel, texto in nuevos.items():
            prueba = os.path.join(tmp, os.path.basename(rel))
            with open(prueba, "w", encoding="utf-8", newline="") as f:
                f.write(texto)
            try:
                py_compile.compile(prueba, doraise=True)
            except py_compile.PyCompileError as error:
                salir("El resultado de %s no compila (%s). No se cambió nada." % (rel, error))
    for rel, texto in nuevos.items():
        ruta = os.path.join(raiz, rel)
        if not os.path.exists(ruta + SUFIJO):
            shutil.copy2(ruta, ruta + SUFIJO)
        escribir(ruta, texto)
        print("parchado    ", rel, "(copia: %s)" % os.path.basename(ruta + SUFIJO))
    ruta = os.path.join(raiz, JSON)
    texto = leer(ruta)
    if "tolerancia_paso_mm" in texto:
        print("panel.json ya tiene los valores nuevos.")
    elif texto.count(ANCLA_JSON) == 1:
        escribir(ruta, texto.replace(ANCLA_JSON, ANCLA_JSON + LINEAS_JSON))
        print("panel.json   + 4 valores en «brazo»")
    else:
        print("panel.json difiere: no lo toqué. El código usa estos valores si faltan; "
              "para fijarlos, agregue en «brazo»:\n" + LINEAS_JSON.rstrip())
    print("Listo: reinicie el panel (Ctrl+C y python3 panel.py). Para volver atrás: "
          "python3 arreglar_alcance.py --deshacer")


def main():
    ap = argparse.ArgumentParser(description="Parche de alcance del brazo (reversible).")
    ap.add_argument("--deshacer", action="store_true")
    ap.add_argument("--carpeta", help="carpeta panel_granprix (por defecto, la del script)")
    args = ap.parse_args()
    raiz = args.carpeta or os.path.dirname(os.path.abspath(__file__))
    falta = [r for r in PY + (JSON,) if not os.path.exists(os.path.join(raiz, r))]
    if falta:
        salir("No encuentro %s en %s. Ejecútelo dentro de la carpeta panel_granprix (junto a "
              "panel.py) o use --carpeta." % (", ".join(falta), raiz))
    deshacer(raiz) if args.deshacer else aplicar(raiz)


if __name__ == "__main__":
    main()
