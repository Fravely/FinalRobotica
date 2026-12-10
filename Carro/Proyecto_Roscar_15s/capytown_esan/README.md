# capytown_esan 2.2 · GranPrix Delivery Semiautónomo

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
| ROSCAR PIT DASHBOARD (100 % offline) | `nucleo/tablero_html.py` (ver «4b. Tablero») |
| Modos de espera en estación: OFICIAL MQTT y TEMPORIZADOR (5 a 30 s) | `nucleo/piloto.py` → `_enviar_solicitud` |
| Rechazo de la estación (ok=false con motivo): medir, corregir y reenviar (máx. 2) | `nucleo/piloto.py` → `_rechazo`; `nucleo/contrato.py` → `resultado` |
| Pestaña CALIBRACIÓN: wheel_params, ensayos de recta y giro, cámara, montaje, tag, cd/ca | `nucleo/calibracion.py`, `nucleo/yaml_editar.py` (ver «4c») |
| RESET A CERO (mantener 1 s) con confirmación de /odom en cero | `nucleo/piloto.py` → `_acc_reset_cero` |
| Sentido de recorrido horario / antihorario | `nucleo/config.py` → `docks_con_sentido` (ver «4d») |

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
`http://192.168.50.1NN:8080` en la red de la carrera. Antes de «INICIAR GRAND PRIX» se elige
la estación inicial y el modo de espera y se marca «Bloque verificado sobre el Roscar»; la
cuenta 3-2-1 arranca en la estación elegida (E1 en el reto).

`carrera.yaml` trae `equipo: 20` (el del tablero y del ROS_DOMAIN_ID). Si el docente confirma
otro número, cámbienlo ahí o lancen con `equipo:=NN` y `estacion_simulada --equipo NN`: los
tópicos son `granprix/eqNN/...` y la cabecera del tablero muestra el número que se usa.

| Situación | Comando |
|---|---|
| Ensayo sin brazos ni broker | `ros2 launch capytown_esan carrera.launch.py estaciones:=local` |
| JetCobot autónomo (sin MQTT de estación) | `ros2 launch capytown_esan carrera.launch.py estaciones:=temporizador` (o TEMPORIZADOR en el tablero) |
| Ensayo con estaciones simuladas | terminal A: `ros2 run capytown_esan broker_dev`; terminal B: `ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 20 --race-control`; terminal C: `ros2 launch capytown_esan carrera.launch.py broker:=127.0.0.1` |
| Probar rechazos de la estación | terminal B con `--rechazos 1` (1 rechazo por pit, se recupera) o `--rechazos 3` (debe terminar en FALLA) |
| Día de la tanda | `export GRANPRIX_MQTT_CLAVE=...` y `ros2 launch capytown_esan carrera.launch.py modo:=carrera equipo:=NN broker:=192.168.50.10` |
| Comparar estrategias | `estrategia:=recal`, `reset` o `abierta` (las tres del simulador) |

### Cómo es un pit (sección 7)

1. Al terminar la recta de ~2,00 m el carrito frena en el dock y empieza a contar el tiempo de pit.
2. **Buscar el tag.** Si no ve el AprilTag del dock al frenar (`pit.sin_tag: saltar`), registra el evento, gira ~90° y sigue a la siguiente estación (con `buscar`, gira ±10° y luego FALLA, como antes).
3. **Medir.** Junta 8 imágenes del tag con el carrito quieto y toma la mediana: (dx, dy, dθ). El rumbo del tag se fusiona con el que cree la odometría, pesado por la incertidumbre de cada uno, y la posición sale del centro del tag, que es preciso. Esa primera medida es el "error antes" y alimenta el estimador de escalas (cd, ca).
4. **Acoplar.** Fuera de 3,5 cm o 5° (la tolerancia del reto menos un margen) hace un reintento: gira y avanza; si el error lateral pasa de 3 cm, retrocede 8 cm y vuelve a entrar. Son 2 como máximo; si sigue fuera, FALLA. Dentro de tolerancia corrige dx y dθ con un ajuste fino barato (no es reintento) si el pit va a tiempo, y envía la pose prevista sin volver a medir.
5. **Modo de espera.** OFICIAL MQTT: publica la pose en `granprix/estacion/<n>/solicitud`, espera CAMBIANDO y el resultado (reenvía si no responde en 4 s; FALLA a los 15 s). TEMPORIZADOR: espera el tiempo configurado (5 a 30 s, 20 s por defecto) mientras el JetCobot hace su rutina.
6. **Rechazo** (`ok=false`, con o sin `motivo`): vuelve a medir, corrige la posición y reenvía, hasta 2 veces (`estaciones.reintentos_rechazo`); al tercer rechazo, FALLA con el motivo. Si la estación confirma el cambio después de rechazar (simulador del curso), se acepta sin pedir otro.
7. **Mientras la estación cambia la pieza**, sigue midiendo quieto: con ~90 imágenes la pose final es muy precisa.
8. **Reset y recalibración.** Corrige map → odom con la pose final (el "error después") y sale al siguiente dock.

