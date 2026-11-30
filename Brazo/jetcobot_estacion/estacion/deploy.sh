#!/usr/bin/env bash
# Despliega app_equipo a una estación, verifica sha256 y revierte si falla (tarea M3).
#
#   ./deploy.sh granprix-deploy@192.168.50.21   # por SSH, con clave
#   ./deploy.sh                                 # en esta misma computadora
#   ./deploy.sh --forzar [usuario@host]         # permite poses con calibrado: false
#
# Salida: 0 correcto | 1 no se cambió nada | 2 falló y se revirtió | 3 revisar a mano
#
# Variables: ORIGEN, DESTINO, SERVICIO, CMD_REINICIO, CMD_ESTADO, ESPERA (segundos).
# El usuario necesita escribir en la carpeta padre de DESTINO y ejecutar con sudo sin
# contraseña solo el reinicio del servicio.
set -euo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ORIGEN="${ORIGEN:-$AQUI/plantilla_equipo/src/app_equipo}"
DESTINO="${DESTINO:-/opt/granprix/app_equipo}"
SERVICIO="${SERVICIO:-app-equipo}"
CMD_REINICIO="${CMD_REINICIO:-sudo -n systemctl restart $SERVICIO}"
CMD_ESTADO="${CMD_ESTADO:-systemctl is-active --quiet $SERVICIO}"
ESPERA="${ESPERA:-5}"

abortar() { echo "ERROR: $*" >&2; exit 1; }

FORZAR=0
HOST=""
for arg in "$@"; do
    case "$arg" in
        --forzar) FORZAR=1 ;;
        -*) abortar "opción desconocida: $arg" ;;
        *) [ -z "$HOST" ] || abortar "solo se acepta una estación por llamada"; HOST="$arg" ;;
    esac
done

# DESTINO se borra y se mueve: solo rutas absolutas, simples y de al menos dos niveles.
[[ "$DESTINO" =~ ^(/[A-Za-z0-9_.-]+){2,}$ && "$DESTINO" != *..* ]] \
    || abortar "DESTINO no es una ruta segura: $DESTINO"

en_destino() {
    if [ -n "$HOST" ]; then
        ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=5 \
            "$HOST" "bash -c $(printf '%q' "$1")"
    else
        bash -c "$1"
    fi
}

# ------------------------------------------------------------ 1. comprobar el origen
[ -f "$ORIGEN/estrategia.py" ] || abortar "no encuentro $ORIGEN/estrategia.py"
python3 -c 'import ast, sys
for ruta in sys.argv[1:]:
    ast.parse(open(ruta, encoding="utf-8").read(), ruta)' "$ORIGEN"/*.py \
    || abortar "hay errores de sintaxis"
for poses in "$ORIGEN"/poses*.yaml; do
    [ -f "$poses" ] || abortar "no hay poses.yaml"
    if ! grep -Eq '^calibrado:[[:space:]]*true([[:space:]]|$)' "$poses"; then
        [ "$FORZAR" = 1 ] || abortar "$(basename "$poses") no está calibrado (use --forzar)"
        echo "AVISO: $(basename "$poses") sin calibrar"
    fi
done

# ------------------------------------------------------------ 2. manifiesto y copia
TEMPORAL="$(mktemp -d)"
trap 'rm -rf "$TEMPORAL"' EXIT
(cd "$ORIGEN" && find . -type f ! -path '*/__pycache__/*' ! -name '*.pyc' \
    ! -name MANIFIESTO.sha256 | LC_ALL=C sort) > "$TEMPORAL/lista"
(cd "$ORIGEN" && tr '\n' '\0' < "$TEMPORAL/lista" | xargs -0 sha256sum --) \
    > "$TEMPORAL/MANIFIESTO.sha256"

echo "Copiando $(wc -l < "$TEMPORAL/lista") archivos a ${HOST:-esta computadora}:$DESTINO"
tar -cf - -C "$ORIGEN" -T "$TEMPORAL/lista" -C "$TEMPORAL" MANIFIESTO.sha256 \
    | en_destino "rm -rf '$DESTINO.nuevo' && mkdir -p '$DESTINO.nuevo' && tar -xf - -C '$DESTINO.nuevo'" \
    || abortar "falló la copia; la estación sigue con su versión anterior"

# ------------------------------------------------------------ 3. verificar integridad
if ! en_destino "cd '$DESTINO.nuevo' && sha256sum -c --quiet MANIFIESTO.sha256"; then
    en_destino "rm -rf '$DESTINO.nuevo'" || true
    abortar "sha256 no coincide; la estación sigue con su versión anterior"
fi

# ------------------------------------------------------------ 4. intercambiar
if ! en_destino "rm -rf '$DESTINO.anterior' && { [ ! -e '$DESTINO' ] || mv '$DESTINO' '$DESTINO.anterior'; } && mv '$DESTINO.nuevo' '$DESTINO'"; then
    if ! en_destino "[ -e '$DESTINO' ] || [ ! -e '$DESTINO.anterior' ] || mv '$DESTINO.anterior' '$DESTINO'"; then
        echo "CRÍTICO: no se pudo restaurar $DESTINO" >&2
        exit 3
    fi
    abortar "no se pudo activar la versión nueva"
fi

# ------------------------------------------------------------ 5. reiniciar y revertir
servicio_sano() {
    en_destino "$CMD_REINICIO" || return 1
    local i
    for ((i = 0; i < ESPERA; i++)); do
        sleep 1
        en_destino "$CMD_ESTADO" || return 1
    done
    en_destino "$CMD_ESTADO"
}

if servicio_sano; then
    echo "OK: versión nueva activa en ${HOST:-esta computadora}"
    exit 0
fi

echo "El servicio no quedó activo: revirtiendo" >&2
if en_destino "[ -d '$DESTINO.anterior' ]" \
    && en_destino "rm -rf '$DESTINO.fallido' && mv '$DESTINO' '$DESTINO.fallido' && mv '$DESTINO.anterior' '$DESTINO'" \
    && servicio_sano; then
    echo "REVERTIDO: la estación quedó con la versión anterior" >&2
    exit 2
fi
echo "CRÍTICO: no se pudo dejar el servicio activo; revise la estación a mano" >&2
exit 3
