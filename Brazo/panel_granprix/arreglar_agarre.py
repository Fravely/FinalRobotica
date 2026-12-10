#!/usr/bin/env python3
"""Corrige el error "el controlador no ejecutó el movimiento" al ir a recoger el cubo.

Uso, desde la carpeta donde está panel.py:
    python3 arreglar_agarre.py              # aplica el arreglo y lo comprueba
    python3 arreglar_agarre.py --deshacer   # vuelve a como estaba

No abre el puerto del brazo ni lo mueve.
"""
import ast
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
OPER = RAIZ / "granprix_panel" / "operaciones.py"
CONFIG = RAIZ / "config" / "panel.json"
POSES = RAIZ / "config" / "poses.json"
COPIA = ".antes_agarre"
ALTURA_NUEVA = 25.0

ORIGINAL = '''    def tomar(self, coords: List[float], nombre: str) -> Optional[int]:
        b = self.cfg["brazo"]
        altura = float(self.cfg["acciones"]["altura_aproximacion_mm"])
        piso = self.z_minimo()
        arriba = self.sobre(coords, altura)
        self.abrir_pinza()
        self.brazo.mover_coords(arriba, b["velocidad"], z_minimo=piso)
        self.brazo.mover_coords(coords, b["velocidad_aproximacion"], lineal=True, z_minimo=piso)
        valor = self.cerrar_pinza()
        umbral = b.get("umbral_pinza_vacia")
        self.brazo.mover_coords(arriba, b["velocidad_aproximacion"], lineal=True, z_minimo=piso)
        if umbral is not None and valor is not None and valor <= int(umbral):
            raise PinzaVacia("la pinza cerró vacía en %s (lectura %d, umbral %d)"
                             % (nombre, valor, int(umbral)))
        return valor

    def dejar(self, coords: List[float], nombre: str) -> None:
        b = self.cfg["brazo"]
        altura = float(self.cfg["acciones"]["altura_aproximacion_mm"])
        piso = self.z_minimo()
        arriba = self.sobre(coords, altura)
        self.brazo.mover_coords(arriba, b["velocidad"], z_minimo=piso)
        self.brazo.mover_coords(coords, b["velocidad_aproximacion"], lineal=True, z_minimo=piso)
        self.abrir_pinza()
        self.brazo.mover_coords(arriba, b["velocidad_aproximacion"], lineal=True, z_minimo=piso)
'''

NUEVO = '''    def tomar(self, coords: List[float], nombre: str) -> Optional[int]:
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
'''

PRUEBA = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from granprix_panel.brazo import ErrorBrazo
from granprix_panel.configuracion import Archivos
from granprix_panel.operaciones import Operaciones
a = Archivos(Path(sys.argv[1]) / "config")
z = 213.0
punto = [-70.0, -210.0, z, -175.7, -2.9, -124.2]

class Falso:                                   # brazo de mentira: no abre ningún puerto
    def __init__(self, techo, sin_recta=False):
        self.techo, self.sin_recta, self.hechos = techo, sin_recta, []
    def mover_coords(self, c, v=None, lineal=False, z_minimo=None):
        if c[2] > self.techo or (lineal and self.sin_recta):
            raise ErrorBrazo("el controlador no ejecutó el movimiento")
        self.hechos.append((round(c[2] - z), lineal))
    def pinza(self, valor, velocidad=None):
        self.hechos.append("pinza")
        return valor

h = float(a.panel["acciones"]["altura_aproximacion_mm"])
alto, bajo = round(h), round(h * 0.6)
casos = [
    ("todo alcanzable", Falso(999), ["pinza", (alto, False), (0, True), "pinza", (alto, True)]),
    ("arriba muy alto", Falso(z + h * 0.7), ["pinza", (bajo, False), (0, True), "pinza", (bajo, True)]),
    ("sin modo recto", Falso(999, True), ["pinza", (alto, False), (0, False), "pinza", (alto, False)]),
]
bien = True
for nombre, brazo, esperado in casos:
    Operaciones(brazo, a).tomar(punto, "el carro")
    ok = brazo.hechos == esperado
    bien = bien and ok
    print("  %-18s %s" % (nombre, "OK" if ok else "FALLA %s" % brazo.hechos))