En 50 tandas simuladas (`sim_tanda.py --semillas 50`): 800 de 800 pits en ≤ 10 s (máximo
9,5 s; antes 12 pits de hasta 14,3 s) y 84,5 % de paradas con menos error después (antes 78,9 %;
contra la pose real del simulador, 93 %). Con TEMPORIZADOR de 20 s a 0,10 m/s la tanda dura
~12:28: no caben 4 vueltas en 12:00 (con 17 s, 11:39). El tablero muestra esa estimación al
mover el control deslizante.

En los últimos 70 cm de cada tramo, el carrito apunta al centro del tag del dock siguiente.
Ese rumbo sale de la posición del tag en la imagen, no de su giro, así que es muy preciso. En
la tanda simulada bajó los reintentos de 3,9 a 0,1 por tanda y las llegadas fuera de
tolerancia de 20 % a 0 %. Se desactiva con `servo_tag: false`.

### Seguridad

- Solo `guardia_cmd` publica `/cmd_vel`, siempre recortado a 0,20 m/s y 0,8 rad/s.
- **E-STOP** (botón rojo o tecla Esc en el tablero): `/cmd_vel` en cero al momento (0,04 s en la prueba) y la máquina de estados queda bloqueada: solo se acepta «Reset Estado» (y declarar). Reset Estado resincroniza (replanifica el tramo o vuelve a medir el pit) y deja el carrito EN ESPERA: arranca solo con «REANUDAR». Resetear nunca arranca solo.
- **Vigilante.** Si el broker no responde por 1,5 s, el carrito se detiene (0,13 s si se cae el broker). Está activo si las estaciones son MQTT, en modo carrera, o si el broker ya respondió alguna vez (la bandera roja llega por MQTT). Si el nodo `carrito` se cae, la guardia frena.
- **Bandera roja** (Race Control o la «de prueba» del tablero en modo ensayo): para al momento y no deja iniciar; el pad también queda bloqueado.
- **NTP**: el nodo mide el desfase contra `red.ntp` cada 15 s; el tablero avisa si pasa de 50 ms.

### Intervenciones

Cada acción del tablero después de «Iniciar» se publica en `granprix/eqNN/evento` como
`intervencion`, con subtipo web, teleoperacion, fisica o software y un número de episodio. El
contador del tablero aplica la regla de los 10 s sobre el mismo problema; por ejemplo, E-STOP,
Reset Estado y Reanudar cuentan 1. «DECLARAR TOQUE» registra un toque físico antes de que lo
descubra el video, que si no se declara cuenta 3; el botón muestra el puntaje de autonomía
estimado (0 toques = 3 pts, 1 a 2 = 2, 3 a 5 = 1, 6 o más = 0).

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

### 4b. Tablero (ROSCAR PIT DASHBOARD)

Una sola página en `nucleo/tablero_html.py`, sin nada de internet (ni fuentes, ni CDN, ni
librerías): usa las fuentes del sistema de la laptop. Pensada para 1440×900; en 1366×768 y
1600×730 las columnas se desplazan por dentro. Debajo de la cabecera hay una barra fija con las
pestañas **CARRERA** y **CALIBRACIÓN** y, a la derecha, el estado («✓ listo para salir», el
motivo si no está listo) o la alerta activa con su botón (E-STOP, falla, bandera roja, ensayo
en curso). La pestaña elegida queda en la dirección (`#calibracion`).

