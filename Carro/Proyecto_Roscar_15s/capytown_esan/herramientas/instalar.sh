#!/bin/bash
# Compila capytown_esan y deja listas las carpetas de trabajo. Se corre DENTRO del
# contenedor ros2_dev (lo llama enviar_al_roscar.ps1, o a mano):
#   bash /root/yahboomcar_ws/src/capytown_esan/herramientas/instalar.sh
set -e
WS=/root/yahboomcar_ws
PKG=$WS/src/capytown_esan
source /opt/ros/humble/setup.bash
cd "$WS"
echo "== Compilando capytown_esan"
colcon build --packages-select capytown_esan --symlink-install 2>&1 | grep -v -E "EasyInstallDeprecationWarning|SetuptoolsDeprecationWarning|easy_install|setup.py install is deprecated|!!|^\s*\*{5,}|^\s*$" || true
source "$WS/install/setup.bash"

echo "== Carpetas de trabajo"
mkdir -p "$WS/mision1/bags" "$WS/evidencia"
cp "$PKG/herramientas/mision1/analizar_mision1.py" "$PKG/herramientas/mision1/herramienta_apriltag.py" "$WS/mision1/"
for f in mision1_medidas.csv mision1_llegadas.csv; do
  [ -f "$WS/mision1/$f" ] || cp "$PKG/herramientas/mision1/$f" "$WS/mision1/"   # no pisa lo ya medido
done
echo "   $WS/mision1 y $WS/evidencia"

echo "== Ejecutables"
ros2 pkg executables capytown_esan | sed 's/^/   /'

echo "== Calibración activa (config/wheel_params.yaml)"
grep -E "wheel_radius|wheel_separation" "$PKG/config/wheel_params.yaml" | grep -v firmware | sed 's/^/   /'

echo "== Cámara y detector"
python3 - <<'EOF' || true
try:
    import cv2
    a = hasattr(cv2, "aruco") and hasattr(cv2.aruco, "DICT_APRILTAG_36h11")
    print(f"   OpenCV {cv2.__version__} · AprilTag 36h11 en cv2.aruco: {'sí' if a else 'NO'}")
except ImportError:
    print("   OpenCV no está: el carrito anda, pero sin cámara ni video")
import glob
print("   video:", ", ".join(glob.glob("/dev/video*")) or "ningún /dev/video* en el contenedor")
EOF
echo
echo "== Tablero (ROSCAR PIT DASHBOARD)"
echo "   con carrera.launch.py: http://10.42.0.1:8080 (hotspot del Roscar) · sin robot: ros2 run capytown_esan demo_tablero"
echo
echo "Listo. Siguiente: ros2 run capytown_esan diagnostico   (con el bringup corriendo)"
