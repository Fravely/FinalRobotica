# capytown_esan 2.2.0 · Calibración, RESET A CERO y sentido de recorrido

Cambios sobre la 2.1.0. Se instala igual (README §1). Siguen sin tocarse `pc-race/`, su
`contrato/`, `odom_corrector.py`, `calibrate_beff.py`, los demás nodos de RC-0 y `guardia_cmd.py`.

## Qué hay de nuevo en el tablero

- **Pestañas CARRERA | CALIBRACIÓN** en una barra fija bajo la cabecera, que también muestra
  el estado («✓ listo para salir» o el motivo) o la alerta activa con su botón.
- **RESET A CERO**: bloque grande junto a INICIAR, con /odom x · y · θ en vivo.
  - Se mantiene pulsado 1 s y solo funciona en ESPERA/FIN, sin E-STOP, ensayo ni pad.
  - Confirma cuando /odom marca menos de 5 mm y 0,5°: destello verde, «✓ CERO APLICADO hh:mm:ss»,
    aviso y la estación resaltada en el mapa. Si no llega en 2 s, aviso en rojo.
  - En FIN también prepara la tanda nueva.
- **Sentido** Horario / Antihorario en la configuración, con «Sale de E1 → E2 girando a la …»
  y la flecha de SALIDA en el mapa.
- **Mapa**: vista real desde arriba (antes estaba reflejado: el carro giraba a la izquierda y
  en pantalla parecía girar a la derecha), con chevrons del sentido.
- **Calibración**:
  - Odometría: `wheel_params.yaml` en vivo y en el archivo, recta → r y giro → b.
  - Cámara: `camara.yaml` y captura del tablero de ajedrez.
  - Tag en vivo (medir_tag) y montaje (calibrar_montaje).
  - Docks, escalas cd/ca (restablecer, guardar base, pasar a wheel_params) y archivos.
- «Guardar predet.» deja estación inicial, sentido y modo de espera en `carrera.yaml`.

## Archivos

| Archivo | Cambio |
|---|---|
| `nucleo/tablero_html.py` | Pestañas, barra de estado, RESET A CERO, sentido, mapa desde arriba, pestaña CALIBRACIÓN (sigue 100 % offline) |
| `nucleo/calibracion.py` | Nuevo: fórmulas (r, b, montaje), ensayos, medidor del tag, captura del tablero, `PanelCalibracion` (/api/calibracion) |
| `nucleo/yaml_editar.py` | Nuevo: cambia solo la línea de cada clave (comentarios, orden y CRLF intactos), verifica, escritura atómica y `.bak`; escribe también `src/` si se lanzó una copia de `install/` |
| `nucleo/piloto.py` | `reset_cero` con confirmación; `config {sentido}`; ensayos `calib_recta` / `calib_giro` con el mismo ejecutor (solo ESPERA/FIN, cancelados por E-STOP o bandera roja); `calib_medir`; `escalas_reset` / `escalas_fijar`; campos `odom`, `cero`, `ruta`, `calib` en el estado |
| `nucleo/config.py` | `sentido` (antihorario por defecto) y reflejo de los docks (`docks_base`, `sentido_de`, `docks_con_sentido`, `giro_salida`) |
| `nucleo/tablero.py` | `GET` y `POST /api/calibracion` |
| `nucleo/geometria.py` | `remontar`: lectura del tag con un montaje nuevo |
| `nucleo/camara.py` | `ultimo_cuadro()` y `recargar_intrinsecos()` |
| `nucleo/simulacion.py` | La cámara girada del simulador gira alrededor de la cámara (solo cambia con `cam_yaw_deg` ≠ 0) |
| `carrito.py` | `/api/calibracion`, servicios `/odom_corrector/set_parameters` y `get_parameters`, `/granprix/sentido`, `/odom_true` en simulación, el ensayo publica en ESPERA, montaje en vivo |
| `robot_simulado.py` | Sigue el sentido (refleja su pista) |
| `demo_tablero.py` | Calibración sin ROS: copia los YAML a /tmp, imita odom_corrector, cámara girada `--cam-yaw` |
| `launch/carrera.launch.py`, `launch/carrera_sim.launch.py` | Pasan `wheel_params` al carrito |
| `config/carrera.yaml` | `sentido: antihorario` |
| `test/test_calibracion.py` | Nuevo (16 pruebas) |
| `test/integracion_ros.py` | Escenario `calibracion`; el rclpy falso tiene servicios de parámetros |
| `test/sim_tanda.py` | `--sentido` y `--cam-yaw` |
| `herramientas/enviar_al_roscar.ps1` | También conserva el `camara.yaml` calibrado del robot |
| `README.md`, `setup.py`, `package.xml` | 2.2.0; secciones 4b, 4c y 4d |