| Zona | Qué muestra o hace | De dónde sale |
|---|---|---|
| Cabecera | Bandera de pista (verde/roja; clic = bandera roja de prueba en ensayo), Watchdog MQTT con latencia, NTP con alerta > 50 ms, E-STOP | `bandera_pista`, `mqtt`, `ntp`, POST `estop` |
| Cámara frontal | Video solo con turno (switch «Turno del equipo activo»; en carrera lo da Race Control). Overlay dx, dy (≤ 4,0 cm) y dθ (≤ 6,0°) frente al dock. Sin cámara (simulación) dibuja una vista sintética del tag | `/video.mjpg`, `tag`, `turno_efectivo` |
| Mapa de pista | Vista desde arriba (x al este, y al norte), docks con las coordenadas del archivo, flechas del sentido, flecha de SALIDA con el lado del giro, Roscar en vivo con su pieza y la estación activa | `docks`, `pista`, `pose`, `pieza`, `ruta` |
| Configuración | 01 estación inicial, 02 sentido (Horario / Antihorario) con «Sale de E1 → E2 girando a la …», regla de intercambio, 03 TEMPORIZADOR (5–30 s) u OFICIAL MQTT, «Bloque verificado», **RESET A CERO** junto a INICIAR / REANUDAR / NUEVA TANDA, «Guardar predet.» | POST `config`, `reset_cero`, `iniciar`, `reanudar`, `nueva_tanda`, `/api/calibracion carrera_guardar` |
| Navegación | Estado, progreso de la recta, regla del tag, cuenta regresiva del pit con anillo. Controles de prueba (solo en ensayo): «Tag visible al frenar» y «SIMULAR RECHAZO» | `nav`, `pit`, POST `tag_visible`, `simular_rechazo` |
| Controles | Pad (solo fuera de la carrera autónoma), Reset Estado, DECLARAR TOQUE y «⋯» con reintentar pit, reenviar solicitud, saltar estación, reiniciar vuelta | POST `/api/teleop`, `reset_estado`, `declarar` |
| Métricas | Vueltas válidas, cronómetro / 12:00, último pit (verde ≤ 10 s) | `metricas`, `crono`, `ultimo_pit` |
| Recalibración | cd y ca, estabilidad (Δ < 0,005 en los últimos 4 pits), % de pits con menos error | `metricas.estabilidad`, `metricas.mejora_pct` |
| Evidencia | Video por vuelta, rosbag2 (sqlite3), 5 CSV, prediccion.json firmada | `evidencia_estado` |
| Consola | Transiciones de estado, tags, reintentos, rechazos y alertas, con hora; exportar a .txt | `eventos` |

No hay WebSocket: la página pide `GET /api/estado` cada 250 ms (se recupera sola si se corta
el WiFi) y las órdenes van por `POST /api/accion` y `POST /api/teleop`. La pestaña
CALIBRACIÓN pide `GET /api/calibracion` cada 500 ms solo mientras está abierta y manda
`POST /api/calibracion`. Para revisar la interfaz sin el robot: `ros2 run capytown_esan
demo_tablero` (o `python3 -m capytown_esan.demo_tablero --rapido 3`) y abrir
`http://localhost:8080`; la demo copia los YAML a una carpeta temporal y guarda ahí.

**RESET A CERO** (bloque grande al lado de INICIAR). Se mantiene pulsado 1 s (si se suelta
antes, no pasa nada). Publica `/odom_reset`, ancla la pose a la cruz de la estación inicial y
espera a que `/odom` marque menos de 5 mm y 0,5°: entonces el bloque se pone verde con
«✓ CERO APLICADO hh:mm:ss», x/y/θ en 0, un aviso abajo y la estación resaltada en el mapa. Si
`/odom` no vuelve a cero en 2 s, queda en rojo («¿corre odom_corrector?»). Solo funciona en
ESPERA o FIN (en FIN además prepara la tanda nueva), sin E-STOP, ensayo en curso ni pad.

### 4c. Calibración desde el tablero

Todo con `carrera.launch.py` corriendo: la cámara y `/cmd_vel` siguen en manos del nodo (los
scripts de RC-0 publican directo en `/cmd_vel` y piden detenerlo). Solo en ESPERA o FIN; en
carrera la pestaña queda en solo lectura.

