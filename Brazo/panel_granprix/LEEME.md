# Panel de control del JetCobot · GranPrix

Panel web para el JetCobot 03 (Jetson `172.32.1.7`, brazo en `/dev/ttyUSB0` a 1 000 000
baudios). Se abre desde el navegador de cualquier laptop de la misma red.

## 1. Arquitectura

```
 Laptop (navegador)                         Jetson del JetCobot
 ┌──────────────────────┐   HTTP :8080   ┌────────────────────────────────────────────┐
 │ panel (HTML + JS)     │ ─────────────► │ panel.py  (UN solo proceso)                 │
 │  · video MJPEG        │ ◄───────────── │  ├─ servidor.py   web, API JSON, video      │
 │  · estado cada 300 ms │                │  ├─ maquina.py    estados y reglas del reto │
 │  · órdenes con código │                │  │    └─ operaciones.py  tomar / dejar      │
 └──────────────────────┘                │  ├─ brazo.py      pymycobot ─► /dev/ttyUSB0 │
                                          │  ├─ camara.py     OpenCV   ─► /dev/video0   │
                                          │  ├─ vision.py     color, quietud, anotación │
                                          │  ├─ calibracion.py  píxeles ─► mm           │
                                          │  └─ stock.py      stock.json por estación   │
                                          └────────────────────────────────────────────┘
```

- **Un solo dueño del brazo y de la cámara.** Solo `panel.py` abre el puerto serie y la
  cámara; el navegador nunca habla con el robot. Así no se repite el choque entre notebooks,
  `sync_plan_nx` y otros programas. Antes de abrir, el panel revisa si otro proceso los usa
  y lo dice.
- **Servidor con la biblioteca estándar de Python.** No hay que instalar Flask ni nada:
  funciona aunque el Jetson no tenga internet. Usa OpenCV, numpy y pymycobot, que ya vienen
  en el Jetson. Streamlit no sirve aquí, porque reejecuta el programa en cada clic y perdería
  el puerto serie.
- **Solo el hilo de la máquina de estados mueve el brazo.** PARAR actúa de inmediato desde
  cualquier hilo.
- **Lo que se reutilizó:**
  - De **Logística 2**: los rangos de color HSV, la velocidad 35, la pinza (100 abierta,
    15 cerrada), el comando espaciado 50 ms, el plazo de lectura de 0,5 s, la llegada
    "cerca y quieto dos veces" con un reenvío, y que la pinza no se abre sola tras una falla.
  - De los **notebooks**: los límites de joints (`ctrl_joints`) y de coordenadas
    (`ctrl_coords`), las 10 poses de `ctrl_poses` como referencia y el `home`.

## 2. Archivos

| Archivo | Para qué |
|---|---|
| `panel.py` | Inicia todo. `--simulado` para probar sin robot |
| `granprix_panel/maquina.py` | Ciclo: observación, frenado + 2 s, acción, stock, salida del carro |
| `granprix_panel/operaciones.py` | Ir a una pose, tomar y dejar un cubo, huecos de las filas |
| `granprix_panel/brazo.py` | Acceso seguro a pymycobot (límites, plazos, PARAR) |
| `granprix_panel/camara.py`, `vision.py` | Captura, detección por color y video anotado |
| `granprix_panel/calibracion.py` | Corrección del punto de agarre con la cámara |
| `granprix_panel/stock.py` | Stock por estación y fila de reposición |
| `granprix_panel/servidor.py` | Web, API y video |
| `granprix_panel/simulador.py` | Brazo, carro y cámara simulados |
| `web/` | El panel (HTML, CSS y JavaScript) |
| `config/panel.json` | Parámetros (los edita el equipo) |
| `config/poses.json`, `calibracion.json`, `seleccion.json`, `stock.json` | Los crea el panel |
| `registros/ciclos.csv` | Una fila por ciclo, para la evidencia |
| `tests/` | 51 pruebas automáticas |

## 3. Arrancar en el Jetson

1. Suba `panel_granprix.zip` a la carpeta de inicio con **Upload** en Jupyter y, en la terminal:

   ```bash
   cd ~
   unzip -n -q panel_granprix.zip
   cd panel_granprix
   ```

2. Cierre los notebooks que usen el brazo o la cámara (`ctrl_joints`, `ctrl_coords`,
   `ctrl_poses`): **Kernel → Shut Down Kernel**. Cerrar la pestaña no basta.
3. Inicie el panel:

   ```bash
   python3 panel.py
   ```

   La terminal muestra el enlace, por ejemplo `http://172.32.1.7:8080/?t=3fa9c1`. Ábralo en
   la laptop. El código `t=` es necesario para mover el brazo: sin él, el panel solo muestra.
   Para un código fijo, ponga `"token": "1234"` en `config/panel.json`.
4. Para cerrar: **Ctrl+C**. El brazo se detiene, se cierra el puerto y se libera la cámara.

