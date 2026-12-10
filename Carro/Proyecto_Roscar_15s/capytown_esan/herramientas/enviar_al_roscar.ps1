# Envía capytown_esan al Roscar y lo compila. Se corre en la laptop (PowerShell), conectada
# a la red del robot (RosCar10):
#
#   cd $env:USERPROFILE\Downloads\capytown_esan
#   powershell -ExecutionPolicy Bypass -File .\herramientas\enviar_al_roscar.ps1
#
# Pide la clave de pi tres veces (respaldo, copia y compilación).
# 1. Respalda el paquete que ya está en el robot (~/yahboomcar_ws/capytown_esan_respaldo_FECHA).
# 2. Copia esta carpeta a /home/pi/yahboomcar_ws/src/capytown_esan.
# 3. Conserva el wheel_params.yaml que ya tenía el robot (su calibración más reciente).
# 4. Compila dentro del contenedor ros2_dev con herramientas/instalar.sh.

param(
    [string]$Robot = "pi@10.42.0.1",
    [string]$Carpeta = ""
)
$ErrorActionPreference = "Stop"
if (-not $Carpeta) { $Carpeta = Split-Path -Parent $PSScriptRoot }
if (Test-Path (Join-Path $Carpeta "capytown_esan\package.xml")) { $Carpeta = Join-Path $Carpeta "capytown_esan" }
if (-not (Test-Path (Join-Path $Carpeta "package.xml"))) {
    Write-Error "No encuentro package.xml en $Carpeta. Pasa la carpeta con -Carpeta."
}
Write-Host "== Paquete: $Carpeta"
Write-Host "== Robot:   $Robot"

Write-Host "`n[1/3] Respaldo del paquete actual en el robot..."
ssh $Robot "cd ~/yahboomcar_ws && if [ -d src/capytown_esan ]; then R=capytown_esan_respaldo_`$(date +%Y%m%d_%H%M%S); cp -r src/capytown_esan `$R && rm -rf capytown_esan_respaldo_ultimo && cp -r src/capytown_esan capytown_esan_respaldo_ultimo && echo respaldo: ~/yahboomcar_ws/`$R; else echo no habia paquete previo; fi"

Write-Host "`n[2/3] Copiando (scp)..."
scp -r -q "$Carpeta" "${Robot}:/home/pi/yahboomcar_ws/src/"
if ((Split-Path -Leaf $Carpeta) -ne "capytown_esan") {
    $nombre = Split-Path -Leaf $Carpeta
    ssh $Robot "cd ~/yahboomcar_ws/src && rm -rf capytown_esan_nuevo && mv '$nombre' capytown_esan_nuevo && cp -r capytown_esan_nuevo/. capytown_esan/ && rm -rf capytown_esan_nuevo"
}

Write-Host "`n[3/3] Conservando la calibración del robot y compilando en ros2_dev..."
ssh $Robot "cd ~/yahboomcar_ws && if [ -f capytown_esan_respaldo_ultimo/config/wheel_params.yaml ]; then cp capytown_esan_respaldo_ultimo/config/wheel_params.yaml src/capytown_esan/config/wheel_params.yaml && echo 'wheel_params.yaml: se conservo el del robot'; fi; if grep -q '^fx:' capytown_esan_respaldo_ultimo/config/camara.yaml 2>/dev/null; then cp capytown_esan_respaldo_ultimo/config/camara.yaml src/capytown_esan/config/camara.yaml && echo 'camara.yaml: se conservo la calibracion del robot'; fi; docker start ros2_dev >/dev/null 2>&1; docker exec ros2_dev bash -lc 'bash /root/yahboomcar_ws/src/capytown_esan/herramientas/instalar.sh'"

Write-Host "`nListo. En el robot: docker exec -it ros2_dev bash, y luego ros2 run capytown_esan diagnostico"
