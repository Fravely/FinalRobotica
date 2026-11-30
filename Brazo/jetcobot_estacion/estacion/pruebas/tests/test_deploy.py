"""deploy.sh: copia verificada, reversión y protecciones. No usa systemd ni red."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ESTACION = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="deploy.sh se prueba en Linux")


@pytest.fixture
def entorno(tmp_path):
    origen = tmp_path / "app_equipo"
    shutil.copytree(ESTACION / "plantilla_equipo" / "src" / "app_equipo", origen,
                    ignore=shutil.ignore_patterns("__pycache__"))
    poses = origen / "poses.yaml"
    poses.write_text(poses.read_text(encoding="utf-8").replace(
        "calibrado: false", "calibrado: true"), encoding="utf-8")
    destino = tmp_path / "opt" / "granprix" / "app_equipo"
    env = dict(os.environ, ORIGEN=str(origen), DESTINO=str(destino), ESPERA="0",
               CMD_REINICIO="true", CMD_ESTADO="true")
    return origen, destino, env


def desplegar(env, *args):
    return subprocess.run(["bash", str(ESTACION / "deploy.sh"), *args], env=env,
                          capture_output=True, text=True, timeout=60)


def ejecutable(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("#!/usr/bin/env bash\n" + texto, encoding="utf-8")
    ruta.chmod(ruta.stat().st_mode | stat.S_IEXEC)


def test_despliegue_y_segunda_version(entorno):
    origen, destino, env = entorno
    assert desplegar(env).returncode == 0
    assert (destino / "estrategia.py").exists() and (destino / "MANIFIESTO.sha256").exists()
    (origen / "version.txt").write_text("v2")
    assert desplegar(env).returncode == 0
    assert (destino / "version.txt").read_text() == "v2"
    assert not Path(str(destino) + ".anterior", "version.txt").exists()


def test_revierte_si_el_servicio_no_arranca(entorno):
    origen, destino, env = entorno
    (origen / "version.txt").write_text("buena")
    assert desplegar(env).returncode == 0
    (origen / "version.txt").write_text("mala")
    env["CMD_ESTADO"] = "grep -q buena '%s/version.txt'" % destino
    resultado = desplegar(env)
    assert resultado.returncode == 2, resultado.stderr
    assert (destino / "version.txt").read_text() == "buena"
    assert Path(str(destino) + ".fallido", "version.txt").read_text() == "mala"


def test_sin_version_anterior_avisa_critico(entorno):
    _, _, env = entorno
    env["CMD_ESTADO"] = "false"
    assert desplegar(env).returncode == 3


def test_sha256_distinto_no_cambia_nada(entorno, tmp_path):
    origen, destino, env = entorno
    (origen / "version.txt").write_text("v1")
    assert desplegar(env).returncode == 0
    (origen / "version.txt").write_text("v2")
    real = shutil.which("sha256sum")
    ejecutable(tmp_path / "bin" / "sha256sum",
               '[ "$1" = "-c" ] && exit 1\nexec %s "$@"\n' % real)
    env["PATH"] = "%s:%s" % (tmp_path / "bin", env["PATH"])
    resultado = desplegar(env)
    assert resultado.returncode == 1 and "sha256" in resultado.stderr
    assert (destino / "version.txt").read_text() == "v1"
    assert not Path(str(destino) + ".nuevo").exists()


def test_ruta_por_ssh(entorno, tmp_path):
    _, destino, env = entorno
    # ssh falso: ejecuta en local el último argumento, como haría la shell remota
    ejecutable(tmp_path / "bin" / "ssh", 'exec bash -c "${@: -1}"\n')
    env["PATH"] = "%s:%s" % (tmp_path / "bin", env["PATH"])
    resultado = desplegar(env, "deploy@estacion")
    assert resultado.returncode == 0, resultado.stderr
    assert (destino / "estrategia.py").exists()


def test_no_despliega_poses_sin_calibrar(entorno):
    origen, destino, env = entorno
    poses = origen / "poses.yaml"
    poses.write_text(poses.read_text(encoding="utf-8").replace(
        "calibrado: true", "calibrado: false"), encoding="utf-8")
    assert desplegar(env).returncode == 1 and not destino.exists()
    assert desplegar(env, "--forzar").returncode == 0


def test_error_de_sintaxis_no_se_despliega(entorno):
    origen, destino, env = entorno
    (origen / "roto.py").write_text("def (:\n")
    assert desplegar(env).returncode == 1 and not destino.exists()


@pytest.mark.parametrize("ruta", ["/", "/opt", "relativa/app", "/opt/../app", "/opt/a b"])
def test_destino_inseguro(entorno, ruta):
    _, _, env = entorno
    env["DESTINO"] = ruta
    assert desplegar(env).returncode == 1
