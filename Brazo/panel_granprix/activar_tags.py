#!/usr/bin/env python3
"""Activa en el panel la lectura del color por el AprilTag del cubo y, si no se ve
el tag, por el color de la cara lisa. (Versión 2)

Uso, desde la carpeta donde está panel.py:
    python3 activar_tags.py              # aplica los cambios y los comprueba
    python3 activar_tags.py --deshacer   # vuelve a como estaba

No abre la cámara ni mueve el brazo.
"""
import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VISION = RAIZ / "granprix_panel" / "vision.py"
CONFIG = RAIZ / "config" / "panel.json"
COPIA = ".antes_tags"
TAGS = {"1": "azul", "2": "verde", "3": "rojo", "4": "amarillo"}

BLOQUE = '''_buscador_tags = None


def buscar_tags(gris):
    """AprilTags tag36h11 de una imagen en gris: lista de (id, esquinas 4x2)."""
    global _buscador_tags
    import cv2
    if _buscador_tags is None:
        aruco = cv2.aruco
        diccionario = aruco.getPredefinedDictionary(aruco.DICT_APRILTAG_36h11)
        nuevo = hasattr(aruco, "ArucoDetector")      # OpenCV 4.7 o superior
        parametros = aruco.DetectorParameters() if nuevo else aruco.DetectorParameters_create()
        # El borde negro del cubo rodea al tag: con el valor por defecto (0.125)
        # OpenCV puede juntar los dos cuadrados y no leer el de dentro.
        parametros.minMarkerDistanceRate = 0.02
        if nuevo:
            _buscador_tags = aruco.ArucoDetector(diccionario, parametros).detectMarkers
        else:
            _buscador_tags = lambda g: aruco.detectMarkers(g, diccionario, parameters=parametros)
    esquinas, ids, _ = _buscador_tags(gris)
    if ids is None:
        return []
    return [(int(i), e.reshape(4, 2)) for e, i in zip(esquinas, ids.ravel())]


def detectar_tag(cuadro, color: str, tags: Dict[str, str], roi: Sequence[float],
                 area_min: float, t: float = 0.0, n: int = 0) -> Deteccion:
    """Cubo del color pedido según el id de su AprilTag, con el centro dentro de la ROI."""
    import cv2
    alto, ancho = cuadro.shape[:2]
    x0, y0, x1, y1 = roi_en_pixeles(roi, ancho, alto)
    gris = cv2.cvtColor(cuadro, cv2.COLOR_BGR2GRAY)
    mejor, mejor_area = None, 0.0
    for tag_id, esquinas in buscar_tags(gris):
        if tags.get(str(tag_id)) != color:
            continue
        cx, cy = esquinas.mean(axis=0)
        if not (x0 <= cx < x1 and y0 <= cy < y1):
            continue
        area = float(cv2.contourArea(esquinas))
        if area > mejor_area:
            mejor, mejor_area = esquinas, area
    if mejor is None or mejor_area < area_min:
        return Deteccion(False, color, t, n, area=mejor_area)
    cx, cy = mejor.mean(axis=0)
    return Deteccion(True, color, t, n, (float(cx), float(cy)), mejor_area,
                     cv2.boundingRect(mejor))
'''

PROCESAR = '''    def procesar(self, cuadro, t: float, n: int) -> Deteccion:
        area_min = float(self.cfg["area_min_px"])
        if self.cfg.get("metodo", "color") == "tag":
            d = detectar_tag(cuadro, self.color, self.cfg["tags"], self.cfg["roi"],
                             area_min, t, n)
            if d.encontrado:
                return d
            # Sin tag de ese color a la vista: se busca la cara de color liso. Se pide una
            # mancha grande para no confundir cables, fondo o dedos con un cubo.
            area_min = float(self.cfg.get("area_min_color_px", 10000))
        return detectar(cuadro, self.color, self.cfg["rangos"], self.cfg["roi"], area_min, t, n)
'''