| Bloque | Qué hace | Se guarda en |
|---|---|---|
| Odometría | `wheel_radius` y `wheel_separation` del archivo y los que usa `odom_corrector` en vivo (se los pregunta por su servicio de parámetros), k_lin y k_ang. Editar y «Guardar y aplicar en vivo» | `wheel_params.yaml` + `/odom_corrector/set_parameters` |
| 1 · Recta | El carro avanza 0,50 / 1,00 / 1,50 m por `/odom` (mismo ejecutor, sin escalas). Se escribe la cinta en cm: r_nuevo = r · d_real / d_odom | `wheel_params.yaml` |
| 2 · Giro | Gira 360° o 720° en el sitio (hacia el lado del sentido). Se escribe el ángulo real: b_nuevo = b · ang_odom / ang_real. Primero r, después b | `wheel_params.yaml` |
| Cámara | Estado de `camara.yaml` (calibrada o FOV aproximado). Captura del tablero de ajedrez con la cámara del nodo (una foto por posición nueva, 20) y cálculo con OpenCV; recarga los intrínsecos en vivo | `camara.yaml` (mismo formato que `calibrar_camara`) |
| Tag en vivo | dx, dy, dθ al momento y media ± σ de 40 lecturas (`medir_tag`) | — |
| Montaje | Carro exacto en la cruz mirando al tag: la cuenta de `calibrar_montaje` con las lecturas del nodo; muestra la pose que daría con el montaje nuevo y avisa si la perspectiva no cuadra. Se aplica en vivo | `carrera.yaml` → `camara.montaje` |
| Escalas cd y ca | Valores, base, Δ, historia por pit, estabilidad. «Restablecer a base» (mantener 1 s), «Guardar actuales como base» y «Usar en Odometría» (r' = r·cd, b' = b·cd/ca; al guardar, cd y ca vuelven a 1) | `carrera.yaml` → `calibracion.cd_inicial/ca_inicial` |

Cómo se escriben los YAML (`nucleo/yaml_editar.py`): se cambia solo el valor de la línea de
cada clave, así quedan los comentarios, el orden y los fines de línea; antes de escribir se
vuelve a leer con `yaml.safe_load` y, si el valor no quedó igual, no se toca nada. La escritura
es atómica y la versión anterior queda en `<archivo>.bak`. Se escribe el archivo real (con
`--symlink-install`, `share/` apunta a `src/`); si se lanzó una copia de `install/`, también
la de `src/`, para que sobreviva a `colcon build`. El archivo nuevo queda con el dueño del
original (pi), aunque el contenedor corra como root. `enviar_al_roscar.ps1` conserva el
`wheel_params.yaml` y el `camara.yaml` calibrado del robot; `carrera.yaml` (montaje, base de
cd/ca, predeterminados) se reemplaza por el del paquete y queda en el respaldo.

Después de un ensayo el carro quedó lejos de la cruz: INICIAR pide volver a ponerlo en la
estación inicial y pulsar RESET A CERO.

### 4d. Sentido de recorrido

Con los docks del reto el carro gira +90° (a la izquierda) en cada esquina: visto desde arriba
recorre E1 → E2 → E3 → E4 en **antihorario**, que es el valor por defecto (`sentido:
antihorario`, el mismo comportamiento de antes). **Horario** hace que gire a la derecha: se
refleja la geometría de los docks (y, rumbo y tag_lateral sobre la línea media), con el mismo
orden E1 → E2 → E3 → E4, la misma regla de piezas y el tag de frente al llegar. El tablero
rotula los docks con las coordenadas del archivo y dibuja el mapa como se ve desde arriba.

Para elegir: con el carro en la cruz de E1 mirando su tag, si E2 queda a la derecha es
Horario; si queda a la izquierda, Antihorario. El selector está en la configuración (solo
antes de iniciar), con la línea «Sale de E1 → E2 girando a la …» y la flecha de SALIDA en el
mapa; «Guardar predet.» lo deja en `carrera.yaml`. En simulación, `robot_simulado` refleja su
pista igual (tópico `/granprix/sentido`). En 50 tandas simuladas en horario: 50/50 con 4
vueltas válidas, 85,9 % de mejora y 799 de 800 pits en ≤ 10 s (uno de 12,9 s con reintento).

La predicción firmada: `python3 -m capytown_esan.nucleo.prediccion firmar
/root/yahboomcar_ws/prediccion.json --equipo 20` (agrega el sha256; si después cambia un
número, el tablero dice «alterada»). Se copia sola a la carpeta de cada tanda.

---

## 5. Ensayar sin robot

En cualquier PC con ROS 2 Humble (o en el mismo Pi, con el robot apagado):

```bash
ros2 run capytown_esan broker_dev &
ros2 run capytown_esan estacion_simulada --broker 127.0.0.1 --equipo 20 --race-control &
ros2 launch capytown_esan carrera_sim.launch.py          # tablero en http://localhost:8080
ros2 launch capytown_esan carrera_sim.launch.py cam_yaw_deg:=1.5 kd:=1.03   # robustez
```

Sin ROS, la lógica completa se prueba con Python 3 en la laptop:

