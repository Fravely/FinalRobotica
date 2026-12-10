#!/usr/bin/env python3
"""Calibrar con el color elegido en la web, no solo con el verde.

Qué pasaba: _calibrar_camara leía el color de config/seleccion.json, y ese archivo solo se
escribe al pulsar Automatizar o Manual. Los botones de color de la web mandan la orden
"vista", que cambia lo que se ve en el video pero no guarda nada. Resultado: elegías rojo,
el video mostraba rojo, y al calibrar el panel seguía buscando el verde guardado, así que no
encontraba el cubo. Había que lanzar un ciclo antes, o editar seleccion.json a mano.

Ahora la calibración usa el color que se está viendo, y recurre al de seleccion.json solo si
no hay ninguno. No cambia nada más: seleccion.json se sigue escribiendo igual que antes.

Requiere mejoras_panel.py aplicado antes.

Uso, desde la carpeta donde está panel.py:
    python3 calibrar_cualquier_color.py              # aplica
    python3 calibrar_cualquier_color.py --deshacer   # vuelve a como estaba

No abre el puerto del brazo ni lo mueve.
"""
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
COPIA = ".antes_color"
M = RAIZ / "granprix_panel" / "maquina.py"
TEST = RAIZ / "tests" / "test_calibracion_color.py"

ORIGINAL = '    def _calibrar_camara(self) -> None:\n        color = self.archivos.seleccion["color"]\n        self.vision.fijar_color(color)\n'

NUEVO = '    def _calibrar_camara(self) -> None:\n        # El color que se está viendo en el video, no el de config/seleccion.json. Ese archivo\n        # solo se escribe al pulsar Automatizar o Manual, así que elegir rojo en la web y\n        # darle a Calibrar seguía midiendo el verde guardado: la cámara no encontraba el cubo.\n        color = self.vision.color or self.archivos.seleccion["color"]\n        self.vision.fijar_color(color)\n'

PRUEBA = '"""La calibración debe usar el color elegido en la web, no el guardado en seleccion.json."""\nimport copy\n\nimport pytest\n\nfrom tests.test_maquina import RAPIDO, apps, crear_app, esperar  # noqa: F401\n\n\ndef preparar(tmp_path, apps, color_cubo):\n    ajustes = copy.deepcopy(RAPIDO)\n    ajustes.setdefault("calibracion_camara", {}).update(\n        {"modo": "cartesiano", "tolerancia_mm": 25.0})\n    app = crear_app(tmp_path / "c", ajustes=ajustes, calibracion=False)\n    apps.append(app)\n    app.mundo.color_carro = color_cubo\n    for cubo in app.mundo.cubos:\n        cubo["color"] = color_cubo\n    assert esperar(lambda: app.mundo.carro["fase"] == "detenido", 15)\n    return app\n\n\ndef test_calibra_con_el_color_elegido_en_la_web(tmp_path, apps):\n    """seleccion.json dice verde, pero en la web se eligió rojo: debe calibrar con rojo."""\n    app = preparar(tmp_path, apps, "rojo")\n    assert app.archivos.seleccion["color"] == "verde"\n    ok, _ = app.orden("vista", {"color": "rojo"})          # el botón de color de la web\n    assert ok\n    ok, texto = app.orden("calibrar_camara", {})\n    assert ok, texto\n    assert esperar(lambda: not app.maquina.ocupado, 90)\n    c = app.archivos.calibracion\n    assert c, [e["texto"] for e in app.registro.eventos()][-5:]\n    assert c["color"] == "rojo", c\n    assert app.archivos.seleccion["color"] == "verde"      # no se tocó el archivo\n\n\ndef test_sin_elegir_nada_sigue_usando_el_guardado(tmp_path, apps):\n    app = preparar(tmp_path, apps, "verde")\n    ok, texto = app.orden("calibrar_camara", {})\n    assert ok, texto\n    assert esperar(lambda: not app.maquina.ocupado, 90)\n    assert (app.archivos.calibracion or {}).get("color") == "verde"\n'


def fallo(mensaje):
    print("  ERROR: %s" % mensaje)
    sys.exit(1)


def deshacer():
    hechos = 0
    if TEST.exists() and (TEST.parent / (TEST.name + COPIA)).exists():
        TEST.unlink()
        (TEST.parent / (TEST.name + COPIA)).unlink()
        print("  tests/test_calibracion_color.py eliminado")
        hechos += 1
    copia = M.with_suffix(M.suffix + COPIA)
    if copia.exists():
        shutil.copy2(copia, M)
        copia.unlink()
        print("  maquina.py restaurado")
        hechos += 1
    print("Listo: %d archivo(s) como estaban." % hechos if hechos
          else "No había nada que deshacer (no existe ninguna copia %s)." % COPIA)
    return 0


def aplicar():
    print("Comprobando...")
    if not M.exists():
        fallo("no encuentro granprix_panel/maquina.py. ¿Está junto a panel.py?")
    if M.with_suffix(M.suffix + COPIA).exists() or TEST.exists():
        fallo("el parche parece aplicado. Use --deshacer primero.")
    texto = M.read_text(encoding="utf-8")
    veces = texto.count(ORIGINAL)
    if veces != 1:
        if "self.vision.color or" in texto:
            fallo("maquina.py ya trae este arreglo.")
        fallo("en maquina.py esperaba 1 copia del fragmento y encontré %d. ¿Aplicó "
              "mejoras_panel.py primero? No se tocó nada." % veces)
    print("  coincide")
    M.with_suffix(M.suffix + COPIA).write_text(texto, encoding="utf-8")
    M.write_text(texto.replace(ORIGINAL, NUEVO), encoding="utf-8")
    print("  granprix_panel/maquina.py")
    TEST.write_text(PRUEBA, encoding="utf-8")
    (TEST.parent / (TEST.name + COPIA)).write_text("", encoding="utf-8")
    print("  tests/test_calibracion_color.py (nuevo)")
    hubo = subprocess.run([sys.executable, "-m", "compileall", "-q",
                           str(RAIZ / "granprix_panel")], capture_output=True, text=True)
    if hubo.returncode != 0:
        print(hubo.stdout + hubo.stderr)
        deshacer()
        return 1
    print("  compila")
    print("""
Listo. Reinicie el panel (Ctrl+C y python3 panel.py).

Para calibrar con otro color: pulse su botón de color (o la tecla J rojo, Z azul, Y
amarillo), compruebe que el video diga "Detectando rojo", y pulse Calibrar cámara.
Ya no hace falta lanzar un ciclo antes ni tocar config/seleccion.json.

Para volver atrás: python3 calibrar_cualquier_color.py --deshacer
""")
    return 0


if __name__ == "__main__":
    if "--deshacer" in sys.argv:
        sys.exit(deshacer())
    sys.exit(aplicar())