PRUEBA = r'''
import sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, sys.argv[1])
from granprix_panel.configuracion import Archivos
from granprix_panel.vision import ProcesadorVision
v = Archivos(Path(sys.argv[1]) / "config").panel["vision"]
print("  metodo que leerá el panel:", v.get("metodo"), "(y color si no ve el tag)")
bien = v.get("metodo") == "tag"
d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
dibujar = getattr(cv2.aruco, "generateImageMarker", None) or cv2.aruco.drawMarker

def detecta(img, color):                       # el mismo método que usa el panel
    class Falso:
        pass
    yo = Falso()
    yo.color, yo.cfg = color, v
    return ProcesadorVision.procesar(yo, img, 0.0, 0).encontrado

def centrar(parche):
    img = np.full((480, 640, 3), 190, np.uint8)
    alto, ancho = parche.shape[:2]
    y, x = (480 - alto) // 2, (640 - ancho) // 2
    img[y:y + alto, x:x + ancho] = parche
    return img

for tag, color in sorted(v["tags"].items()):
    m = dibujar(d, int(tag), 200)
    m = np.pad(np.pad(m, 34, constant_values=225), 20, constant_values=30)  # cubo con tag
    con_tag = detecta(centrar(cv2.cvtColor(m, cv2.COLOR_GRAY2BGR)), color)
    r = v["rangos"][color]
    tono = sum(r["h"][0]) // 2
    cara = np.uint8([[[tono, max(190, r["s_min"] + 30), max(200, r["v_min"] + 30)]]])
    cara = np.tile(cv2.cvtColor(cara, cv2.COLOR_HSV2BGR), (260, 260, 1))     # cara lisa
    lisa = detecta(centrar(cara), color)
    print("  id %s %-9s  tag: %-5s  cara lisa: %s" % (
        tag, color, "OK" if con_tag else "FALLA", "OK" if lisa else "FALLA"))
    bien = bien and con_tag and lisa
sys.exit(0 if bien else 1)
'''


class Fallo(Exception):
    pass


