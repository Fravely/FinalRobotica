#!/usr/bin/env python3
"""
matar_procesos.py - Libera /dev/ttyUSB0 y /dev/video0 en el JetCobot.

Hace lo mismo que estos comandos, en orden:
    sudo fuser -v /dev/ttyUSB0 /dev/video0
    ps -eo pid,ppid,lstart,cmd | grep -E "panel.py|app_jetcobot|ipykernel|yahboom|jetcobot"
    sudo systemctl stop yahboom_app jetcobot-agent
    fuser -k -TERM /dev/ttyUSB0 /dev/video0 ; sleep 2
    sudo fuser -k /dev/ttyUSB0            (SIGKILL a lo que siga vivo)

Uso:
    sudo python3 matar_procesos.py                  # todo
    sudo python3 matar_procesos.py --dry-run        # solo muestra, no mata nada
    sudo python3 matar_procesos.py --solo-dispositivos
        # solo mata a quien tenga abiertos los dispositivos
        # (no toca los kernels de Jupyter ni otros procesos por nombre)
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import time

DISPOSITIVOS = ["/dev/ttyUSB0", "/dev/video0"]
SERVICIOS = ["yahboom_app", "jetcobot-agent"]
PATRONES = ["panel.py", "app_jetcobot", "ipykernel", "yahboom", "jetcobot"]
ESPERA_TERM = 2.0  # segundos entre SIGTERM y SIGKILL


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def asegurar_root():
    if os.geteuid() != 0:
        print("[i] Hace falta root, relanzando con sudo...")
        os.execvp("sudo", ["sudo", sys.executable] + sys.argv)


def pids_protegidos():
    """Este script y sus procesos padre (sudo, shell, Jupyter...) no se tocan."""
    pids, pid = set(), os.getpid()
    while pid > 1:
        pids.add(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


def dispositivos_presentes():
    presentes = [d for d in DISPOSITIVOS if os.path.exists(d)]
    for d in DISPOSITIVOS:
        if d not in presentes:
            print(f"[!] {d} no existe (desconectado?), se omite")
    return presentes


def pids_en_dispositivos(devs):
    """PIDs que tienen abierto alguno de los dispositivos (fuser)."""
    if not devs:
        return set()
    out = run(["fuser"] + devs).stdout  # fuser pone los PIDs en stdout
    return {int(p) for p in re.findall(r"\d+", out)}


def pids_por_patron(protegidos):
    """Equivale a: ps -eo pid,cmd | grep -E 'panel.py|app_jetcobot|...'"""
    regex = re.compile("|".join(re.escape(p) for p in PATRONES))
    encontrados = {}
    for linea in run(["ps", "-eo", "pid=,args="]).stdout.splitlines():
        partes = linea.strip().split(None, 1)
        if len(partes) < 2:
            continue
        pid, cmd = int(partes[0]), partes[1]
        if pid in protegidos or "grep" in cmd:
            continue
        if regex.search(cmd):
            encontrados[pid] = cmd
    return encontrados


def mostrar_estado(devs, titulo):
    print(f"\n=== {titulo} ===")
    if devs:
        r = run(["fuser", "-v"] + devs)
        texto = (r.stderr + r.stdout).strip()
        print(texto if texto else "Ningun proceso usa los dispositivos.")
    r = run(["ps", "-eo", "pid,ppid,lstart,cmd"])
    regex = re.compile("|".join(re.escape(p) for p in PATRONES))
    lineas = [l for l in r.stdout.splitlines()[1:]
              if regex.search(l) and "grep" not in l and "matar_procesos" not in l]
    if lineas:
        print("\nProcesos relacionados:")
        print("\n".join(lineas))


def detener_servicios(dry):
    print("\n=== Deteniendo servicios ===")
    for s in SERVICIOS:
        if dry:
            print(f"[dry-run] systemctl stop {s}")
            continue
        r = run(["systemctl", "stop", s])
        if r.returncode == 0:
            print(f"[ok] {s} detenido")
        else:
            print(f"[!] {s}: {r.stderr.strip() or 'no se pudo detener'}")


def senal(pids, sig, dry):
    nombre = signal.Signals(sig).name
    for pid in sorted(pids):
        if dry:
            print(f"[dry-run] kill -{nombre} {pid}")
            continue
        try:
            os.kill(pid, sig)
            print(f"[{nombre}] {pid}")
        except ProcessLookupError:
            pass
        except PermissionError:
            print(f"[!] sin permiso para {pid}")


def vivos(pids):
    resto = set()
    for pid in pids:
        try:
            os.kill(pid, 0)
            resto.add(pid)
        except ProcessLookupError:
            pass
        except PermissionError:
            resto.add(pid)
    return resto


def main():
    ap = argparse.ArgumentParser(description="Libera ttyUSB0 y video0 del JetCobot")
    ap.add_argument("--dry-run", action="store_true", help="solo mostrar, no matar")
    ap.add_argument("--solo-dispositivos", action="store_true",
                    help="no matar por nombre, solo a quien use los dispositivos")
    args = ap.parse_args()

    asegurar_root()
    protegidos = pids_protegidos()
    devs = dispositivos_presentes()

    mostrar_estado(devs, "Estado inicial")
    detener_servicios(args.dry_run)

    objetivos = pids_en_dispositivos(devs)
    if not args.solo_dispositivos:
        objetivos |= set(pids_por_patron(protegidos))
    objetivos -= protegidos

    if not objetivos:
        print("\nNo hay procesos que matar.")
    else:
        print(f"\n=== SIGTERM a {len(objetivos)} proceso(s) ===")
        senal(objetivos, signal.SIGTERM, args.dry_run)

        if not args.dry_run:
            limite = time.time() + ESPERA_TERM
            while time.time() < limite and vivos(objetivos):
                time.sleep(0.2)

            # Lo que siga vivo o que haya vuelto a abrir los dispositivos
            restantes = vivos(objetivos) | (pids_en_dispositivos(devs) - protegidos)
            if restantes:
                print(f"\n=== SIGKILL a {len(restantes)} proceso(s) que resistieron ===")
                senal(restantes, signal.SIGKILL, False)
                time.sleep(0.5)

    mostrar_estado(devs, "Estado final")

    if args.dry_run:
        return 0
    ocupados = pids_en_dispositivos(devs) - protegidos
    if ocupados:
        print(f"\n[X] Siguen ocupados por: {sorted(ocupados)}")
        return 1
    print("\n[OK] /dev/ttyUSB0 y /dev/video0 estan libres.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