Si la terminal de Jupyter se cierra, el panel también. Para dejarlo corriendo aparte, use
`nohup python3 panel.py > panel.log 2>&1 &` y lea el enlace con `cat panel.log`.

## 4. Probar sin robot (cualquier PC)

```bash
pip install opencv-python numpy      # en el Jetson ya están
python3 panel.py --simulado
```

Abre el mismo panel con un brazo, un carro y una cámara simulados, y las poses ya
enseñadas. Sirve para ensayar Manual, Automatizar, los modos y el stock. Los tiempos del
simulador no dicen nada del robot real. Usa su propia carpeta, `config_simulado/`.

## 5. Primera puesta a punto (una sola vez por mesa)

Abra **Calibración y utilidades** en el panel. Tenga a alguien listo para pulsar PARAR.

1. **Enseñe las poses, en el orden de la lista.** Para cada una: *Soltar torque* (sostenga el
   brazo), llévelo con la mano, *Guardar aquí* y *Bloquear torque*.
   - *Observación*: la cámara mira la zona donde frena el carro. La pose `l2_escaneo` de
     Logística 2 es un buen punto de partida (*Poses de referencia*).
   - *Agarre en el carro*: la pinza abierta alrededor del cubo, con el carro en su punto de
     frenado.
   - *Almacén*, primer y último hueco: los extremos de la fila (6 huecos por defecto); los del
     medio se calculan.
   - *Reposición*, primer y último cubo: la fila de cubos del mismo color.
   - *Punto elevado*: donde se mantiene el cubo.
2. **Pruebe cada pose con *Ir*** a baja velocidad. Entre zonas, el brazo pasa por
   Observación; revise que ese camino esté libre.
3. **ROI:** ajuste la zona de detección para que cubra solo donde frena el carro y no la
   fila de reposición. El rectángulo blanco del video la muestra.
4. **Calibrar cámara:** con un cubo del color objetivo en el punto de agarre del carro, el
   brazo va a Observación y mueve la cámara 2 cm en X y en Y. Así calcula cuántos píxeles
   son un milímetro y corrige el agarre si el carro frena unos centímetros corrido (máximo
   4 cm). Sin calibración, el modo fijo recoge justo en el punto enseñado y el modo
   seguimiento no se puede usar. Si vuelve a enseñar Observación o el agarre, el panel borra
   la calibración.
5. **Pinza vacía:** cierre la pinza sin cubo (*Cerrar pinza*), mire el valor de *Pinza* en
   Joints y ponga en `config/panel.json` `"umbral_pinza_vacia"` un poco por encima (por
   ejemplo 2 → 8). Sin ese valor, el panel no detecta un agarre fallido.

## 6. Uso

- **Estación:** Id1 a Id4. Cada una trae su color (Id1 verde, Id2 rojo, Id3 verde, Id4
  azul) y se puede cambiar con *Color objetivo*. El video muestra al instante qué detecta.
- **Acción:**

  | Acción | Qué hace |
  |---|---|
  | Agarrar y guardar | Lleva el cubo al siguiente hueco del almacén. Stock +1 |
  | Agarrar y cambiar por otro color | Guarda el cubo (stock +1), toma uno de la fila de reposición y lo deja en el carro |
  | Agarrar y mantener en un punto elevado | Lo sube y lo mantiene 5 s; luego lo guarda (stock +1). Ver `tras_mantener` |
  | No hacer nada | Espera el frenado y no se mueve |

- **Modo:**
  - *Fijo (industrial)*: el brazo mira desde Observación, espera y baja a recoger.
  - *Seguimiento*: el brazo sigue el cubo con la cámara mientras el carro llega (hasta 8 cm
    alrededor de Observación) y recoge desde donde quedó.
- **Manual:** hace un solo ciclo con lo elegido, sin guardarlo. Si en 30 s no aparece un
  cubo quieto, avisa y se detiene.
- **Automatizar:** guarda la configuración (`config/seleccion.json`) y repite el ciclo con
  cada carro. El mismo botón pasa a ser *Detener automático*: si el brazo está en plena
  acción, termina esa acción y se detiene; para cortar ya, PARAR.
- **Stock:** cada cubo guardado suma 1 a la estación elegida y se guarda en
  `config/stock.json`. *Vaciar almacén* pone en 0 la estación elegida (retire antes los
  cubos); *Reponer fila* rellena la reposición.

### Reglas del reto implementadas

1. **Carro frenado por completo:** el cubo debe estar quieto 0,5 s (menos de 3 mm de
   variación con cámara calibrada; 8 px sin calibrar).
2. **Margen de 2 s:** recién entonces corre una cuenta de 2 s, visible en el panel y en el
   video. Si el cubo se mueve, la cuenta vuelve a cero. Las pruebas automáticas comprueban
   que nunca baja antes.
3. **Cubos en fila del mismo color:** el almacén y la reposición son filas de huecos; el
   hueco n se calcula entre el primero y el último enseñados.