try:
    Operaciones(Falso(z - 5), a).tomar(punto, "el carro")
    ok = False
except ErrorBrazo as error:
    ok = "fuera de alcance" in str(error)
print("  %-18s %s" % ("fuera de alcance", "OK" if ok else "FALLA"))
sys.exit(0 if bien and ok else 1)
'''


class Fallo(Exception):
    pass


# --------------------------------------------------------------- cálculo del alcance (estimado)
def alcance():
    """Con un modelo del MyCobot 280 estima si el brazo llega a la pose carro_agarre."""
    import numpy as np
    dh = [(131.22, 0, 90, 0), (0, -110.4, 0, -90), (0, -96, 0, 0),
          (63.4, 0, 90, -90), (75.05, 0, -90, 90), (45.6, 0, 0, 0)]
    extremo = np.array([-0.84, 1.97, 3.03])
    lim = np.array([(-168, 168), (-135, 90), (-150, 150), (-145, 145), (-165, 165),
                    (-180, 180)], float)

    def fk(q):
        T = np.eye(4)
        for ang, (d, a, al, des) in zip(q, dh):
            t, al = math.radians(ang + des), math.radians(al)
            c, s, ca, sa = math.cos(t), math.sin(t), math.cos(al), math.sin(al)
            T = T @ np.array([[c, -s * ca, s * sa, a * c], [s, c * ca, -c * sa, a * s],
                              [0, sa, ca, d], [0, 0, 0, 1]])
        return T

    def giro(rx, ry, rz):
        rx, ry, rz = map(math.radians, (rx, ry, rz))
        X = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
        Y = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
        Z = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
        return Z @ Y @ X

    def llega(c, semilla):
        R, p = giro(*c[3:]), np.array(c[:3], float)

        def resto(q):
            T = fk(q)
            return np.r_[T[:3, 3] + T[:3, :3] @ extremo - p, (T[:3, :3] - R).ravel() * 60]

        azar = np.random.default_rng(0)
        for k in range(8):
            q = np.array(semilla, float) + (0 if k == 0 else azar.normal(0, 25, 6))
            q = np.clip(q, lim[:, 0], lim[:, 1])
            lam, r = 1.0, resto(q)
            for _ in range(60):
                J = np.array([(resto(q + e) - r) / 1e-4 for e in np.eye(6) * 1e-4]).T
                paso = np.linalg.solve(J.T @ J + lam * np.eye(6), -J.T @ r)
                qn = np.clip(q + paso, lim[:, 0], lim[:, 1])
                rn = resto(qn)
                if rn @ rn < r @ r:
                    q, r, lam = qn, rn, max(lam / 3, 1e-4)
                else:
                    lam *= 4
                if np.abs(r).max() < 0.5:
                    return True
                if lam > 1e6:
                    break
        return False

    pose = json.loads(POSES.read_text(encoding="utf-8"))["carro_agarre"]
    c, q = pose["coords"], pose["angulos"]
    radio = math.hypot(c[0], c[1])

    def mover(cm_afuera, subir):
        f = 1 + cm_afuera * 10 / radio
        return [c[0] * f, c[1] * f, c[2] + subir] + c[3:]

    encima = next((h for h in range(40, -1, -5) if llega(mover(0, h), q)), None)
    lejos = llega(mover(2, 0), q)
    print("  carro_agarre %s, a %.0f mm de la base" % ([round(v) for v in c[:3]], radio))
    if encima is None:
        print("  el modelo no logra reproducir esa pose; no doy estimación")
        return
    print("  sobre ese punto el brazo llega a unos %d mm de altura" % encima)
    print("  un cubo 2 cm más lejos de la base: %s" % ("alcanzable" if lejos else "NO se alcanza"))
    if encima < 40 or not lejos:
        print("  RECOMENDADO: acerca la parada del carro unos 3 cm a la base, vuelve a enseñar")
        print("  carro_agarre y recalibra la cámara.")


def validar(texto):
    try:
        arbol = ast.parse(texto)
    except SyntaxError as error:
        raise Fallo("error de sintaxis en la línea %s" % error.lineno)
    clase = next((n for n in arbol.body
                  if isinstance(n, ast.ClassDef) and n.name == "Operaciones"), None)
    metodos = [n.name for n in clase.body if isinstance(n, ast.FunctionDef)] if clase else []
    for nombre in ("tomar", "dejar", "ir_encima", "recta", "comprobar_distancia"):
        if metodos.count(nombre) != 1:
            raise Fallo("el método %s no quedó una sola vez" % nombre)


def nuevo_operaciones(texto):
    a, b = texto.find("    def tomar("), texto.find("    def comprobar_distancia(")
    if a < 0 or b < a:
        raise Fallo("no encuentro tomar() en operaciones.py")
    actual = texto[a:b].strip()
    if actual == NUEVO.strip():
        return texto
    if actual != ORIGINAL.strip():
        raise Fallo("tu tomar()/dejar() es distinto del que revisé; mándame operaciones.py")
    texto = texto[:a] + NUEVO + "\n" + texto[b:]
    validar(texto)
    return texto


def nuevo_config(texto):
    try:
        datos = json.loads(texto)
        altura = datos["acciones"]["altura_aproximacion_mm"]
    except (ValueError, KeyError, TypeError) as error:
        raise Fallo("no pude leer panel.json: %s" % error)
    if altura != 40:
        return texto
    datos["acciones"]["altura_aproximacion_mm"] = ALTURA_NUEVA
    return json.dumps(datos, indent=2, ensure_ascii=False) + "\n"


def deshacer():
    for ruta in (OPER, CONFIG):
        copia = Path(str(ruta) + COPIA)
        if copia.is_file():
            shutil.copy2(str(copia), str(ruta))
            print("restaurado", ruta.name)
        else:
            print("no hay copia de", ruta.name)
    print("Reinicia el panel (Ctrl+C y python3 panel.py).")


def main():
    if not (RAIZ / "panel.py").is_file() or not OPER.is_file() or not CONFIG.is_file():
        print("Pon arreglar_agarre.py en la carpeta donde está panel.py. Ahora está en:", RAIZ)
        return 1
    if "--deshacer" in sys.argv:
        deshacer()
        return 0
    print("Carpeta:", RAIZ)
    try:                                   # primero se preparan los dos; luego se escribe
        oper = nuevo_operaciones(OPER.read_text(encoding="utf-8"))
        config = nuevo_config(CONFIG.read_text(encoding="utf-8"))
    except Fallo as error:
        print("NO se cambió nada ->", error)
        return 1
    for ruta, texto in ((OPER, oper), (CONFIG, config)):
        copia = Path(str(ruta) + COPIA)
        if not copia.exists():
            shutil.copy2(str(ruta), str(copia))
        ruta.write_text(texto, encoding="utf-8")
        print("%-15s listo, copia en %s" % (ruta.name, copia.name))
    print("Prueba con un brazo de mentira:")
    if subprocess.call([sys.executable, "-c", PRUEBA, str(RAIZ)], cwd=str(RAIZ)) != 0:
        print("LA PRUEBA FALLÓ: manda una captura de esta pantalla.")
        return 1
    print("Alcance estimado en tu robot (tarda unos segundos):")
    try:
        alcance()
    except Exception as error:             # es solo informativo
        print("  no se pudo calcular:", error)
    print("LISTO. Reinicia el panel: Ctrl+C y python3 panel.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
