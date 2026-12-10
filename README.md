# Gran Prix ESAN · Roscar y JetCobot

Proyecto de Robótica del equipo 20. El **Roscar** recorre una pista cuadrada de 2 × 2 m y usa AprilTags para corregir su trayectoria hacia cuatro estaciones. El **JetCobot** observa la zona de parada con su propia cámara, localiza un cubo por color y ejecuta la operación elegida desde su panel web.

El equipo observó al Roscar completar vueltas en pista. El panel del brazo admite simulación y operación física. La coordinación automática entre ambos mediante MQTT queda pendiente de integración y validación con el brazo real.

## Recorrido del Roscar

1. El carro sale de E1 alineado hacia E2. La secuencia de destinos es **E2 → E3 → E4 → E1**.
2. Mientras avanza, sostiene el rumbo con la odometría. Cuando reconoce el ID de destino, el controlador PID calcula una corrección angular para dirigirse hacia ese tag. Cada nueva imagen actualiza la corrección.
3. Frena al confirmar el tag cerca de la marca y alineado en tres lecturas recientes, o al completar el tramo de 2 m por odometría. Un tag visible a distancia ya sirve para corregir la dirección.
4. En una esquina intermedia espera 3 s, gira 90° en el sentido elegido, permanece detenido durante la pausa programada y sale hacia la siguiente estación.
5. Al volver a E1 se cierra la vuelta. Al alcanzar el número programado, la tanda termina allí. La validez de una vuelta en la competición también depende de los intercambios en las estaciones.

### Parámetros y calibración

Las rutas de esta tabla parten de la carpeta del paquete ROS, `capytown_esan/`.

| Ajuste | Valor | Dónde se controla |
|---|---|---|
| Vueltas y pausa después del giro | El archivo distribuido trae **4 vueltas y 15 s**. El ajuste solicitado para la demostración es **3 vueltas y 20 s**. | `config/carrera.yaml`, clave `vueltas`, y `capytown_esan/nucleo/piloto.py`, función `_planificar_tramo`, instrucción `movimientos.append(("espera", 15.0))` |
| Velocidad de avance y giro | 0,10 m/s y 0,50 rad/s | `config/carrera.yaml`, claves `v_lineal` y `v_angular` |
| Pausa antes del giro local | 3 s | `config/carrera.yaml`, clave `t_cambio_local_s` |
| Radio de rueda y separación efectiva | 0,03120 m y 0,2230 m | `config/wheel_params.yaml`, leído por `odom_corrector` para corregir la odometría |
| Cámara y marcadores | 640 × 480 px, familia 36h11, lado de 60 mm | `config/camara.yaml` y `config/carrera.yaml` |
| Guiado visual | Kp = 1,2, Ki = 0,10 y Kd = 0,06 | `kp_servo` en `carrera.yaml` y `_corregir_tag` en `capytown_esan/nucleo/ejecutor.py` |

El Roscar obtuvo un error RMS de reproyección de **0,797 px** con 20 imágenes del tablero de ajedrez. Para reproducir esa calibración hay que conservar el `camara.yaml` guardado en el robot. El archivo del ZIP solo incluye la resolución.

### Arrancar el carro en el laboratorio

Estos comandos suponen que el paquete ya está instalado en el Roscar 10, con ROS 2 Humble y el contenedor `ros2_dev` en ejecución. Desde Windows, entra por SSH con `ssh pi@10.42.0.1`. Si ya estás en el escritorio remoto, abre una terminal en el robot.

```bash
docker exec -it ros2_dev bash
source /opt/ros/humble/setup.bash
source /root/yahboomcar_ws/install/setup.bash
export ROS_DOMAIN_ID=20
ros2 launch capytown_esan carrera.launch.py modo:=ensayo equipo:=20 estaciones:=local estrategia:=recal
```

Deja la terminal abierta. Desde un equipo conectado a la red del Roscar, abre el [tablero del carro](http://10.42.0.1:8080). En **Carrera**, selecciona E1 y el sentido de la pista. Coloca el carro en la marca, usa **Reset a cero** con el carro en su posición inicial y confirma **Bloque verificado sobre el Roscar** cuando corresponda. Pulsa **Iniciar Gran Prix**. **Terminar tanda** finaliza el recorrido y **E-STOP** detiene el movimiento y bloquea los mandos.

## Operación del JetCobot

Desde la carpeta del proyecto del brazo, elige una de estas dos formas de arranque.

**Simulación en una computadora con Python 3, OpenCV y NumPy**

```bash
cd panel_granprix
python3 panel.py --simulado --puerto 8090
```

**Brazo físico en el Jetson**, con OpenCV, NumPy y pymycobot instalados

```bash
cd ~/panel_granprix
python3 panel.py
```

Abre la URL con el código de acceso que imprime la terminal. Para usar el equipo físico, cierra antes los kernels de Jupyter que tengan abiertos el puerto del brazo o la cámara. En **Calibración y utilidades** comprueba las poses de Observación, agarre y depósito, y la zona de imagen donde frena el carro. La simulación usa su propia carpeta `config_simulado/`.

En el panel selecciona estación, color, acción y modo. **Manual** ejecuta un ciclo y **Automatizar** repite el proceso con cada llegada. El brazo observa el cubo, comprueba su quietud y espera un margen de 2 s antes de bajar. Si el cubo vuelve a moverse durante ese margen, reinicia la espera. Las acciones disponibles incluyen guardar el cubo, intercambiarlo, mantenerlo elevado o dejarlo en su sitio. El archivo revisado trae **E2, rojo, mantener, modo fijo**. Para un intercambio, selecciona **Agarrar y cambiar por otro color**. **PARAR** detiene el brazo.

## Archivos para seguir el código

| Proyecto | Archivo | Función |
|---|---|---|
| Roscar | `launch/carrera.launch.py` y `capytown_esan/carrito.py` | Lanzan los nodos, cargan los parámetros y conectan el piloto con ROS y el tablero. |
| Roscar | `capytown_esan/nucleo/tag.py` y `piloto.py` en la misma carpeta | El detector obtiene el ID. El piloto recibe la observación en `muestra_tag` y decide si corresponde al destino. |
| Roscar | `capytown_esan/nucleo/ejecutor.py` | Aplica la corrección de rumbo y ejecuta los movimientos y las esperas. |
| Brazo | `panel.py` y `granprix_panel/servidor.py` | Inician la aplicación y exponen la interfaz web, el estado y el video. |
| Brazo | `granprix_panel/vision.py` y `granprix_panel/maquina.py` | Detectan el cubo y coordinan el paso de observación a agarre, acción y retirada. |
| Brazo | `granprix_panel/operaciones.py`, `brazo.py` y `stock.py` en la misma carpeta | Ejecutan las poses, controlan el hardware y registran el inventario. |

## Integración prevista entre carro y brazo

En el circuito local, la pausa posterior al giro termina por tiempo. Para operar con el brazo físico, el siguiente avance debe depender también del resultado de la estación.

Para E2, el Roscar dispone del contrato MQTT `granprix/estacion/2/solicitud` y `granprix/estacion/2/resultado`. El adaptador pendiente en el JetCobot debe asociar cada solicitud con **un solo ciclo**, conservar su identificador y responder cuando la operación termine y el brazo vuelva a Observación, fuera de la trayectoria. El carro podrá salir cuando se hayan cumplido la pausa mínima y la confirmación de esa solicitud. Ante un fallo o pérdida de enlace debe permanecer detenido.

La aceptación de una orden por la API del panel indica que el brazo la puso en cola. La confirmación de salida debe emitirse después de la retirada física. Este intercambio queda pendiente de prueba conjunta en pista.
