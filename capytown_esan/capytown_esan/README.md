# capytown_esan 2.0 · GranPrix Delivery Semiautónomo

Paquete ROS 2 Humble (ament_python) para el carrito Yahboom MicroROS-Pi5 ("Roscar") del
equipo. Tiene lo de RC-0 sin cambios (odom_corrector, calibrate_beff, teleop_key, ...) y
todo lo que el reto final pide al carrito:

| Algoritmo del reto (sección 3) | Dónde está |
|---|---|
| Visión de tag: AprilTag 36h11 y pose con PnP, en el marco del dock | `nucleo/tag.py`, `nucleo/camara.py` |
| Planificador de tramo (giro = atan2 − θ, distancia = hipotenusa) | `nucleo/piloto.py` → `_planificar_tramo` |
| Ejecutor: giro y avance con las escalas (φ/ca, L/cd) | `nucleo/ejecutor.py` |
| Estimador de calibración con filtro α y paso limitado | `nucleo/escalas.py` |
| Reset de pose map → odom (REP-105) | `nucleo/geometria.py` → `map_a_odom`, tf publicada por `carrito` |
| Acople fino hasta 4 cm y 6° o 2 reintentos | `nucleo/acople.py` |
| Máquina de estados NAVEGANDO, ACOPLANDO, ESPERANDO, INTERCAMBIO, SALIENDO, FALLA | `nucleo/piloto.py` |
| Vigilante: para si se pierde el broker 1,5 s o hay bandera roja | `nucleo/mqtt_min.py` + `guardia_cmd` |
| Registro: video por vuelta, bag y CSV con hora común | `nucleo/registro.py`, `nucleo/camara.py` |
| Puente MQTT y tablero web (http://IP:8080) | `nucleo/contrato.py`, `nucleo/tablero.py` |

No necesita internet ni instalar nada en el robot. MQTT, el broker de prueba y la web usan
solo la biblioteca estándar de Python, y el tag se detecta con OpenCV (`cv2.aruco`), sin
`pupil_apriltags`.

---

## 1. Enviar el paquete al Roscar

La carpeta se llama `capytown_esan`, así que todos los comandos de RC-0 y del protocolo de la
Misión 1 siguen iguales. Va a `/home/pi/yahboomcar_ws/src/capytown_esan`, que dentro del
contenedor es `/root/yahboomcar_ws/src/capytown_esan`.

### A. Con el script (recomendado)

1. Descomprime `capytown_esan.zip` en Descargas, de modo que quede `Descargas\capytown_esan\package.xml`.
2. Conéctate al WiFi del robot (RosCar10) y abre PowerShell:

```powershell
cd $env:USERPROFILE\Downloads\capytown_esan
powershell -ExecutionPolicy Bypass -File .\herramientas\enviar_al_roscar.ps1
```

El script respalda el paquete que ya está en el robot, copia el nuevo, conserva el
`wheel_params.yaml` del robot (su calibración más reciente) y compila. Pide la clave de `pi`
tres veces.

### B. A mano

```powershell
cd $env:USERPROFILE\Downloads
ssh pi@10.42.0.1 "cp -r ~/yahboomcar_ws/src/capytown_esan ~/yahboomcar_ws/capytown_esan_respaldo"
scp -r .\capytown_esan pi@10.42.0.1:/home/pi/yahboomcar_ws/src/
ssh pi@10.42.0.1
```

En el robot:

```bash
cp ~/yahboomcar_ws/capytown_esan_respaldo/config/wheel_params.yaml ~/yahboomcar_ws/src/capytown_esan/config/   # conserva la calibración
docker exec -it ros2_dev bash
bash /root/yahboomcar_ws/src/capytown_esan/herramientas/instalar.sh
```

### Comprobar

Dentro del contenedor, con el bringup corriendo:

```bash
source /opt/ros/humble/setup.bash && source /root/yahboomcar_ws/install/setup.bash && export ROS_DOMAIN_ID=20
ros2 pkg executables capytown_esan        # 18 ejecutables
ros2 run capytown_esan diagnostico        # deja diagnostico_FECHA.txt (captura para el informe)
```

`instalar.sh` también copia `analizar_mision1.py`, `herramienta_apriltag.py` y las
plantillas CSV a `/root/yahboomcar_ws/mision1`, como pedía el M0 del protocolo, y crea
`/root/yahboomcar_ws/evidencia`.

---

## 2. Qué hay en el paquete

```
capytown_esan/
├── capytown_esan/
│   ├── odom_corrector.py, calibrate_beff.py, teleop_key.py,
│   │   run_square.py, error_odom.py, fake_robot.py     RC-0, sin cambios
│   ├── carrito.py           nodo de carrera: piloto + cámara + MQTT + evidencia + tablero
│   ├── guardia_cmd.py       único que publica /cmd_vel en carrera: E-STOP, límites, vigilante
│   ├── robot_simulado.py    placa, IMU y cámara simuladas para ensayar sin robot
│   ├── ensayo_giro.py       M2: giro con el ejecutor de carrera y registro en el CSV
│   ├── ensayo_recta.py      M1/M5: recta frenando por odometría (o por tiempo)
│   ├── medir_tag.py         M3: lecturas del tag (JSON compatible con analizar_mision1.py)
│   ├── calibrar_camara.py   intrínsecos con tablero de ajedrez -> config/camara.yaml
│   ├── calibrar_montaje.py  dónde está la cámara en el carrito (imprescindible)
│   ├── diagnostico.py       revisa entorno, cámara, tópicos, broker, NTP y disco
│   ├── estacion_simulada.py las 4 estaciones (y un Race Control mínimo) por MQTT
│   ├── broker_dev.py        broker MQTT de prueba
│   ├── analizar_tanda.py    resumen de la tanda para el informe + revisión de evidencia
│   └── nucleo/              la lógica sin ROS (se prueba con pytest en cualquier PC)
├── config/
│   ├── wheel_params.yaml    r = 0.03120 m y b_eff = 0.198 m (RC-0)
│   ├── carrera.yaml         todos los parámetros de la carrera, comentados
│   └── camara.yaml          intrínsecos (los escribe calibrar_camara)
├── launch/
│   ├── bringup.launch.py, sim.launch.py      RC-0
│   ├── carrera.launch.py    odom_corrector + guardia_cmd + carrito
│   └── carrera_sim.launch.py  lo mismo con robot_simulado
├── herramientas/            instalar.sh, enviar_al_roscar.ps1, mision1/
├── evidencia_rc0/           calibration_log.csv y linea_recta.csv de RC-0
├── scripts/                 imu_giro.py, prueba_1m.py, prueba_recta.py, recta_hasta.py (RC-0)
└── test/                    pytest, tanda simulada y prueba de integración
```

---

## 3. Misión 1 con las herramientas nuevas

El protocolo de la Misión 1 sigue valiendo. Las herramientas nuevas hacen lo mismo con menos
errores de anotación y con el mismo control que usará la carrera. Todas escriben en
`mision1_medidas.csv` de la carpeta actual: llenan las filas vacías de la plantilla.

Terminal 1, el bringup de siempre:

```bash
ros2 launch capytown_esan bringup.launch.py wheel_params:=/root/yahboomcar_ws/src/capytown_esan/config/wheel_params.yaml
```

Terminal 2, en `/root/yahboomcar_ws/mision1`:

| Paso | Comando | Qué deja |
|---|---|---|
| M0 | `ros2 run capytown_esan diagnostico` | informe de entorno, cámara y tópicos |
| Cámara | `ros2 run capytown_esan calibrar_camara --columnas 9 --filas 6 --cuadro-mm 25` | `config/camara.yaml` (fx, fy, cx, cy, distorsión) |
| Montaje | `ros2 run capytown_esan calibrar_montaje --dock 1` (carrito exacto en la cruz) | `montaje:` para pegar en `carrera.yaml` |
| M2b | `ros2 run capytown_esan ensayo_giro --angulo 90 --repetir 10` | 10 filas `giro` (M2b) |
| M2a | `ros2 run capytown_esan ensayo_giro --angulo 360 --repetir 10` | 10 filas `giro` (M2a) |
| M1 | `ros2 run capytown_esan ensayo_recta --repetir 10` | 10 filas `recta` |
| M3 | `ros2 run capytown_esan medir_tag --id 1 --max-cuadros 50 --salida m3_28cm.jsonl --anotada m3_28cm.png` y después `python3 analizar_mision1.py importar-tag m3_28cm.jsonl --id 1 >> mision1_medidas.csv` | 50 filas `tag` |
| M5 | `ros2 run capytown_esan ensayo_recta --distancia 2.0 --repetir 10` | llegadas de un tramo sin pit |
| Análisis | `python3 analizar_mision1.py analizar mision1_medidas.csv --json parametros.json` | parámetros para el simulador |

Notas:

- `ensayo_giro` y `ensayo_recta` publican directo en `/cmd_vel`: no corran `carrera.launch.py` ni `teleop_key` al mismo tiempo.
- Si `/odom` termina siempre por debajo del objetivo (por ejemplo, 88,4° pidiendo 90°), bajen `anticipo_deg` en `carrera.yaml` en esa diferencia. Lo mismo con `anticipo_m` en las rectas.
- **`calibrar_montaje` es imprescindible.** En el simulador del paquete, una cámara girada 1,5° sin corregir sube de 0,3 a 5 reintentos por tanda; con 3° casi ninguna llegada queda dentro de 6°. El giro se calcula con el rumbo al centro del tag, que sale muy preciso.

---

## 4. La carrera

### Lanzar

```bash
# terminal 1 (en lugar del bringup: carrera.launch.py ya incluye odom_corrector)
ros2 launch capytown_esan carrera.launch.py
```

El tablero queda en `http://10.42.0.1:8080` (hotspot del robot) o en
`http://192.168.50.1NN:8080` en la red de la carrera. «Iniciar» hace la cuenta 3-2-1 y el
carrito empieza en E1.

| Situación | Comando |
|---|---|
| Ensayo sin brazos ni broker | `ros2 launch capytown_esan carrera.launch.py estaciones:=local` |
| Ensayo con estaciones simuladas | terminal A: `ros2 run capytown_esan broker_dev`; terminal B: `ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 10 --race-control`; terminal C: `ros2 launch capytown_esan carrera.launch.py broker:=127.0.0.1` |
| Día de la tanda | `export GRANPRIX_MQTT_CLAVE=...` y `ros2 launch capytown_esan carrera.launch.py modo:=carrera equipo:=NN broker:=192.168.50.10` |
| Comparar estrategias | `estrategia:=recal`, `reset` o `abierta` (las tres del simulador) |

### Cómo es un pit (sección 7)

1. El carrito frena en el dock y empieza a contar el tiempo de pit.
2. **Medir.** Junta 8 imágenes del tag con el carrito quieto y toma la mediana: (dx, dy, dθ). El rumbo del tag se fusiona con el que cree la odometría, pesado por la incertidumbre de cada uno, y la posición sale del centro del tag, que es preciso. Esa primera medida es el "error antes" y alimenta el estimador de escalas.
3. **Acoplar.** Fuera de 3,5 cm o 5° (la tolerancia del reto menos un margen) hace un reintento: gira y avanza, o retrocede 12 cm y vuelve a entrar si el error es lateral. Son 2 como máximo; si sigue fuera, FALLA y hace falta un humano. Dentro de tolerancia pero a más de 1 cm o 1°, hace un ajuste fino barato, que no cuenta como reintento.
4. **Solicitar.** Publica la pose en `granprix/estacion/<n>/solicitud` y espera la respuesta. Si no responde en 4 s, reenvía una vez.
5. **Mientras la estación cambia la pieza**, sigue midiendo quieto: con ~90 imágenes la pose final es muy precisa.
6. **Reset y recalibración.** Corrige map → odom con la pose final (el "error después") y sale al siguiente dock.

En los últimos 70 cm de cada tramo, el carrito apunta al centro del tag del dock siguiente.
Ese rumbo sale de la posición del tag en la imagen, no de su giro, así que es muy preciso. En
la tanda simulada bajó los reintentos de 3,9 a 0,1 por tanda y las llegadas fuera de
tolerancia de 20 % a 0 %. Se desactiva con `servo_tag: false`.

### Seguridad

- Solo `guardia_cmd` publica `/cmd_vel`, siempre recortado a 0,20 m/s y 0,8 rad/s.
- **E-STOP** (botón rojo o tecla Esc en el tablero): `/cmd_vel` en cero al momento. En la prueba tardó 0,04 s.
- **Vigilante.** Si el broker no responde por 1,5 s, el carrito se detiene. En la prueba: 0,05 s si se cae el broker y 1,1 s si la red queda muda. Lo mismo pasa con la bandera roja de Race Control, y si el nodo `carrito` se cae, la guardia frena.

### Intervenciones

Cada acción del tablero después de «Iniciar» se publica en `granprix/eqNN/evento` como
`intervencion`, con subtipo web, teleoperacion, fisica o software y un número de episodio. El
contador del tablero aplica la regla de los 10 s sobre el mismo problema; por ejemplo, E-STOP
más liberar cuenta 1. «Declarar toque» registra un toque físico antes de que lo descubra el
video, que si no se declara cuenta 3.

### Evidencia (sección 9)

La evidencia queda en `/root/yahboomcar_ws/evidencia/tanda_FECHA_eqNN/`: `videos/lapNN.mp4`
(640×480 a 15 fps, con vuelta y tiempo encima), `bags/tanda/` (con `/pit/medicion` y
`/pit/calibracion`), y `sensores.csv`, `vueltas.csv`, `pits.csv`, `intervenciones.csv` y
`mensajes.csv`. Después de la tanda:

```bash
ros2 run capytown_esan analizar_tanda /root/yahboomcar_ws/evidencia/tanda_..._eq10 --prediccion prediccion.json
scp -r pi@10.42.0.1:/home/pi/yahboomcar_ws/evidencia .\evidencia     # en la laptop
```

`analizar_tanda` revisa los archivos y escribe `resumen_tanda.md`, `pits_error.png` y
`escalas.png`. Ahí salen el error antes y después, la evolución de las escalas, la predicción
contra el resultado y la lista de intervenciones: lo que piden las 2 páginas del informe.

---

## 5. Ensayar sin robot

En cualquier PC con ROS 2 Humble (o en el mismo Pi, con el robot apagado):

```bash
ros2 run capytown_esan broker_dev &
ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 10 --race-control &
ros2 launch capytown_esan carrera_sim.launch.py          # tablero en http://localhost:8080
ros2 launch capytown_esan carrera_sim.launch.py cam_yaw_deg:=1.5 kd:=1.03   # robustez
```

Sin ROS, la lógica completa se prueba con Python 3 en la laptop:

```bash
cd capytown_esan
python3 -m pytest test/ -q                     # 15 pruebas
python3 test/sim_tanda.py --semillas 20        # 20 tandas de 4 vueltas en segundos
python3 test/integracion_ros.py                # todos los nodos + MQTT + web, con rclpy falso
```

---

## 6. Pendientes

### Medir en el robot

| Valor en `carrera.yaml` | Cómo |
|---|---|
| `camara.montaje` | `calibrar_montaje` |
| `config/camara.yaml` | `calibrar_camara` (si no, se usa `fov_h_deg: 70`, aproximado) |
| `anticipo_m`, `anticipo_deg` | `ensayo_recta` y `ensayo_giro` |
| `sigma_tag_deg`, `sigma_giro_deg`, `sigma_avance_deg_m` | M3, M2 y M1 (`analizar_mision1.py`) |
| `tag_tamano_m` | regla sobre el tag impreso |
| `servo_s1`, `servo_s2` | solo si el soporte de la cámara no queda mirando al frente |

### Preguntar al docente

- Número de equipo y ROS_DOMAIN_ID: la placa quedó fija en 20 en RC-0, y el reto pide el número de equipo.
- `docks/dock_frames.yaml` y la convención de (dx, dy, dθ) del brazo. Aquí se usa la geometría de la sección 4: x hacia el tag, y a la izquierda.
- Nombres exactos de columnas de `validador_evidencia.py`.
- Qué es la "predicción firmada".
- Qué pasa si un pit dura más de 10 s.
- Si una vuelta con FALLA resuelta por un humano sigue siendo válida.

### No incluido

- El programa de la estación (JetCobot, `estacion/` y `deploy.sh`).
- La odometría visual del bono.
- El respeto del ACL lo verifica Race Control.

El contrato usado es el de `pc-race/contrato/modelos.py`: `v`, `ts` y los campos de cada
mensaje, más los del enunciado como campos opcionales.

---

## 7. Día de carrera

1. `ros2 run capytown_esan diagnostico`: cámara, tópicos, broker 192.168.50.10, NTP con menos de 50 ms y disco.
2. `carrera.yaml` con `equipo`, `montaje` medido y `modo: carrera`. Exportar `GRANPRIX_MQTT_CLAVE`.
3. `ROS_DOMAIN_ID` y `ROS_LOCALHOST_ONLY=1`, si el docente lo confirma.
4. Calentamiento (3 min, sin conteo): `ros2 launch capytown_esan carrera.launch.py modo:=carrera` y una vuelta con «Iniciar».
5. Tanda: carrito en la cruz de E1 mirando al sur, «Iniciar» (se habilita solo con el turno) y no tocar nada.
6. Al terminar: `analizar_tanda`, copiar la evidencia y correr `validador_evidencia.py` del curso.

## 8. Comandos de RC-0 que siguen igual

```bash
ros2 launch capytown_esan bringup.launch.py wheel_params:=/root/yahboomcar_ws/src/capytown_esan/config/wheel_params.yaml
ros2 topic pub --once /odom_reset std_msgs/msg/Empty "{}"
ros2 run capytown_esan teleop_key
ros2 run capytown_esan calibrate_beff --ros-args -p b_eff:=0.198 -p target_angle_deg:=360.0 -p angular_vel:=0.5
ros2 param get /odom_corrector wheel_radius
```
