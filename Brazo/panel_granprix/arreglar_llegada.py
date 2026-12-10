#!/usr/bin/env python3
"""Revierte la tolerancia adaptable de los ángulos, que rompía los movimientos a una pose.

Qué pasaba: mejoras_panel.py apretaba la tolerancia de llegada en proporción al tamaño del
paso, para que un ajuste de 1° no se diera por llegado sin que el servo se moviera. Pero este
brazo se asienta con cerca de 2° de error, así que en un movimiento corto entre dos poses la
tolerancia quedaba por debajo de lo que el brazo puede dar y el movimiento vencía el plazo:

    ErrorBrazo: no llegó a [114.3, -14.8, -22.7, -42.1, 14.3, -26.9] en 20 s
                (última lectura [114.9, -16.4, -23.9, -44.0, 13.4, -26.2])

Ese error es de 1,9° y tolerancia_grados vale 3,0: tenía que haber pasado.

Qué cambia:
  * La tolerancia de llegada vuelve a ser la de brazo.tolerancia_grados, sin apretarla.
  * El problema del paso de 1° se arregla como corresponde: en vez de exigir más precisión,
    se exige que la articulación SE HAYA DESPEGADO del punto de partida antes de dar el
    movimiento por bueno. Así un paso chico se cumple de verdad y uno normal no se estropea.
  * Si el controlador nunca baja is_moving (pasa con el brazo estirado, apoyado o forzando),
    basta con llevar CERCA_S = 1,5 s dentro de tolerancia. Antes se esperaba para siempre
    aunque el brazo ya estuviera donde debía.

Requiere mejoras_panel.py aplicado antes.

Uso, desde la carpeta donde está panel.py:
    python3 arreglar_llegada.py              # aplica y comprueba
    python3 arreglar_llegada.py --deshacer   # vuelve a como estaba

No abre el puerto del brazo ni lo mueve.
"""
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
COPIA = ".antes_llegada"
B = RAIZ / "granprix_panel" / "brazo.py"
TEST = RAIZ / "tests" / "test_llegada_angulos.py"

PRUEBA = '"""Llegada de los ángulos: el brazo real se asienta ~2° corto y eso debe bastar."""\nimport pytest\nfrom granprix_panel.brazo import BrazoJetCobot, ErrorBrazo\nfrom granprix_panel.configuracion import POR_DEFECTO\nfrom tests.test_brazo import RobotFalso\n\n\nclass RobotCorto(RobotFalso):\n    """Se queda a `desvio` grados del destino, como el JetCobot bajo su propio peso."""\n    def __init__(self, desvio=1.9, siempre_moviendo=False):\n        super().__init__()\n        self.desvio, self.siempre_moviendo = desvio, siempre_moviendo\n\n    def send_angles(self, a, v):\n        self.llamadas.append(("send_angles", list(a), v))\n        self.angulos = [x - self.desvio for x in a]\n\n    def send_angle(self, joint, angulo, v):\n        self.llamadas.append(("send_angle", joint, angulo, v))\n        self.angulos[int(joint) - 1] = angulo - self.desvio\n\n    def is_moving(self):\n        return 1 if self.siempre_moviendo else 0\n\n\ndef armar(robot):\n    b = BrazoJetCobot(dict(POR_DEFECTO["brazo"]))\n    b.robot, b.torque, b.conectado = robot, True, True\n    return b\n\n\n@pytest.mark.parametrize("salto", [2.0, 5.0, 40.0])\ndef test_se_acepta_asentarse_dentro_de_tolerancia(salto):\n    """El caso del laboratorio: el brazo se asienta 1,9° corto y tolerancia_grados es 3,0.\n\n    Falla solo en los movimientos CORTOS, que es lo que hace la calibración al ir de\n    carro_agarre a observacion: con la tolerancia atada al tamaño del paso, un salto de 5°\n    la dejaba en 1,5° y el brazo no puede dar eso."""\n    robot = RobotCorto(1.9)\n    robot.angulos = [0.0] * 6\n    b = armar(robot)\n    llegada = b.mover_angulos([salto] * 6, timeout=8.0)\n    assert llegada == pytest.approx([salto - 1.9] * 6, abs=0.01)\n\n\ndef test_fuera_de_tolerancia_sigue_fallando():\n    b = armar(RobotCorto(6.0))\n    with pytest.raises(ErrorBrazo, match="no llegó"):\n        b.mover_angulos([10.0] * 6, timeout=3.0)\n\n\ndef test_si_is_moving_nunca_baja_igual_termina():\n    """Antes se esperaba el plazo entero aunque el brazo ya estuviera en su sitio."""\n    b = armar(RobotCorto(0.5, siempre_moviendo=True))\n    import time\n    t0 = time.monotonic()\n    b.mover_angulos([20.0] * 6, timeout=12.0)\n    assert time.monotonic() - t0 < 6.0, "debería cortar por CERCA_S, no por el plazo"\n\n\ndef test_un_paso_chico_no_se_da_por_llegado_sin_moverse():\n    """El bug original: pedir 1° con tolerancia 3° devolvía \'llegado\' sin mover el servo."""\n    class Pegado(RobotFalso):\n        def send_angle(self, joint, angulo, v):\n            self.llamadas.append(("send_angle", joint, angulo, v))   # no se mueve\n    b = armar(Pegado())\n    b.angulos = [0.0] * 6\n    with pytest.raises(ErrorBrazo):\n        b.mover_joint(1, 1.0, timeout=5.0)\n\n\ndef test_un_paso_chico_que_si_se_mueve_termina_bien():\n    b = armar(RobotCorto(0.2))\n    assert b.mover_joint(1, 1.0)[0] == pytest.approx(0.8, abs=0.01)\n'

