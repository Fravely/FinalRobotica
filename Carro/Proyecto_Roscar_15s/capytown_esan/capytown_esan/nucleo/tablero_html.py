"""ROSCAR PIT DASHBOARD (Tablero de Pits). Una sola página, 100 % offline: no hay internet en
la red de la carrera, así que todo el HTML, CSS, SVG y JavaScript vive en este archivo (sin
Google Fonts, sin CDN, sin librerías). Las fuentes son las del sistema del que mira
(Bahnschrift/Consolas en Windows, DejaVu en Linux).

Diseño: escritorio 1440x900 (también 1366x768 y 1600x900), cabecera fija de seguridad con dos
pestañas:
  * CARRERA: tres columnas (visión y mapa; configuración con estación inicial, sentido, modo de
    espera, RESET A CERO e INICIAR, navegación y controles; telemetría, recalibración, evidencia
    y consola). El mapa es una vista desde arriba (x al este, y al norte) con el sentido del
    recorrido y la flecha de salida.
  * CALIBRACIÓN: odometría (wheel_params.yaml, ensayos de recta y giro), cámara (camara.yaml y
    tablero de ajedrez), tag en vivo (medir_tag), montaje (calibrar_montaje), docks, escalas
    cd/ca (escalas.py) y archivos. Ver nucleo/calibracion.py.

Conexión con el nodo carrito (nucleo/tablero.py):
  GET  /api/estado        cada 250 ms (todo lo que se pinta)
  POST /api/accion        {"accion": ...}  órdenes (E-STOP, Reset Estado, reset_cero, config, ...)
  POST /api/teleop        {"v", "w"}       pad, solo fuera de la carrera autónoma
  GET  /video.mjpg        video en vivo, solo con el turno del equipo
  GET  /api/calibracion   cada 500 ms, solo con la pestaña CALIBRACIÓN abierta
  POST /api/calibracion   {"accion": ...}  ensayos, mediciones y guardado en los YAML
Teclado: Esc = E-STOP · W A S D o flechas = pad (si está habilitado) · espacio = parar.
Los botones que no deben tocarse por error (RESET A CERO, restablecer escalas) se mantienen
pulsados 1 s.
"""

PAGINA = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ROSCAR PIT DASHBOARD</title>
<style>
:root{
  --bg:#05080d;--panel:#0a1018;--panel2:#0c131c;--linea:#17212c;--linea2:#223041;
  --txt:#e6edf3;--txt2:#9aa8b8;--txt3:#5d6b7d;
  --cian:#22d3ee;--cian2:#0891b2;--cianbg:#0b2630;
  --verde:#22c55e;--verde2:#15803d;--verdebg:#0a2416;
  --ambar:#f5a524;--ambar2:#a16207;--ambarbg:#251907;
  --rojo:#ef4444;--rojo2:#b91c1c;--rojobg:#2a0c10;--morado:#a855f7;
  --mono:"JetBrains Mono","IBM Plex Mono","Cascadia Mono","SF Mono",Consolas,Menlo,"DejaVu Sans Mono","Liberation Mono",monospace;
  --disp:"Bahnschrift Condensed","Bahnschrift","Barlow Condensed","Roboto Condensed","Arial Narrow","DejaVu Sans Condensed","Liberation Sans Narrow",system-ui,sans-serif;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--txt);font:13px/1.35 var(--sans);overflow:hidden;-webkit-font-smoothing:antialiased}
button{font:inherit;color:inherit}
svg{display:block}
.oculto{display:none!important}