def validar_vision(texto):
    try:
        arbol = ast.parse(texto)
    except SyntaxError as error:
        raise Fallo("error de sintaxis en la línea %s" % error.lineno)
    funciones = [n.name for n in ast.walk(arbol) if isinstance(n, ast.FunctionDef)]
    arriba = {n.name: n for n in arbol.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for nombre in ("detectar", "buscar_tags", "detectar_tag"):
        if nombre not in arriba or funciones.count(nombre) != 1:
            raise Fallo("la función %s no quedó una sola vez" % nombre)
    clase = arriba.get("ProcesadorVision")
    metodos = [n.name for n in clase.body if isinstance(n, ast.FunctionDef)] if clase else []
    if metodos.count("procesar") != 1 or "_bucle" not in metodos:
        raise Fallo("procesar no quedó dentro de ProcesadorVision")


def nuevo_vision(texto):
    """Rehace las dos zonas que cambian, estén como estén (sin editar o a medias)."""
    fin = "(bx + x0, by + y0, bw, bh))\n"          # última línea de detectar()
    i, j = texto.find(fin), texto.find("class DetectorQuietud:")
    if i < 0 or j < i:
        raise Fallo("no encuentro detectar() o DetectorQuietud")
    texto = texto[:i + len(fin)] + "\n\n" + BLOQUE + "\n\n" + texto[j:]
    a, b = texto.find("def procesar("), texto.find("    def _bucle(")
    if a < 0 or b < a:
        raise Fallo("no encuentro procesar()")
    a = texto.rfind("\n", 0, a) + 1
    texto = texto[:a] + PROCESAR + "\n" + texto[b:]
    validar_vision(texto)
    return texto


def nuevo_config(texto):
    try:
        datos = json.loads(texto)
    except ValueError:
        # Error típico al pegar las dos líneas: se quitan y se vuelve a intentar.
        resto = [li for li in texto.splitlines(True)
                 if not li.strip().startswith(('"metodo"', '"tags"'))]
        resto = [li.rstrip() + ",\n" if li.strip().startswith('"area_min_px"')
                 and not li.rstrip().endswith(",") else li for li in resto]
        try:
            datos = json.loads("".join(resto))
        except ValueError as error:
            raise Fallo("JSON mal escrito: %s" % error)
    if not isinstance(datos.get("vision"), dict):
        raise Fallo('falta la sección "vision"')
    datos["vision"]["metodo"] = "tag"
    datos["vision"]["tags"] = dict(TAGS)
    datos["vision"].setdefault("area_min_color_px", 10000)
    # El fondo rosado y los dedos entraban como rojo (saturación cerca de 60 a 120);
    # la cara roja del cubo ronda 190. Solo se cambia si sigue el valor de fábrica.
    rojo = datos["vision"].get("rangos", {}).get("rojo", {})
    if rojo.get("s_min") == 80:
        rojo["s_min"] = 130
    return json.dumps(datos, indent=2, ensure_ascii=False) + "\n"


def preparar(ruta, transformar):
    """Prueba con el archivo actual y, si está dañado, con sus copias de respaldo."""
    motivos = []
    for origen in (ruta, Path(str(ruta) + COPIA), Path(str(ruta) + ".bak")):
        if not origen.is_file():
            continue
        try:
            return transformar(origen.read_text(encoding="utf-8")), origen
        except Fallo as error:
            motivos.append("%s: %s" % (origen.name, error))
    raise Fallo("; ".join(motivos))


def paneles_abiertos():
    abiertos = []
    for proceso in Path("/proc").glob("[0-9]*"):
        try:
            args = [a.decode() for a in (proceso / "cmdline").read_bytes().split(b"\0") if a]
            if not args or "python" not in os.path.basename(args[0]):
                continue
            for a in args[1:]:
                if os.path.basename(a) == "panel.py":
                    ruta = os.path.realpath(os.path.join(os.readlink(str(proceso / "cwd")), a))
                    abiertos.append((proceso.name, Path(ruta).parent))
        except (OSError, UnicodeDecodeError):
            continue
    return abiertos


def deshacer():
    for ruta in (VISION, CONFIG):
        copia = Path(str(ruta) + COPIA)
        if copia.is_file():
            shutil.copy2(str(copia), str(ruta))
            print("restaurado", ruta.name)
        else:
            print("no hay copia de", ruta.name)
    print("Reinicia el panel (Ctrl+C y python3 panel.py).")


def main():
    if not (RAIZ / "panel.py").is_file() or not VISION.is_file() or not CONFIG.is_file():
        print("Pon activar_tags.py en la carpeta donde está panel.py. Ahora está en:", RAIZ)
        return 1
    if "--deshacer" in sys.argv:
        deshacer()
        return 0
    print("Carpeta:", RAIZ)
    try:                                   # primero se preparan los dos; luego se escribe
        vision, de_vision = preparar(VISION, nuevo_vision)
        config, de_config = preparar(CONFIG, nuevo_config)
    except Fallo as error:
        print("NO se cambió nada ->", error)
        return 1
    for ruta, texto, origen in ((VISION, vision, de_vision), (CONFIG, config, de_config)):
        copia = Path(str(ruta) + COPIA)
        if not copia.exists():
            shutil.copy2(str(ruta), str(copia))
        ruta.write_text(texto, encoding="utf-8")
        nota = "" if origen == ruta else " (reconstruido desde %s)" % origen.name
        print("%-11s actualizado, copia en %s%s" % (ruta.name, copia.name, nota))
    print("Prueba sin cámara:")
    if subprocess.call([sys.executable, "-c", PRUEBA, str(RAIZ)], cwd=str(RAIZ)) != 0:
        print("LA PRUEBA FALLÓ: manda una captura de esta pantalla.")
        return 1
    abiertos = paneles_abiertos()
    if not abiertos:
        print("LISTO. Abre el panel con: python3 panel.py")
    for pid, carpeta in abiertos:
        if carpeta == RAIZ:
            print("LISTO. El panel está abierto (proceso %s): ciérralo con Ctrl+C "
                  "y ejecuta otra vez python3 panel.py" % pid)
        else:
            print("OJO: el panel abierto (proceso %s) es de OTRA carpeta: %s" % (pid, carpeta))
            print("     Copia activar_tags.py allí y ejecútalo en esa carpeta.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
