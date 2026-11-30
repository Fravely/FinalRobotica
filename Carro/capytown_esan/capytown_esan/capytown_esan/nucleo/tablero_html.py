"""Página del Tablero de Pits. Una sola página, sin dependencias externas (no hay internet
en la red de la carrera): HTML, CSS y JavaScript en este archivo."""

PAGINA = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tablero de Pits · CapyTown</title>
<style>
:root{--fondo:#0f1115;--panel:#181b22;--borde:#2a2f3a;--texto:#e8eaf0;--suave:#8b93a7;
--verde:#1fbf5f;--amarillo:#f2c230;--rojo:#e5383b;--morado:#a35cff;--azul:#3d8bfd;--gris:#555c6b}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--texto);font:14px/1.35 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;align-items:center;gap:18px;padding:10px 16px;background:#0b0c10;border-bottom:1px solid var(--borde);position:sticky;top:0;z-index:5;flex-wrap:wrap}
.marca{font-weight:700;font-size:16px;letter-spacing:.3px}
.marca small{color:var(--suave);font-weight:500}
.dato{display:flex;flex-direction:column;align-items:flex-start;min-width:90px}
.dato .et{font-size:11px;color:var(--suave);text-transform:uppercase;letter-spacing:.8px}
.dato .va{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
#bandera{padding:6px 14px;border-radius:6px;font-weight:800;letter-spacing:1px;font-size:15px;min-width:150px;text-align:center}
.b-verde{background:var(--verde);color:#04120a}.b-amarilla{background:var(--amarilla,var(--amarillo));color:#1d1600}
.b-roja{background:var(--rojo);color:#fff}.b-espera{background:var(--gris);color:#fff}
.b-cuadros{color:#000;background-color:#fff;background-image:linear-gradient(45deg,#000 25%,transparent 25%,transparent 75%,#000 75%),linear-gradient(45deg,#000 25%,transparent 25%,transparent 75%,#000 75%);background-size:16px 16px;background-position:0 0,8px 8px;text-shadow:0 0 4px #fff,0 0 2px #fff}
#estop{margin-left:auto;background:var(--rojo);color:#fff;border:3px solid #ff8a8c;border-radius:50%;width:84px;height:84px;font-weight:900;font-size:15px;cursor:pointer;box-shadow:0 0 0 4px #000 inset}
#estop.activo{animation:parpadeo 1s infinite}
@keyframes parpadeo{50%{filter:brightness(1.6)}}
main{display:grid;grid-template-columns:repeat(12,1fr);gap:12px;padding:12px}
.panel{background:var(--panel);border:1px solid var(--borde);border-radius:8px;padding:12px;min-width:0}
.panel h2{margin:0 0 10px;font-size:12px;text-transform:uppercase;letter-spacing:1px;color:var(--suave)}
.c4{grid-column:span 4}.c5{grid-column:span 5}.c3{grid-column:span 3}.c7{grid-column:span 7}.c8{grid-column:span 8}.c12{grid-column:span 12}
@media(max-width:1100px){.c3,.c4,.c5,.c7,.c8{grid-column:span 12}}
button{font:inherit;border-radius:6px;border:1px solid var(--borde);background:#232836;color:var(--texto);padding:8px 10px;cursor:pointer}
button:hover:not(:disabled){filter:brightness(1.2)}
button:disabled{opacity:.4;cursor:not-allowed}
.botones{display:grid;grid-template-columns:1fr 1fr;gap:8px}
#iniciar{grid-column:span 2;background:var(--verde);color:#04120a;font-weight:800;font-size:18px;padding:12px}
.aviso{font-size:12px;color:var(--suave);margin-top:8px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:5px 6px;border-bottom:1px solid var(--borde);text-align:right}
th:first-child,td:first-child{text-align:left}
th{font-size:11px;color:var(--suave);font-weight:600;text-transform:uppercase}
.morado{color:var(--morado);font-weight:700}.verde{color:var(--verde);font-weight:700}.amarillo{color:var(--amarillo)}
.crono-grande{display:flex;gap:22px;flex-wrap:wrap;margin-bottom:10px}
.est{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.est .tarjeta{border:1px solid var(--borde);border-radius:6px;padding:8px;background:#11141a}
.est .nom{font-weight:800;font-size:16px}
.est .estado{display:inline-block;margin:4px 0;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:700;background:var(--gris)}
.e-libre{background:#2b3a2f!important;color:#8fe3a9}.e-acoplando{background:var(--azul)!important}
.e-intercambiando{background:var(--morado)!important}.e-reintento{background:var(--amarillo)!important;color:#1d1600}
.e-falla{background:var(--rojo)!important}.e-offline{background:#000!important;color:#aaa}
.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 12px}
.kv div:nth-child(odd){color:var(--suave)}
.pieza{display:inline-block;width:22px;height:22px;border-radius:4px;vertical-align:middle;border:1px solid #000;margin-right:6px}
#video{width:100%;aspect-ratio:4/3;background:#000;border-radius:6px;display:flex;align-items:center;justify-content:center;color:var(--suave);overflow:hidden}
#video img{width:100%;height:100%;object-fit:contain}
#contador{font-size:64px;font-weight:900;line-height:1;text-align:center;margin:4px 0 10px}
.lista{max-height:260px;overflow:auto;font-size:13px}
.lista div{padding:4px 2px;border-bottom:1px solid var(--borde)}
.lista .aviso{color:var(--amarillo);font-size:13px}.lista .error{color:#ff7b7d}
#falla{display:none;grid-column:span 12;background:#3a1416;border:1px solid var(--rojo);color:#ffd1d2;padding:10px 14px;border-radius:8px;font-weight:600}
#cuenta{position:fixed;inset:0;display:none;align-items:center;justify-content:center;font-size:220px;font-weight:900;background:rgba(0,0,0,.6);z-index:10}
.tele{display:grid;grid-template-columns:repeat(3,56px);gap:6px;justify-content:center;margin-top:8px}
.tele button{height:48px;font-size:20px}
.oculto{display:none}
svg{width:100%;height:90px;background:#11141a;border-radius:6px}
#mensaje{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);background:#232836;border:1px solid var(--borde);padding:8px 14px;border-radius:6px;display:none;z-index:11}
</style>
</head>
<body>
<header>
  <div class="marca">CapyTown <small id="eq">eq--</small><br><small id="modo">—</small></div>
  <div id="bandera" class="b-espera">ESPERA</div>
  <div class="dato"><span class="et">Cronómetro</span><span class="va" id="crono">00:00.0</span></div>
  <div class="dato"><span class="et">Vuelta</span><span class="va" id="vuelta">0/4</span></div>
  <div class="dato"><span class="et">Intervenciones</span><span class="va" id="nint">0</span></div>
  <div class="dato"><span class="et">Estado</span><span class="va" style="font-size:18px" id="estado">—</span></div>
  <div class="dato"><span class="et">Turno</span><span class="va" style="font-size:18px" id="turno">—</span></div>
  <button id="estop" title="Detiene /cmd_vel (tecla Esc)">E-STOP</button>
</header>
<main>
  <div id="falla"></div>

  <section class="panel c3">
    <h2>Control</h2>
    <div class="botones">
      <button id="iniciar" disabled>Iniciar</button>
      <button data-acc="reset" data-int="1">Reset carrito</button>
      <button data-acc="reiniciar_vuelta" data-int="1">Reiniciar vuelta</button>
      <button data-acc="reintentar_estacion" data-int="1" id="resetE">Reset E-</button>
      <button data-acc="saltar_estacion" data-int="1">Saltar estación</button>
      <button id="liberar" data-acc="liberar_estop" data-int="1">Liberar E-STOP</button>
      <button id="btele" data-int="1">Tomar control</button>
      <button data-acc="declarar" data-int="1" data-extra='{"subtipo":"fisica"}'>Declarar toque</button>
      <button data-acc="declarar" data-int="1" data-extra='{"subtipo":"software"}'>Declarar software</button>
    </div>
    <div id="pad" class="oculto">
      <div class="tele"><span></span><button data-tv="1,0">▲</button><span></span>
      <button data-tv="0,1">◀</button><button data-tv="0,0">■</button><button data-tv="0,-1">▶</button>
      <span></span><button data-tv="-1,0">▼</button><span></span></div>
      <div class="aviso">Teclas W A S D o flechas mientras tengas el control.</div>
    </div>
    <div class="aviso" id="avisoIniciar"></div>
    <div class="aviso">Toda acción después de «Iniciar», salvo mirar, cuenta como intervención. Esc = E-STOP.</div>
  </section>

  <section class="panel c5">
    <h2>Cronometraje</h2>
    <div class="crono-grande">
      <div class="dato"><span class="et">Última</span><span class="va" id="ultima">—</span></div>
      <div class="dato"><span class="et">Mejor</span><span class="va" id="mejor">—</span></div>
      <div class="dato"><span class="et">Delta</span><span class="va" id="delta">—</span></div>
      <div class="dato"><span class="et">Sector</span><span class="va" id="sector">—</span></div>
    </div>
    <table><thead><tr><th>V</th><th>S1 E1→E2</th><th>S2 E2→E3</th><th>S3 E3→E4</th><th>S4 E4→E1</th><th>Total</th><th></th></tr></thead>
    <tbody id="sectores"></tbody></table>
    <div class="aviso">Morado: mejor de la tanda · verde: mejor que la vuelta anterior · amarillo: más lento.</div>
  </section>

  <section class="panel c4">
    <h2>Estaciones</h2>
    <div class="est" id="estaciones"></div>
  </section>

  <section class="panel c4">
    <h2>Carrito</h2>
    <div id="video">sin video</div>
    <div class="kv" style="margin-top:10px">
      <div>Pieza a bordo</div><div id="pieza">—</div>
      <div>Escala distancia</div><div id="cd">—</div>
      <div>Escala giro</div><div id="ca">—</div>
      <div>v · ω</div><div id="vw">—</div>
      <div>Batería</div><div id="bat">—</div>
      <div>Latencia</div><div id="lat">—</div>
      <div>Pose (map)</div><div id="pose">—</div>
      <div>Tag visto</div><div id="tag">—</div>
      <div>Sistema</div><div id="sistema">—</div>
    </div>
    <svg id="grafico" viewBox="0 0 300 90" preserveAspectRatio="none"></svg>
    <div class="aviso">Escalas por pit: <span style="color:#3d8bfd">distancia</span> y <span style="color:#f2c230">giro</span>.</div>
  </section>

  <section class="panel c4">
    <h2>Intervenciones</h2>
    <div id="contador">0</div>
    <div class="lista" id="bitacora"></div>
  </section>

  <section class="panel c4">
    <h2>Eventos</h2>
    <div class="lista" id="eventos"></div>
  </section>
</main>
<div id="cuenta"></div>
<div id="mensaje"></div>
<script>
const $ = s => document.querySelector(s);
const COLOR_PIEZA = {A:'#e5383b', B:'#1fbf5f', C:'#3d8bfd'};
let E = null, tele = false, teclas = {}, ultimoVideo = null;

function mmss(t){ if(t==null) return '—'; const m=Math.floor(t/60), s=t-60*m; return String(m).padStart(2,'0')+':'+s.toFixed(1).padStart(4,'0'); }
function f(x,d=1,u=''){ return (x==null||x==='')?'—':(Number(x).toFixed(d)+u); }
function hora(t){ const d=new Date(t*1000); return d.toTimeString().slice(0,8); }
function aviso(txt){ const m=$('#mensaje'); m.textContent=txt; m.style.display='block'; clearTimeout(m._t); m._t=setTimeout(()=>m.style.display='none',2500); }

async function accion(nombre, extra={}, cuenta=false){
  if(cuenta && E && E.estado!=='ESPERA' && E.estado!=='FIN' && nombre!=='estop'){
    if(!confirm('Esto cuenta como intervención. ¿Seguir?')) return;
  }
  try{
    const r = await fetch('/api/accion',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({accion:nombre},extra))});
    const j = await r.json(); aviso(j.mensaje||'');
  }catch(e){ aviso('sin conexión con el carrito'); }
}

$('#estop').onclick = () => accion('estop');
$('#iniciar').onclick = () => accion('iniciar');
document.querySelectorAll('button[data-acc]').forEach(b => b.onclick = () => accion(b.dataset.acc, b.dataset.extra?JSON.parse(b.dataset.extra):{}, !!b.dataset.int));
$('#btele').onclick = () => accion(tele?'teleop_soltar':'teleop_tomar', {}, true);

async function enviarTele(v,w){ try{ await fetch('/api/teleop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({v,w})}); }catch(e){} }
document.querySelectorAll('button[data-tv]').forEach(b=>{
  const [a,g]=b.dataset.tv.split(',').map(Number);
  const ir=()=>{ teclas={btn:[a,g]}; }, parar=()=>{ teclas={}; enviarTele(0,0); };
  b.onmousedown=ir; b.ontouchstart=e=>{e.preventDefault();ir();}; b.onmouseup=parar; b.onmouseleave=parar; b.ontouchend=parar;
});
const MAPA={w:[1,0],arrowup:[1,0],s:[-1,0],arrowdown:[-1,0],a:[0,1],arrowleft:[0,1],d:[0,-1],arrowright:[0,-1]};
document.addEventListener('keydown',e=>{
  const k=e.key.toLowerCase();
  if(k==='escape'){ accion('estop'); return; }
  if(tele && MAPA[k]){ teclas[k]=MAPA[k]; e.preventDefault(); }
});
document.addEventListener('keyup',e=>{ const k=e.key.toLowerCase(); if(MAPA[k]){ delete teclas[k]; if(tele && !Object.keys(teclas).length) enviarTele(0,0);} });
setInterval(()=>{ if(!tele) return; let a=0,g=0; Object.values(teclas).forEach(([x,y])=>{a+=x;g+=y;}); if(a||g) enviarTele(0.10*Math.sign(a), 0.5*Math.sign(g)); },100);

function pintar(e){
  E = e;
  $('#eq').textContent = 'eq'+String(e.equipo).padStart(2,'0');
  $('#modo').textContent = e.modo+' · '+e.estrategia;
  const b=$('#bandera'); b.className='b-'+e.bandera; b.textContent={verde:'BANDERA VERDE',amarilla:'BANDERA AMARILLA',roja:'BANDERA ROJA',cuadros:'CUADROS',espera:'ESPERA'}[e.bandera]||e.bandera;
  $('#crono').textContent = mmss(e.crono.tiempo);
  $('#vuelta').textContent = Math.min(e.vuelta,e.vueltas)+'/'+e.vueltas;
  $('#nint').textContent = e.intervenciones; $('#contador').textContent = e.intervenciones;
  $('#estado').textContent = e.estado + (e.sub?(' · '+e.sub):'');
  $('#turno').textContent = e.turno ? 'sí' : (e.requiere_turno ? 'NO' : 'no hace falta');
  $('#estop').classList.toggle('activo', e.pausas.estop);
  $('#liberar').disabled = !e.pausas.estop;
  const ini=$('#iniciar'); ini.disabled = !e.puede_iniciar;
  ini.textContent = e.estado==='ESPERA' ? 'Iniciar' : e.estado==='CUENTA' ? 'Cuenta regresiva…' : e.estado==='FIN' ? 'Tanda terminada' : 'En carrera';
  let av='';
  if(e.estado==='ESPERA' && !e.puede_iniciar){
    if(e.requiere_turno && !e.turno) av='«Iniciar» se habilita con el turno de Race Control.';
    else if(!e.enlace) av='Sin broker MQTT.'; else if(e.pausas.estop) av='Libera el E-STOP.'; else av='Esperando /odom.';
  }
  if(e.fase_rc) av += ' Race Control: '+e.fase_rc+'.';
  $('#avisoIniciar').textContent = av;
  $('#resetE').textContent = 'Reset E'+e.estacion;
  tele = e.teleop; $('#btele').textContent = tele?'Soltar control':'Tomar control'; $('#pad').classList.toggle('oculto',!tele);
  const fa=$('#falla');
  if(e.estado==='FALLA'){ fa.style.display='block'; fa.textContent='FALLA en E'+e.estacion+': '+e.falla; }
  else if(e.estado==='FIN'){ fa.style.display='block'; fa.style.background='#14243a'; fa.style.borderColor='#3d8bfd'; fa.textContent='Tanda terminada: '+(e.motivo_fin||''); }
  else fa.style.display='none';
  const cu=$('#cuenta'); if(e.cuenta!=null){ cu.style.display='flex'; cu.textContent=Math.ceil(e.cuenta)||'¡YA!'; } else cu.style.display='none';
  // cronometraje
  const c=e.crono; $('#ultima').textContent=mmss(c.ultima); $('#mejor').textContent=mmss(c.mejor);
  $('#delta').textContent = c.delta==null?'—':((c.delta>=0?'+':'')+c.delta.toFixed(1)+' s');
  $('#sector').textContent = e.crono.tiempo>0 ? ('S'+c.sector+' · '+c.sector_t.toFixed(1)+' s') : '—';
  $('#sectores').innerHTML = c.vueltas.map(v=>'<tr><td>'+v.vuelta+'</td>'+v.sectores.map((s,k)=>'<td class="'+(v.colores[k]||'')+'">'+f(s)+'</td>').join('')+
     '<td>'+(v.total==null?'—':mmss(v.total))+'</td><td>'+(v.total==null?'':(v.valida?'✔':'✘'))+'</td></tr>').join('');
  // estaciones
  const rol={1:'carga A',2:'A → B',3:'B → C',4:'descarga C'};
  $('#estaciones').innerHTML=[1,2,3,4].map(n=>{const s=e.estaciones[n]; const st=s.estado||'—';
    const err = s.antes_cm==null?'—':(f(s.antes_cm)+' → '+(s.despues_cm==null?'…':f(s.despues_cm))+' cm');
    return '<div class="tarjeta"><div class="nom">E'+n+'</div><div style="color:var(--suave);font-size:12px">'+rol[n]+'</div>'+
      '<span class="estado e-'+st+'">'+st+'</span><div>pit '+f(s.t_pit,1,' s')+'</div><div>'+err+'</div>'+
      (s.reintentos?('<div style="color:var(--amarillo)">'+s.reintentos+' reint.</div>'):'')+'</div>';}).join('');
  // carrito
  $('#pieza').innerHTML = e.pieza ? '<span class="pieza" style="background:'+COLOR_PIEZA[e.pieza]+'"></span>'+e.pieza : 'vacío';
  $('#cd').textContent=f(e.cd,4); $('#ca').textContent=f(e.ca,4);
  $('#vw').textContent=f(e.v,2,' m/s')+' · '+f(e.w,2,' rad/s');
  $('#bat').textContent=f(e.bateria,2,' V'); $('#lat').textContent=e.latencia_ms==null?'—':(e.latencia_ms+' ms');
  $('#pose').textContent=f(e.pose.x,3)+', '+f(e.pose.y,3)+' m · '+f(e.pose.th,1)+'°';
  $('#tag').textContent=e.tag?('E'+e.tag.dock+': '+e.tag.dx_cm+', '+e.tag.dy_cm+' cm · '+e.tag.dth_deg+'°'):'—';
  const sis=e.sistema||{}; $('#sistema').textContent=[sis.camara, sis.guardia, sis.bag, sis.mqtt].filter(Boolean).join(' · ')||'—';
  const quiere = e.video_ok ? '/video.mjpg' : null;
  if(quiere!==ultimoVideo){ ultimoVideo=quiere; $('#video').innerHTML = quiere?'<img src="'+quiere+'" alt="video">':(e.video_motivo||'sin video'); }
  // gráfico de escalas
  const h=e.escalas_historia||[]; let svg='';
  if(h.length){ const vals=h.flatMap(x=>[x.cd,x.ca]).concat([1]); let lo=Math.min(...vals), hi=Math.max(...vals); if(hi-lo<0.02){lo-=0.01;hi+=0.01;}
    const X=i=>h.length<2?150:i*300/(h.length-1), Y=v=>85-(v-lo)/(hi-lo)*80;
    svg+='<line x1="0" x2="300" y1="'+Y(1)+'" y2="'+Y(1)+'" stroke="#444" stroke-dasharray="3 3"/>';
    svg+='<polyline fill="none" stroke="#3d8bfd" stroke-width="2" points="'+h.map((x,i)=>X(i)+','+Y(x.cd)).join(' ')+'"/>';
    svg+='<polyline fill="none" stroke="#f2c230" stroke-width="2" points="'+h.map((x,i)=>X(i)+','+Y(x.ca)).join(' ')+'"/>'; }
  $('#grafico').innerHTML=svg;
  $('#bitacora').innerHTML=e.bitacora.slice().reverse().map(a=>'<div>'+hora(a.t)+' · <b>'+a.tipo+'</b> ('+a.origen+') '+a.descripcion+(a.nueva?(' · interv. '+a.episodio):' · mismo episodio')+'</div>').join('')||'<div style="color:var(--suave)">ninguna</div>';
  $('#eventos').innerHTML=e.eventos.slice().reverse().map(a=>'<div class="'+a.nivel+'">'+mmss(a.crono)+' · '+a.texto+'</div>').join('');
}

let fallos=0;
async function refrescar(){
  try{ const r=await fetch('/api/estado',{cache:'no-store'}); pintar(await r.json()); fallos=0; }
  catch(e){ if(++fallos>3){ $('#estado').textContent='SIN CONEXIÓN'; } }
}
setInterval(refrescar, 250); refrescar();
</script>
</body>
</html>
"""