## Verificación (sin robot)

- `pytest test/`: 63 pruebas.
- `sim_tanda.py --semillas 50`: igual que 2.1.0 (50/50 tandas válidas, 800/800 pits ≤ 10 s,
  84,5 % de mejora).
- `--sentido horario`: 50/50 tandas válidas, 85,9 % de mejora, 799/800 pits ≤ 10 s (uno de
  12,9 s con reintento).
- `integracion_ros.py`: completo, seguridad y rechazo como antes, y `calibracion`, que con la
  cámara girada 1,5° en el simulador dio:
  - montaje medido: yaw 1,44°;
  - r y b aplicados en vivo a odom_corrector, iguales a los de la copia de `wheel_params.yaml`;
  - horario, RESET A CERO confirmado y vuelta válida.
- Tablero en Chrome headless a 1440×900, 1600×730 y 1366×768: sin errores de JavaScript ni
  pedidos a internet.

## A tener en cuenta

- Comprueben el sentido en la pista real: si E2 queda a la derecha de E1 (mirando su tag),
  Horario.
- Los ensayos mueven el carro: necesitan 1,5 m libres, y no frente a una estación. Después hay
  que volver a la cruz y hacer RESET A CERO (INICIAR lo pide).
- El montaje se mide con el carro exacto en la cruz; si no, el error de colocación entra en el
  montaje.
- Reenviar el paquete: `enviar_al_roscar.ps1` conserva el `wheel_params.yaml` del robot y ahora
  también su `camara.yaml` si está calibrado. `carrera.yaml` sí se reemplaza por el del zip
  (los mismos valores de la 2.1.0 más `sentido`). Si guardaron desde el tablero el montaje, la
  base de cd/ca o los predeterminados, copien esas líneas desde el respaldo
  (`~/yahboomcar_ws/capytown_esan_respaldo_ultimo/config/carrera.yaml`) o vuelvan a guardarlas.

---

# capytown_esan 2.1.0 · ROSCAR PIT DASHBOARD · EQUIPO 20

Cambios sobre la 2.0.0 (la del zip FinalRobotica). Se instala igual que antes: README §1
(`enviar_al_roscar.ps1`, o a mano con `scp` + `instalar.sh`). El script respalda el paquete
anterior en `~/yahboomcar_ws/capytown_esan_respaldo_ultimo` y conserva `wheel_params.yaml`.

## No se tocó

- `pc-race/` ni su carpeta `contrato/` (no vienen en este paquete).
- Nodos validados de RC-0: `odom_corrector.py`, `teleop_key.py`, `calibrate_beff.py`,
  `error_odom.py`, `fake_robot.py`, `run_square.py`. Tampoco `guardia_cmd.py`, que sigue siendo
  el único nodo que publica `/cmd_vel`.
- Los valores medidos o pendientes de `carrera.yaml` (cámara, montaje, anticipo, sigmas, docks)
  ni `wheel_params.yaml`.

## Archivos