CAMBIOS = [('ESPACIO_ENTRE_COMANDOS_S = 0.05\n', 'ESPACIO_ENTRE_COMANDOS_S = 0.05\n# Si el controlador no baja is_moving (brazo estirado, apoyado o forzando), basta con haber\n# estado dentro de tolerancia este tiempo para dar el movimiento por terminado.\nCERCA_S = 1.5\n'), ('        self._exigir_torque()\n        inicio_ang = self.leer_angulos(intentos=2)\n        if inicio_ang is not None:\n            # Un paso chico no puede darse por llegado solo: con la tolerancia fija de 3°\n            # bastaba pedir 1° para que diera "llegado" sin que el servo se moviera.\n            salto = max(diferencia_angular(a, b) for a, b in zip(inicio_ang, destino))\n            tol = min(tol, max(0.4, 0.3 * salto))\n        self._llamar("send_angles", destino, v, orden=True)\n        limite = time.monotonic() + plazo\n        ultimo_envio = time.monotonic()\n        reenvios, estables, quieto_desde, actual = 0, 0, None, None\n', '        self._exigir_torque()\n        self._llamar("send_angles", destino, v, orden=True)\n        limite = time.monotonic() + plazo\n        ultimo_envio = time.monotonic()\n        reenvios, estables, quieto_desde, actual = 0, 0, None, None\n        cerca_desde = None\n'), ('                error = max(diferencia_angular(a, b) for a, b in zip(actual, destino))\n                estables = estables + 1 if (error <= tol and moviendo == 0) else 0\n                if estables >= 2:\n                    return actual\n                # Logística 2: un solo reenvío si quedó quieto cerca pero fuera de tolerancia.\n                ahora = time.monotonic()\n', '                error = max(diferencia_angular(a, b) for a, b in zip(actual, destino))\n                ahora = time.monotonic()\n                if error <= tol:\n                    cerca_desde = cerca_desde or ahora\n                    if moviendo == 0:\n                        estables += 1\n                    if estables >= 2 or ahora - cerca_desde >= CERCA_S:\n                        return actual\n                else:\n                    estables, cerca_desde = 0, None\n                # Logística 2: un solo reenvío si quedó quieto cerca pero fuera de tolerancia.\n'), ('        inicio = self.leer_angulos(intentos=2)\n        if inicio is not None:\n            # Con la tolerancia fija de 3° un paso de 1° se daba por llegado sin que el\n            # servo llegara a moverse. La tolerancia se ajusta al tamaño del paso.\n            salto = diferencia_angular(inicio[i], destino)\n            tol = min(tol, max(0.4, 0.3 * salto))\n        self._llamar("send_angle", joint, destino, v, orden=True)\n        t_inicio = t_envio = time.monotonic()\n        estables, reenvios, actual = 0, 0, inicio\n', '        inicio = self.leer_angulos(intentos=2)\n        salto = diferencia_angular(inicio[i], destino) if inicio is not None else 0.0\n        self._llamar("send_angle", joint, destino, v, orden=True)\n        t_inicio = t_envio = time.monotonic()\n        estables, reenvios, actual, cerca_desde = 0, 0, inicio, None\n'), ('                error = diferencia_angular(actual[i], destino)\n                estables = estables + 1 if (error <= tol and moviendo == 0) else 0\n                if estables >= 2:\n                    return actual\n', '                error = diferencia_angular(actual[i], destino)\n                # Un paso menor que la tolerancia (1° con tolerancia 3°) caía dentro de ella\n                # desde el primer instante y se daba por llegado sin que el servo se moviera.\n                # Por eso se exige, además, haberse despegado del punto de partida.\n                arranco = (inicio is None or salto < 0.5\n                           or diferencia_angular(actual[i], inicio[i]) >= min(0.5, 0.5 * salto))\n                if error <= tol and arranco:\n                    cerca_desde = cerca_desde or ahora\n                    if moviendo == 0:\n                        estables += 1\n                    if estables >= 2 or ahora - cerca_desde >= CERCA_S:\n                        return actual\n                else:\n                    estables, cerca_desde = 0, None\n')]