```bash
cd capytown_esan
python3 -m pytest test/ -q                     # 63 pruebas (test_calibracion.py, test_rechazo.py, test_operacion.py, test_nucleo.py)
python3 test/sim_tanda.py --semillas 50        # 50 tandas: metas t_pit ≤ 10 s y mejora ≥ 70 %
python3 test/sim_tanda.py --semillas 5 --modo-espera temporizador --t-temporizador 17
python3 test/sim_tanda.py --semillas 5 --rechazos-por-pit 2      # 2 rechazos por pit: se recupera
python3 test/integracion_ros.py --escenario completo   # todos los nodos + MQTT + web, con rclpy falso
python3 test/integracion_ros.py --escenario seguridad  # E-STOP, Reset Estado, Reanudar y caída del broker
python3 test/integracion_ros.py --escenario rechazo    # 1 rechazo con motivo en cada pit
python3 test/integracion_ros.py --escenario calibracion --vueltas 1   # CALIBRACIÓN por HTTP, sentido horario y RESET A CERO
python3 test/sim_tanda.py --semillas 50 --sentido horario      # el sentido reflejado
python3 -m capytown_esan.demo_tablero --rapido 3       # el tablero en http://localhost:8080
```

---

## 6. Pendientes

### Medir en el robot

| Valor en `carrera.yaml` | Cómo |
|---|---|
| `camara.montaje` | CALIBRACIÓN → Montaje (o `calibrar_montaje`) |
| `config/camara.yaml` | CALIBRACIÓN → Cámara, tablero de ajedrez (o `calibrar_camara`; si no, `fov_h_deg: 70`, aproximado) |
| `wheel_radius`, `wheel_separation` | CALIBRACIÓN → Odometría, recta y giro (o `ensayo_recta` / `calibrate_beff`) |
| `sentido` | en la pista: E2 a la derecha de E1 (mirando su tag) = horario |
| `anticipo_m`, `anticipo_deg` | `ensayo_recta` y `ensayo_giro` |
| `sigma_tag_deg`, `sigma_giro_deg`, `sigma_avance_deg_m` | M3, M2 y M1 (`analizar_mision1.py`) |
| `tag_tamano_m` | regla sobre el tag impreso |
| `servo_s1`, `servo_s2` | solo si el soporte de la cámara no queda mirando al frente |

### Preguntar al docente

- Número de equipo y ROS_DOMAIN_ID: la placa quedó fija en 20 en RC-0, y el reto pide el número de equipo.
- `docks/dock_frames.yaml` y la convención de (dx, dy, dθ) del brazo. Aquí se usa la geometría de la sección 4: x hacia el tag, y a la izquierda. **[ADAPTAR]** `config/dock_frames.yaml` es un formato supuesto con las coordenadas oficiales; cuando llegue el del curso, cópienlo encima: si `nucleo/docks.py` no lo reconoce, el carrito avisa y usa los `docks:` de carrera.yaml.
- Nombres exactos de columnas de `validador_evidencia.py` (no está en el paquete; las columnas nuevas de pits.csv van al final).
- Qué es la "predicción firmada". **[ADAPTAR]** aquí es un sha256 dentro de `prediccion.json` (`nucleo/prediccion.py`).
- El enunciado oficial del último reto: la regla «sin tag al frenar: gira 90° y sigue» y el modo TEMPORIZADOR salen del diseño del tablero.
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
5. Tanda: carrito en la cruz de E1 mirando a su tag, estación inicial E1 y el sentido que corresponde a la pista, **RESET A CERO** (mantener 1 s hasta ver «✓ CERO APLICADO»), marcar «Bloque verificado sobre el Roscar» e «INICIAR GRAND PRIX» (se habilita solo con el turno, sin E-STOP ni bandera roja) y no tocar nada.
6. Al terminar: `analizar_tanda`, copiar la evidencia y correr `validador_evidencia.py` del curso.

## 8. Comandos de RC-0 que siguen igual

```bash
ros2 launch capytown_esan bringup.launch.py wheel_params:=/root/yahboomcar_ws/src/capytown_esan/config/wheel_params.yaml
ros2 topic pub --once /odom_reset std_msgs/msg/Empty "{}"
ros2 run capytown_esan teleop_key
ros2 run capytown_esan calibrate_beff --ros-args -p b_eff:=0.198 -p target_angle_deg:=360.0 -p angular_vel:=0.5
ros2 param get /odom_corrector wheel_radius
```