| Archivo | Cambio |
|---|---|
| `nucleo/tablero_html.py` | Reescrito: ROSCAR PIT DASHBOARD. Una sola página (HTML + CSS + SVG + JS, ~81 KB) sin CDN, sin fuentes web ni librerías externas |
| `nucleo/piloto.py` | Modos de espera OFICIAL MQTT / TEMPORIZADOR / local; rechazo `ok=false` → volver a medir, corregir y reenviar (máx. 2) antes de FALLA; E-STOP con bloqueo → Reset Estado → REANUDAR; estación inicial E1–E4; sin tag al frenar → registra, gira y sigue; pit más rápido; datos nuevos para el tablero |
| `nucleo/contrato.py` | `resultado()` devuelve también `motivo` y `error` |
| `estacion_simulada.py` | Simula rechazos: `--rechazos N`, `--p-rechazo`, `--motivo`, `--solo-estacion`. Equipo por defecto: `GRANPRIX_EQUIPO` o 20 |
| `test/test_rechazo.py` | Nuevo (8 pruebas): los 2 reintentos por rechazo, FALLA al tercero, SIMULAR RECHAZO y la estación simulada por MQTT real |
| `test/test_operacion.py` | Nuevo (23 pruebas): E-STOP, Reset Estado, temporizador, estación inicial, turno y video, bandera de prueba, pad, dock_frames, predicción y la página offline |
| `carrito.py` | `/odom_reset` desde el tablero, `/granprix/estacion_inicial`, NTP periódico, estado de MQTT/NTP/evidencia para el tablero y copia de `prediccion.json` a la tanda |
| `nucleo/config.py` | Claves nuevas con valor por defecto (un `carrera.yaml` viejo sigue cargando) y lectura de `dock_frames.yaml` |
| `nucleo/docks.py` | Nuevo: lector tolerante de `dock_frames.yaml` **[ADAPTAR]** |
| `nucleo/prediccion.py` | Nuevo: firma sha256 de `prediccion.json` **[ADAPTAR]** |
| `nucleo/ejecutor.py` | El anticipo se escala con la velocidad pedida (las correcciones pequeñas ya no terminan antes de empezar); perfil por movimiento |
| `nucleo/cronometro.py` | La vuelta cierra en la estación inicial |
| `nucleo/registro.py` | `pits.csv`: 4 columnas nuevas al final (`rechazos`, `motivo`, `modo_espera`, `saltado`) |
| `nucleo/mqtt_min.py` | `edad_rx`, para la latencia del watchdog |
| `nucleo/tablero.py` | Rutas y acciones documentadas; sin caché en `/`; `/favicon.ico` → 204 |
| `robot_simulado.py` | Arranca en la estación inicial y se reubica si cambia antes de iniciar |
| `demo_tablero.py` | Nuevo: el tablero con el Piloto real y un mundo simulado, sin ROS ni robot |
| `config/carrera.yaml` | `equipo: 20` y claves nuevas (abajo) |
| `config/dock_frames.yaml` | Nuevo: E1 (40,40), E2 (240,40), E3 (240,240), E4 (40,240) cm **[ADAPTAR al formato del curso]** |
| `launch/carrera.launch.py` | `estaciones:=mqtt\|temporizador\|local` |
| `setup.py`, `package.xml` | Versión 2.1.0 y ejecutable `demo_tablero` |
| `herramientas/instalar.sh` | Indica dónde abrir el tablero |
| `test/sim_tanda.py`, `test/integracion_ros.py`, `test/test_nucleo.py` | Rechazos, temporizador, estación inicial y seguridad; metas de 10 s y 70 % |
| `README.md` | §4 pit y seguridad, §4b tablero, §5 pruebas, §6 pendientes |

## Compatibilidad

- **Tópicos ROS 2:** los mismos. Nuevo `/granprix/estacion_inicial` (std_msgs/Int32), que usa
  `robot_simulado`. `/odom_reset` (std_msgs/Empty) es el de RC-0.
- **MQTT:** los mismos tópicos y campos del contrato. El `evento` de un rechazo sigue siendo de
  tipo `reintento` y lleva el `motivo`.
