#!/usr/bin/env python3
"""Revisa la evidencia de una tanda y saca los números del informe (sección 10).

    ros2 run capytown_esan analizar_tanda /root/yahboomcar_ws/evidencia/tanda_..._eq10
    ros2 run capytown_esan analizar_tanda <carpeta> --prediccion prediccion.json
    python -m capytown_esan.analizar_tanda <carpeta>        # en la laptop, sin ROS

Escribe en la carpeta de la tanda:
  resumen_tanda.md   vueltas, sectores, pits (error antes y después), escalas,
                     intervenciones, predicción contra resultado y una estimación de la
                     rúbrica en lo que se puede medir con los archivos
  *.png              gráficas (si hay matplotlib)
y revisa lo que pide la sección 9: un video por vuelta, el bag y los cinco CSV con sus
columnas. Es una ayuda: el validador oficial es evaluacion/validador_evidencia.py.

prediccion.json (la predicción firmada): {"reintentos": 3.3, "t_vuelta_s": 119,
"fuera_tolerancia_pct": 22}. Los nombres pueden faltar.
"""
import argparse
import csv
import glob
import json
import math
import os
import statistics as st

from capytown_esan.nucleo.registro import ESQUEMAS


def leer(carpeta, nombre):
    ruta = os.path.join(carpeta, f'{nombre}.csv')
    if not os.path.exists(ruta):
        return None, []
    with open(ruta, newline='', encoding='utf-8') as f:
        r = csv.DictReader(f)
        return r.fieldnames or [], list(r)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def mmss(t):
    if t is None:
        return '—'
    m = int(t // 60)
    return f'{m:02d}:{t - 60 * m:04.1f}'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('carpeta')
    ap.add_argument('--prediccion', default=None)
    ap.add_argument('--sin-graficas', action='store_true')
    a, _ = ap.parse_known_args()
    c = a.carpeta
    md = [f'# Resumen de la tanda · {os.path.basename(os.path.abspath(c))}', '']
    avisos = []

    # ------------------------------------------------------------ evidencia
    md += ['## Evidencia (sección 9)', '', '| Archivo | Estado |', '|---|---|']
    columnas_ok = True
    datos = {}
    for nombre, cols in ESQUEMAS.items():
        campos, filas = leer(c, nombre)
        datos[nombre] = filas
        if campos is None:
            md.append(f'| {nombre}.csv | **falta** |')
            columnas_ok = False
            continue
        faltan = [x for x in cols if x not in campos]
        md.append(f'| {nombre}.csv | {len(filas)} filas' + (f', faltan columnas {faltan}' if faltan else '') + ' |')
        columnas_ok &= not faltan
    vueltas = datos['vueltas']
    videos = sorted(glob.glob(os.path.join(c, 'videos', 'lap*.*')))
    md.append(f'| videos/ | {len(videos)} archivos: {", ".join(os.path.basename(v) for v in videos) or "ninguno"} |')
    if len(videos) < len(vueltas):
        avisos.append(f'hay {len(vueltas)} vueltas y {len(videos)} videos: el reto pide uno por vuelta')
    meta = glob.glob(os.path.join(c, 'bags', 'tanda', 'metadata.yaml'))
    bag_topicos = []
    if meta:
        try:
            import yaml
            with open(meta[0], encoding='utf-8') as f:
                m = yaml.safe_load(f)
            info = m.get('rosbag2_bagfile_information', m)
            bag_topicos = [t['topic_metadata']['name'] for t in info.get('topics_with_message_count', [])
                           if t.get('message_count', 0) > 0]
        except Exception as e:  # noqa: BLE001
            avisos.append(f'no se pudo leer el metadata del bag: {e}')
    md.append(f'| bags/tanda | {"con " + ", ".join(bag_topicos) if meta else "**falta**"} |')
    pedidos = ['/odom', '/cmd_vel', '/tf', '/imu', '/battery_state', '/pit/medicion', '/pit/calibracion']
    faltan_bag = [t for t in pedidos if meta and t not in bag_topicos]
    if faltan_bag:
        avisos.append(f'tópicos pedidos que no tienen mensajes en el bag: {faltan_bag}')
    ev_ok = bool(meta) and columnas_ok and len(videos) >= len(vueltas) > 0

    # ------------------------------------------------------------ vueltas
    md += ['', '## Vueltas', '', '| V | S1 | S2 | S3 | S4 | Total | Interv. | Válida |', '|---|---|---|---|---|---|---|---|']
    tiempos = []
    for v in vueltas:
        t = num(v['tiempo'])
        tiempos.append(t)
        md.append(f"| {v['vuelta']} | " + ' | '.join(f"{num(v[k]):.1f}" if num(v[k]) is not None else '—'
                                                    for k in ('s1', 's2', 's3', 's4'))
                  + f" | {mmss(t)} | {v['intervenciones']} | {'sí' if v['valida'] == '1' else 'no'} |")
    validas = sum(1 for v in vueltas if v['valida'] == '1')
    t_medio = st.mean([t for t in tiempos if t]) if any(tiempos) else None
    md += ['', f'Vueltas válidas: **{validas}** de {len(vueltas)} · tiempo medio por vuelta {t_medio:.1f} s'
           if t_medio else f'Vueltas válidas: **{validas}** de {len(vueltas)}']

    # ------------------------------------------------------------ pits
    pits = datos['pits']
    md += ['', '## Pits', '']
    mejora = 0
    if pits:
        md += ['| V | E | t pit | antes cm/° | después cm/° | reint. | cd | ca | pieza | ok |', '|---|---|---|---|---|---|---|---|---|---|']
        for p in pits:
            pa, pd_ = num(p['err_pos_antes_cm']), num(p['err_pos_despues_cm'])
            if pa is not None and pd_ is not None and pd_ < pa:
                mejora += 1
            md.append(f"| {p['vuelta']} | E{p['estacion']} | {num(p['t_pit']):.1f}{' ⚠' if p.get('mas_de_10s') == '1' else ''} | "
                      f"{p['err_pos_antes_cm']} / {p['err_ang_antes_deg']} | {p['err_pos_despues_cm']} / {p['err_ang_despues_deg']} | "
                      f"{p['reintentos']} | {p['cd']} | {p['ca']} | {p['pieza'] or '—'} | {'sí' if p['ok'] == '1' else 'no'} |")
        n = len(pits)
        reint = sum(int(p['reintentos'] or 0) for p in pits)
        ok = sum(1 for p in pits if p['ok'] == '1')
        largos = sum(1 for p in pits if p.get('mas_de_10s') == '1')
        fuera = sum(1 for p in pits if (num(p['err_pos_antes_cm']) or 0) > 4 or (num(p['err_ang_antes_deg']) or 0) > 6)
        antes = [num(p['err_pos_antes_cm']) for p in pits if num(p['err_pos_antes_cm']) is not None]
        desp = [num(p['err_pos_despues_cm']) for p in pits if num(p['err_pos_despues_cm']) is not None]
        md += ['', f'- Paradas: {n} · pieza entregada y recibida (ok): {ok} ({ok / n * 100:.0f} %) · reintentos: {reint}',
               f'- Llegadas fuera de 4 cm / 6°: {fuera} ({fuera / n * 100:.0f} %) · pits de más de 10 s: {largos}',
               f'- Error de posición medio: antes {st.mean(antes):.2f} cm, después {st.mean(desp):.2f} cm',
               f'- Paradas con menos error después que antes: **{mejora} de {n} ({mejora / n * 100:.0f} %)** (la rúbrica pide 70 %)']
        cds = [num(p['cd']) for p in pits if num(p['cd'])]
        cas = [num(p['ca']) for p in pits if num(p['ca'])]
        if len(cds) >= 4:
            ult = cds[-4:]
            ulta = cas[-4:]
            conv = (max(ult) - min(ult)) < 0.005 and (max(ulta) - min(ulta)) < 0.005
            md.append(f'- Escalas: cd {cds[0]:.4f} → {cds[-1]:.4f}, ca {cas[0]:.4f} → {cas[-1]:.4f}; '
                      f'en los últimos 4 pits varían {max(ult) - min(ult):.4f} y {max(ulta) - min(ulta):.4f} '
                      f'({"convergen" if conv else "todavía se mueven"})')
    else:
        md.append('Sin paradas registradas.')

    # ------------------------------------------------------------ intervenciones
    inter = datos['intervenciones']
    episodios = len({i['episodio'] for i in inter}) if inter else 0
    md += ['', '## Intervenciones', '', f'Acciones registradas: {len(inter)} · intervenciones (episodios): **{episodios}**']
    if inter:
        md += ['', '| Hora | Tipo | Origen | Descripción | Episodio | Vuelta | E |', '|---|---|---|---|---|---|---|']
        import time as _t
        for i in inter:
            h = _t.strftime('%H:%M:%S', _t.localtime(num(i['tiempo']) or 0))
            md.append(f"| {h} | {i['tipo']} | {i['origen']} | {i['descripcion']} | {i['episodio']} | {i['vuelta']} | {i['estacion']} |")
        md += ['', 'Para el informe: causa raíz de cada una y qué la evitaría.']

    # ------------------------------------------------------------ predicción
    if a.prediccion and os.path.exists(a.prediccion):
        with open(a.prediccion, encoding='utf-8') as f:
            pr = json.load(f)
        md += ['', '## Predicción contra resultado', '', '| Magnitud | Predicción | Resultado |', '|---|---|---|']
        if 'reintentos' in pr and pits:
            md.append(f"| Reintentos por tanda | {pr['reintentos']} | {sum(int(p['reintentos'] or 0) for p in pits)} |")
        if 't_vuelta_s' in pr and t_medio:
            md.append(f"| Tiempo por vuelta (s) | {pr['t_vuelta_s']} | {t_medio:.1f} |")
        if 'fuera_tolerancia_pct' in pr and pits:
            md.append(f"| Llegadas fuera de tolerancia | {pr['fuera_tolerancia_pct']} % | {fuera / len(pits) * 100:.0f} % |")

    # ------------------------------------------------------------ rúbrica
    md += ['', '## Rúbrica estimada (solo lo que se mide con los archivos)', '', '| Componente | Estimado | Nota |', '|---|---|---|']
    pts_tanda = {4: 4, 3: 3, 2: 1}.get(min(validas, 4), 0)
    md.append(f'| Tanda (4) | {pts_tanda} | {validas} vueltas válidas |')
    if pits:
        ok_pct = ok / len(pits) * 100
        md.append(f'| Estación (3) | {3 if ok_pct >= 90 else 2 if ok_pct >= 75 else 1 if ok_pct >= 50 else 0} | '
                  f'{ok_pct:.0f} % de paradas con pieza (además hace falta deploy.sh) |')
        md.append(f"| Pit (3) | {'3?' if mejora / len(pits) >= 0.7 else '<3'} | {mejora / len(pits) * 100:.0f} % mejora; "
                  'también cuentan medición, acople, reset y que las escalas converjan |')
    md.append(f"| Evidencia (3) | {'3?' if ev_ok else '<3'} | videos, bag y CSV |")
    md.append(f"| Autonomía (3) | {3 if episodios == 0 else 2 if episodios <= 2 else 1 if episodios <= 5 else 0} | "
              f'{episodios} intervenciones registradas por el carrito (el juez suma las físicas) |')
    md.append('| Tablero (2), informe (1), defensa (1) | — | se evalúan aparte |')
    if avisos:
        md += ['', '## Avisos', ''] + [f'- {x}' for x in avisos]

    if not a.sin_graficas and pits:
        try:
            import matplotlib
            matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            x = list(range(1, len(pits) + 1))
            et = [f"V{p['vuelta']}E{p['estacion']}" for p in pits]
            fig, ax = plt.subplots(figsize=(9, 3.4))
            ax.bar([i - 0.2 for i in x], [num(p['err_pos_antes_cm']) for p in pits], 0.4, label='antes', color='#d1495b')
            ax.bar([i + 0.2 for i in x], [num(p['err_pos_despues_cm']) for p in pits], 0.4, label='después', color='#00798c')
            ax.axhline(4, ls='--', c='k', lw=1, label='tolerancia 4 cm')
            ax.set_xticks(x)
            ax.set_xticklabels(et, rotation=60, fontsize=7)
            ax.set_ylabel('error de posición (cm)')
            ax.legend(fontsize=8)
            ax.set_title('Error antes y después de cada pit')
            fig.tight_layout()
            fig.savefig(os.path.join(c, 'pits_error.png'), dpi=150)
            fig, ax = plt.subplots(figsize=(9, 3.0))
            ax.plot(x, [num(p['cd']) for p in pits], 'o-', label='cd (distancia)', color='#3d8bfd')
            ax.plot(x, [num(p['ca']) for p in pits], 's-', label='ca (giro)', color='#e0a100')
            ax.axhline(1.0, ls=':', c='gray')
            ax.set_xticks(x)
            ax.set_xticklabels(et, rotation=60, fontsize=7)
            ax.set_ylabel('escala')
            ax.legend(fontsize=8)
            ax.set_title('Evolución de las escalas estimadas')
            fig.tight_layout()
            fig.savefig(os.path.join(c, 'escalas.png'), dpi=150)
            md += ['', '![error](pits_error.png)', '', '![escalas](escalas.png)']
        except ImportError:
            md.append('\n(sin matplotlib: no se hicieron gráficas)')
    ruta = os.path.join(c, 'resumen_tanda.md')
    with open(ruta, 'w', encoding='utf-8') as f:
        f.write('\n'.join(md) + '\n')
    print('\n'.join(md))
    print(f'\nescrito {ruta}')


if __name__ == '__main__':
    main()
