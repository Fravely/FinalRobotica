# JetCobot · código de la estación

El supervisor y la interfaz real del brazo son del curso y todavía no existen. Aquí hay la
app del equipo y sustitutos de prueba, escritos en Python 3 (sintaxis compatible con 3.8).

## Qué hay y a qué tarea responde

| Archivo | Para qué | Tarea |
|---|---|---|
| `plantilla_equipo/src/app_equipo/estrategia.py` | `cambiar(pose, pieza_trae)` para E1 a E4 | A3 |
| `.../geometria_pit.py` | Corrige los puntos del carrito con dx, dy, dth | A3 |
| `.../movimientos.py`, `config.py`, `interfaz.py` | Tomar y dejar, lectura de YAML, interfaz provisional | A3 |
| `.../poses.yaml` | Posiciones (**de ejemplo, hay que medirlas**) | A4 |
| `.../brazo_simulado.py`, `plantilla_equipo/tests/` | Pruebas sin robot | M2 |
| `pruebas/ejecutar_local.py`, `estacion_logica.py` | Estación MQTT de prueba | M1 |
| `pruebas/brazo_pymycobot.py` | Adaptador provisional del brazo real | A4 |
| `pruebas/diagnostico.py`, `ensenar_poses.py`, `calibrar_dock.py` | Puesta en marcha | A4 |
| `pruebas/medir_cambios.py` | 20 cambios por estación, CSV y resumen | A3 |
| `deploy.sh` | Despliegue con sha256 y reversión | M3 |

Criterio "Estación" (estimado por el equipo, falta la rúbrica oficial): 3 puntos con >= 90 %
de paradas con pieza correcta, 2 con >= 75 %, 1 con >= 50 %; además exige `deploy.sh`.

## 1. Probar sin robot

Desde la carpeta `estacion/`:

```
pip install -r requirements-jetcobot.txt
python3 -m pytest plantilla_equipo pruebas
python3 pruebas/medir_cambios.py --estacion 2 --auto
python3 pruebas/ejecutar_local.py --estacion 2 --broker localhost --turno 20
```

El último necesita un broker (Mosquitto). La clave va en `GRANPRIX_MQTT_CLAVE`.
En su teclado: `r` rearma, `q` sale.

## 2. Pasar al robot real (en este orden, con una persona lista para cortar la energía)

1. `cd pruebas` y `python3 diagnostico.py --puerto-serie /dev/ttyUSB0 --baudios 1000000`.
   No mueve el brazo. Puerto y velocidad están **por confirmar**.
2. `python3 ensenar_poses.py --salida poses_nuevo.yaml`. **Suelta el torque: sostenga el brazo.**
3. `python3 calibrar_dock.py --origen X Y --hacia-tag X Y --izquierda X Y` y copiar la salida
   en `marco_dock`.
4. Copiar el archivo como `app_equipo/poses.yaml` (o `poses_E1.yaml` ... si cada mesa difiere).
   Ajustar `zona_segura` a la mesa. Bajar las velocidades a 10-15.
5. Revisar a mano que los recorridos no choquen. Entre puntos altos el brazo se mueve por
   articulaciones, no en línea recta. Solo entonces poner `calibrado: true`.
6. Con un cubo, probar los extremos: ±4 cm y ±6°. Si la pinza gira al revés que el carrito,
   poner `signo_giro: -1`.
7. Medir el valor de la pinza cerrada sin pieza (`diagnostico.py`) y poner `pinza.umbral_vacio`
   un poco por encima. Sin ese valor **el código no detecta un agarre vacío** y respondería ok.
8. `python3 medir_cambios.py --estacion 2 --brazo real --salida e2.csv`

Empiece cada cambio con el brazo en un lugar despejado y la pinza vacía.

## 3. Desplegar

```
./deploy.sh granprix-deploy@192.168.50.21
```

Necesita: clave SSH y huella en `known_hosts`; permiso de escritura en `/opt/granprix`;
`sudo` sin contraseña para `systemctl restart app-equipo` (el servicio lo debe definir quien
instale el supervisor; conviene `PYTHONDONTWRITEBYTECODE=1`). Todos los `poses*.yaml` deben
tener `calibrado: true`.

## Tiempo del cambio

| Estación | Movimientos | Órdenes de pinza (0,5 s c/u) | Por movimiento para 5,8 s | Para el límite de 13 s |
|---|---|---|---|---|
| E1, E4 | 7 | 3 | 0,61 s | 1,64 s |
| E2, E3 | 13 | 5 | 0,25 s | 0,81 s |

La meta de 5,8 s (propia, tomada del simulador) se ve difícil en E2 y E3. El carrito falla a
los 15 s y la estación de prueba corta a los 13 s. Medir primero y después subir velocidad o
reducir `espera_s` y `altura_aproximacion_mm`.

## Supuestos por confirmar con el docente

- Nombres de la interfaz (`mover`, `abrir_pinza`, `cerrar_pinza`, `Destino`).
- Cómo recibe la app el número de estación (hoy: argumento, `GRANPRIX_ESTACION` o YAML).
- Convención de `dx, dy, dth` y punto de referencia del carrito (ver `geometria_pit.py`).
- Campo `motivo` en el resultado: lo espera el plan del carrito; el contrato no lo define.
- Quién publica `granprix/estacion/<n>/turno` (use `--turno` mientras tanto).
- Cómo se reponen las piezas: cada almacén y depósito es **una sola posición**. Alguien debe
  reponer y vaciar entre cambios, o habrá que programar varias posiciones.

## Seguridad

- Bandera roja: se congela y se suelta el torque (lo pide la arquitectura): el brazo puede
  bajar por su peso. La estación de prueba pide rearme manual después.
- El programa no reemplaza un corte físico de energía.