def fallo(mensaje):
    print("  ERROR: %s" % mensaje)
    sys.exit(1)


def deshacer():
    if TEST.exists() and (TEST.parent / (TEST.name + COPIA)).exists():
        TEST.unlink()
        (TEST.parent / (TEST.name + COPIA)).unlink()
        print("  tests/test_llegada_angulos.py eliminado")
    copia = B.with_suffix(B.suffix + COPIA)
    if not copia.exists():
        print("No había nada que deshacer (no existe ninguna copia %s)." % COPIA)
        return 0
    shutil.copy2(copia, B)
    copia.unlink()
    print("  brazo.py restaurado\nListo: 1 archivo como estaba.")
    return 0


def aplicar():
    print("Comprobando...")
    if not B.exists():
        fallo("no encuentro granprix_panel/brazo.py. ¿Está junto a panel.py?")
    if TEST.exists():
        fallo("ya existe tests/test_llegada_angulos.py: use --deshacer primero.")
    if B.with_suffix(B.suffix + COPIA).exists():
        fallo("ya existe una copia %s: el parche parece aplicado. Use --deshacer primero." % COPIA)
    texto = B.read_text(encoding="utf-8")
    if "CERCA_S" in texto:
        fallo("brazo.py ya trae este arreglo.")
    nuevo = texto
    for original, reemplazo in CAMBIOS:
        veces = nuevo.count(original)
        if veces != 1:
            fallo("en brazo.py esperaba 1 copia de un fragmento y encontré %d. ¿Aplicó "
                  "mejoras_panel.py primero? No se tocó nada." % veces)
        nuevo = nuevo.replace(original, reemplazo)

    print("  los 5 fragmentos coinciden")
    B.with_suffix(B.suffix + COPIA).write_text(texto, encoding="utf-8")
    B.write_text(nuevo, encoding="utf-8")
    print("  granprix_panel/brazo.py")
    TEST.write_text(PRUEBA, encoding="utf-8")
    (TEST.parent / (TEST.name + COPIA)).write_text("", encoding="utf-8")
    print("  tests/test_llegada_angulos.py (nuevo)")

    hubo = subprocess.run([sys.executable, "-m", "compileall", "-q",
                           str(RAIZ / "granprix_panel")], capture_output=True, text=True)
    if hubo.returncode != 0:
        print(hubo.stdout + hubo.stderr)
        print("  Algo quedó mal: deshaciendo.")
        deshacer()
        return 1
    print("  compila")
    print("""
Listo. Reinicie el panel (Ctrl+C y python3 panel.py).

La tolerancia de llegada vuelve a ser brazo.tolerancia_grados (3,0 en su config), que es
holgada para los 1,9° con que se asienta este brazo. Si aun así viera el mismo error con una
diferencia MAYOR de 3°, suba tolerancia_grados a 4,0 en config/panel.json y avíseme.

Para volver atrás: python3 arreglar_llegada.py --deshacer
""")
    return 0


if __name__ == "__main__":
    if "--deshacer" in sys.argv:
        sys.exit(deshacer())
    sys.exit(aplicar())