- **HTTP:** las mismas rutas (`/`, `/api/estado`, `/api/accion`, `/api/teleop`, `/video.mjpg`,
  `/video.jpg`), con acciones nuevas en `/api/accion`. No hay WebSocket: la página consulta
  `/api/estado` cada 250 ms.
- **CSV:** solo se agregan columnas al final de `pits.csv`. En una estación saltada por no ver el
  tag, los errores quedan vacíos (no 0,0 cm).
- **carrera.yaml viejo:** carga igual. Las claves nuevas toman su valor por defecto y
  `fino_pos_m` solo genera un aviso.

## carrera.yaml

- `equipo: 10 → 20`.
- Nuevas: `estacion_inicial: 1`, `dock_frames`, `red.vigilante: auto`, `red.ntp_max_ms: 50`,
  `red.ntp_periodo_s: 15`, `estaciones.t_temporizador_s: 20`, `estaciones.reintentos_rechazo: 2`,
  `movimiento.anticipo_escalado: true`, `registro.prediccion`, `tablero.requiere_verificacion: true`
  y `tablero.controles_dev: auto`.
- Pit, afinado con `sim_tanda.py --semillas 50`: `asentar_s` 0,35 → 0,25, `fino_ang_deg` 1,0 → 0,5,
  `fino_hasta_s` 4,0 → 2,5, `lateral_directo_m` 0,015 → 0,030, `retroceso_m` 0,12 → 0,08 y
  `fino_pos_m` → `fino_dx_m: 0.003`. Nuevas: `fino_remedir: false`, `reaproximacion` y
  `sin_tag: saltar`.

## Verificación (sin robot, en simulación)

- `pytest test/`: 47 pruebas.
- `sim_tanda.py --semillas 50`: 50/50 tandas con 4 vueltas válidas. 800/800 pits ≤ 10 s
  (máximo 9,52 s; antes 12 pits > 10 s y máximo 14,30 s). 84,5 % de paradas con menos error
  después (antes 78,9 %), y 44/50 tandas ≥ 70 % (antes 37/50).
- `integracion_ros.py`:
  - completo: FIN sin intervenciones.
  - seguridad: E-STOP en 0,04 s, bloqueado hasta Reset Estado, quieto tras el reset y sin
    broker para en 0,14 s.
  - rechazo: 8 rechazos, FIN sin intervenciones.
- Tablero en Chrome headless (1440×900 y 1366×768): sin errores de JavaScript ni pedidos a
  internet.

El simulador usa el ruido supuesto en `carrera.yaml`; los tiempos reales hay que medirlos en el
Roscar.

## Pendiente / [ADAPTAR]

- `dock_frames.yaml` del curso. El formato de `nucleo/docks.py` es supuesto; si no lo reconoce,
  el carrito avisa y usa los `docks:` de `carrera.yaml`.
- `validador_evidencia.py` (no venía en el zip): revisar los nombres de columnas. Las nuevas van
  al final.
- Formato de la «predicción firmada». Aquí es un sha256 dentro del JSON.
- Enunciado oficial: la regla «sin tag al frenar: gira 90° y sigue» y el modo TEMPORIZADOR salen
  del diseño del tablero.
- Número de equipo: el tablero y `carrera.yaml` usan 20; el resumen de comandos usa `equipo:=10`.
- TEMPORIZADOR de 20 s a 0,10 m/s: la tanda estimada es de ~12:28, así que no caben 4 vueltas en
  12:00 (con 17 s, 11:39). El tablero lo marca en rojo.

## Clave MQTT

`GRANPRIX_MQTT_CLAVE` va solo en el entorno (`read -rsp`). El nodo la lee al conectarse y no la
guarda en `config_usada.yaml` ni en ningún otro archivo.

## Fines de línea

El zip original venía con CRLF (Windows). Los archivos tocados quedan en LF y el resto sigue
igual. Python y YAML aceptan los dos formatos, pero bash no: un `.sh` con CRLF falla
(`set: -: invalid option`), y `enviar_al_roscar.ps1` corre `instalar.sh` con bash.