/* ---------------------------------------------------------------- cabecera */
#cab{height:64px;display:flex;align-items:stretch;background:#04070b;border-bottom:1px solid var(--linea);position:relative;z-index:5}
.id{display:flex;align-items:center;gap:14px;padding:0 18px 0 20px;min-width:0}
.insignia{width:46px;height:34px;display:grid;place-items:center;position:relative;flex:none}
.insignia::before{content:"";position:absolute;inset:0;border:1.5px solid var(--cian);transform:skewX(-12deg);border-radius:3px;background:linear-gradient(180deg,rgba(34,211,238,.13),rgba(34,211,238,.02));box-shadow:inset 0 0 10px rgba(34,211,238,.18),0 0 10px rgba(34,211,238,.10)}
.insignia b{position:relative;font:700 19px/1 var(--disp);color:var(--cian);letter-spacing:.02em}
.titulo{font:700 18px/1.05 var(--disp);font-stretch:condensed;letter-spacing:.05em;text-transform:uppercase;white-space:nowrap}
.subid{margin-top:6px;display:flex;align-items:center;gap:9px;font:500 11px/1 var(--mono);color:var(--txt3);white-space:nowrap}
.subid i{font-style:normal;opacity:.6}
.punto{width:7px;height:7px;border-radius:50%;background:var(--verde);box-shadow:0 0 6px var(--verde);flex:none}
.punto.mal{background:var(--rojo);box-shadow:0 0 6px var(--rojo)}
.celdas{margin-left:auto;display:flex;align-items:stretch}
.celda{display:flex;align-items:center;gap:12px;padding:0 20px;border-left:1px solid var(--linea);min-width:172px}
.celda svg{width:18px;height:18px;flex:none}
.celda .et{font:500 9px/1 var(--mono);letter-spacing:.17em;color:var(--txt3);text-transform:uppercase;white-space:nowrap}
.celda .va{margin-top:6px;font:600 13px/1 var(--mono);color:var(--txt);white-space:nowrap}
.celda .va small{font-weight:500;color:var(--txt3);font-size:10px;margin-left:4px}
.celda.clic{cursor:pointer}.celda.clic:hover{background:#0a1119}
.c-verde svg{color:var(--verde)}.c-rojo svg{color:var(--rojo)}.c-ambar svg{color:var(--ambar)}.c-cian svg{color:var(--cian)}.c-gris svg{color:var(--txt3)}
.c-rojo .va{color:#fecaca}.c-ambar .va{color:#fde68a}
.celda.c-rojo{background:linear-gradient(180deg,rgba(239,68,68,.12),rgba(239,68,68,.04))}
#estop{display:flex;align-items:center;gap:14px;padding:0 28px 0 22px;min-width:214px;border:0;border-left:1px solid #000;cursor:pointer;background:linear-gradient(180deg,#e2252f,#b3121c);color:#fff;text-align:left}
#estop:hover{filter:brightness(1.08)}#estop:active{filter:brightness(.92)}
#estop .anillo{width:34px;height:34px;border-radius:50%;border:2px solid rgba(255,255,255,.88);display:grid;place-items:center;flex:none}
#estop .anillo i{width:11px;height:11px;border:2px solid #fff;border-radius:2px}
#estop .et{font:600 9px/1 var(--mono);letter-spacing:.17em;opacity:.88;white-space:nowrap}
#estop .va{margin-top:5px;font:800 23px/1 var(--disp);letter-spacing:.07em;white-space:nowrap}
#estop.activo{animation:latido .9s steps(2) infinite}
@keyframes latido{50%{background:#6f0911}}

/* ---------------------------------------------------------------- alerta y rejilla */
#barra{height:34px;display:flex;align-items:stretch;border-bottom:1px solid var(--linea);background:#04070b}
#alerta{flex:1;min-width:0;display:flex;align-items:center;gap:14px;padding:0 18px;font:600 11px/1 var(--mono);letter-spacing:.1em;text-transform:uppercase;border-left:1px solid var(--linea)}
#alerta>span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
#alerta.neutral{color:var(--txt3);font-weight:500;letter-spacing:.08em}
#alerta.neutral.listo{color:#86efac}
#alerta.rojo{background:linear-gradient(90deg,#3a0b10,#1c0a0d);color:#fecaca}
#alerta.ambar{background:linear-gradient(90deg,#33220a,#191207);color:#fde68a}
#alerta button{margin-left:auto;background:transparent;border:1px solid currentColor;border-radius:3px;padding:5px 10px;cursor:pointer;letter-spacing:.1em;font:600 10px/1 var(--mono)}
#alerta button+button{margin-left:0}
main{height:calc(100% - 98px);display:grid;grid-template-columns:minmax(0,40fr) minmax(0,30fr) minmax(0,30fr);gap:10px;padding:10px}
.col{display:flex;flex-direction:column;gap:10px;min-height:0;min-width:0;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;scrollbar-color:#223041 transparent}
.col::-webkit-scrollbar{width:6px}.col::-webkit-scrollbar-thumb{background:#223041;border-radius:3px}
.panel{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--linea);border-radius:4px;display:flex;flex-direction:column;min-height:0;position:relative;flex:none}
.crece{flex:1 0 auto}
.ph{display:flex;align-items:center;gap:10px;padding:0 14px;height:38px;border-bottom:1px solid var(--linea);flex:none}
.ph>svg{width:17px;height:17px;color:var(--cian);flex:none}
.pt{font:700 14px/1 var(--disp);letter-spacing:.06em;text-transform:uppercase;white-space:nowrap}
.ps{flex:0 1 auto;min-width:0;font:500 9.5px/1 var(--mono);letter-spacing:.05em;color:var(--txt3);text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pr{margin-left:auto;min-width:0;overflow:hidden;text-overflow:ellipsis;display:flex;align-items:center;gap:8px;font:500 10px/1 var(--mono);letter-spacing:.14em;color:var(--txt3);text-transform:uppercase;white-space:nowrap}
.pb{padding:10px 14px;min-height:0}
.et2{font:500 9.5px/1 var(--mono);letter-spacing:.15em;color:var(--txt3);text-transform:uppercase}

/* switch */
.sw{position:relative;width:34px;height:18px;border-radius:9px;background:#212c39;border:1px solid #2c3a4b;cursor:pointer;flex:none;transition:background .15s}
.sw::after{content:"";position:absolute;top:2px;left:2px;width:12px;height:12px;border-radius:50%;background:#7d8b9c;transition:left .15s}
.sw.on{background:#0d3a22;border-color:var(--verde2)}.sw.on::after{left:18px;background:var(--verde);box-shadow:0 0 6px var(--verde)}
.sw.dis{opacity:.55;cursor:not-allowed}
.si{color:var(--verde);font-weight:700}.no{color:var(--rojo);font-weight:700}

/* ---------------------------------------------------------------- cámara */
#vista{position:relative;flex:none;height:clamp(190px,31vh,300px);background:#04070a;overflow:hidden;border-radius:0 0 4px 4px}
#vista img,#vista svg.sint{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
#vista::after{content:"";position:absolute;inset:0;pointer-events:none;z-index:2;background:repeating-linear-gradient(180deg,rgba(255,255,255,.022) 0 1px,transparent 1px 4px)}
.vtag{position:absolute;z-index:4;font:500 10px/1.55 var(--mono);color:var(--txt3);letter-spacing:.08em}
.vtag.si2{top:10px;left:12px}.vtag.sd{top:10px;right:12px;text-align:right}
.vivo{color:var(--rojo)}.vivo.sint{color:var(--cian)}
#ovl{position:absolute;left:12px;bottom:12px;z-index:4;background:rgba(4,8,12,.84);border:1px solid var(--linea2);border-left:2px solid var(--verde);padding:8px 11px;font:500 10px/1 var(--mono);display:grid;grid-template-columns:auto 64px 66px auto;gap:7px 9px;align-items:center}
#ovl .l{color:var(--txt3)}#ovl .v{color:var(--txt);font-weight:700}
#ovl .b{height:4px;background:#1a2430;border-radius:2px;overflow:hidden}#ovl .b i{display:block;height:100%;width:0;background:var(--verde);transition:width .2s}
#ovl .b.mal i{background:var(--rojo)}#ovl .v.mal{color:#fca5a5}
#ovl .t{color:var(--txt3)}
#ovl.fuera{border-left-color:var(--rojo)}#ovl.sin{border-left-color:var(--txt3)}
.bloq{position:absolute;inset:0;z-index:3;display:grid;place-items:center;text-align:center;color:var(--txt2);font:600 11px/1.7 var(--mono);letter-spacing:.14em;text-transform:uppercase;background:radial-gradient(ellipse at center,rgba(18,26,36,.7),rgba(4,7,10,.96))}
.bloq svg{width:26px;height:26px;margin:0 auto 8px;color:var(--rojo)}

/* ---------------------------------------------------------------- mapa */
#mapa{position:relative;flex:1 1 0;min-height:250px;overflow:hidden;border-radius:0 0 4px 4px}
#mapa>svg{position:absolute;inset:0;width:100%;height:100%}
.leyenda{display:flex;gap:16px}.leyenda span{display:flex;align-items:center;gap:6px}
.leyenda span::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--cian)}.leyenda .dk::before{background:var(--ambar)}
.m-dock rect.caja{fill:#0e151f;stroke:#2b3847;stroke-width:1}
.m-dock.activo rect.caja{fill:#241906;stroke:var(--ambar);stroke-width:1.5;filter:drop-shadow(0 0 6px rgba(245,165,36,.45))}
.m-dock text{font-family:var(--mono)}

/* ---------------------------------------------------------------- configuración */
.paso{display:flex;align-items:center;gap:10px;font:500 10px/1 var(--mono);letter-spacing:.15em;color:var(--txt3);text-transform:uppercase;margin:0 0 7px}
.paso b{color:var(--cian);font-weight:700}
.seg{display:grid;border:1px solid var(--linea2);border-radius:3px;overflow:hidden}
.seg button{background:transparent;border:0;border-right:1px solid var(--linea2);padding:8px 0;font:600 12px/1 var(--mono);color:var(--txt2);cursor:pointer;letter-spacing:.07em;position:relative}
.seg button:last-child{border-right:0}
.seg button:hover:not(:disabled){background:#0f1822}
.seg button.on{background:var(--cianbg);color:var(--cian)}
.seg button.on::after{content:"";position:absolute;left:0;right:0;bottom:0;height:2px;background:var(--cian)}
.seg button:disabled{cursor:not-allowed}
.seg.bloq2 button:not(.on){opacity:.45}
.regla{display:flex;align-items:center;justify-content:space-between;margin:8px 0 7px;padding:6px 10px;border-left:2px solid var(--ambar);background:rgba(245,165,36,.04)}
.regla .va{font:700 12px/1 var(--mono);color:var(--ambar);letter-spacing:.03em}
.chk{display:flex;align-items:center;gap:10px;margin:0 0 8px;cursor:pointer;font:500 12px/1 var(--mono);color:var(--txt);user-select:none}
.chk i{width:15px;height:15px;border:1.5px solid #c9d3de;border-radius:2px;background:#e7edf3;flex:none;display:grid;place-items:center;font-style:normal;color:#04150c;font-size:11px;font-weight:900}
.chk.on i{background:var(--verde);border-color:var(--verde)}
.chk .estadochk{margin-left:auto;font:500 9.5px/1 var(--mono);letter-spacing:.14em;color:var(--txt3)}
.chk.on .estadochk{color:var(--verde)}
.chk.dis{cursor:not-allowed;opacity:.6}
.fila{display:flex;align-items:center;justify-content:space-between;gap:10px}
.grande{font:700 19px/1 var(--mono)}.grande small{font:500 11px/1 var(--mono);color:var(--txt3);margin-left:6px}
.rango{width:100%;-webkit-appearance:none;appearance:none;height:4px;border-radius:2px;background:linear-gradient(90deg,var(--cian) var(--p,60%),#2a3644 var(--p,60%));outline:none;margin:9px 0 6px;cursor:pointer}
.rango::-webkit-slider-thumb{-webkit-appearance:none;width:16px;height:16px;border-radius:50%;background:var(--cian);box-shadow:0 0 0 4px rgba(34,211,238,.16)}
.rango::-moz-range-thumb{width:16px;height:16px;border:0;border-radius:50%;background:var(--cian)}
.rango:disabled{cursor:not-allowed;opacity:.5}
.chips{display:flex;gap:5px;margin:9px 0 7px;flex-wrap:nowrap;overflow:hidden}
.chip{border:1px solid var(--linea2);border-radius:3px;padding:5px 6px;font:600 9.5px/1 var(--mono);letter-spacing:.06em;color:var(--txt2);white-space:nowrap}
.chip b{color:var(--txt)}
.estim{display:flex;justify-content:space-between;gap:8px;white-space:nowrap;font:500 9.5px/1 var(--mono);letter-spacing:.12em;color:var(--txt3);text-transform:uppercase}
.estim .bien{color:var(--verde)}.estim .mal{color:var(--rojo)}
#iniciar{width:100%;margin-top:10px;border:0;border-radius:3px;padding:9px 10px;background:linear-gradient(180deg,#1fd385,#12b26b);color:#03140b;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:14px;box-shadow:0 0 18px rgba(31,211,133,.12)}
#iniciar:hover:not(:disabled){filter:brightness(1.07)}
#iniciar .tri{width:0;height:0;border-left:13px solid currentColor;border-top:8px solid transparent;border-bottom:8px solid transparent}
#iniciar .t1{font:800 17px/1 var(--disp);letter-spacing:.08em;text-transform:uppercase}
#iniciar .t2{font:600 9px/1 var(--mono);letter-spacing:.15em;opacity:.75;margin-top:4px;text-transform:uppercase}
#iniciar:disabled{background:#18212c;color:#6b7a8c;cursor:not-allowed;box-shadow:none}
#iniciar.reanudar{background:linear-gradient(180deg,#f8b93a,#e39b12);color:#1d1203}
#iniciar.nueva{background:linear-gradient(180deg,#22d3ee,#0ea5c6);color:#031318}

/* ---------------------------------------------------------------- navegación */
.estadochip{white-space:nowrap;border:1px solid var(--txt2);border-radius:2px;padding:4px 8px;font:600 10px/1 var(--mono);letter-spacing:.12em;color:var(--txt);text-transform:uppercase}
.estadochip.verde{border-color:var(--verde);color:var(--verde)}.estadochip.cian{border-color:var(--cian);color:var(--cian)}
.estadochip.ambar{border-color:var(--ambar);color:var(--ambar)}.estadochip.rojo{border-color:var(--rojo);color:var(--rojo);background:var(--rojobg)}
.sec{padding:8px 14px;border-bottom:1px solid var(--linea)}.sec:last-child{border-bottom:0}
.barra{height:8px;background:#141d28;border-radius:1px;overflow:hidden;margin:8px 0;position:relative}
.barra i{position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,#0e7490,var(--cian));transition:width .25s}
.barra i::after{content:"";position:absolute;right:0;top:0;bottom:0;width:2px;background:#e0fbff}
.regla2{display:flex;align-items:center;gap:9px;font:500 10.5px/1.35 var(--mono);color:var(--txt2);white-space:nowrap;overflow:hidden}
.regla2>span:last-child{overflow:hidden;text-overflow:ellipsis}
.regla2 .k{flex:none;background:var(--cianbg);color:var(--cian);border:1px solid #155e75;border-radius:2px;padding:3px 5px;font-weight:700;font-size:9.5px}
.ramas{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:7px}
.rama{border:1px solid var(--linea2);border-radius:3px;padding:4px 7px;font:500 9.5px/1.35 var(--mono);color:var(--txt3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rama b{font-weight:700;letter-spacing:.06em;margin-right:5px;color:var(--txt2)}
.rama.ultima.no-tag{border-color:var(--ambar2);background:rgba(245,165,36,.05)}.rama.ultima.no-tag b{color:var(--ambar)}
.rama.ultima.con-tag{border-color:var(--verde2);background:rgba(34,197,94,.05)}.rama.ultima.con-tag b{color:var(--verde)}
.cuenta{display:flex;align-items:center;justify-content:space-between;gap:12px}
.cuenta .num{font:700 34px/1 var(--mono);letter-spacing:-.01em}.cuenta .num small{font:600 13px/1 var(--mono);color:var(--txt3);margin-left:3px}
.cuenta .det{margin-top:6px;font:500 9.5px/1 var(--mono);letter-spacing:.12em;color:var(--txt3);text-transform:uppercase}
.aro{width:56px;height:56px;flex:none}
.aro circle{fill:none;stroke-width:4}.aro .f{stroke:#1b2532}.aro .p{stroke:var(--ambar);stroke-linecap:round;transition:stroke-dashoffset .25s;transform:rotate(-90deg);transform-origin:32px 32px}
.aro text{font:600 7.5px var(--mono);fill:var(--txt2);letter-spacing:.08em}
.dev{display:flex;align-items:center;gap:10px}
.dev .etq{font:500 11.5px/1 var(--mono);color:var(--txt)}
.btn-ambar{margin-left:auto;background:#1e1505;border:1px solid var(--ambar2);color:var(--ambar);border-radius:3px;padding:8px 12px;font:700 10.5px/1 var(--mono);letter-spacing:.1em;cursor:pointer;display:flex;align-items:center;gap:8px}
.btn-ambar small{font:500 8.5px/1 var(--mono);color:var(--txt3);letter-spacing:.1em}
.btn-ambar:disabled,.dev.dis .sw{opacity:.45;cursor:not-allowed}

/* ---------------------------------------------------------------- controles */
.ctrl{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:center}
.pad{display:grid;grid-template-columns:repeat(3,34px);grid-template-rows:repeat(3,28px);gap:4px;justify-content:center}
.pad button{background:#0e1620;border:1px solid var(--linea2);border-radius:3px;color:var(--txt2);cursor:pointer;display:grid;place-items:center;font:600 15px/1 var(--mono);touch-action:none}
.pad button:hover:not(:disabled){border-color:#3b4d62;color:var(--txt)}
.pad button.pulsado{background:var(--cianbg);border-color:var(--cian);color:var(--cian)}
.pad .stop{border-color:#6b1f25;color:var(--rojo)}
.pad .stop i{width:11px;height:11px;border:2px solid currentColor;border-radius:2px}
.pad button:disabled{opacity:.35;cursor:not-allowed}
.acciones{display:flex;flex-direction:column;gap:8px}
.btn-l{display:flex;align-items:center;gap:12px;background:#0b121b;border:1px solid var(--linea2);border-radius:3px;padding:10px 12px;font:600 10.5px/1 var(--mono);letter-spacing:.12em;color:var(--txt2);text-transform:uppercase;cursor:pointer;text-align:left}
.btn-l svg{width:16px;height:16px;color:var(--cian);flex:none}
.btn-l:hover:not(:disabled){border-color:#3b4d62;color:var(--txt)}
.btn-l:disabled{opacity:.4;cursor:not-allowed}
.btn-l.atento{border-color:var(--ambar);color:var(--ambar)}
.nota{font:500 9.5px/1.4 var(--mono);color:var(--txt3);letter-spacing:.06em;text-align:center;margin-top:7px}
#declarar{flex:1;min-width:0;display:flex;justify-content:space-between;align-items:center;padding:10px 14px;background:linear-gradient(90deg,#2b1c05,#1d1405);border:1px solid #7a5512;border-radius:3px;color:var(--ambar);font:700 11.5px/1 var(--mono);letter-spacing:.1em;cursor:pointer;text-transform:uppercase}
#declarar:hover:not(:disabled){filter:brightness(1.12)}
#declarar:disabled{opacity:.6;cursor:not-allowed}
#declarar .pts{font-weight:600;letter-spacing:.08em}
details.mas{position:relative}
details.mas summary{cursor:pointer;height:100%;display:grid;place-items:center;font:700 15px/1 var(--mono);color:var(--txt2);list-style:none;border:1px solid var(--linea2);border-radius:3px;padding:0 12px;background:#0b121b}
details.mas summary:hover{color:var(--txt);border-color:#3b4d62}
details.mas summary::-webkit-details-marker{display:none}

.rejilla-mas{position:absolute;right:0;bottom:calc(100% + 6px);z-index:30;width:300px;display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:9px;background:#0b121b;border:1px solid var(--linea2);border-radius:4px;box-shadow:0 12px 30px rgba(0,0,0,.6)}
.rejilla-mas button{background:#0b121b;border:1px solid var(--linea2);border-radius:3px;padding:8px 6px;font:600 9.5px/1.2 var(--mono);letter-spacing:.06em;color:var(--txt2);cursor:pointer;text-transform:uppercase}
.rejilla-mas button:hover:not(:disabled){color:var(--txt);border-color:#3b4d62}
.rejilla-mas button:disabled{opacity:.35;cursor:not-allowed}
.rejilla-mas button.rojo{color:#fca5a5;border-color:#5b1d22}

/* ---------------------------------------------------------------- métricas */
.dos{display:grid;grid-template-columns:1fr 1fr}
.dos>div{padding:12px 14px}.dos>div+div{border-left:1px solid var(--linea)}
.enorme{font:700 38px/1 var(--mono);margin-top:9px;letter-spacing:-.01em}.enorme small{font:600 12px/1 var(--mono);color:var(--txt3);margin-left:6px}
.casillas{display:flex;gap:6px;margin-top:10px}
.casillas span{width:30px;height:20px;border:1px solid var(--linea2);border-radius:2px;display:grid;place-items:center;font:600 10px/1 var(--mono);color:var(--txt3)}
.casillas .curso{border-color:var(--cian);color:var(--cian);background:var(--cianbg)}
.casillas .ok{border-color:var(--verde2);color:#02130a;background:var(--verde)}
.casillas .mal{border-color:var(--rojo2);color:#fecaca;background:var(--rojobg)}
.mini{height:3px;background:#18212c;border-radius:2px;overflow:hidden;margin-top:14px}.mini i{display:block;height:100%;width:0;background:var(--cian)}
.mini.ambar i{background:var(--ambar)}.mini.rojo i{background:var(--rojo)}
.ultpit{display:flex;align-items:center;justify-content:space-between;padding:9px 14px;border-top:1px solid var(--linea)}
.ultpit .v{margin-top:6px;font:700 15px/1 var(--mono)}.v.bien{color:var(--verde)}.v.mal{color:var(--rojo)}
.chipmeta{border:1px solid var(--linea2);border-radius:3px;padding:7px 10px;font:600 9.5px/1 var(--mono);letter-spacing:.12em;color:var(--txt2);text-transform:uppercase}

/* ---------------------------------------------------------------- recalibración */
.esc{display:grid;grid-template-columns:1fr auto 86px;align-items:center;gap:10px;padding:10px 14px;border-bottom:1px solid var(--linea)}
.esc .n{font:500 11.5px/1 var(--mono);color:var(--txt2)}.esc .n b{color:var(--cian);font-weight:700}
.esc .val{font:700 16px/1 var(--mono)}.esc .d{font:600 10px/1 var(--mono);color:var(--cian);text-align:right}
.estab{display:flex;align-items:center;justify-content:space-between;gap:10px;white-space:nowrap;margin:10px 14px 0;padding:8px 10px;border-left:2px solid var(--verde);background:linear-gradient(90deg,rgba(34,197,94,.10),rgba(34,197,94,.02))}
.estab .va{font:700 11px/1 var(--mono);color:var(--verde)}
.estab.ambar{border-left-color:var(--ambar);background:linear-gradient(90deg,rgba(245,165,36,.10),rgba(245,165,36,.02))}.estab.ambar .va{color:var(--ambar)}
.estab.gris{border-left-color:var(--txt3);background:rgba(255,255,255,.02)}.estab.gris .va{color:var(--txt3)}
.mejora{padding:10px 14px 12px}
.mbarra{position:relative;height:9px;background:#18212c;border-radius:1px;margin-top:17px}
.mbarra i{position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,#15803d,var(--verde));transition:width .3s}
.mbarra .meta{position:absolute;top:-13px;bottom:-2px;width:0;border-left:1.5px solid #cbd5e1}
.mbarra .meta span{position:absolute;left:4px;top:0;font:500 8.5px/1 var(--mono);color:var(--txt3);white-space:nowrap}
.mejora .fila .va{font:700 11px/1 var(--mono);color:var(--verde)}.mejora .fila .va.mal{color:var(--ambar)}

/* ---------------------------------------------------------------- evidencia */
.evid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.evid>div{display:flex;align-items:flex-start;gap:10px;padding:11px 14px;border-bottom:1px solid var(--linea)}
.evid>div:nth-child(odd){border-right:1px solid var(--linea)}
.evid>div:nth-child(n+3){border-bottom:0}
.led{width:8px;height:8px;border-radius:50%;margin-top:2px;flex:none;background:var(--txt3)}
.led.verde{background:var(--verde);box-shadow:0 0 6px var(--verde)}.led.rojo{background:var(--rojo);box-shadow:0 0 6px var(--rojo)}
.led.ambar{background:var(--ambar);box-shadow:0 0 5px var(--ambar)}.led.parpadea{animation:parpadeo 1s steps(2) infinite}
.evid .n{font:600 11px/1.2 var(--mono);color:var(--txt);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.evid>div>div{min-width:0}.evid .s{margin-top:4px;font:500 9.5px/1.2 var(--mono);color:var(--txt3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:190px}

/* ---------------------------------------------------------------- consola */
.envivo{display:flex;align-items:center;gap:7px;color:var(--verde);font-weight:700}
.envivo::before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor;box-shadow:0 0 6px currentColor;animation:parpadeo 1.4s steps(2) infinite}
.envivo.mal{color:var(--rojo)}
#log{flex:1 1 0;overflow:auto;padding:9px 14px 4px;font:500 11px/1.75 var(--mono);color:#c9d4df;min-height:110px}
#log .ln{display:flex;gap:16px}
#log .ts{color:var(--txt3);flex:none}
#log .m{white-space:pre-wrap;word-break:break-word}
#log .estado .m{color:#7dd3fc}#log .tag .m{color:#86efac}#log .nav .m{color:#a5b4c3}
#log .rechazo .m,#log .reintento .m{color:#fcd34d}#log .seguridad .m{color:#fca5a5}
#log .config .m,#log .dev .m{color:#c4b5fd}#log .pit .m{color:#e2e8f0}#log .vuelta .m{color:#f0abfc}
#log .aviso .m{color:#fcd34d}#log .error .m{color:#f87171;font-weight:700}
#log .sistema .m b{color:#fde68a;font-weight:600}
.cursor{color:var(--verde);animation:parpadeo 1s steps(2) infinite;padding-left:0}
@keyframes parpadeo{50%{opacity:0}}
.pie{display:flex;align-items:center;gap:14px;padding:8px 14px;border-top:1px solid var(--linea);font:500 9.5px/1 var(--mono);letter-spacing:.14em;color:var(--txt3);text-transform:uppercase;flex:none}
.pie button{background:none;border:0;padding:0;cursor:pointer;color:var(--txt3);letter-spacing:.14em;font:inherit;text-transform:uppercase}
.pie button:hover{color:var(--txt)}.pie .der{margin-left:auto;display:flex;gap:14px}
.pie button.on{color:var(--cian)}

/* ---------------------------------------------------------------- superposiciones */
#cuenta{position:fixed;inset:0;display:none;align-items:center;justify-content:center;z-index:20;background:rgba(2,5,8,.72);font:800 210px/1 var(--disp);color:var(--txt);text-shadow:0 0 40px rgba(34,211,238,.35)}
#toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:21;background:#0f1722;border:1px solid var(--linea2);border-left:3px solid var(--cian);padding:9px 14px;font:500 11.5px/1.3 var(--mono);color:var(--txt);border-radius:3px;display:none;max-width:70vw}
#toast.mal{border-left-color:var(--rojo)}#toast.ok{border-left-color:var(--verde)}

/* ---------------------------------------------------------------- pestañas */
.tabs{display:flex;align-items:stretch;flex:none;padding-left:8px}
.tabs button{background:transparent;border:0;border-bottom:2px solid transparent;padding:0 16px;cursor:pointer;display:flex;align-items:center;gap:8px;font:700 12.5px/1 var(--disp);letter-spacing:.12em;color:var(--txt3);text-transform:uppercase;white-space:nowrap;position:relative}
.tabs button svg{width:15px;height:15px;flex:none}
.tabs button:hover{color:var(--txt);background:#0a1119}
.tabs button.on{color:var(--cian);border-bottom-color:var(--cian);background:linear-gradient(180deg,transparent,rgba(34,211,238,.08))}
.tabs .pto{width:7px;height:7px;border-radius:50%;background:var(--ambar);box-shadow:0 0 6px var(--ambar);display:none;flex:none}
.tabs .pto.on{display:block}
#mainCalib{display:none;grid-template-columns:repeat(3,minmax(0,1fr))}
body.tab-calib #mainCarrera{display:none}
body.tab-calib #mainCalib{display:grid}

/* ---------------------------------------------------------------- estación + sentido */
.doble{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:10px}
.doble .seg button{height:36px;padding:0 2px}
.seg.sent button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;font-size:11px;letter-spacing:.05em}
.seg.sent button small{font:500 8.5px/1 var(--mono);letter-spacing:.04em;color:var(--txt3);text-transform:none}
.seg.sent button.on small{color:#67e8f9}
.seg.sent .ic{font-size:13px;margin-right:4px}
.salida{display:flex;align-items:center;gap:9px;margin:8px 0 0;padding:5px 10px;border:1px solid #155e75;border-radius:3px;background:linear-gradient(90deg,rgba(34,211,238,.11),rgba(34,211,238,.02));font:500 10.5px/1.25 var(--mono);color:var(--txt2);white-space:nowrap;overflow:hidden}
.salida .flecha{font:700 19px/1 var(--mono);color:var(--cian);flex:none}
.salida b{color:var(--txt)}.salida .lado{color:var(--cian);font-weight:700}
.salida .orden{margin-left:auto;color:var(--txt3);font-size:9.5px;letter-spacing:.04em;overflow:hidden;text-overflow:ellipsis}
@media (max-width:1500px){.leyenda.dl{display:none}}
.chipsent{border:1px solid #155e75;border-radius:3px;padding:4px 8px;font:700 10px/1 var(--mono);letter-spacing:.06em;color:var(--cian);background:var(--cianbg);white-space:nowrap;text-transform:none}
.guardar{background:transparent;border:1px solid var(--linea2);border-radius:3px;padding:4px 7px;font:600 9px/1 var(--mono);letter-spacing:.1em;color:var(--txt2);cursor:pointer;text-transform:uppercase;white-space:nowrap}
.guardar:hover:not(:disabled){color:var(--cian);border-color:#155e75}
.guardar:disabled{opacity:.35;cursor:not-allowed}

/* ---------------------------------------------------------------- reset a cero + iniciar */
.salir{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:8px;margin-top:10px}
.salir #iniciar{margin-top:0;padding:8px 8px;gap:10px}
.salir #iniciar .t1{font-size:14px;letter-spacing:.06em;white-space:nowrap}
.salir #iniciar .tri{border-left-width:11px;border-top-width:7px;border-bottom-width:7px}
.salir #iniciar .t2{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.salir #iniciar>span:last-child{min-width:0;text-align:left}
#cero{position:relative;overflow:hidden;border:1.5px solid #1d7f99;border-radius:3px;background:#06171e;color:var(--cian);cursor:pointer;padding:7px 10px;text-align:left;display:flex;flex-direction:column;justify-content:center;gap:5px;touch-action:none;user-select:none;-webkit-user-select:none;min-width:0}
#cero::before{content:"";position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,rgba(34,211,238,.42),rgba(34,211,238,.20));pointer-events:none}
#cero.cargando::before,.mantener.cargando::before{width:100%;transition:width .9s linear}
#cero>*{position:relative}
#cero .t1{display:flex;align-items:center;gap:7px;font:800 14.5px/1 var(--disp);letter-spacing:.08em;text-transform:uppercase;white-space:nowrap}
#cero .t1 svg{width:15px;height:15px;flex:none}
#cero .odo{font:600 10.5px/1 var(--mono);color:var(--txt2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#cero .odo b{color:var(--txt);font-weight:700}
#cero .t3{font:500 8.5px/1.1 var(--mono);letter-spacing:.03em;color:var(--txt3);text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#cero:hover:not(:disabled){border-color:var(--cian);background:#082029}
#cero:disabled{opacity:.5;cursor:not-allowed;border-color:var(--linea2);color:var(--txt3)}
#cero.ok{border-color:var(--verde);background:#05200f;color:var(--verde)}
#cero.ok .odo b{color:#86efac}#cero.ok .t3{color:#4ade80}
#cero.flash{animation:flashCero 1.1s ease-out 2}
#cero.falla{border-color:var(--rojo);color:#fca5a5}#cero.falla .t3{color:#fca5a5}
#cero.requerido{border-color:var(--ambar);color:var(--ambar);animation:latidoAmbar 1.4s ease-in-out infinite}
#cero.requerido .t3{color:var(--ambar)}
@keyframes flashCero{0%{box-shadow:0 0 0 0 rgba(34,197,94,.8);background:#0f4a24}100%{box-shadow:0 0 0 14px rgba(34,197,94,0)}}
@keyframes latidoAmbar{50%{box-shadow:0 0 14px rgba(245,165,36,.4)}}
.m-dock.cero rect.caja{animation:pulsoDock .8s ease-out 3}
@keyframes pulsoDock{0%{stroke:#22c55e;stroke-width:3;filter:drop-shadow(0 0 8px rgba(34,197,94,.9))}100%{stroke-width:1.5}}

/* ---------------------------------------------------------------- calibración */
.cal-sec{padding:10px 14px;border-bottom:1px solid var(--linea)}
.cal-sec:last-child{border-bottom:0}
.cal-h{display:flex;align-items:center;gap:8px;margin-bottom:8px;font:700 11px/1 var(--mono);letter-spacing:.11em;color:var(--txt);text-transform:uppercase;white-space:nowrap}
.cal-h .n{display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;background:var(--cianbg);color:var(--cian);border:1px solid #155e75;font-size:10px;flex:none}
.cal-h .der{margin-left:auto;font-weight:500;color:var(--txt3);letter-spacing:.04em;font-size:9.5px;text-transform:none;overflow:hidden;text-overflow:ellipsis}
.kv{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px 10px;align-items:center;font:500 11px/1.25 var(--mono)}
.kv .k{color:var(--txt2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.kv .k b{color:var(--cian);font-weight:700}
.kv .v{text-align:right;color:var(--txt);white-space:nowrap}.kv .s{color:var(--txt3);font-size:9.5px;white-space:nowrap}
.kv .v.bien{color:var(--verde)}.kv .v.mal{color:#fca5a5}.kv .v.ambar{color:#fcd34d}
.num-in{width:118px;background:#060b11;border:1px solid var(--linea2);border-radius:3px;color:var(--txt);font:600 12px/1 var(--mono);padding:6px 8px;text-align:right}
.num-in:focus{outline:none;border-color:var(--cian);box-shadow:0 0 0 2px rgba(34,211,238,.15)}
.num-in:disabled{opacity:.45}
.num-in.sucio{border-color:var(--ambar);color:#fde68a}
.num-in.chico{width:58px}
.btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:9px}
.btn{position:relative;overflow:hidden;background:#0b121b;border:1px solid var(--linea2);border-radius:3px;padding:7px 10px;font:600 10px/1 var(--mono);letter-spacing:.07em;color:var(--txt2);cursor:pointer;text-transform:uppercase;display:inline-flex;align-items:center;gap:6px;white-space:nowrap;user-select:none;touch-action:none}
.btn>*{position:relative}
.btn:hover:not(:disabled){border-color:#3b4d62;color:var(--txt)}
.btn:disabled{opacity:.38;cursor:not-allowed}
.btn.pri{background:var(--cianbg);border-color:#155e75;color:var(--cian)}
.btn.ok{background:#082414;border-color:var(--verde2);color:var(--verde)}
.btn.warn{background:#1e1505;border-color:var(--ambar2);color:var(--ambar)}
.btn.rojo{background:var(--rojobg);border-color:var(--rojo2);color:#fca5a5}
.mantener::before{content:"";position:absolute;left:0;top:0;bottom:0;width:0;background:rgba(245,165,36,.32);pointer-events:none}
.res{margin-top:8px;padding:7px 9px;border-left:2px solid var(--txt3);background:rgba(255,255,255,.02);font:500 10.5px/1.55 var(--mono);color:var(--txt2)}
.res.ok{border-left-color:var(--verde);background:rgba(34,197,94,.05)}.res.mal{border-left-color:var(--rojo);background:rgba(239,68,68,.05)}
.res.curso{border-left-color:var(--cian);background:rgba(34,211,238,.05)}.res.ambar{border-left-color:var(--ambar);background:rgba(245,165,36,.05)}
.res b{color:var(--txt)}
.medida{display:flex;align-items:center;gap:8px;margin-top:8px;font:500 10.5px/1 var(--mono);color:var(--txt2)}
.medida .k2{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prev{font:600 10.5px/1.35 var(--mono);color:var(--cian);min-width:0}
.prev.mal{color:#fca5a5}
.tabla{width:100%;border-collapse:collapse;font:500 10.5px/1.3 var(--mono)}
.tabla th{font-weight:500;color:var(--txt3);text-align:right;padding:3px 5px;border-bottom:1px solid var(--linea);letter-spacing:.05em;font-size:9.5px;white-space:nowrap}
.tabla td{padding:4px 5px;text-align:right;border-bottom:1px solid #0f1720;color:var(--txt);white-space:nowrap}
.tabla th:first-child,.tabla td:first-child{text-align:left;color:var(--txt2)}
.tabla tr.act td{color:var(--ambar)}
.nota2{font:500 9.5px/1.5 var(--mono);color:var(--txt3);margin-top:7px}
.nota2.ambar{color:#fcd34d}
.term{margin-top:6px;background:#04080c;border:1px solid var(--linea);border-radius:3px;padding:7px 9px;font:500 10px/1.65 var(--mono);color:#a5f3fc;white-space:pre-wrap;word-break:break-word;user-select:all}
details.cli summary{cursor:pointer;font:600 10px/1 var(--mono);letter-spacing:.1em;color:var(--txt3);text-transform:uppercase;list-style:none}
details.cli summary::-webkit-details-marker{display:none}
details.cli summary::before{content:"▸ "}details.cli[open] summary::before{content:"▾ "}
details.cli summary:hover{color:var(--txt)}
.grande2{font:700 28px/1 var(--mono);margin-top:8px}
.sub2{margin-top:6px;font:500 9.5px/1.3 var(--mono);color:var(--txt3);white-space:nowrap}
.spark{width:100%;height:86px;display:block;background:#060b11;border:1px solid var(--linea);border-radius:3px}
.leyenda2{display:flex;gap:14px;margin:6px 0 8px;font:500 9.5px/1 var(--mono);color:var(--txt3)}
.leyenda2 span::before{content:"";display:inline-block;width:10px;height:2px;margin-right:5px;vertical-align:middle;background:currentColor}
.leyenda2 .lcd{color:#22d3ee}.leyenda2 .lca{color:#f5a524}.leyenda2 .lbase{color:#5d6b7d}
.leyenda2 .n2{margin-left:auto}.leyenda2 .n2::before{display:none}
.prog{height:5px;background:#18212c;border-radius:2px;overflow:hidden;margin-top:9px}.prog i{display:block;height:100%;width:0;background:var(--cian);transition:width .3s}
.chipvivo,.chipro{border:1px solid var(--linea2);border-radius:3px;padding:4px 7px;font:700 9.5px/1 var(--mono);letter-spacing:.08em;color:var(--txt3);white-space:nowrap}
.chipvivo.ok{border-color:var(--verde2);color:var(--verde);background:var(--verdebg)}
.chipro{border-color:var(--ambar2);color:var(--ambar);background:var(--ambarbg)}
.inl{display:flex;align-items:center;gap:8px;font:500 10.5px/1 var(--mono);color:var(--txt2)}
.inl .seg{flex:1}
.logcal{flex:1 1 0;overflow:auto;padding:8px 14px;font:500 10.5px/1.7 var(--mono);color:#c9d4df;min-height:120px}
.logcal .ts{color:var(--txt3);margin-right:12px}
.logcal .aviso{color:#fcd34d}.logcal .ok{color:#86efac}
.vivo2{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
.vivo2>div{border:1px solid var(--linea2);border-radius:3px;padding:6px 7px;background:#070c12}
.vivo2 .et2{font-size:8.5px}.vivo2 .v{margin-top:5px;font:700 13px/1 var(--mono);white-space:nowrap}
.vivo2 .v.mal{color:#fca5a5}

/* ---------------------------------------------------------------- laptops (1366x768) */
@media (max-height:860px){
  .ph{height:34px}.pb{padding:8px 12px}.sec{padding:7px 12px}
  #vista{height:clamp(160px,27vh,240px)}
  .ramas{display:none}
  .cuenta .num{font-size:28px}.aro{width:48px;height:48px}
  .seg button{padding:7px 0}.regla{margin:6px 0 5px;padding:5px 9px}.chk{margin-bottom:7px}
  .paso{margin-bottom:6px}.rango{margin:7px 0 5px}
  #iniciar{padding:7px 10px;margin-top:8px}#iniciar .t1{font-size:15px}
  .enorme{font-size:32px;margin-top:6px}.casillas{margin-top:7px}
  .dos>div{padding:9px 12px}.ultpit{padding:7px 12px}.esc{padding:7px 12px}
  .estab{margin-top:8px}.mejora{padding:8px 12px 9px}.evid>div{padding:8px 12px}
  .pad{grid-template-rows:repeat(3,25px)}.btn-l{padding:8px 10px}#declarar{padding:8px 12px}
  .doble .seg button{height:32px}#cero{padding:5px 9px;gap:4px}.salida{margin-top:6px;padding:4px 9px}
  .cal-sec{padding:8px 12px}.grande2{font-size:24px;margin-top:6px}
}
@media (max-width:1400px){
  .celda{min-width:150px;padding:0 14px}
  .tabs button{padding:0 12px}
  .dev .etq{font-size:10.5px;white-space:nowrap}.btn-ambar{padding:7px 9px;white-space:nowrap}
}
/* ---------------------------------------------------------------- pantallas chicas */
@media (max-width:1180px){
  body{overflow:auto}
  main{height:auto;grid-template-columns:1fr 1fr}
  #col-izq{grid-column:span 2}
  #mapa{height:420px;flex:none}
  .crece{flex:none}
  #log{height:300px;flex:none}
  #mainCalib{grid-template-columns:1fr 1fr}
}
@media (max-width:760px){main{grid-template-columns:1fr}#col-izq{grid-column:auto}.celdas .celda{display:none}#cab{height:auto}#mainCalib{grid-template-columns:1fr}}
</style>
</head>
<body>
<header id="cab">
  <div class="id">
    <div class="insignia"><b id="insignia">20</b></div>
    <div>
      <div class="titulo" id="titulo">ROSCAR PIT DASHBOARD · EQUIPO 20</div>
      <div class="subid"><span class="punto" id="puntoConexion"></span><span id="host">10.42.0.1:8080</span><i>·</i><span id="paquete">capytown_esan</span><i>·</i><span id="dominio">ROS_DOMAIN_ID=20</span></div>
    </div>
  </div>
  <div class="celdas">
    <div class="celda c-verde" id="celdaBandera" title="Bandera de Race Control (granprix/carrera/bandera). Roja = el carrito se detiene.">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>
      <div><div class="et">Estado de pista</div><div class="va" id="bandera">BANDERA VERDE</div></div>
    </div>
    <div class="celda c-verde" id="celdaWatchdog" title="Latido del broker MQTT: si se pierde más de 1,5 s, parada automática (vigilante).">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="2"/><path d="M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7M5.6 18.4a9 9 0 0 1 0-12.8M18.4 5.6a9 9 0 0 1 0 12.8"/></svg>
      <div><div class="et" id="watchdogEt">Watchdog</div><div class="va" id="watchdog">MQTT —</div></div>
    </div>
    <div class="celda c-cian clic" id="celdaNtp" title="Desfase contra el NTP de Race Control (máximo 50 ms). Clic: medir ahora.">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
      <div><div class="et">Sincronización</div><div class="va" id="ntp">NTP: —</div></div>
    </div>
    <button id="estop" title="Parada de emergencia (tecla Esc): velocidad cero y máquina bloqueada hasta Reset Estado">
      <span class="anillo"><i></i></span>
      <span><span class="et" id="estopEt" style="display:block">PARADA DE EMERGENCIA</span><span class="va" id="estopVa" style="display:block">E-STOP</span></span>
    </button>
  </div>
</header>
<div id="barra">
<nav class="tabs" id="tabs">
    <button data-tab="carrera" class="on" title="Vista de carrera"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>CARRERA</button>
    <button data-tab="calib" title="Calibraciones: odometría, cámara, montaje, escalas cd/ca"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg>CALIBRACIÓN<span class="pto" id="ptoCalib"></span></button>
</nav>
<div id="alerta" class="neutral"><span id="alertaTxt">conectando con el Roscar…</span><button id="alertaB1" class="oculto"></button><button id="alertaB2" class="oculto"></button></div>
</div>

<main id="mainCarrera">
  <!-- =============================================== columna izquierda: visión y mapa -->
  <section class="col" id="col-izq">
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>
        <span class="pt">Cámara frontal</span><span class="ps" id="camSub">AprilTag 36h11 · 60 mm</span>
        <div class="pr" style="letter-spacing:0;text-transform:none;gap:6px;flex-shrink:0">
          <div class="sw on" id="swTurno" title="Turno del equipo activo"></div>
          <span style="font:500 10px var(--mono);color:var(--txt);white-space:nowrap">Turno del equipo activo</span><span id="turnoTxt" class="si">SÍ</span>
        </div>
      </div>
      <div id="vista">
        <svg class="sint" id="sint" viewBox="0 0 640 480" preserveAspectRatio="xMidYMid meet"></svg>
        <div class="bloq oculto" id="bloqueo"><div><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg><div id="bloqueoTxt">Feed bloqueado · fuera de turno</div></div></div>
        <div class="vtag si2">CAM 01 · <span class="vivo" id="vivo">● EN VIVO</span></div>
        <div class="vtag sd" id="res">640×480<br>15 FPS</div>
        <div id="ovl" class="sin">
          <span class="l">dx</span><span class="v" id="ovDx">—</span><span class="b" id="ovDxB"><i></i></span><span class="t" id="ovTp1">≤ 4.0</span>
          <span class="l">dy</span><span class="v" id="ovDy">—</span><span class="b" id="ovDyB"><i></i></span><span class="t" id="ovTp2">≤ 4.0</span>
          <span class="l">dθ</span><span class="v" id="ovDt">—</span><span class="b" id="ovDtB"><i></i></span><span class="t" id="ovTa">≤ 6.0</span>
        </div>
      </div>
    </div>
    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3z"/><path d="M9 3v15M15 6v15"/></svg>
        <span class="pt">Mapa de pista</span><span class="ps" id="mapaSub">Escala 2.0 × 2.0 m</span>
        <div class="pr"><span class="chipsent" id="mapaSent">↺ Antihorario</span><span class="leyenda dl"><span>Roscar</span><span class="dk">Dock</span></span></div>
      </div>
      <div id="mapa"><svg id="svgMapa"></svg></div>
    </div>
  </section>

  <!-- =============================================== columna central -->
  <section class="col" id="col-centro">
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>
        <span class="pt">Configuración de carrera</span>
        <div class="pr"><button class="guardar" id="btnGuardarCfg" title="Guardar estación inicial, sentido y modo de espera como predeterminados en carrera.yaml">Guardar predet.</button><span id="cfgEstado">Previo a salida</span></div>
      </div>
      <div class="pb">
        <div class="doble">
          <div>
            <div class="paso"><b>01</b> Estación inicial</div>
            <div class="seg" id="segEst" style="grid-template-columns:repeat(4,1fr)">
              <button data-n="1">E1</button><button data-n="2">E2</button><button data-n="3">E3</button><button data-n="4">E4</button>
            </div>
          </div>
          <div>
            <div class="paso"><b>02</b> Sentido</div>
            <div class="seg sent" id="segSent" style="grid-template-columns:1fr 1fr">
              <button data-s="horario" title="Horario (visto desde arriba): gira a la DERECHA en cada esquina"><span><span class="ic">↻</span>Horario</span><small>gira derecha</small></button>
              <button data-s="antihorario" title="Antihorario (visto desde arriba): gira a la IZQUIERDA en cada esquina"><span><span class="ic">↺</span>Antihorario</span><small>gira izquierda</small></button>
            </div>
          </div>
        </div>
        <div class="salida" id="salida" title="Hacia dónde saldrá el carro al INICIAR: parado en la cruz de la estación inicial, mirando al tag. Para elegir: si E2 queda a tu derecha, Horario."><span class="flecha" id="salFlecha">↰</span><span id="salTxt">Sale de <b>E1</b> → <b>E2</b> girando a la <span class="lado">IZQUIERDA</span></span><span class="orden" id="salOrden">E1→E2→E3→E4→E1</span></div>
        <div class="regla"><span class="et2">Regla de intercambio</span><span class="va" id="regla">E1: Vacío → A</span></div>
        <div class="paso"><b>03</b> Modo de espera en estación</div>
        <div class="seg" id="segModo" style="grid-template-columns:1fr 1fr">
          <button data-m="temporizador">TEMPORIZADOR</button><button data-m="mqtt">OFICIAL MQTT</button>
        </div>
        <div id="bloqueTemp">
          <div class="fila" style="margin-top:9px"><span class="et2">Espera configurable del brazo</span><span class="grande"><span id="tempVal">20</span><small>seg</small></span></div>
          <input type="range" class="rango" id="tempRango" min="5" max="30" step="1" value="20">
          <div class="estim"><span>5 s</span><span id="estim1">—</span><span>30 s</span></div>
        </div>
        <div id="bloqueMqtt" class="oculto">
          <div class="chips"><span class="chip">reenvío <b id="mqResp">4 s</b></span><span class="chip">falla <b id="mqFalla">15 s</b></span><span class="chip">pit <b>≤ 10 s</b></span><span class="chip">rechazos <b id="mqRech">2</b></span></div>
          <div class="estim" style="justify-content:center"><span id="estim2">—</span></div>
        </div>
        <div class="chk" id="chkBloque" style="margin:10px 0 0"><i id="chkMarca"></i><span>Bloque verificado sobre el Roscar</span><span class="estadochk" id="chkTxt">PENDIENTE</span></div>
        <div class="salir">
          <button id="cero" title="Mantén pulsado 1 s: Reset /odom y pose a la cruz de la estación inicial">
            <span class="t1"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/><circle cx="12" cy="12" r="2.5"/></svg><span id="ceroT1">Reset a cero</span></span>
            <span class="odo" id="ceroOdo">x <b>0.00</b> · y <b>0.00</b> · θ <b>0.0°</b></span>
            <span class="t3" id="ceroT3">Reset /odom + pose en E1 · mantén 1 s</span>
          </button>
          <button id="iniciar"><span class="tri"></span><span><span class="t1" id="iniT1">Iniciar Grand Prix</span><span class="t2" id="iniT2" style="display:block">Secuencia autónoma · 4 vueltas</span></span></button>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="ph">
        <span class="pt">Lógica activa de navegación</span><span class="estadochip verde" id="navChip">LISTO</span>
        <div class="pr" id="navSub">En espera</div>
      </div>
      <div class="sec">
        <div class="fila"><span class="et2">Progreso de recta</span><span class="grande" style="font-size:15px"><span id="rectaHecha">0.00 m</span><small id="rectaTotal">/ 2.00 m</small></span></div>
        <div class="barra"><i id="rectaBarra"></i></div>
        <div class="regla2"><span class="k">SI</span><span id="reglaRecta">Recta &gt; 2.00 m → frena → busca tag 36h11 (IDs 1–4)</span></div>
        <div class="ramas">
          <div class="rama" id="ramaNo" title="Sin tag al frenar: registra el evento, gira 90° y pasa a la siguiente estación"><b>✗ SIN TAG</b>gira 90° y sigue</div>
          <div class="rama" id="ramaSi" title="Con tag: mide dx, dy, dθ, valida ≤ 4 cm / ≤ 6°, recalibra (reset + cd/ca) y ejecuta el modo de espera"><b>✓ CON TAG</b>mide, valida, espera</div>
        </div>
      </div>
      <div class="sec">
        <div class="cuenta">
          <div><div class="et2">Cuenta regresiva del pit</div><div class="num"><span id="cuentaNum">20.0</span><small>s</small></div><div class="det" id="cuentaDet">temporizador · 20 s</div></div>
          <svg class="aro" viewBox="0 0 64 64"><circle class="f" cx="32" cy="32" r="27"/><circle class="p" id="aroP" cx="32" cy="32" r="27" stroke-dasharray="169.65" stroke-dashoffset="0"/><text id="aroTxt" x="32" y="34.5" text-anchor="middle">ESPERA</text></svg>
        </div>
      </div>
      <div class="sec dev" id="filaDev" title="Controles de prueba: solo en modo simulación o ensayo">
        <div class="sw on" id="swTag"></div><span class="etq">Tag visible al frenar</span><span id="tagTxt" class="si">SÍ</span>
        <button class="btn-ambar" id="simRechazo">SIMULAR RECHAZO <small id="simRechazoInfo">DEV</small></button>
      </div>
    </div>

    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/></svg>
        <span class="pt">Controles operativos</span>
        <div class="pr"><span id="padNota">Teleoperación manual</span></div>
      </div>
      <div class="pb" style="overflow:visible">
        <div class="ctrl">
          <div>
            <div class="pad" id="pad">
              <span></span><button data-tv="1,0" title="Adelante (W)">↑</button><span></span>
              <button data-tv="0,1" title="Izquierda (A)">←</button><button class="stop" data-tv="0,0" title="Parar (espacio)"><i></i></button><button data-tv="0,-1" title="Derecha (D)">→</button>
              <span></span><button data-tv="-1,0" title="Atrás (S)">↓</button><span></span>
            </div>
          </div>
          <div class="acciones">
            <button class="btn-l" id="btnTerminarTanda" disabled>Terminar tanda</button>
            <button class="btn-l" id="btnReset" title="Libera el E-STOP o la FALLA y resincroniza; después REANUDAR">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 12a9 9 0 0 1 15.3-6.4L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15.3 6.4L3 16"/><path d="M3 21v-5h5"/></svg>Reset estado</button>
          </div>
        </div>
        <div style="display:flex;gap:6px;margin-top:10px">
          <button id="declarar"><span>Declarar toque</span><span class="pts" id="toques">0 toques · 3/3 pts</span></button>
          <details class="mas" id="masAcc">
            <summary title="Más acciones: recuperación y pruebas">⋯</summary>
            <div class="rejilla-mas">
              <button data-acc="reset" data-int="1">Reintentar pit / tramo</button>
              <button data-acc="reintentar_estacion" data-int="1">Reenviar solicitud</button>
              <button data-acc="saltar_estacion" data-int="1">Saltar estación</button>
              <button data-acc="reiniciar_vuelta" data-int="1">Reiniciar vuelta</button>
              <button data-acc="declarar" data-int="1" data-extra='{"subtipo":"software"}'>Declarar software</button>
              <button id="btnRoja" class="rojo">Bandera roja de prueba</button>
              <button data-acc="ntp_medir">Medir NTP ahora</button>
              <button data-acc="recargar_docks">Recargar dock_frames</button>
            </div>
          </details>
        </div>
      </div>
    </div>
  </section>

  <!-- =============================================== columna derecha -->
  <section class="col" id="col-der">
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M9 2h6"/></svg>
        <span class="pt">Métricas de tanda</span><div class="pr" id="limite">Límite 12:00</div>
      </div>
      <div class="dos">
        <div><div class="et2">Vueltas válidas</div><div class="enorme"><span id="validas">0</span><small id="vueltasTot">/ 4</small></div><div class="casillas" id="casillas"></div></div>
        <div><div class="et2">Cronómetro de tanda</div><div class="enorme"><span id="crono">00:00</span><small id="cronoLim">/ 12:00</small></div><div class="mini" id="cronoMini"><i id="cronoBarra"></i></div></div>
      </div>
      <div class="ultpit">
        <div><div class="et2">Último pit</div><div class="v" id="ultPit">—</div></div>
        <span class="chipmeta">Objetivo ≤ 10 s</span>
      </div>
    </div>

    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/></svg>
        <span class="pt">Recalibración en pit</span><div class="pr">Meta: ≥ 70% mejora</div>
      </div>
      <div class="esc"><span class="n">Escala distancia <b>cd</b></span><span class="val" id="cd">1.0000</span><span class="d" id="cdD">Δ +0.0000</span></div>
      <div class="esc"><span class="n">Escala giro <b>ca</b></span><span class="val" id="ca">1.0000</span><span class="d" id="caD">Δ +0.0000</span></div>
      <div class="estab gris" id="estab" title="Rango de cd y ca en los últimos 4 pits (rúbrica: menos de 0,005)"><span class="et2">Estabilidad · últ. 4 pits</span><span class="va" id="estabTxt">faltan pits</span></div>
      <div class="mejora">
        <div class="fila"><span class="et2">Pits con reducción de error</span><span class="va" id="mejoraTxt">—</span></div>
        <div class="mbarra"><i id="mejoraBarra"></i><div class="meta" style="left:70%"><span>70% meta</span></div></div>
      </div>
    </div>

    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 8h4l2-3h6l2 3h4v12H3z"/><circle cx="12" cy="13" r="3.5"/></svg>
        <span class="pt">Evidencia y grabación</span><div class="pr" id="evidCuenta">0/4 sistemas</div>
      </div>
      <div class="evid">
        <div><span class="led" id="ledVideo"></span><div><div class="n">REC Video Vuelta</div><div class="s" id="sVideo">en espera</div></div></div>
        <div><span class="led" id="ledBag"></span><div><div class="n">rosbag2 (sqlite3)</div><div class="s" id="sBag">en espera</div></div></div>
        <div><span class="led" id="ledCsv"></span><div><div class="n" id="nCsv">5 CSVs activos</div><div class="s" id="sCsv">en espera</div></div></div>
        <div><span class="led" id="ledPred"></span><div><div class="n">prediccion.json firmada</div><div class="s" id="sPred">—</div></div></div>
      </div>
    </div>

    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" style="color:var(--verde)"><path d="M4 7l5 5-5 5"/><path d="M12 18h8"/></svg>
        <span class="pt">Consola de eventos</span><div class="pr"><span class="envivo" id="enVivo">EN VIVO</span></div>
      </div>
      <div id="log"><div class="ln" id="cursorLn"><span class="cursor">▸</span></div></div>
      <div class="pie"><span id="nEventos">0 eventos</span><button id="btnAuto" class="on">auto-scroll</button><span class="der"><button id="btnExportar">exportar</button><button id="btnLimpiar">limpiar</button></span></div>
    </div>
  </section>
</main>
<main id="mainCalib">
  <!-- =============================================== calibración: odometría -->
  <section class="col">
    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2"/><path d="M12 4v6M12 14v6M4 12h6M14 12h6"/></svg>
        <span class="pt">Odometría</span><span class="ps">wheel_params.yaml · odom_corrector</span>
        <div class="pr"><span class="chipro oculto" id="roOdom">solo lectura</span><span class="chipvivo" id="ruedaVivo">—</span></div>
      </div>
      <div class="cal-sec">
        <div class="cal-h">Parámetros del modelo <span class="der" id="ruedaArchivo">—</span></div>
        <div class="kv">
          <span class="k">wheel_radius <b>r</b></span><input class="num-in" id="inR" type="number" step="0.00001" min="0.015" max="0.08" inputmode="decimal"><span class="s">m</span>
          <span class="k">wheel_separation <b>b_eff</b></span><input class="num-in" id="inB" type="number" step="0.0001" min="0.08" max="0.4" inputmode="decimal"><span class="s">m</span>
        </div>
        <div class="kv" style="margin-top:9px">
          <span class="k">en vivo (odom_corrector)</span><span class="v" id="ruedaVivoVal">—</span><span class="s">r / b</span>
          <span class="k">firmware r0 / b0</span><span class="v" id="ruedaFw">—</span><span class="s">no tocar</span>
          <span class="k">k_lin / k_ang</span><span class="v" id="ruedaK">—</span><span class="s">r/r0 · r/r0·b0/b</span>
        </div>
        <div class="btns"><button class="btn pri" id="btnRuedaGuardar">Guardar y aplicar en vivo</button><button class="btn" id="btnRuedaDeshacer">Deshacer cambios</button></div>
        <div class="nota2" id="ruedaNota">—</div>
      </div>
      <div class="cal-sec">
        <div class="cal-h"><span class="n">1</span>Recta → wheel_radius <span class="der">primero r, después b</span></div>
        <div class="inl">
          <div class="seg" id="segRecta" style="grid-template-columns:repeat(3,1fr)"><button data-v="0.5">0.50 m</button><button data-v="1">1.00 m</button><button data-v="1.5">1.50 m</button></div>
          <button class="btn pri" id="btnRecta">▶ Recta</button>
        </div>
        <div class="res" id="resRecta">—</div>
        <div class="medida"><span class="k2">Distancia real con cinta</span><input class="num-in" id="inRecta" type="number" step="0.1" placeholder="cm" inputmode="decimal"><span>cm</span></div>
        <div class="fila" style="margin-top:7px"><span class="prev" id="prevRecta">—</span><button class="btn ok" id="btnAplicarRecta">Aplicar r</button></div>
      </div>
      <div class="cal-sec">
        <div class="cal-h"><span class="n">2</span>Giro en el sitio → wheel_separation</div>
        <div class="inl">
          <div class="seg" id="segGiro" style="grid-template-columns:1fr 1fr"><button data-v="360">360°</button><button data-v="720">720°</button></div>
          <button class="btn pri" id="btnGiro">▶ Giro</button>
        </div>
        <div class="res" id="resGiro">—</div>
        <div class="medida"><span class="k2">Ángulo real girado</span><input class="num-in" id="inGiro" type="number" step="0.5" placeholder="°" inputmode="decimal"><span>°</span></div>
        <div class="fila" style="margin-top:7px"><span class="prev" id="prevGiro">—</span><button class="btn ok" id="btnAplicarGiro">Aplicar b</button></div>
        <div class="btns"><button class="btn rojo" id="btnCancelarEnsayo">■ Cancelar ensayo</button></div>
      </div>
      <div class="cal-sec">
        <details class="cli"><summary>Herramientas de terminal (RC-0)</summary>
          <div class="nota2">Publican directo en /cmd_vel: úsalas solo con el bringup, con carrera.launch.py detenido.</div>
          <div class="term">ros2 run capytown_esan ensayo_recta --distancia 1.0
ros2 run capytown_esan ensayo_giro --angulo 360
ros2 run capytown_esan calibrate_beff --ros-args -p b_eff:=0.198 -p target_angle_deg:=360.0 -p angular_vel:=0.5
ros2 param get /odom_corrector wheel_radius</div>
        </details>
      </div>
    </div>
  </section>

  <!-- =============================================== calibración: cámara, tag y montaje -->
  <section class="col">
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 8h4l2-3h6l2 3h4v12H3z"/><circle cx="12" cy="13" r="3.5"/></svg>
        <span class="pt">Cámara</span><span class="ps">camara.yaml · intrínsecos</span>
        <div class="pr"><span class="chipvivo" id="camChip">—</span></div>
      </div>
      <div class="cal-sec">
        <div class="kv" id="camKv"></div>
        <div class="btns"><button class="btn" id="btnCamRecargar">Recargar camara.yaml</button></div>
      </div>
      <div class="cal-sec">
        <div class="cal-h">Tablero de ajedrez <span class="der">calibrar_camara</span></div>
        <div class="inl">esquinas <input class="num-in chico" id="inCol" type="number" value="9" min="3" max="20"> × <input class="num-in chico" id="inFil" type="number" value="6" min="3" max="20"> · cuadro <input class="num-in chico" id="inMm" type="number" value="25" step="0.5" min="5"> mm</div>
        <div class="btns"><button class="btn pri" id="btnCaptura">Iniciar captura</button><button class="btn ok" id="btnCalcular">Calcular y guardar</button></div>
        <div class="prog"><i id="capBarra"></i></div>
        <div class="res" id="resCaptura">—</div>
      </div>
    </div>
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="1"/><rect x="8" y="8" width="8" height="8"/></svg>
        <span class="pt">Tag en vivo</span><span class="ps">medir_tag</span>
        <div class="pr"><span class="chipvivo" id="tagChip">—</span></div>
      </div>
      <div class="cal-sec">
        <div class="vivo2">
          <div><div class="et2">tag</div><div class="v" id="tvId">—</div></div>
          <div><div class="et2">dx</div><div class="v" id="tvDx">—</div></div>
          <div><div class="et2">dy</div><div class="v" id="tvDy">—</div></div>
          <div><div class="et2">dθ</div><div class="v" id="tvDt">—</div></div>
        </div>
        <div class="btns"><button class="btn pri" id="btnMedirTag">Medir 40 lecturas</button></div>
        <div class="res" id="resTag">Pose del carro en el marco del dock: x hacia el tag, y a la izquierda (lo que va en la solicitud).</div>
      </div>
    </div>
    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/><circle cx="12" cy="12" r="5"/></svg>
        <span class="pt">Montaje de la cámara</span><span class="ps">carrera.yaml · camara.montaje</span>
        <div class="pr"><span class="chipro oculto" id="roMont">solo lectura</span></div>
      </div>
      <div class="cal-sec">
        <div class="kv" id="montActual"></div>
        <div class="nota2 ambar" id="montNota">Carro con el centro del eje EXACTO en la cruz de E1, mirando al tag de frente (escuadra y cinta).</div>
        <div class="btns"><button class="btn pri" id="btnMontMedir">Medir montaje</button><button class="btn ok" id="btnMontGuardar">Guardar y aplicar</button></div>
        <div class="res" id="resMont">—</div>
      </div>
      <div class="cal-sec">
        <div class="cal-h">Docks <span class="der" id="docksOrigen">—</span></div>
        <table class="tabla" id="tablaDocks"></table>
        <div class="btns"><button class="btn" id="btnDocks">Recargar dock_frames</button></div>
      </div>
    </div>
  </section>

  <!-- =============================================== calibración: escalas y archivos -->
  <section class="col">
    <div class="panel">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/></svg>
        <span class="pt">Recalibración en vivo</span><span class="ps">escalas.py · cd y ca</span>
        <div class="pr"><span class="chipro oculto" id="roEsc">solo lectura</span></div>
      </div>
      <div class="dos">
        <div><div class="et2">Distancia cd</div><div class="grande2" id="escCd">1.0000</div><div class="sub2" id="escCdD">—</div></div>
        <div><div class="et2">Giro ca</div><div class="grande2" id="escCa">1.0000</div><div class="sub2" id="escCaD">—</div></div>
      </div>
      <div class="cal-sec">
        <svg class="spark" id="spark" viewBox="0 0 300 86" preserveAspectRatio="none"></svg>
        <div class="leyenda2"><span class="lcd">cd</span><span class="lca">ca</span><span class="lbase">base</span><span class="n2" id="escN">0 pits</span></div>
        <div class="kv" id="escParams"></div>
        <div class="estab gris" id="escEstab" style="margin:9px 0 0"><span class="et2">Estabilidad · últ. 4 pits</span><span class="va" id="escEstabTxt">—</span></div>
        <div class="btns"><button class="btn warn mantener" id="btnEscReset" title="Mantén pulsado 1 s">Restablecer a base · mantén</button><button class="btn" id="btnEscBase">Guardar actuales como base</button></div>
      </div>
      <div class="cal-sec">
        <div class="cal-h">Pasar a wheel_params</div>
        <div class="nota2" style="margin-top:0">Si cd y ca quedaron estables lejos de 1, pásalas a la odometría: r' = r·cd y b' = b·cd/ca. Al guardar, cd y ca vuelven a 1.000.</div>
        <div class="res" id="escSug">—</div>
        <div class="btns"><button class="btn pri" id="btnEscUsar">Usar en Odometría</button></div>
      </div>
    </div>
    <div class="panel crece">
      <div class="ph">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5"/></svg>
        <span class="pt">Archivos y registro</span>
        <div class="pr" id="ultGuardado">sin cambios</div>
      </div>
      <div class="cal-sec"><div class="kv" id="archivos"></div><div class="nota2">Se edita solo la línea de cada clave (los comentarios quedan) y la versión anterior queda en .bak.</div></div>
      <div class="logcal" id="logCal"></div>
    </div>
  </section>
</main>
<div id="cuenta"><span id="cuentaSalida"></span><button id="btnTerminarCuenta" class="btn-l" style="position:absolute;bottom:12vh;font:700 16px sans-serif">Terminar tanda</button></div>
<div id="toast"></div>

<script>
'use strict';
const $ = id => document.getElementById(id);
const COLOR_PIEZA = {A: '#f87171', B: '#4ade80', C: '#60a5fa'};
const NOMBRE_EST = {ESPERA: 'LISTO', CUENTA: 'CUENTA', NAVEGANDO: 'NAVEGANDO', ACOPLANDO: 'ACOPLANDO',
  ESPERANDO: 'ESPERANDO', INTERCAMBIO: 'INTERCAMBIO', SALIENDO: 'SALIENDO', FALLA: 'FALLA', FIN: 'FIN'};
let E = null, fallos = 0, ultimoSeq = 0, autoScroll = true, firmaMapa = '', rastro = [], videoOn = false;
let eventosLocales = [], arrastrando = false, teclas = {}, padVec = null, limpiadoHasta = 0;

// ------------------------------------------------------------------ utilidades
function mmss(t) { t = Math.max(0, Number(t) || 0); return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(Math.floor(t % 60)).padStart(2, '0'); }
function sg(x, d) { if (x == null || isNaN(x)) return '—'; const v = Number(x); return (v >= 0 ? '+' : '') + v.toFixed(d); }
function hora(t) { return new Date(t * 1000).toTimeString().slice(0, 8); }
function txt(id, v) { const el = $(id); v = String(v); if (el && el.textContent !== v) el.textContent = v; }
function tog(id, c, on) { const el = typeof id === 'string' ? $(id) : id; if (el) el.classList.toggle(c, !!on); }
function setCls(el, base) { if (el.className !== base) el.className = base; }
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c])); }
function pieza(p) { return p ? p : 'Vacío'; }
function toast(m, tipo) {
  if (!m) return; const t = $('toast'); t.textContent = m; t.className = tipo || ''; t.style.display = 'block';
  clearTimeout(t._t); t._t = setTimeout(() => t.style.display = 'none', 2600);
}
async function post(url, datos, ms) {
  const ctl = new AbortController(); const tm = setTimeout(() => ctl.abort(), ms || 2500);
  try {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(datos), signal: ctl.signal});
    return await r.json();
  } finally { clearTimeout(tm); }
}
function enCarrera() { return E && E.estado !== 'ESPERA' && E.estado !== 'FIN'; }
async function accion(nombre, extra, op) {
  op = op || {};
  if (op.cuenta && enCarrera() && !confirm('Esta acción cuenta como intervención humana. ¿Seguir?')) return null;
  try {
    const j = await post('/api/accion', Object.assign({accion: nombre}, extra || {}));
    if (!op.silencio) toast(j.mensaje || '', j.ok ? 'ok' : 'mal');
    refrescar(); return j;
  } catch (e) { toast('sin conexión con el Roscar', 'mal'); return null; }
}

// ------------------------------------------------------------------ cabecera
function pintarCabecera(e) {
  txt('insignia', String(e.equipo).padStart(2, '0'));
  txt('titulo', 'ROSCAR PIT DASHBOARD · EQUIPO ' + String(e.equipo).padStart(2, '0'));
  document.title = 'ROSCAR PIT DASHBOARD · EQUIPO ' + String(e.equipo).padStart(2, '0');
  txt('host', location.host || '10.42.0.1:8080'); txt('paquete', e.paquete || 'capytown_esan');
  txt('dominio', 'ROS_DOMAIN_ID=' + (e.ros_domain_id == null ? '?' : e.ros_domain_id));
  const b = e.bandera_pista || {color: 'verde'};
  const nb = {verde: 'BANDERA VERDE', roja: 'BANDERA ROJA', amarilla: 'BANDERA AMARILLA', cuadros: 'BANDERA A CUADROS'}[b.color] || b.color;
  txt('bandera', nb + (b.color === 'roja' && b.origen === 'prueba' ? ' (PRUEBA)' : ''));
  setCls($('celdaBandera'), 'celda ' + ({verde: 'c-verde', roja: 'c-rojo', amarilla: 'c-ambar', cuadros: 'c-cian'}[b.color] || 'c-gris') + (e.dev && e.dev.activo ? ' clic' : ''));
  $('celdaBandera').title = e.dev && e.dev.activo ? 'Clic: bandera roja de prueba (modo ensayo)' : 'Bandera de Race Control (granprix/carrera/bandera)';
  const m = e.mqtt || {estado: 'apagado'};
  let wv = 'MQTT APAGADO', wc = 'c-gris';
  if (m.estado === 'ok') { wv = 'MQTT OK · ' + (m.latencia_ms == null ? '—' : Math.round(m.latencia_ms)) + ' ms'; wc = 'c-verde'; }
  else if (m.estado === 'lento') { wv = 'MQTT LENTO · ' + (m.latencia_ms == null ? '—' : Math.round(m.latencia_ms)) + ' ms'; wc = 'c-ambar'; }
  else if (m.estado === 'caido') { wv = 'MQTT CAÍDO' + (m.vigilante && enCarrera() ? ' · PARADA' : ''); wc = m.vigilante ? 'c-rojo' : 'c-ambar'; }
  txt('watchdog', wv); setCls($('celdaWatchdog'), 'celda ' + wc);
  txt('watchdogEt', 'Watchdog' + (m.vigilante === false ? ' · inactivo' : ' · > ' + (m.timeout_s || 1.5) + ' s'));
  $('celdaWatchdog').title = 'Broker ' + (m.broker || '') + (m.edad_rx_s != null ? ' · último latido hace ' + m.edad_rx_s + ' s' : '') + (m.error ? ' · ' + m.error : '');
  const n = e.ntp || {estado: 'apagado'};
  const el = $('ntp'); let nc = 'c-cian', h;
  if (n.estado === 'ok') h = 'NTP: ' + Math.round(Math.abs(n.desfase_ms)) + ' ms<small>(&lt; ' + n.max_ms + ' ms OK)</small>';
  else if (n.estado === 'alerta') { h = 'NTP: ' + Math.round(Math.abs(n.desfase_ms)) + ' ms<small>(&gt; ' + n.max_ms + ' ms)</small>'; nc = 'c-rojo'; }
  else if (n.estado === 'sin_respuesta') { h = 'NTP: sin respuesta<small>(' + esc(n.servidor || '') + ')</small>'; nc = 'c-ambar'; }
  else if (n.estado === 'midiendo') h = 'NTP: midiendo…';
  else { h = 'NTP: apagado'; nc = 'c-gris'; }
  if (el.innerHTML !== h) el.innerHTML = h;
  setCls($('celdaNtp'), 'celda clic ' + nc);
  const es = e.pausas && e.pausas.estop;
  tog('estop', 'activo', es);
  txt('estopEt', es ? 'MÁQUINA BLOQUEADA' : 'PARADA DE EMERGENCIA');
  txt('estopVa', es ? 'E-STOP ACTIVO' : 'E-STOP');
}

// ------------------------------------------------------------------ cámara
function pintarCamara(e) {
  const c = e.camara || {};
  txt('camSub', 'AprilTag ' + String(c.familia || 'tag36h11').replace(/^tag/i, '').toUpperCase() + ' · ' + (c.tag_mm != null ? Math.round(c.tag_mm) : 60) + ' mm');
  const sw = $('swTurno'); tog(sw, 'on', e.turno_efectivo); tog(sw, 'dis', !e.turno_editable);
  sw.title = e.turno_editable ? 'Clic: simular turno (modo ensayo)' : 'El turno lo da Race Control (granprix/eq' + String(e.equipo).padStart(2, '0') + '/turno)';
  const tt = $('turnoTxt'); tt.textContent = e.turno_efectivo ? 'SÍ' : 'NO'; tt.className = e.turno_efectivo ? 'si' : 'no';
  txt('res', '');
  $('res').innerHTML = (c.ancho || 640) + '×' + (c.alto || 480) + '<br>' + Math.round(c.fps_medido || c.fps || 15) + ' FPS';
  const vista = $('vista');
  let img = vista.querySelector('img');
  if (e.video_ok) {
    if (!img) { img = document.createElement('img'); img.alt = 'video en vivo'; img.src = '/video.mjpg?t=' + Date.now(); vista.insertBefore(img, $('bloqueo')); }
    $('sint').classList.add('oculto'); $('bloqueo').classList.add('oculto');
    $('vivo').textContent = '● EN VIVO'; $('vivo').className = 'vivo';
  } else {
    if (img) { img.src = ''; img.remove(); }
    if (c.disponible && !e.turno_efectivo) {
      $('bloqueo').classList.remove('oculto'); $('sint').classList.add('oculto');
      txt('bloqueoTxt', 'Feed bloqueado · fuera de turno');
      $('vivo').textContent = '● BLOQUEADA'; $('vivo').className = 'vivo';
    } else if (!c.disponible && !e.turno_efectivo) {
      $('bloqueo').classList.remove('oculto'); $('sint').classList.add('oculto');
      txt('bloqueoTxt', 'Fuera de turno · sin video');
      $('vivo').textContent = '● BLOQUEADA'; $('vivo').className = 'vivo';
    } else {
      $('bloqueo').classList.add('oculto'); $('sint').classList.remove('oculto');
      vistaSintetica(e);
      $('vivo').textContent = '● SINTÉTICA · ' + (e.video_motivo || 'sin cámara'); $('vivo').className = 'vivo sint';
    }
  }
  // overlay dx, dy, dθ frente al dock
  const tol = e.tol || {pos_cm: 4, ang_deg: 6};
  txt('ovTp1', '≤ ' + tol.pos_cm.toFixed(1)); txt('ovTp2', '≤ ' + tol.pos_cm.toFixed(1)); txt('ovTa', '≤ ' + tol.ang_deg.toFixed(1));
  const t = e.tag; const o = $('ovl');
  if (!t) {
    txt('ovDx', '—'); txt('ovDy', '—'); txt('ovDt', e.dev && !e.dev.tag_visible ? 'oculto' : 'sin tag');
    ['ovDxB', 'ovDyB', 'ovDtB'].forEach(id => $(id).firstChild.style.width = '0');
    o.className = 'sin'; return;
  }
  const fila = (id, v, lim, u, d) => {
    const mal = Math.abs(v) > lim; txt(id, sg(v, d) + ' ' + u); tog(id, 'mal', mal);
    const b = $(id + 'B'); tog(b, 'mal', mal); b.firstChild.style.width = Math.min(100, Math.abs(v) / lim * 100) + '%';
    return mal;
  };
  const m1 = fila('ovDx', t.dx_cm, tol.pos_cm, 'cm', 1), m2 = fila('ovDy', t.dy_cm, tol.pos_cm, 'cm', 1), m3 = fila('ovDt', t.dth_deg, tol.ang_deg, '°', 1);
  const pos = Math.hypot(t.dx_cm, t.dy_cm);
  o.className = (m1 || m2 || m3 || pos > tol.pos_cm) ? 'fuera' : '';
  o.title = 'Tag ID ' + t.id + ' (E' + t.dock + ') · |e| = ' + pos.toFixed(1) + ' cm';
}

// vista sintética (sin cámara, p. ej. robot_simulado): el tag del dock visto desde la pose creída
function vistaSintetica(e) {
  const svg = $('sint');
  const d = (e.docks || []).find(x => x.n === e.estacion);
  let h = '<defs><linearGradient id="gPiso" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b1219"/><stop offset="1" stop-color="#060a0e"/></linearGradient></defs>';
  h += '<rect width="640" height="480" fill="#05090d"/>';
  if (!d || !e.pose) { svg.innerHTML = h; return; }
  const r = d.rumbo_deg * Math.PI / 180, cr = Math.cos(r), sr = Math.sin(r);
  const ex = e.pose.x - d.x, ey = e.pose.y - d.y;
  const p = {x: cr * ex + sr * ey, y: -sr * ex + cr * ey, th: e.pose.th * Math.PI / 180 - r};
  const D = Math.hypot(d.tag_x - d.x, d.tag_y - d.y) || 0.40;
  const f = 320 / Math.tan(35 * Math.PI / 180), cx = 320, cy = 240, mx = 0.12, hc = 0.12;
  const proy = (X, Y, Z) => {   // punto del marco del dock -> píxel (pinhole, cámara mirando al frente)
    const c = Math.cos(-p.th), s = Math.sin(-p.th);
    const bx = c * (X - p.x) - s * (Y - p.y), by = s * (X - p.x) + c * (Y - p.y);
    const fx = bx - mx, fy = by;
    if (fx < 0.03) return null;
    return [cx - f * fy / fx, cy - f * Z / fx];
  };
  // piso y pared del tag
  const pared = [proy(D, 1.4, -hc), proy(D, -1.4, -hc), proy(D, -1.4, 0.35), proy(D, 1.4, 0.35)];
  if (pared.every(Boolean)) {
    h += '<polygon points="' + pared.map(q => q.join(',')).join(' ') + '" fill="#0d1520" stroke="#1d2a38"/>';
    h += '<line x1="' + pared[0][0] + '" y1="' + pared[0][1] + '" x2="' + pared[1][0] + '" y2="' + pared[1][1] + '" stroke="#55657a" stroke-width="1.5"/>';
  }
  for (const yy of [-0.25, 0.25]) {     // líneas del carril hacia el dock
    const a = proy(Math.max(p.x + 0.2, -1.2), yy, -hc), b = proy(D, yy, -hc);
    if (a && b) h += '<line x1="' + a[0] + '" y1="' + a[1] + '" x2="' + b[0] + '" y2="' + b[1] + '" stroke="#8b98a8" stroke-width="2"/>';
  }
  const cruz = [proy(0.04, 0, -hc), proy(-0.04, 0, -hc), proy(0, 0.04, -hc), proy(0, -0.04, -hc)];
  if (cruz.every(Boolean)) h += '<path d="M' + cruz[0] + 'L' + cruz[1] + 'M' + cruz[2] + 'L' + cruz[3] + '" stroke="#f5a524" stroke-width="2"/>';
  // tag: margen blanco, borde negro y una marca interior
  const s = ((e.camara && e.camara.tag_mm) || 60) / 1000, quad = k => [proy(D, k, k), proy(D, -k, k), proy(D, -k, -k), proy(D, k, -k)];
  const qs = [[s * 0.75, '#e8edf2'], [s * 0.5, '#05070a'], [s * 0.3, '#e8edf2'], [s * 0.15, '#05070a']];
  for (const [k, col] of qs) { const q = quad(k); if (q.every(Boolean)) h += '<polygon points="' + q.map(v => v.join(',')).join(' ') + '" fill="' + col + '"/>'; }
  if (e.tag) { const q = quad(s * 0.5); if (q.every(Boolean)) h += '<polygon points="' + q.map(v => v.join(',')).join(' ') + '" fill="none" stroke="#22c55e" stroke-width="2"/>'; }
  h += '<text x="320" y="468" text-anchor="middle" fill="#3f4d5e" font-family="monospace" font-size="12">vista sintética · tag ID ' + d.tag_id + ' de E' + d.n + '</text>';
  svg.innerHTML = h;
}

// ------------------------------------------------------------------ mapa
let T = null;   // mapa -> pantalla: vista desde arriba (x al este, y al norte hacia arriba), anisotrópica como el diseño
function construirMapa(e) {
  const box = $('mapa').getBoundingClientRect(); const W = Math.max(200, box.width), H = Math.max(160, box.height);
  const ds = e.docks; const xs = ds.map(d => d.x), ys = ds.map(d => d.y);
  const x0 = Math.min(...xs) - 0.4, x1 = Math.max(...xs) + 0.4, y0 = Math.min(...ys) - 0.4, y1 = Math.max(...ys) + 0.4;
  const mg = 18, sx = (W - 2 * mg) / (x1 - x0), sy = (H - 2 * mg) / (y1 - y0);
  T = {W, H, x: x => mg + (x - x0) * sx, y: y => mg + (y1 - y) * sy, sx, sy};
  const ru = e.ruta || {}, por = {}; ds.forEach(d => por[d.n] = d);
  let h = '<defs><pattern id="gr" width="' + (0.1 * sx) + '" height="' + (0.1 * sy) + '" patternUnits="userSpaceOnUse" x="' + T.x(0) + '" y="' + T.y(0) + '"><path d="M ' + (0.1 * sx) + ' 0 L 0 0 0 ' + (0.1 * sy) + '" fill="none" stroke="#111a24" stroke-width="1"/></pattern>' +
    '<radialGradient id="vig" cx="50%" cy="50%" r="70%"><stop offset="60%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity=".45"/></radialGradient>' +
    '<marker id="mFlecha" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3.2" markerHeight="3.2" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#67e8f9"/></marker></defs>';
  h += '<rect width="' + W + '" height="' + H + '" fill="#070c12"/><rect width="' + W + '" height="' + H + '" fill="url(#gr)"/>';
  for (let g = Math.ceil(x0 * 2) / 2; g <= x1; g += 0.5) h += '<line x1="' + T.x(g) + '" y1="0" x2="' + T.x(g) + '" y2="' + H + '" stroke="#152030"/>';
  for (let g = Math.ceil(y0 * 2) / 2; g <= y1; g += 0.5) h += '<line x1="0" y1="' + T.y(g) + '" x2="' + W + '" y2="' + T.y(g) + '" stroke="#152030"/>';
  const orden = [1, 2, 3, 4].map(n => por[n]).filter(Boolean);
  const pts = orden.concat([orden[0]]).map(d => T.x(d.x) + ',' + T.y(d.y)).join(' ');
  h += '<polyline points="' + pts + '" fill="none" stroke="#1a2531" stroke-width="16" stroke-linejoin="round"/>';
  h += '<polyline points="' + pts + '" fill="none" stroke="#2a3a4c" stroke-width="16" stroke-opacity=".35" stroke-linejoin="round"/>';
  h += '<polyline points="' + pts + '" fill="none" stroke="#3d4f63" stroke-width="1.4" stroke-dasharray="7 7"/>';
  // medidas de los dos lados que tocan E1, por fuera de la pista
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const lado = (a, b) => {
    const mx = (T.x(a.x) + T.x(b.x)) / 2, my = (T.y(a.y) + T.y(b.y)) / 2, ox = mx - T.x(cx), oy = my - T.y(cy), k = Math.hypot(ox, oy) || 1;
    const px = mx + ox / k * 30, py = my + oy / k * 30 + 3, vert = Math.abs(T.x(a.x) - T.x(b.x)) < Math.abs(T.y(a.y) - T.y(b.y));
    return '<text x="' + px + '" y="' + py + '" text-anchor="middle" fill="#6b7a8c" font-size="10" font-family="monospace"' +
      (vert ? ' transform="rotate(-90 ' + px + ' ' + py + ')"' : '') + '>' + Math.hypot(b.x - a.x, b.y - a.y).toFixed(2) + ' m</text>';
  };
  if (por[1] && por[2] && por[4]) h += lado(por[1], por[2]) + lado(por[4], por[1]);
  h += '<text x="' + T.x(cx) + '" y="' + (T.y(cy) - 26) + '" text-anchor="middle" fill="#5d6b7d" font-size="9.5" letter-spacing="2" font-family="monospace">TRAZADO OFICIAL</text>';
  h += '<text x="' + T.x(cx) + '" y="' + (T.y(cy) + 8) + '" text-anchor="middle" fill="#a3b1c2" font-size="30" font-weight="600" font-family="monospace">' + e.pista.perimetro_m.toFixed(2) + ' m</text>';
  h += '<text x="' + T.x(cx) + '" y="' + (T.y(cy) + 28) + '" text-anchor="middle" fill="#5d6b7d" font-size="9.5" letter-spacing="2" font-family="monospace">PERÍMETRO TOTAL</text>';
  h += '<text x="10" y="' + (H - 9) + '" fill="#3d4b5c" font-size="9" font-family="monospace">docks: ' + esc(e.pista.origen) + ' · vista desde arriba · x → este · y ↑ norte' +
    (ru.reflejado ? ' · reflejado (' + esc(String(ru.nombre || '').toLowerCase()) + ')' : '') + '</text>';
  for (const d of ds) {   // tags en las paredes
    h += '<rect x="' + (T.x(d.tag_x) - 4) + '" y="' + (T.y(d.tag_y) - 4) + '" width="8" height="8" fill="#0b1118" stroke="#9aa8b8" stroke-width="1"/>';
    h += '<line x1="' + T.x(d.x) + '" y1="' + T.y(d.y) + '" x2="' + T.x(d.tag_x) + '" y2="' + T.y(d.tag_y) + '" stroke="#2b3847" stroke-dasharray="2 3"/>';
  }
  // sentido del recorrido: chevrons en cada lado (E1 → E2 → E3 → E4 → E1)
  for (let i = 0; i < orden.length; i++) {
    const a = orden[i], b = orden[(i + 1) % orden.length];
    const ax = T.x(a.x), ay = T.y(a.y), bx = T.x(b.x), by = T.y(b.y), ang = Math.atan2(by - ay, bx - ax) * 180 / Math.PI;
    for (const f of [0.32, 0.68]) h += '<path d="M-5,-5 L2,0 L-5,5" fill="none" stroke="#22d3ee" stroke-opacity=".55" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" transform="translate(' +
      (ax + (bx - ax) * f).toFixed(1) + ',' + (ay + (by - ay) * f).toFixed(1) + ') rotate(' + ang.toFixed(1) + ')"/>';
  }
  h += '<polyline id="mRastro" fill="none" stroke="#22d3ee" stroke-opacity=".35" stroke-width="1.5" points=""/>';
  h += '<line id="mObjetivo" stroke="#22d3ee" stroke-opacity=".5" stroke-dasharray="4 4" x1="0" y1="0" x2="0" y2="0"/>';
  // salida: flecha gruesa desde la estación inicial hacia la siguiente, con el lado del giro
  const ini = por[e.estacion_inicial] || orden[0], sig = por[ini.n % 4 + 1] || orden[1];
  if (ini && sig) {
    const ax = T.x(ini.x), ay = T.y(ini.y), bx = T.x(sig.x), by = T.y(sig.y), L = Math.hypot(bx - ax, by - ay) || 1, ux = (bx - ax) / L, uy = (by - ay) / L;
    const a0 = Math.min(44, L * 0.2), a1 = Math.max(a0 + 20, Math.min(L * 0.58, L - 44));
    const p0 = [ax + ux * a0, ay + uy * a0], p1 = [ax + ux * a1, ay + uy * a1];
    let nx = -uy, ny = ux; const mx = (p0[0] + p1[0]) / 2, my = (p0[1] + p1[1]) / 2;
    if ((mx + nx - T.x(cx)) ** 2 + (my + ny - T.y(cy)) ** 2 > (mx - nx - T.x(cx)) ** 2 + (my - ny - T.y(cy)) ** 2) { nx = -nx; ny = -ny; }   // etiqueta hacia adentro
    const lado2 = ru.salida ? ru.salida.lado.toUpperCase() : '';
    h += '<g id="mSalida"><line x1="' + p0[0].toFixed(1) + '" y1="' + p0[1].toFixed(1) + '" x2="' + p1[0].toFixed(1) + '" y2="' + p1[1].toFixed(1) +
      '" stroke="#67e8f9" stroke-width="5" stroke-linecap="round" marker-end="url(#mFlecha)" style="filter:drop-shadow(0 0 5px rgba(34,211,238,.8))"/>' +
      '<text x="' + (mx + nx * 22).toFixed(1) + '" y="' + (my + ny * 22 + 4).toFixed(1) + '" text-anchor="middle" fill="#a5f3fc" font-size="10.5" font-weight="700" letter-spacing="1" font-family="monospace">SALIDA → E' + sig.n + (lado2 ? ' · ' + (lado2 === 'DERECHA' ? '↱ ' : '↰ ') + lado2 : '') + '</text></g>';
  }
  for (const d of ds) {
    const X = T.x(d.x), Y = T.y(d.y), xc = d.x_cfg != null ? d.x_cfg : d.x, yc = d.y_cfg != null ? d.y_cfg : d.y;
    h += '<g class="m-dock" id="mDock' + d.n + '" transform="translate(' + X + ',' + Y + ')"><rect class="caja" x="-34" y="-22" width="68" height="44" rx="2"/>' +
      '<text x="0" y="-2" text-anchor="middle" font-size="13" font-weight="700" fill="#e6edf3">E' + d.n + '<tspan fill="#7b8a9c" font-weight="500"> / D' + d.n + '</tspan></text>' +
      '<text x="0" y="13" text-anchor="middle" font-size="8.5" fill="#5d6b7d">(' + Math.round(xc * 100) + ', ' + Math.round(yc * 100) + ') cm</text></g>';
  }
  h += '<g id="mRobot"><rect x="-13" y="-8.5" width="26" height="17" rx="2.5" fill="#06222a" stroke="#22d3ee" stroke-width="1.6"/><rect x="-6" y="-4.5" width="12" height="9" rx="1" fill="none" stroke="#22d3ee" stroke-opacity=".7"/><path d="M13 -5 L19 0 L13 5 Z" fill="#22d3ee"/></g>';
  h += '<g id="mPieza"><rect id="mPiezaR" x="-22" y="-10" width="44" height="18" rx="2" fill="#0b1118" stroke="#3b4a5c"/><text id="mPiezaT" x="0" y="3" text-anchor="middle" font-size="10" font-weight="700" font-family="monospace" fill="#e6edf3">Vacío</text></g>';
  h += '<rect width="' + W + '" height="' + H + '" fill="url(#vig)" pointer-events="none"/>';
  $('svgMapa').setAttribute('viewBox', '0 0 ' + W + ' ' + H);
  $('svgMapa').innerHTML = h;
}
function pintarMapa(e) {
  if (!e.docks || e.docks.length !== 4) return;
  const p = e.pista || {};
  txt('mapaSub', 'Escala ' + (p.ancho_m || 2).toFixed(1) + ' × ' + (p.alto_m || 2).toFixed(1) + ' m');
  const box = $('mapa').getBoundingClientRect();
  const ru = e.ruta || {};
  const firma = JSON.stringify(e.docks) + '|' + Math.round(box.width) + 'x' + Math.round(box.height) + '|' + (p.perimetro_m || 0) + p.origen + '|' + e.estacion_inicial + '|' + ru.sentido;
  if (ru.sentido) { txt('mapaSent', (ru.sentido === 'horario' ? '↻ ' : '↺ ') + ru.nombre); $('mapaSent').title = 'Sale de E' + ru.salida.desde + ' girando a la ' + ru.salida.lado + ' (' + sg(ru.salida.giro_deg, 0) + '°)'; }
  if (firma !== firmaMapa) { firmaMapa = firma; construirMapa(e); }
  for (const d of e.docks) tog('mDock' + d.n, 'activo', d.n === e.estacion);
  const sal = $('mSalida'); if (sal) sal.style.display = (e.estado === 'ESPERA' || e.estado === 'CUENTA') ? '' : 'none';
  if (!e.pose || !T) return;
  if (e.estado === 'ESPERA' || e.estado === 'CUENTA') rastro = [];
  const ult = rastro[rastro.length - 1];
  if (!ult || Math.hypot(ult[0] - e.pose.x, ult[1] - e.pose.y) > 0.01) { rastro.push([e.pose.x, e.pose.y]); if (rastro.length > 600) rastro.shift(); }
  $('mRastro').setAttribute('points', rastro.map(q => T.x(q[0]).toFixed(1) + ',' + T.y(q[1]).toFixed(1)).join(' '));
  const X = T.x(e.pose.x), Y = T.y(e.pose.y), th = e.pose.th * Math.PI / 180;
  const ang = Math.atan2(-Math.sin(th) * T.sy, Math.cos(th) * T.sx) * 180 / Math.PI;   // y de pantalla hacia abajo
  $('mRobot').setAttribute('transform', 'translate(' + X.toFixed(1) + ',' + Y.toFixed(1) + ') rotate(' + ang.toFixed(1) + ')');
  $('mPieza').setAttribute('transform', 'translate(' + X.toFixed(1) + ',' + (Y - 37).toFixed(1) + ')');
  txt('mPiezaT', e.pieza ? 'Pieza ' + e.pieza : 'Vacío');
  $('mPiezaT').setAttribute('fill', e.pieza ? COLOR_PIEZA[e.pieza] : '#e6edf3');
  $('mPiezaR').setAttribute('stroke', e.pieza ? COLOR_PIEZA[e.pieza] : '#3b4a5c');
  const ob = $('mObjetivo'), d = e.docks.find(x => x.n === e.estacion);
  if (e.estado === 'NAVEGANDO' && d) { ob.setAttribute('x1', X); ob.setAttribute('y1', Y); ob.setAttribute('x2', T.x(d.x)); ob.setAttribute('y2', T.y(d.y)); ob.style.display = ''; }
  else ob.style.display = 'none';
}

// ------------------------------------------------------------------ configuración
function pintarConfig(e) {
  const c = e.config; const ed = c.editable;
  txt('cfgEstado', ed ? 'Previo a salida' : (e.estado === 'FIN' ? 'Terminada' : 'Bloqueada'));
  document.querySelectorAll('#segEst button').forEach(b => { b.classList.toggle('on', Number(b.dataset.n) === c.estacion_inicial); b.disabled = !ed; });
  tog('segEst', 'bloq2', !ed);
  const ru = c.ruta || e.ruta;
  if (ru) {
    document.querySelectorAll('#segSent button').forEach(b => { b.classList.toggle('on', b.dataset.s === ru.sentido); b.disabled = !ed; });
    tog('segSent', 'bloq2', !ed);
    txt('salFlecha', ru.salida.lado === 'derecha' ? '↱' : '↰');
    setHtml('salTxt', 'Sale de <b>E' + ru.salida.desde + '</b> → <b>E' + ru.salida.hacia + '</b> girando a la <span class="lado">' + ru.salida.lado.toUpperCase() + '</span>');
    $('salida').title = 'Giro de salida ' + sg(ru.salida.giro_deg, 0) + '° (parado en la cruz, mirando al tag). Orden ' + ru.orden.map(n => 'E' + n).join(' → ') + '. Si en la pista E' + ru.salida.hacia + ' queda al otro lado, cambia el sentido.';
    txt('salOrden', ru.orden.map(n => 'E' + n).join('→'));
  }
  $('btnGuardarCfg').classList.toggle('oculto', !ed); $('cfgEstado').classList.toggle('oculto', ed);
  const rg = c.regla[String(c.estacion_inicial)] || ['Vacío', 'A'];
  txt('regla', 'E' + c.estacion_inicial + ': ' + rg[0] + ' → ' + rg[1]);
  const ck = $('chkBloque'); tog(ck, 'on', c.bloque_verificado); tog(ck, 'dis', !ed);
  txt('chkMarca', c.bloque_verificado ? '✓' : '');
  txt('chkTxt', c.bloque_verificado ? 'VERIFICADO' : (c.requiere_verificacion ? 'PENDIENTE' : 'OPCIONAL'));
  const modo = c.modo_espera;
  document.querySelectorAll('#segModo button').forEach(b => { b.classList.toggle('on', b.dataset.m === modo); b.disabled = !ed; });
  tog('segModo', 'bloq2', !ed);
  $('bloqueTemp').classList.toggle('oculto', modo === 'mqtt');
  $('bloqueMqtt').classList.toggle('oculto', modo !== 'mqtt');
  const r = $('tempRango'); r.disabled = !ed || modo === 'mqtt';
  if (!arrastrando) { r.value = c.t_temporizador; txt('tempVal', Math.round(c.t_temporizador)); }
  r.min = c.t_min; r.max = c.t_max;
  r.style.setProperty('--p', ((r.value - c.t_min) / (c.t_max - c.t_min) * 100) + '%');
  const est = '≈ ' + mmss(c.estimado_s) + (c.cabe ? ' · dentro de ' : ' · supera ') + mmss(c.limite_s);
  for (const id of ['estim1', 'estim2']) { const el = $(id); el.textContent = (e.estado === 'ESPERA' ? 'estimado ' : 'proyección ') + c.vueltas + ' vueltas ' + est; el.className = c.cabe ? 'bien' : 'mal'; }
  const p = e.pit || {}; txt('mqResp', '4 s'); txt('mqRech', String(p.max_rechazos == null ? 2 : p.max_rechazos));
  // botón principal
  const b = $('iniciar'); b.classList.remove('reanudar', 'nueva');
  if (e.pausas.hold && !e.pausas.estop) {
    b.disabled = false; b.classList.add('reanudar'); txt('iniT1', 'Reanudar'); txt('iniT2', 'el piloto retoma desde el estado resincronizado');
  } else if (e.estado === 'FIN') {
    b.disabled = false; b.classList.add('nueva'); txt('iniT1', 'Nueva tanda'); txt('iniT2', e.motivo_fin || 'tanda terminada');
  } else if (e.estado === 'ESPERA') {
    b.disabled = !e.puede_iniciar; txt('iniT1', 'Iniciar Grand Prix');
    txt('iniT2', e.puede_iniciar ? 'Secuencia autónoma · ' + c.vueltas + ' vueltas · ≤ ' + mmss(c.limite_s) : (e.motivo_no_inicia || 'no se puede iniciar'));
  } else {
    b.disabled = true; txt('iniT1', e.estado === 'CUENTA' ? 'Cuenta regresiva…' : 'En carrera');
    txt('iniT2', 'vuelta ' + Math.min(e.vuelta, e.vueltas) + '/' + e.vueltas + ' · ' + mmss(e.crono.tiempo));
  }
}

// ------------------------------------------------------------------ navegación
function pintarNav(e) {
  const chip = $('navChip'); let et = NOMBRE_EST[e.estado] || e.estado, col = 'cian';
  if (e.estado === 'ESPERA') { et = e.puede_iniciar ? 'LISTO' : 'NO LISTO'; col = e.puede_iniciar ? 'verde' : 'ambar'; }
  if (e.estado === 'FALLA') col = 'rojo'; if (e.estado === 'FIN') col = 'verde';
  if (e.pausas.estop) { et = 'E-STOP'; col = 'rojo'; } else if (e.pausas.roja) { et = 'BANDERA ROJA'; col = 'rojo'; }
  else if (e.pausas.enlace) { et = 'SIN BROKER'; col = 'rojo'; } else if (e.pausas.hold) { et = 'EN ESPERA'; col = 'ambar'; }
  else if (e.pausas.teleop) { et = 'TELEOP'; col = 'ambar'; }
  if ((e.nav || {}).fase === 'calibracion' && !e.pausas.estop) { et = 'CALIBRANDO'; col = 'ambar'; }
  chip.textContent = et; chip.className = 'estadochip ' + col;
  const n = e.nav || {};
  let sub = 'En espera';
  if (e.estado === 'NAVEGANDO') sub = (n.fase === 'giro' ? 'giro ' + (n.giro_deg != null ? sg(n.giro_deg, 0) + '°' : '') : (n.servo ? 'servo' : 'recta')) + ' → E' + n.hacia;
  else if (['ACOPLANDO', 'ESPERANDO', 'INTERCAMBIO', 'SALIENDO'].includes(e.estado)) sub = 'pit E' + e.estacion;
  else if (e.estado === 'FALLA') sub = 'falla en E' + e.estacion;
  else if (e.estado === 'FIN') sub = 'fin de tanda';
  else if (e.estado === 'CUENTA') sub = 'arranque en E' + e.estacion_inicial;
  if (n.fase === 'calibracion') sub = 'ensayo de calibración';
  if (n.fase === 'espera_brazo') sub = 'Quieto para el brazo · ' + Math.ceil(n.espera_brazo_s || 0) + ' s';
  txt('navSub', sub);
  const tot = n.recta_total_m || 2.0, he = Math.min(tot, n.recta_hecha_m || 0);
  txt('rectaHecha', he.toFixed(2) + ' m'); txt('rectaTotal', '/ ' + tot.toFixed(2) + ' m');
  $('rectaBarra').style.width = (tot > 0 ? he / tot * 100 : 0) + '%';
  txt('reglaRecta', 'Recta > ' + tot.toFixed(2) + ' m → frena → ' + (n.buscando_tag ? 'BUSCANDO tag 36h11…' : 'busca tag 36h11 (IDs 1–4)'));
  $('reglaRecta').title = 'Tras superar la recta frena y evalúa la cámara buscando el AprilTag 36h11 del dock (IDs 1 a 4)';
  const up = e.ultimo_pit; const cur = e.pit && e.pit.activo ? e.pit : null;
  const rNo = $('ramaNo'), rSi = $('ramaSi');
  const local = e.pit && e.pit.modo === 'local';
  if (local) {
    txt('reglaRecta', 'Tag centrado en la marca o recta de 2 m → pausa y giro de 90°');
    $('reglaRecta').title = 'La odometría limita el tramo si el tag no aparece';
  }
  rNo.lastChild.textContent = local ? '2 m → pausa y giro' : 'gira 90° y sigue';
  rNo.title = local ? 'Al completar 2 m, pausa y gira' : 'Sin tag: pasa a la siguiente estación';
  rNo.className = 'rama'; rSi.className = 'rama';
  if (cur && cur.medida) rSi.className = 'rama ultima con-tag';
  else if (up) (up.saltado ? rNo : rSi).className = 'rama ultima ' + (up.saltado ? 'no-tag' : 'con-tag');
  // cuenta regresiva del pit
  const p = e.pit || {}; const c = p.cuenta || {restante: 0, total: 1, etiqueta: '—', detalle: ''};
  txt('cuentaNum', Number(c.restante).toFixed(1));
  let det = (p.nombre_modo || '').toLowerCase();
  if (p.activo) det = 'pit E' + p.estacion + ' · ' + Number(p.t_pit).toFixed(1) + ' s' + (p.rechazos ? ' · rechazos ' + p.rechazos + '/' + p.max_rechazos : '') + (p.reintentos ? ' · reintentos ' + p.reintentos + '/' + p.max_reintentos : '') + (c.detalle ? ' · ' + c.detalle : '');
  else det += p.modo === 'mqtt' ? ' · reenvío 4 s · falla 15 s' : ' · ' + Math.round(p.t_temporizador) + ' s';
  txt('cuentaDet', det);
  const frac = c.total > 0 ? Math.max(0, Math.min(1, c.restante / c.total)) : 0;
  $('aroP').setAttribute('stroke-dashoffset', (169.65 * (1 - frac)).toFixed(2));
  $('aroP').style.stroke = c.etiqueta === 'FALLA' ? 'var(--rojo)' : (p.activo && p.modo === 'mqtt' && c.restante < 1.5 ? 'var(--rojo)' : 'var(--ambar)');
  txt('aroTxt', c.etiqueta);
  // controles dev
  const dv = e.dev || {};
  tog('filaDev', 'dis', !dv.activo);
  const st = $('swTag'); tog(st, 'on', dv.tag_visible); tog(st, 'dis', !dv.activo);
  const tt = $('tagTxt'); tt.textContent = dv.tag_visible ? 'SÍ' : 'NO'; tt.className = dv.tag_visible ? 'si' : 'no';
  $('simRechazo').disabled = !dv.activo;
  txt('simRechazoInfo', dv.activo ? (dv.rechazos_armados ? dv.rechazos_armados + ' ARMADO' + (dv.rechazos_armados > 1 ? 'S' : '') : 'DEV') : 'SOLO ENSAYO');
}

// ------------------------------------------------------------------ controles
function pintarControles(e) {
  $('btnTerminarTanda').disabled = ['ESPERA', 'FIN'].includes(e.estado);
  const pad = e.teleop_permitido;
  document.querySelectorAll('#pad button').forEach(b => b.disabled = !pad);
  txt('padNota', pad ? (e.teleop ? 'Teleoperando' + (enCarrera() ? ' · cuenta' : '') : 'Teleoperación manual') : 'Teleop. bloqueada');
  $('padNota').title = pad ? 'Pad activo (W A S D / flechas, espacio para parar)' : 'El pad solo funciona fuera de la carrera autónoma (espera, falla o pausa)';
  $('padNota').style.color = pad ? '' : 'var(--ambar)';
  const rs = e.pausas.estop || e.pausas.hold || e.estado === 'FALLA';
  $('btnReset').disabled = !(e.pausas.estop || e.estado === 'FALLA');
  tog('btnReset', 'atento', e.pausas.estop || e.estado === 'FALLA');
  const m = e.metricas || {toques: 0, puntos_autonomia: 3};
  txt('toques', m.toques + (m.toques === 1 ? ' toque' : ' toques') + ' · ' + m.puntos_autonomia + '/3 pts');
  $('declarar').disabled = !enCarrera();
  $('btnRoja').disabled = !(e.dev && e.dev.activo);
  txt('btnRoja', e.dev && e.dev.bandera_prueba ? 'Quitar bandera roja' : 'Bandera roja de prueba');
  document.querySelectorAll('.rejilla-mas button[data-acc]').forEach(b => {
    const a = b.dataset.acc;
    if (['reset', 'reintentar_estacion', 'saltar_estacion', 'reiniciar_vuelta', 'declarar'].includes(a)) b.disabled = !enCarrera() || e.pausas.estop;
    if (a === 'recargar_docks') b.disabled = !(e.estado === 'ESPERA' && e.config.dock_frames);
  });
  void rs;
}

// ------------------------------------------------------------------ métricas, recalibración, evidencia
function pintarMetricas(e) {
  const m = e.metricas;
  txt('limite', 'Límite ' + mmss(e.tiempo_max)); txt('validas', m.validas); txt('vueltasTot', '/ ' + m.vueltas);
  const cas = $('casillas'); const h = m.estado_vueltas.map((s, i) => '<span class="' + s + '">' + (i + 1) + '</span>').join('');
  if (cas.innerHTML !== h) cas.innerHTML = h;
  txt('crono', mmss(e.crono.tiempo)); txt('cronoLim', '/ ' + mmss(e.tiempo_max));
  const fr = Math.min(1, e.crono.tiempo / e.tiempo_max);
  $('cronoBarra').style.width = (fr * 100) + '%';
  $('cronoMini').className = 'mini' + (fr > 0.95 ? ' rojo' : fr > 0.8 ? ' ambar' : '');
  const u = e.ultimo_pit; const el = $('ultPit');
  if (!u) { el.textContent = '—'; el.className = 'v'; }
  else {
    el.textContent = u.saltado ? 'E' + u.estacion + ' saltada (sin tag)' : u.t_pit.toFixed(1) + ' s · E' + u.estacion + (u.rechazos ? ' · ' + u.rechazos + ' rechazo' + (u.rechazos > 1 ? 's' : '') : '');
    el.className = 'v ' + (u.saltado ? 'mal' : (u.t_pit <= 10.0 ? 'bien' : 'mal'));
  }
  const ci = m.cd_inicial || 1, ai = m.ca_inicial || 1;
  txt('cd', Number(e.cd).toFixed(4)); txt('ca', Number(e.ca).toFixed(4));
  txt('cdD', 'Δ ' + sg(e.cd - ci, 4)); txt('caD', 'Δ ' + sg(e.ca - ai, 4));
  const s = m.estabilidad; const es = $('estab');
  if (s.ok === null || s.ok === undefined) { es.className = 'estab gris'; txt('estabTxt', 'faltan pits ' + s.n + '/4'); }
  else if (s.ok) { es.className = 'estab'; txt('estabTxt', 'Δ < ' + s.umbral + ' OK'); }
  else { es.className = 'estab ambar'; txt('estabTxt', 'Δ ' + Math.max(s.delta_cd, s.delta_ca).toFixed(4) + ' · ajustando'); }
  const mt = $('mejoraTxt');
  if (m.mejora_pct == null) { mt.textContent = '—'; mt.className = 'va'; $('mejoraBarra').style.width = '0'; }
  else { mt.textContent = Math.round(m.mejora_pct) + '% · ' + m.pits_mejoran + '/' + m.pits; mt.className = 'va' + (m.mejora_pct >= m.meta_mejora_pct ? '' : ' mal'); $('mejoraBarra').style.width = m.mejora_pct + '%'; }
}
function pintarEvidencia(e) {
  const v = e.evidencia_estado || {}; let act = 0;
  const led = (id, clase) => { $(id).className = 'led ' + clase; };
  const vd = v.video || {};
  if (vd.activo) { led('ledVideo', 'rojo parpadea'); txt('sVideo', (vd.archivo || '') + ' · grabando'); act++; }
  else { led('ledVideo', vd.habilitado === false ? '' : 'ambar'); txt('sVideo', vd.habilitado === false ? 'sin cámara / deshabilitado' : 'en espera (empieza al iniciar)'); }
  const bg = v.bag || {};
  if (bg.activo) { led('ledBag', 'verde'); txt('sBag', 'grabando · -s sqlite3'); act++; }
  else { led('ledBag', bg.habilitado === false ? '' : 'ambar'); txt('sBag', bg.habilitado === false ? 'deshabilitado' : 'en espera · -s sqlite3'); }
  const cs = v.csv || {activos: 0, total: 5};
  txt('nCsv', cs.total + ' CSVs activos');
  if (cs.activos >= cs.total && cs.total) { led('ledCsv', 'verde'); txt('sCsv', (cs.nombres || []).join(' · ')); act++; }
  else { led('ledCsv', 'ambar'); txt('sCsv', cs.activos ? cs.activos + '/' + cs.total + ' abiertos' : 'en espera (empieza al iniciar)'); }
  const pr = v.prediccion || {estado: 'falta'};
  const mp = {firmada: ['verde', 'firmada · sha256 OK'], sin_firma: ['ambar', 'sin firma'], alterada: ['rojo', 'alterada tras firmar'], invalida: ['rojo', 'JSON inválido'], falta: ['', 'falta el archivo']}[pr.estado] || ['', pr.estado];
  led('ledPred', mp[0]); txt('sPred', mp[1] + (pr.equipo ? ' · eq' + pr.equipo : '')); if (pr.estado === 'firmada') act++;
  $('sPred').title = pr.archivo || '';
  txt('evidCuenta', act + '/4 sistemas');
}

// ------------------------------------------------------------------ consola
function pintarConsola(e) {
  const log = $('log'), cur = $('cursorLn');
  const nuevos = (e.eventos || []).filter(x => x.seq > ultimoSeq && x.seq > limpiadoHasta);
  if (!nuevos.length) { txt('nEventos', eventosLocales.length + ' eventos'); return; }
  const abajo = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
  const frag = document.createDocumentFragment();
  for (const ev of nuevos) {
    ultimoSeq = Math.max(ultimoSeq, ev.seq); eventosLocales.push(ev);
    const d = document.createElement('div'); d.className = 'ln ' + (ev.tipo || 'info') + ' ' + (ev.nivel || 'info');
    let m = esc(ev.texto);
    if (ev.tipo === 'sistema') m = m.replace(/^(Watchdog MQTT armado|NTP sincronizado|Sistema listo)/, '<b>$1</b>');
    d.innerHTML = '<span class="ts">[' + hora(ev.t) + ']</span><span class="m">' + m + '</span>';
    frag.appendChild(d);
  }
  log.insertBefore(frag, cur);
  while (log.children.length > 400) log.removeChild(log.firstChild);
  if (eventosLocales.length > 2000) eventosLocales = eventosLocales.slice(-2000);
  if (autoScroll && (abajo || nuevos.length)) log.scrollTop = log.scrollHeight;
  txt('nEventos', eventosLocales.length + ' eventos');
}

// ------------------------------------------------------------------ alertas y cuenta
function pintarAlertas(e) {
  let t = '', c = '', b1 = null, b2 = null;
  if (e.pausas.estop) { t = '■ E-STOP activo · velocidad cero · máquina de estados bloqueada hasta Reset Estado'; c = 'rojo'; b1 = ['Reset estado', 'reset_estado']; }
  else if (e.estado === 'FALLA') { t = '✗ FALLA en E' + e.estacion + ': ' + (e.falla || '') ; c = 'rojo'; b1 = ['Reset estado', 'reset_estado']; b2 = ['Reenviar solicitud', 'reintentar_estacion']; }
  else if (e.pausas.roja) { t = '⚑ Bandera roja ' + (e.bandera_pista && e.bandera_pista.origen === 'prueba' ? 'de prueba' : 'de Race Control') + ' · carrito detenido'; c = 'rojo'; if (e.dev && e.dev.bandera_prueba) b1 = ['Quitar bandera de prueba', 'bandera_prueba']; }
  else if (e.pausas.enlace) { t = '⚠ Watchdog: broker perdido más de ' + ((e.mqtt && e.mqtt.timeout_s) || 1.5) + ' s · parada automática de seguridad'; c = 'rojo'; }
  else if (e.pausas.hold) { t = '❚❚ En espera tras Reset Estado · el carrito no se mueve hasta REANUDAR'; c = 'ambar'; b1 = ['Reanudar', 'reanudar']; }
  else if (e.calib && e.calib.ensayo && ['moviendo', 'asentando'].includes(e.calib.ensayo.estado)) { t = '⟲ Ensayo de calibración en curso: el carro se mueve solo · Esc = E-STOP'; c = 'ambar'; b1 = ['Cancelar ensayo', 'calib_cancelar']; }
  else if (e.ntp && e.ntp.estado === 'alerta') { t = '⚠ NTP: desfase de ' + Math.round(Math.abs(e.ntp.desfase_ms)) + ' ms (máximo ' + e.ntp.max_ms + ' ms): sincronicen antes de la tanda'; c = 'ambar'; }
  const al = $('alerta');
  if (!t) {
    const ru = e.ruta || {};
    let st, listo = false;
    if (e.estado === 'ESPERA') { listo = e.puede_iniciar; st = (listo ? '✓ listo para salir' : '○ no listo: ' + (e.motivo_no_inicia || '')) + ' · E' + e.estacion_inicial + (ru.nombre ? ' · ' + ru.nombre : ''); }
    else if (e.estado === 'FIN') st = '■ tanda terminada · ' + (e.motivo_fin || '');
    else st = '▶ ' + (NOMBRE_EST[e.estado] || e.estado) + ' · vuelta ' + Math.min(e.vuelta, e.vueltas) + '/' + e.vueltas + ' · E' + e.estacion + ' · ' + mmss(e.crono.tiempo);
    al.className = 'neutral' + (listo ? ' listo' : ''); document.body.classList.remove('con-alerta');
    txt('alertaTxt', st + ' · Esc = E-STOP'); $('alertaB1').classList.add('oculto'); $('alertaB2').classList.add('oculto');
    return;
  }
  al.className = c; document.body.classList.add('con-alerta'); txt('alertaTxt', t);
  const conf = (btn, x) => { if (!x) { btn.classList.add('oculto'); return; } btn.classList.remove('oculto'); btn.textContent = x[0]; btn.dataset.acc = x[1]; };
  conf($('alertaB1'), b1); conf($('alertaB2'), b2);
}
function pintarCuenta(e) {
  const cu = $('cuenta');
  if (e.cuenta != null && e.estado === 'CUENTA' && !e.pausas.hold && !e.pausas.estop) { cu.style.display = 'flex'; txt('cuentaSalida', Math.ceil(e.cuenta) || '¡YA!'); }
  else cu.style.display = 'none';
}

function pintar(e) {
  E = e;
  const partes = [pintarCabecera, pintarCamara, pintarMapa, pintarConfig, pintarCero, pintarNav, pintarControles, pintarMetricas, pintarEvidencia, pintarConsola, pintarAlertas, pintarCuenta];
  if (tab === 'calib') partes.push(pintarTagVivo);
  for (const f of partes) { try { f(e); } catch (err) { console.error(f.name, err); } }
  const cb = e.calib || {}, en = cb.ensayo;
  tog('ptoCalib', 'on', tab !== 'calib' && ((en && (['moviendo', 'asentando'].includes(en.estado) || (en.estado === 'listo' && !en.aplicado))) || cb.medidor_activo));
}

// ------------------------------------------------------------------ eventos de la página
$('estop').onclick = () => accion('estop');
$('celdaNtp').onclick = () => accion('ntp_medir', {}, {silencio: true});
$('celdaBandera').onclick = () => { if (E && E.dev && E.dev.activo) accion('bandera_prueba', {activa: !E.dev.bandera_prueba}); };
$('btnRoja').onclick = () => { if (E) accion('bandera_prueba', {activa: !E.dev.bandera_prueba}); };
$('swTurno').onclick = () => { if (!E) return; if (!E.turno_editable) { toast('el turno lo da Race Control', 'mal'); return; } accion('turno_prueba', {activo: !E.turno_manual}); };
$('swTag').onclick = () => { if (E && E.dev.activo) accion('tag_visible', {visible: !E.dev.tag_visible}); };
$('simRechazo').onclick = () => accion('simular_rechazo');
document.querySelectorAll('#segEst button').forEach(b => b.onclick = () => accion('config', {estacion_inicial: Number(b.dataset.n)}));
document.querySelectorAll('#segModo button').forEach(b => b.onclick = () => accion('config', {modo_espera: b.dataset.m}));
$('chkBloque').onclick = () => { if (E && E.config.editable) accion('config', {bloque_verificado: !E.config.bloque_verificado}); };
const rango = $('tempRango');
rango.oninput = () => { arrastrando = true; txt('tempVal', rango.value); rango.style.setProperty('--p', ((rango.value - rango.min) / (rango.max - rango.min) * 100) + '%'); };
rango.onchange = async () => { await accion('config', {t_temporizador: Number(rango.value)}); arrastrando = false; };
$('iniciar').onclick = () => {
  if (!E) return;
  if (E.pausas.hold) accion('reanudar', {}, {cuenta: true});
  else if (E.estado === 'FIN') accion('nueva_tanda');
  else accion('iniciar');
};
async function terminarTanda() {
  if (confirm('¿Terminar esta tanda y cerrar la grabación?')) {
    await accion('terminar_tanda');
  }
}
$('btnTerminarTanda').onclick = terminarTanda;
$('btnTerminarCuenta').onclick = terminarTanda;
$('btnReset').onclick = () => accion('reset_estado', {}, {cuenta: true});
$('declarar').onclick = () => accion('declarar', {subtipo: 'fisica', descripcion: 'toque físico declarado'}, {cuenta: true});
document.querySelectorAll('.rejilla-mas button[data-acc]').forEach(b => b.onclick = () => accion(b.dataset.acc, b.dataset.extra ? JSON.parse(b.dataset.extra) : {}, {cuenta: !!b.dataset.int}));
for (const id of ['alertaB1', 'alertaB2']) $(id).onclick = () => {
  const a = $(id).dataset.acc; if (!a) return;
  if (a === 'bandera_prueba') accion(a, {activa: false}); else accion(a, {}, {cuenta: a !== 'reanudar' || true});
};
$('btnAuto').onclick = () => { autoScroll = !autoScroll; tog('btnAuto', 'on', autoScroll); };
$('btnLimpiar').onclick = () => { const log = $('log'); while (log.firstChild !== $('cursorLn')) log.removeChild(log.firstChild); limpiadoHasta = ultimoSeq; eventosLocales = []; txt('nEventos', '0 eventos'); };
$('btnExportar').onclick = () => {
  const lineas = eventosLocales.map(ev => '[' + hora(ev.t) + '] [' + (ev.crono != null ? mmss(ev.crono) : '--:--') + '] ' + (ev.nivel || '') + ' ' + (ev.tipo || '') + ' · ' + ev.texto);
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([lineas.join('\n') + '\n'], {type: 'text/plain'}));
  a.download = 'consola_eq' + (E ? String(E.equipo).padStart(2, '0') : '') + '_' + new Date().toISOString().slice(0, 19).replace(/[:T]/g, '') + '.txt';
  document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
};

// pad: mantener apretado para mover, soltar para parar
const V_PAD = 0.10, W_PAD = 0.50;
async function enviarTele(v, w) { try { const j = await post('/api/teleop', {v, w}); if (!j.ok && (v || w)) toast(j.mensaje, 'mal'); } catch (e) {} }
function soltarPad() { padVec = null; document.querySelectorAll('#pad button').forEach(b => b.classList.remove('pulsado')); enviarTele(0, 0); }
document.querySelectorAll('#pad button').forEach(b => {
  const [a, g] = b.dataset.tv.split(',').map(Number);
  const ir = ev => { ev.preventDefault(); if (b.disabled) return; if (!a && !g) { soltarPad(); post('/api/accion', {accion: 'teleop_soltar'}).catch(() => {}); return; } padVec = [a, g]; b.classList.add('pulsado'); enviarTele(V_PAD * a, W_PAD * g); };
  b.addEventListener('pointerdown', ir); b.addEventListener('pointerup', soltarPad); b.addEventListener('pointerleave', () => { if (padVec) soltarPad(); });
});
const MAPA_T = {w: [1, 0], arrowup: [1, 0], s: [-1, 0], arrowdown: [-1, 0], a: [0, 1], arrowleft: [0, 1], d: [0, -1], arrowright: [0, -1]};
document.addEventListener('keydown', ev => {
  const k = ev.key.toLowerCase();
  if (k === 'escape') { accion('estop'); ev.preventDefault(); return; }
  if (ev.target && ['INPUT', 'TEXTAREA'].includes(ev.target.tagName)) return;
  if (E && E.teleop_permitido && MAPA_T[k]) { teclas[k] = MAPA_T[k]; ev.preventDefault(); }
  if (k === ' ' && E && E.teleop_permitido) { teclas = {}; soltarPad(); ev.preventDefault(); }
});
document.addEventListener('keyup', ev => { const k = ev.key.toLowerCase(); if (MAPA_T[k]) { delete teclas[k]; if (!Object.keys(teclas).length && !padVec) enviarTele(0, 0); } });
setInterval(() => {
  if (!E || !E.teleop_permitido) return;
  let a = 0, g = 0;
  if (padVec) { a = padVec[0]; g = padVec[1]; } else Object.values(teclas).forEach(([x, y]) => { a += x; g += y; });
  if (a || g) enviarTele(V_PAD * Math.sign(a), W_PAD * Math.sign(g));
}, 100);

// ------------------------------------------------------------------ reset a cero (bloque grande junto a INICIAR)
let ultCero = null, ultCeroFalla = null;
function pintarCero(e) {
  const z = e.cero; if (!z) return;
  const b = $('cero'), o = z.odom || {x: 0, y: 0, yaw_deg: 0}, u = z.ultimo;
  b.disabled = !z.permitido;
  txt('ceroT1', z.nueva_tanda ? 'Cero + tanda nueva' : 'Reset a cero');
  setHtml('ceroOdo', 'x <b>' + o.x.toFixed(2) + '</b> · y <b>' + o.y.toFixed(2) + '</b> · θ <b>' + o.yaw_deg.toFixed(1) + '°</b>');
  let cls = '', t3;
  if (!z.permitido) t3 = e.pausas.estop ? 'bloqueado: E-STOP activo' : (enCarrera() ? 'bloqueado en carrera' : (z.motivo || 'no disponible'));
  else if (z.requerido) { cls = 'requerido'; t3 = 'tras el ensayo: carro a la cruz de E' + e.estacion_inicial; }
  else if (u && u.estado === 'pendiente') t3 = 'esperando /odom en cero…';
  else if (u && u.estado === 'falla') { cls = 'falla'; t3 = '✗ /odom no volvió a cero · ' + u.hora; }
  else if (u && u.estado === 'ok' && z.en_cero) { cls = 'ok'; t3 = '✓ cero aplicado ' + u.hora; }
  else t3 = '/odom + pose E' + e.estacion_inicial + ' · mantén 1 s';
  txt('ceroT3', t3);
  for (const k of ['ok', 'falla', 'requerido']) b.classList.toggle(k, k === cls);
  b.title = z.permitido ? 'Mantén pulsado 1 s: Reset /odom (odom_corrector a cero) y pose anclada a la cruz de E' + e.estacion_inicial +
    (z.nueva_tanda ? '; además prepara la tanda nueva' : '') : (z.motivo || '');
  // confirmación: destello verde, toast y la estación inicial resaltada en el mapa
  const marca = u && u.estado === 'ok' ? u.hora + '|' + u.t_ok : '';
  if (ultCero === null) ultCero = marca;
  else if (marca && marca !== ultCero) {
    ultCero = marca;
    b.classList.remove('flash'); void b.offsetWidth; b.classList.add('flash'); setTimeout(() => b.classList.remove('flash'), 2400);
    toast('✓ Cero aplicado · x=' + (u.x || 0).toFixed(2) + ' y=' + (u.y || 0).toFixed(2) + ' yaw=' + (u.yaw_deg || 0).toFixed(1) + '° · carro en la cruz de E' + e.estacion_inicial, 'ok');
    const dk = $('mDock' + e.estacion_inicial);
    if (dk) { dk.classList.remove('cero'); void dk.getBoundingClientRect(); dk.classList.add('cero'); setTimeout(() => dk.classList.remove('cero'), 2600); }
  }
  if (u && u.estado === 'falla' && ultCeroFalla !== u.hora) { ultCeroFalla = u.hora; toast('✗ /odom no volvió a cero en 2 s: ¿corre odom_corrector? ¿se movió el carro?', 'mal'); }
}

// botón de mantener pulsado (evita toques accidentales)
function mantener(btn, ms, alCompletar) {
  let tmr = null;
  const ini = ev => {
    if (btn.disabled || tmr) return; ev.preventDefault();
    btn.classList.add('cargando');
    tmr = setTimeout(() => { tmr = null; btn.classList.remove('cargando'); alCompletar(); }, ms);
  };
  const fin = () => {
    if (!tmr) return; clearTimeout(tmr); tmr = null; btn.classList.remove('cargando');
    if (!btn.disabled) toast('Mantén pulsado 1 s para confirmar', '');
  };
  btn.addEventListener('pointerdown', ini);
  for (const ev of ['pointerup', 'pointerleave', 'pointercancel']) btn.addEventListener(ev, fin);
  btn.addEventListener('keydown', ev => { if ((ev.key === 'Enter' || ev.key === ' ') && !ev.repeat) ini(ev); });
  btn.addEventListener('keyup', ev => { if (ev.key === 'Enter' || ev.key === ' ') fin(); });
  btn.addEventListener('click', ev => ev.preventDefault());
}

// ------------------------------------------------------------------ pestaña CALIBRACIÓN (GET/POST /api/calibracion)
let tab = 'carrera', C = null, sucio = {}, resetEsc = false;
const SEL = {recta: 1, giro: 360};
function fx(v, d) { return v == null || isNaN(v) ? '—' : Number(v).toFixed(d); }
function setHtml(id, h) { const el = $(id); if (el && el.innerHTML !== h) el.innerHTML = h; }
function kvHtml(filas) { return filas.map(f => '<span class="k">' + f[0] + '</span><span class="v' + (f[3] ? ' ' + f[3] : '') + '">' + f[1] + '</span><span class="s">' + (f[2] || '') + '</span>').join(''); }
function corto(p) { return p ? (p.split('/').length > 3 ? '…/' : '') + p.split('/').slice(-3).join('/') : '—'; }
function ponerTab(t) {
  tab = t === 'calib' ? 'calib' : 'carrera';
  document.body.classList.toggle('tab-calib', tab === 'calib');
  document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  const h = tab === 'calib' ? '#calibracion' : '#carrera';
  if (location.hash !== h) { try { history.replaceState(null, '', h); } catch (err) { /* sin historial */ } }
  if (tab === 'calib') refrescarCalib(); else { firmaMapa = ''; if (E) pintarMapa(E); }
}
async function refrescarCalib() {
  if (tab !== 'calib') return;
  const ctl = new AbortController(); const tm = setTimeout(() => ctl.abort(), 2000);
  try { const r = await fetch('/api/calibracion', {cache: 'no-store', signal: ctl.signal}); C = await r.json(); pintarCalib(C); }
  catch (err) { /* reintenta en el próximo ciclo */ } finally { clearTimeout(tm); }
}
async function calib(nombre, extra, op) {
  op = op || {};
  try {
    const j = await post('/api/calibracion', Object.assign({accion: nombre}, extra || {}), 7000);
    if (!op.silencio) toast(j.mensaje || '', j.ok ? 'ok' : 'mal');
    refrescarCalib(); refrescar(); return j;
  } catch (err) { toast('sin conexión con el Roscar', 'mal'); return null; }
}
function ensayoActivo(c) { return !!(c.ensayo && (c.ensayo.estado === 'moviendo' || c.ensayo.estado === 'asentando')); }

function pintarCalib(c) {
  if (!c || c.error) return;
  const ed = !!c.editable, mov = ensayoActivo(c);
  for (const id of ['roOdom', 'roMont', 'roEsc']) tog(id, 'oculto', ed);
  // ---- odometría (wheel_params.yaml)
  const r = c.rueda || {}, v = r.vivo;
  txt('ruedaArchivo', corto(r.archivo)); $('ruedaArchivo').title = r.archivo || '';
  const ch = $('ruedaVivo');
  if (v && v.ok) { ch.textContent = 'EN VIVO ✓'; ch.className = 'chipvivo ok'; }
  else { ch.textContent = 'SIN /odom_corrector'; ch.className = 'chipvivo'; }
  ch.title = v ? 'odom_corrector corre con r = ' + fx(v.r, 5) + ' m, b = ' + fx(v.b, 5) + ' m (' + (v.leido ? 'leído' : 'aplicado') + ' ' + (v.t || '') + ')' : 'no respondió el servicio de parámetros: lo guardado se aplica al relanzar';
  txt('ruedaVivoVal', v ? fx(v.r, 5) + ' / ' + fx(v.b, 5) + ' m' : 'sin respuesta');
  txt('ruedaFw', fx(r.r0, 4) + ' / ' + fx(r.b0, 4) + ' m'); txt('ruedaK', fx(r.k_lin, 4) + ' / ' + fx(r.k_ang, 4));
  for (const [id, val] of [['inR', r.r_actual], ['inB', r.b_actual]]) {
    const el = $(id); el.disabled = !ed || mov;
    if (!sucio[id] && document.activeElement !== el && val != null) el.value = Number(val).toFixed(5);
    tog(el, 'sucio', !!sucio[id]);
  }
  $('btnRuedaGuardar').disabled = !ed || mov || !(sucio.inR || sucio.inB);
  $('btnRuedaDeshacer').disabled = !(sucio.inR || sucio.inB);
  txt('ruedaNota', r.error ? '⚠ ' + r.error : resetEsc ? 'Valores sacados de cd y ca: al guardar, cd y ca vuelven a 1.000 (y su base en carrera.yaml).' :
    'Guarda en ' + (r.archivo ? r.archivo.split('/').pop() : 'wheel_params.yaml') + ' sin perder comentarios (.bak) y lo aplica en vivo con /odom_corrector/set_parameters.');
  $('ruedaNota').className = 'nota2' + (r.error || resetEsc ? ' ambar' : '');
  pintarEnsayo('recta', c, ed, mov); pintarEnsayo('giro', c, ed, mov);
  $('btnCancelarEnsayo').disabled = !mov;
  // ---- cámara (camara.yaml)
  const cam = c.camara || {}, ar = cam.archivo || {}, ku = cam.intrinsecos_en_uso, cp = cam.captura;
  const cc = $('camChip');
  if (ar.calibrada) { cc.textContent = 'CALIBRADA' + (ar.rms_px != null ? ' · rms ' + fx(ar.rms_px, 2) + ' px' : ''); cc.className = 'chipvivo ok'; }
  else { cc.textContent = 'SIN CALIBRAR · FOV ' + fx(cam.fov_h_deg, 0) + '°'; cc.className = 'chipvivo'; }
  const fil = [['backend', esc(cam.backend || '—'), (cam.ancho || 640) + '×' + (cam.alto || 480)]];
  if (ar.calibrada) fil.push(['fx / fy', fx(ar.fx, 1) + ' / ' + fx(ar.fy, 1), 'px'], ['cx / cy', fx(ar.cx, 1) + ' / ' + fx(ar.cy, 1), 'px'],
    ['FOV horizontal', fx(ar.fov_h_deg, 1) + '°', ''], ['distorsión k1 k2', (ar.dist || []).slice(0, 2).map(x => fx(x, 3)).join(' / ') || '—', '']);
  else fil.push(['intrínsecos', 'aproximados', 'fov_h_deg ' + fx(cam.fov_h_deg, 0) + '°', 'ambar']);
  if (ku) fil.push(['en uso por la cámara', fx(ku.fx, 1) + ' / ' + fx(ku.fy, 1), 'fx / fy']);
  fil.push(['tag', esc(cam.familia || 'tag36h11') + ' · ' + fx(cam.tag_mm, 0) + ' mm', '']);
  setHtml('camKv', kvHtml(fil));
  const posible = !!cam.captura_posible, capturando = !!(cp && cp.estado === 'capturando');
  $('btnCamRecargar').disabled = !posible;
  $('btnCaptura').disabled = !posible || (!ed && !capturando);
  txt('btnCaptura', capturando ? 'Detener captura' : 'Iniciar captura');
  $('btnCalcular').disabled = !posible || !ed || !cp || cp.fotos < 8 || capturando;
  for (const id of ['inCol', 'inFil', 'inMm']) $(id).disabled = !posible || capturando;
  $('capBarra').style.width = cp ? Math.min(100, cp.fotos / cp.objetivo * 100) + '%' : '0';
  let hc, cls = 'res';
  if (!posible) hc = 'Este nodo no tiene cámara real (backend ' + esc(cam.backend || '—') + '). En el Roscar, con carrera.launch.py detenido:<div class="term">ros2 run capytown_esan calibrar_camara --columnas 9 --filas 6 --cuadro-mm 25</div>';
  else if (!cp) hc = 'Imprime el tablero al 100 % y mide el cuadro. Muéstralo entero, cerca y lejos, inclinado y en las esquinas de la imagen (sobre todo a ~28 cm): se guarda una foto cada vez que cambia de lugar.';
  else {
    hc = (cp.viendo ? '<b>● viendo el tablero</b> · ' : '') + cp.fotos + '/' + cp.objetivo + ' fotos · ' + esc(cp.mensaje || '');
    if (cp.resultado) hc += '<br>fx ' + fx(cp.resultado.fx, 1) + ' · fy ' + fx(cp.resultado.fy, 1) + ' · cx ' + fx(cp.resultado.cx, 1) + ' · cy ' + fx(cp.resultado.cy, 1) + ' · rms <b>' + fx(cp.resultado.rms_px, 3) + ' px</b>';
    cls += cp.estado === 'calculada' ? ' ok' : capturando ? ' curso' : '';
  }
  setHtml('resCaptura', hc); $('resCaptura').className = cls;
  // ---- tag (medir_tag) y montaje (calibrar_montaje)
  const md = c.medidor, midiendo = !!(md && md.estado === 'midiendo');
  $('btnMedirTag').disabled = midiendo;
  if (md && md.modo === 'medir') {
    if (midiendo) { setHtml('resTag', '▶ midiendo · ' + md.lecturas + '/' + md.n + ' lecturas del tag de E' + md.dock); $('resTag').className = 'res curso'; }
    else if (md.resultado) {
      const R = md.resultado, f = (nom, o, u) => '<tr><td>' + nom + '</td><td>' + fx(o.media, 2) + ' ' + u + '</td><td>± ' + fx(o.sigma, 2) + '</td></tr>';
      setHtml('resTag', '<table class="tabla"><tr><th></th><th>media</th><th>σ</th></tr>' + f('distancia al tag', R.distancia_cm, 'cm') + f('rumbo al centro', R.rumbo_deg, '°') +
        f('giro del tag', R.giro_tag_deg, '°') + f('dx', R.dx_cm, 'cm') + f('dy', R.dy_cm, 'cm') + f('dθ', R.dth_deg, '°') + '</table>' +
        '<div class="nota2">' + R.n + ' lecturas del tag ID ' + R.tag_id + ' (E' + R.dock + '). La σ de dθ por imagen es la de pit.sigma_tag_deg.</div>');
      $('resTag').className = 'res ok';
    } else { setHtml('resTag', '✗ ' + esc(md.error || 'sin lecturas')); $('resTag').className = 'res mal'; }
  }
  const m = c.montaje || {};
  setHtml('montActual', kvHtml([['x · adelante del eje', fx(m.x, 4) + ' m', ''], ['y · a la izquierda', fx(m.y, 4) + ' m', ''], ['yaw · giro de la cámara', sg(m.yaw_deg, 3) + '°', ''], ['pitch', fx(m.pitch_deg, 2) + '°', '']]));
  txt('montNota', 'Carro con el centro del eje EXACTO en la cruz de E' + (E ? E.estacion : 1) + ', mirando al tag de frente (escuadra y cinta). Para comprobar: muévelo 2 cm y 3° y usa «Medir 40 lecturas».');
  let guardable = false;
  if (md && md.modo === 'montaje') {
    if (midiendo) { setHtml('resMont', '▶ midiendo el montaje · ' + md.lecturas + '/' + md.n + ' lecturas'); $('resMont').className = 'res curso'; }
    else if (md.resultado) {
      const M = md.resultado, nu = M.montaje, pn = M.pose_con_nuevo, pa = M.pose_con_actual;
      const ya = Math.abs(nu.x - m.x) < 1e-4 && Math.abs(nu.yaw_deg - m.yaw_deg) < 1e-3;
      guardable = !ya;
      setHtml('resMont', 'sugerido: x <b>' + fx(nu.x, 4) + ' m</b> · yaw <b>' + sg(nu.yaw_deg, 3) + '°</b>' + (ya ? ' · <b>✓ guardado</b>' : ' (actual ' + sg(M.actual.yaw_deg, 3) + '°)') +
        '<br>rumbo al tag ' + sg(M.rumbo_tag_deg, 2) + '° ± ' + fx(M.rumbo_sigma_deg, 2) + '° · distancia ' + fx(M.distancia_cm, 1) + ' cm · ' + M.n + ' lecturas' +
        '<br>pose con el nuevo: dx ' + sg(pn.dx_cm, 2) + ' · dy ' + sg(pn.dy_cm, 2) + ' cm · dθ ' + sg(pn.dth_deg, 2) + '° · con el actual: dy ' + sg(pa.dy_cm, 2) + ' cm · dθ ' + sg(pa.dth_deg, 2) + '°' +
        (M.aviso ? '<br>⚠ ' + esc(M.aviso) : ''));
      $('resMont').className = 'res ' + (M.aviso ? 'ambar' : 'ok');
    } else { setHtml('resMont', '✗ ' + esc(md.error || 'sin lecturas')); $('resMont').className = 'res mal'; }
  } else if (!md || md.modo !== 'montaje') { setHtml('resMont', 'Mide con el carro quieto en la cruz: la cuenta es la de calibrar_montaje (rumbo al centro del tag → yaw, distancia → x).'); $('resMont').className = 'res'; }
  $('btnMontMedir').disabled = !ed || midiendo;
  $('btnMontGuardar').disabled = !ed || !guardable;
  // ---- docks
  txt('docksOrigen', (c.docks_origen || '') + (c.sentido_natural && c.sentido !== c.sentido_natural ? ' · reflejado para ' + c.sentido : ''));
  let td = '<tr><th>dock</th><th>x cm</th><th>y cm</th><th>rumbo</th><th>tag</th><th>a tag</th></tr>';
  for (const d of c.docks || []) td += '<tr' + (E && d.n === E.estacion ? ' class="act"' : '') + '><td>E' + d.n + '</td><td>' + Math.round(d.x_cfg * 100) + '</td><td>' + Math.round(d.y_cfg * 100) + '</td><td>' + fx(d.rumbo_cfg_deg, 0) + '°</td><td>' + d.tag_id + '</td><td>' + Math.round((d.tag_distancia || 0.4) * 100) + ' cm</td></tr>';
  setHtml('tablaDocks', td);
  $('btnDocks').disabled = !(c.estado === 'ESPERA' && c.dock_frames);
  // ---- escalas cd y ca
  const s = c.escalas || {};
  txt('escCd', fx(s.cd, 4)); txt('escCa', fx(s.ca, 4));
  txt('escCdD', 'base ' + fx(s.cd_base, 4) + ' · Δ ' + sg(s.cd - s.cd_base, 4)); txt('escCaD', 'base ' + fx(s.ca_base, 4) + ' · Δ ' + sg(s.ca - s.ca_base, 4));
  spark(s); txt('escN', (s.historia || []).length + ' pits');
  setHtml('escParams', kvHtml([['filtro α', fx(s.alpha, 2), ''], ['paso máximo por pit', fx(s.paso_max, 3), ''], ['límites', fx(s.limite_inf, 2) + ' – ' + fx(s.limite_sup, 2), '']]));
  const st = s.estabilidad || {}, ee = $('escEstab');
  if (st.ok === null || st.ok === undefined) { ee.className = 'estab gris'; txt('escEstabTxt', 'faltan pits ' + (st.n || 0) + '/4'); }
  else if (st.ok) { ee.className = 'estab'; txt('escEstabTxt', 'Δ < ' + st.umbral + ' OK'); }
  else { ee.className = 'estab ambar'; txt('escEstabTxt', 'Δ ' + Math.max(st.delta_cd, st.delta_ca).toFixed(4) + ' · ajustando'); }
  $('btnEscReset').disabled = !ed; $('btnEscBase').disabled = !ed;
  const sgs = c.sugerencia_escalas;
  setHtml('escSug', sgs ? 'r = <b>' + fx(sgs.r, 5) + ' m</b> · b_eff = <b>' + fx(sgs.b, 5) + ' m</b>' + (sgs.cambia ? '' : ' · cd y ca ≈ 1: no hace falta') : '—');
  $('btnEscUsar').disabled = !ed || !sgs || !sgs.cambia;
  // ---- archivos y registro
  const a = c.archivos || {};
  setHtml('archivos', kvHtml([['carrera.yaml', esc(corto(a.carrera)), ''], ['wheel_params.yaml', esc(corto(a.wheel_params)), ''], ['camara.yaml', esc(corto(a.camara)), '']]));
  const u = c.ultimo_guardado || {};
  txt('ultGuardado', u.hora ? 'guardado ' + u.hora : 'sin cambios'); $('ultGuardado').title = u.que || '';
  const lc = eventosLocales.filter(ev => ev.tipo === 'calib' || /cero|Reset \/odom/.test(ev.texto)).slice(-40);
  setHtml('logCal', lc.map(ev => '<div class="' + (ev.nivel === 'aviso' ? 'aviso' : /✓|guardad/.test(ev.texto) ? 'ok' : '') + '"><span class="ts">[' + hora(ev.t) + ']</span>' + esc(ev.texto) + '</div>').join('') || '<div class="ts">sin eventos de calibración todavía</div>');
}

function pintarEnsayo(tipo, c, ed, mov) {
  const R = tipo === 'recta', en = c.ensayo && c.ensayo.tipo === tipo ? c.ensayo : null;
  const res = $(R ? 'resRecta' : 'resGiro'), inp = $(R ? 'inRecta' : 'inGiro'), btnA = $(R ? 'btnAplicarRecta' : 'btnAplicarGiro'), prev = $(R ? 'prevRecta' : 'prevGiro');
  $(R ? 'btnRecta' : 'btnGiro').disabled = !ed || mov;
  document.querySelectorAll('#' + (R ? 'segRecta' : 'segGiro') + ' button').forEach(b => { b.disabled = !ed || mov; b.classList.toggle('on', Number(b.dataset.v) === SEL[tipo]); });
  let h, cls = 'res', listo = false;
  if (!en) h = R ? 'Deja <b>' + (SEL.recta + 0.5).toFixed(1) + ' m libres</b> adelante (no frente a una estación) y marca la partida en el piso: avanza ' + SEL.recta.toFixed(2) + ' m por /odom, sin escalas.'
    : 'Marca con cinta hacia dónde mira el carro: gira ' + SEL.giro + '° por /odom ' + (E && E.ruta && E.ruta.sentido === 'horario' ? 'a la derecha' : 'a la izquierda') + '. Luego mide cuánto giró de verdad.';
  else if (en.estado === 'moviendo' || en.estado === 'asentando') {
    cls += ' curso';
    h = '▶ ' + (R ? 'recta' : 'giro') + ' en curso · /odom ' + (R ? fx(en.d_odom_m, 3) + ' / ' + fx(en.objetivo, 2) + ' m' : fx(Math.abs(en.ang_odom_deg), 1) + '° / ' + fx(Math.abs(en.objetivo), 0) + '°') + ' · ' + fx(en.t, 1) + ' s · <b>Esc = E-STOP</b>';
  } else if (en.estado === 'listo') {
    cls += ' ok'; listo = true;
    if (R) h = '/odom recorrió <b>' + fx(en.d_odom_m, 3) + ' m</b> · lateral ' + sg(en.lateral_cm, 1) + ' cm' + (en.d_real_sim_m != null ? ' · simulador <b>' + fx(en.d_real_sim_m * 100, 1) + ' cm</b>' : '') + '<br>con r = ' + fx(en.r, 5) + ' m';
    else h = '/odom giró <b>' + fx(Math.abs(en.ang_odom_deg), 1) + '°</b>' + (en.ang_imu_deg != null ? ' · IMU ' + fx(Math.abs(en.ang_imu_deg), 1) + '°' : '') + (en.ang_real_sim_deg != null ? ' · simulador <b>' + fx(Math.abs(en.ang_real_sim_deg), 1) + '°</b>' : '') + '<br>con b_eff = ' + fx(en.b, 5) + ' m';
    if (en.aplicado) h += ' · <b>guardado ' + (R ? 'r' : 'b') + ' = ' + fx(en.propuesta, 5) + ' m</b>';
    h += '<br>Después vuelve a poner el carro en la cruz y pulsa RESET A CERO.';
  } else { cls += ' mal'; h = '✗ ' + (en.estado === 'cancelado' ? 'cancelado' : 'error') + (en.mensaje ? ': ' + esc(en.mensaje) : ''); }
  setHtml(res.id, h); res.className = cls;
  inp.disabled = !listo || !ed || !!(en && en.aplicado);
  let tp = '—', mal = false, ok = false;
  const val = parseFloat(inp.value);
  if (listo && !isNaN(val) && val > 0) {
    const ref = R ? en.r : en.b;
    const nuevo = R ? en.r * (val / 100) / en.d_odom_m : en.b * Math.abs(en.ang_odom_deg) / val;
    const d = (nuevo / ref - 1) * 100;
    tp = (R ? 'r' : 'b') + ' nuevo = ' + nuevo.toFixed(5) + ' m (' + sg(d, 2) + ' %)';
    mal = Math.abs(d) > 15; ok = !mal;
    if (mal) tp += ' · revisa la medida';
  }
  txt(prev.id, tp); prev.className = 'prev' + (mal ? ' mal' : '');
  btnA.disabled = !(listo && ok && ed && !en.aplicado);
}

function spark(s) {
  const el = $('spark'), hs = s.historia || [], W = Math.max(200, Math.round(el.clientWidth || 300)), H = 86;
  el.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
  const vals = hs.flatMap(p => [p.cd, p.ca]).concat([s.cd_base, s.ca_base, s.cd, s.ca]).filter(x => x != null);
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = Math.max(0.004, (hi - lo) * 0.15); lo -= pad; hi += pad;
  const Y = x => (H - 8 - (x - lo) / (hi - lo) * (H - 18)).toFixed(1);
  const X = i => (hs.length < 2 ? W / 2 : 40 + i * (W - 48) / (hs.length - 1)).toFixed(1);
  let h = '<line x1="36" x2="' + W + '" y1="' + Y(s.cd_base) + '" y2="' + Y(s.cd_base) + '" stroke="#5d6b7d" stroke-dasharray="3 4"/>';
  if (Math.abs(s.ca_base - s.cd_base) > 1e-6) h += '<line x1="36" x2="' + W + '" y1="' + Y(s.ca_base) + '" y2="' + Y(s.ca_base) + '" stroke="#5d6b7d" stroke-dasharray="1 3"/>';
  if (hs.length) {
    h += '<polyline fill="none" stroke="#22d3ee" stroke-width="1.8" points="' + hs.map((p, i) => X(i) + ',' + Y(p.cd)).join(' ') + '"/>';
    h += '<polyline fill="none" stroke="#f5a524" stroke-width="1.8" points="' + hs.map((p, i) => X(i) + ',' + Y(p.ca)).join(' ') + '"/>';
  } else h += '<text x="' + (W / 2) + '" y="48" text-anchor="middle" fill="#3d4b5c" font-size="11" font-family="monospace">sin pits todavía</text>';
  h += '<text x="4" y="12" fill="#5d6b7d" font-size="9" font-family="monospace">' + hi.toFixed(3) + '</text><text x="4" y="' + (H - 4) + '" fill="#5d6b7d" font-size="9" font-family="monospace">' + lo.toFixed(3) + '</text>';
  setHtml('spark', h);
}

function pintarTagVivo(e) {
  const t = e.tag, tol = e.tol || {pos_cm: 4, ang_deg: 6}, chip = $('tagChip');
  if (!t) {
    txt('tvId', e.dev && !e.dev.tag_visible ? 'oculto' : 'sin tag'); txt('tvDx', '—'); txt('tvDy', '—'); txt('tvDt', '—');
    chip.textContent = 'SIN TAG'; chip.className = 'chipvivo'; return;
  }
  txt('tvId', 'ID ' + t.id + ' · E' + t.dock);
  txt('tvDx', sg(t.dx_cm, 1) + ' cm'); txt('tvDy', sg(t.dy_cm, 1) + ' cm'); txt('tvDt', sg(t.dth_deg, 1) + '°');
  tog('tvDx', 'mal', Math.abs(t.dx_cm) > tol.pos_cm); tog('tvDy', 'mal', Math.abs(t.dy_cm) > tol.pos_cm); tog('tvDt', 'mal', Math.abs(t.dth_deg) > tol.ang_deg);
  chip.textContent = 'VIENDO · ' + t.lecturas + ' lect.'; chip.className = 'chipvivo ok';
}

// ------------------------------------------------------------------ eventos: pestañas, cero, sentido y calibración
document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => ponerTab(b.dataset.tab));
window.addEventListener('hashchange', () => ponerTab(location.hash === '#calibracion' ? 'calib' : 'carrera'));
mantener($('cero'), 900, () => accion('reset_cero'));
document.querySelectorAll('#segSent button').forEach(b => b.onclick = () => accion('config', {sentido: b.dataset.s}));
$('btnGuardarCfg').onclick = () => calib('carrera_guardar');
for (const id of ['inR', 'inB']) $(id).addEventListener('input', () => { sucio[id] = true; if (C) pintarCalib(C); });
$('btnRuedaDeshacer').onclick = () => { sucio = {}; resetEsc = false; if (C) pintarCalib(C); };
$('btnRuedaGuardar').onclick = async () => {
  const r = parseFloat($('inR').value), b = parseFloat($('inB').value);
  if (isNaN(r) || isNaN(b)) { toast('escribe wheel_radius y wheel_separation', 'mal'); return; }
  const j = await calib('rueda_guardar', {r, b, reset_escalas: resetEsc, origen: resetEsc ? 'desde cd/ca' : 'manual'});
  if (j && j.ok) { sucio = {}; resetEsc = false; }
};
document.querySelectorAll('#segRecta button').forEach(b => b.onclick = () => { SEL.recta = Number(b.dataset.v); if (C) pintarCalib(C); });
document.querySelectorAll('#segGiro button').forEach(b => b.onclick = () => { SEL.giro = Number(b.dataset.v); if (C) pintarCalib(C); });
$('btnRecta').onclick = () => { $('inRecta').value = ''; calib('ensayo_recta', {distancia: SEL.recta}); };
$('btnGiro').onclick = () => { $('inGiro').value = ''; calib('ensayo_giro', {angulo: SEL.giro}); };
$('btnCancelarEnsayo').onclick = () => calib('ensayo_cancelar');
for (const id of ['inRecta', 'inGiro']) $(id).addEventListener('input', () => { if (C) pintarCalib(C); });
$('btnAplicarRecta').onclick = () => calib('ensayo_aplicar', {real: parseFloat($('inRecta').value) / 100});
$('btnAplicarGiro').onclick = () => calib('ensayo_aplicar', {real: parseFloat($('inGiro').value)});
$('btnCamRecargar').onclick = () => calib('camara_recargar');
$('btnCaptura').onclick = () => {
  const cp = C && C.camara && C.camara.captura;
  if (cp && cp.estado === 'capturando') calib('camara_captura', {activa: false});
  else calib('camara_captura', {activa: true, columnas: Number($('inCol').value), filas: Number($('inFil').value), cuadro_mm: Number($('inMm').value)});
};
$('btnCalcular').onclick = () => calib('camara_calcular');
$('btnMedirTag').onclick = () => calib('medir_tag', {n: 40});
$('btnMontMedir').onclick = () => calib('montaje_medir', {n: 60});
$('btnMontGuardar').onclick = () => calib('montaje_guardar');
$('btnDocks').onclick = () => accion('recargar_docks');
mantener($('btnEscReset'), 900, () => calib('escalas_reset'));
$('btnEscBase').onclick = () => calib('escalas_guardar_base');
$('btnEscUsar').onclick = () => {
  const s = C && C.sugerencia_escalas; if (!s) return;
  $('inR').value = s.r.toFixed(5); $('inB').value = s.b.toFixed(5); sucio = {inR: true, inB: true}; resetEsc = true;
  pintarCalib(C); toast('Valores puestos en Odometría: revisa y pulsa «Guardar y aplicar en vivo»', '');
};
setInterval(refrescarCalib, 500);

// ------------------------------------------------------------------ refresco
async function refrescar() {
  const ctl = new AbortController(); const tm = setTimeout(() => ctl.abort(), 1500);
  try {
    const r = await fetch('/api/estado', {cache: 'no-store', signal: ctl.signal});
    const e = await r.json(); fallos = 0;
    $('puntoConexion').classList.remove('mal'); $('enVivo').classList.remove('mal'); txt('enVivo', 'EN VIVO');
    pintar(e);
  } catch (err) {
    if (++fallos > 3) {
      $('puntoConexion').classList.add('mal'); $('enVivo').classList.add('mal'); txt('enVivo', 'SIN CONEXIÓN');
      const al = $('alerta'); al.className = 'rojo'; document.body.classList.add('con-alerta');
      txt('alertaTxt', '⚠ Sin conexión con el Roscar (' + (location.host || '10.42.0.1:8080') + '): revisen el WiFi; el carrito sigue con su vigilante');
      $('alertaB1').classList.add('oculto'); $('alertaB2').classList.add('oculto');
    }
  } finally { clearTimeout(tm); }
}
new ResizeObserver(() => { firmaMapa = ''; if (E && tab === 'carrera') pintarMapa(E); }).observe($('mapa'));
ponerTab(location.hash === '#calibracion' ? 'calib' : 'carrera');
setInterval(refrescar, 250); refrescar();
</script>
</body>
</html>
"""