4. **Un cubo por carro:** en automático, el cubo tiene que verse llegar en movimiento. Un
   cubo que siempre estuvo quieto (por ejemplo la fila de reposición, si quedó dentro de la
   ROI) se ignora. Si al pulsar Automatizar ya había un carro frenado, use Manual para ese.
5. **Antes de agarrar** se comprueba que haya hueco en el almacén y cubos de reposición.
   Así el brazo nunca queda con un cubo sin dónde dejarlo.

## 7. Seguridad

- **PARAR** (o la tecla **Esc** con el panel abierto) detiene el brazo y bloquea toda
  orden hasta *Rearmar*. La pinza no se abre sola: puede tener un cubo.
- Cualquier falla de movimiento detiene el brazo y deja el panel en **Error** hasta Rearmar.
  Para soltar un cubo retenido: *Rearmar* → *Abrir pinza*.
- Límites: joints de `ctrl_joints.ipynb`, coordenadas de `ctrl_coords.ipynb` y nunca más
  abajo que la pose baja enseñada más baja (−5 mm). Velocidad máxima 60.
- El panel no mueve nada al arrancar.
- Solo quien tiene el enlace con el código mueve el brazo.
- El software no reemplaza el corte de energía físico.

## 8. Parámetros principales (`config/panel.json`)

| Clave | Por defecto | Qué cambia |
|---|---|---|
| `freno.margen_s` | 2.0 | Espera tras el frenado (regla del reto) |
| `freno.ventana_s` | 0.5 | Tiempo quieto para dar el carro por frenado |
| `freno.exigir_llegada` | true | Ignorar cubos que nunca se movieron |
| `vision.roi` | [0, 0, 1, 1] | Zona de detección; mejor ajustarla desde el panel |
| `vision.rangos` | Logística 2 | HSV por color. El azul se bajó a S ≥ 60 (ver abajo) |
| `brazo.velocidad` | 35 | Velocidad de los movimientos (Logística 2) |
| `brazo.umbral_pinza_vacia` | null | Detección de agarre vacío (ver 5.5) |
| `acciones.altura_aproximacion_mm` | 40 | Altura desde donde baja en línea recta |
| `acciones.max_correccion_mm` | 40 | Cuánto puede corregirse el agarre con la cámara |
| `acciones.mantener_s` | 5 | Tiempo en el punto elevado |
| `acciones.tras_mantener` | "almacen" | "almacen", "carro" (lo devuelve) o "esperar" (botón Liberar) |
| `almacen.capacidad` | 6 | Huecos del almacén |
| `reposicion.cantidad`, `.color` | 6, "azul" | Cubos de la fila de reposición |
| `estaciones` | 1 verde, 2 rojo, 3 verde, 4 azul | Color de cada estación |

Sobre el azul: en las fotos de Logística 2 el cubo azul tiene saturación mediana 69. Con el
mínimo original (110) no se veía en 4 de 11 fotos; con 60 se ve en 10 de 11.

## 9. Problemas frecuentes

| Mensaje | Qué hacer |
|---|---|
| `/dev/ttyUSB0 ya está abierto por otro programa` | Cierre el kernel del notebook o el otro programa |
| `la cámara ... está abierta por otro programa` | Lo mismo con el notebook que usa la cámara |
| `el brazo no responde` | Encendido y cable; el JetCobot 03 usa 1 000 000 baudios |
| `cubo quieto que no se vio llegar` | Ajuste la ROI o use Manual para ese carro |
| `corrección de N mm mayor que el máximo` | El carro frenó lejos del punto enseñado |
| `el controlador no ejecutó el movimiento` | Punto fuera del alcance: vuelva a enseñar la pose |
| Un color no se detecta | Ajuste `vision.rangos` de ese color (baje `s_min`) |

## 10. Pruebas automáticas

```bash
python3 -m pytest tests          # 51 pruebas, unos 2 minutos, sin robot
```

Cubren la detección, la quietud, la calibración, el stock, el acceso al brazo (plazos,
límites y PARAR) y la máquina de estados. Esta última incluye la regla de frenado + 2 s,
el reinicio del margen, los ciclos guardar, cambiar y mantener, el seguimiento, la
calibración y el servidor web.

## 11. Supuestos por confirmar

- **Cambiar por otro color:** el cubo del carro se guarda (stock +1) y el nuevo sale de la
  fila de reposición.
- **Mantener:** al terminar, el cubo se guarda. También puede devolverse al carro o esperar
  el botón *Liberar* (`tras_mantener`).
- **El carro debe esperar** quieto hasta que el brazo termine la acción.
- **Id1 e Id3 tienen el mismo color (verde)**, como en el boceto. Si una debía ser amarilla,
  cámbielo en `estaciones` o con *Color objetivo*.
- **El protocolo MQTT queda fuera:** la arquitectura del repositorio GranPrix decía que el
  brazo no usa cámara y que el carro envía su pose por MQTT. Este panel decide con la cámara.
