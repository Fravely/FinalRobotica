/* Panel JetCobot · GranPrix
   Pide el estado al Jetson cada 300 ms y envía las órdenes con el código de acceso.
   La selección (estación, color, acción, modo) es local hasta pulsar Automatizar o Manual. */
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const COLOR = { verde: "#2e9b4e", rojo: "#c7392f", azul: "#2c6cc0", amarillo: "#e3b21f" };
  const NOMBRE_ESTADO = {
    INACTIVO: "Listo", PREPARANDO: "Yendo a observación", ESPERANDO_CARRO: "Esperando carro",
    CARRO_EN_MOVIMIENTO: "Carro en movimiento", SIGUIENDO: "Siguiendo el cubo",
    MARGEN_SEGURIDAD: "Margen de seguridad", RECOGIENDO: "Recogiendo el cubo",
    EJECUTANDO_ACCION: "Ejecutando la acción", MANTENIENDO: "Manteniendo el cubo",
    ESPERANDO_SALIDA: "Esperando que el carro se vaya", MOVIMIENTO_MANUAL: "Movimiento manual",
    CALIBRANDO: "Calibrando la cámara", PARADO: "Parado", ERROR: "Error",
  };
  const ESPERA = ["PREPARANDO", "ESPERANDO_CARRO", "CARRO_EN_MOVIMIENTO", "SIGUIENDO", "ESPERANDO_SALIDA"];
  const ACCION = ["RECOGIENDO", "EJECUTANDO_ACCION", "MANTENIENDO", "MOVIMIENTO_MANUAL", "CALIBRANDO"];
  let LIMITES = [[-168, 168], [-135, 90], [-150, 150], [-145, 145], [-165, 165], [-180, 180]];
  const PASOS = [1, 5, 10];
  // El brazo tiene 6 articulaciones (get_angles devuelve 6). J1 es la base.
  const PARTE = ["base", "hombro", "codo", "muñeca 1", "muñeca 2", "giro"];
  const NOMBRE_POSE = {
    observacion: "Observación", carro_agarre: "Agarre en el carro",
    almacen_primero: "Almacén, primer hueco", almacen_ultimo: "Almacén, último hueco",
    reposicion_primero: "Reposición, primer cubo", reposicion_ultimo: "Reposición, último cubo",
    punto_elevado: "Punto elevado",
  };
  const DESCRIPCION_MODO = {
    seguimiento: "El brazo sigue el cubo con la cámara",
    fijo: "Mira desde una pose fija y baja a recoger",
  };

  // ------------------------------------------------------------------ código de acceso
  const params = new URLSearchParams(location.search);
  let token = params.get("t") || "";
  try {
    if (token) sessionStorage.setItem("panel_token", token);
    else token = sessionStorage.getItem("panel_token") || "";
  } catch (e) { /* sin almacenamiento: se usa solo el enlace */ }
  $("aviso-token").hidden = Boolean(token);

  let opciones = null;
  let sel = null;
  let colores = {};
  let ultimoEvento = 0;
  let estado = null;
  let temporizadorAviso = null;
  let paso = 5;                 // grados por clic en Ajuste de joints
  let satTocando = false;       // el usuario está arrastrando un deslizador de saturación
  let velTocando = false;       // el usuario mueve el deslizador: no pisarlo con el estado

  // ------------------------------------------------------------------ utilidades
  function aviso(texto, mal) {
    const caja = $("aviso");
    caja.textContent = texto;
    caja.className = "aviso" + (mal ? " mal" : "");
    caja.hidden = false;
    clearTimeout(temporizadorAviso);
    temporizadorAviso = setTimeout(() => { caja.hidden = true; }, mal ? 6000 : 2500);
  }

  async function orden(ruta, datos, silencio) {
    if (!token) {
      aviso("Falta el código de acceso: abra el enlace que muestra la terminal.", true);
      return { ok: false };
    }
    try {
      const r = await fetch("/api/" + ruta, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Token": token },
        body: JSON.stringify(datos || {}),
      });
      const j = await r.json();
      if (!j.ok || !silencio) aviso(capital(j.mensaje || (j.ok ? "Hecho" : "Error")), !j.ok);
      return j;
    } catch (e) {
      aviso("No hay conexión con el Jetson.", true);
      return { ok: false };
    }
  }

  function capital(t) { return t ? t.charAt(0).toUpperCase() + t.slice(1) : t; }
  function fijo(v, d) { return v === null || v === undefined ? "—" : Number(v).toFixed(d); }
  function hora(t) { return new Date(t * 1000).toLocaleTimeString("es-PE", { hour12: false }); }

  function tecla(texto, clase) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tecla" + (clase ? " " + clase : "");
    if (texto) b.textContent = texto;
    return b;
  }

  function radio(contenedor, valor, actual) {
    for (const b of contenedor.querySelectorAll("[data-valor]")) {
      b.setAttribute("aria-checked", String(b.dataset.valor === String(valor)));
    }
  }

  function muestra(color) {
    const s = document.createElement("span");
    s.className = "muestra";
    s.style.background = COLOR[color] || "#888";
    return s;
  }

  // ------------------------------------------------------------------ construcción
  function construir() {
    const est = $("estaciones");
    est.innerHTML = "";
    for (const n of ["1", "2", "3", "4"]) {
      const b = tecla("", "");
      b.setAttribute("role", "radio");
      b.dataset.valor = n;
      b.innerHTML = "<span>Id" + n + "</span><small></small>";
      b.addEventListener("click", () => elegirEstacion(Number(n)));
      est.appendChild(b);
    }
    const col = $("colores");
    col.innerHTML = "";
    for (const c of opciones.colores) {
      const b = tecla("", "");
      b.setAttribute("role", "radio");
      b.dataset.valor = c;
      b.appendChild(muestra(c));
      b.appendChild(document.createTextNode(capital(c)));
      b.addEventListener("click", () => elegirColor(c));
      col.appendChild(b);
    }
    const acc = $("acciones");
    acc.innerHTML = "";
    for (const [clave, texto] of Object.entries(opciones.acciones)) {
      const b = tecla(texto, "");
      b.setAttribute("role", "radio");
      b.dataset.valor = clave;
      b.addEventListener("click", () => { sel.accion = clave; pintarSeleccion(); });
      acc.appendChild(b);
    }
    const mod = $("modos");
    mod.innerHTML = "";
    for (const clave of ["seguimiento", "fijo"]) {
      const b = tecla("", "");
      b.setAttribute("role", "radio");
      b.dataset.valor = clave;
      b.innerHTML = (clave === "fijo" ? "Fijo (industrial)" : "Seguimiento") +
        "<small>" + DESCRIPCION_MODO[clave] + "</small>";
      b.addEventListener("click", () => { sel.modo = clave; pintarSeleccion(); });
      mod.appendChild(b);
    }
    const poses = $("poses");
    poses.innerHTML = "";
    for (const [nombre, texto] of Object.entries(opciones.poses)) {
      const li = document.createElement("li");
      li.innerHTML = '<div class="linea"><b></b><span class="marca-pose pendiente">pendiente</span></div>' +
        '<p class="desc"></p>';
      li.querySelector("b").textContent = NOMBRE_POSE[nombre] || nombre;
      li.querySelector(".desc").textContent = texto;
      li.dataset.pose = nombre;
      const guardar = tecla("Guardar aquí");
      guardar.addEventListener("click", () => orden("guardar_pose", { nombre }));
      const ir = tecla("Ir");
      ir.addEventListener("click", () => orden("ir_pose", { nombre }));
      li.querySelector(".linea").append(guardar, ir);
      poses.appendChild(li);
    }
    const ref = $("sel-ref");
    ref.innerHTML = "";
    for (const nombre of opciones.referencias) {
      const o = document.createElement("option");
      o.value = nombre;
      o.textContent = nombre.replace(/_/g, " ");
      ref.appendChild(o);
    }
    const barras = $("barras");
    barras.innerHTML = "";
    const filas = ["J1", "J2", "J3", "J4", "J5", "J6", "Pinza"];
    filas.forEach((n, i) => {
      const li = document.createElement("li");
      li.innerHTML = "<b>" + n + "</b><div class='pista'><i class='cero'></i><i class='llena" +
        (i === 6 ? " pinza" : "") + "'></i></div><span class='valor'>—</span>";
      barras.appendChild(li);
    });

    // Ajuste de joints: paso y una fila por articulación
    if (Array.isArray(opciones.limites) && opciones.limites.length === 6) LIMITES = opciones.limites;
    const pasos = $("pasos");
    pasos.innerHTML = "";
    for (const v of PASOS) {
      const b = tecla(v + "°", "");
      b.setAttribute("role", "radio");
      b.dataset.valor = String(v);
      b.addEventListener("click", () => { paso = v; radio(pasos, v); });
      pasos.appendChild(b);
    }
    radio(pasos, paso);
    const aj = $("ajuste-joints");
    aj.innerHTML = "";
    for (let i = 0; i < 6; i++) {
      const n = i + 1;
      const [lo, hi] = LIMITES[i];
      const li = document.createElement("li");
      const nombre = document.createElement("b");
      nombre.textContent = "J" + n;
      const parte = document.createElement("small");
      parte.textContent = PARTE[i];          // siempre visible: J1 es la base
      nombre.appendChild(parte);
      const menos = tecla("−", "");
      menos.setAttribute("aria-label", "J" + n + " menos un paso");
      const campo = document.createElement("input");
      campo.type = "number";
      campo.step = "0.1";
      campo.min = String(lo);
      campo.max = String(hi);
      campo.id = "aj" + i;
      campo.setAttribute("aria-label", "Ángulo de J" + n + " en grados");
      const mas = tecla("+", "");
      mas.setAttribute("aria-label", "J" + n + " más un paso");
      const ir = tecla("Ir", "ir");
      ir.setAttribute("aria-label", "Mover J" + n + " al ángulo escrito");
      const rango = document.createElement("small");
      rango.textContent = lo + "° a " + hi + "°";
      campo.addEventListener("input", () => campo.classList.add("editado"));
      campo.addEventListener("keydown", (ev) => { if (ev.key === "Enter") irJoint(i); });
      menos.addEventListener("click", () => pasoJoint(i, -1));
      mas.addEventListener("click", () => pasoJoint(i, 1));
      ir.addEventListener("click", () => irJoint(i));
      li.append(nombre, menos, campo, mas, ir, rango);
      aj.appendChild(li);
    }
  }

  function campoJoint(i) { return $("aj" + i); }

  function soltarCampos() {
    for (let i = 0; i < 6; i++) campoJoint(i).classList.remove("editado");
  }

  function pasoJoint(i, signo) {
    campoJoint(i).classList.remove("editado");
    orden("mover_joint", { joint: i + 1, delta: signo * paso }, true);
  }

  function irJoint(i) {
    const campo = campoJoint(i);
    const v = Number(campo.value);
    const [lo, hi] = LIMITES[i];
    if (campo.value === "" || !Number.isFinite(v) || v < lo || v > hi) {
      aviso("J" + (i + 1) + " debe estar entre " + lo + "° y " + hi + "°.", true);
      return;
    }
    campo.classList.remove("editado");
    orden("mover_joint", { joint: i + 1, angulo: v });
  }

  // velocidad que resulta para cada movimiento (igual que brazo.py)
  function escalar(v, general, base, max) {
    return Math.max(1, Math.min(Math.round(v * general / base), max));
  }

  function pintarVelocidad(general) {
    const vel = estado && estado.velocidad;
    if (!vel) return;
    $("vel-valor").textContent = String(general);
    const pct = Math.round((general / vel.base) * 100);
    $("vel-detalle").textContent = "Movimientos " + escalar(vel.base, general, vel.base, vel.max) +
      " · bajadas " + escalar(vel.aproximacion_base, general, vel.base, vel.max) +
      " · seguimiento " + escalar(vel.seguimiento_base, general, vel.base, vel.max) +
      " (" + pct + " % de lo normal). La pinza no cambia.";
    for (const b of document.querySelectorAll(".vel-atajos [data-vel]")) {
      b.setAttribute("aria-pressed", String(Number(b.dataset.vel) === general));
    }
  }

  function elegirEstacion(n) {
    sel.estacion = n;
    sel.color = colores[String(n)] || sel.color;
    pintarSeleccion();
    orden("vista", { color: sel.color }, true);
  }

  function elegirColor(c) {
    sel.color = c;
    colores[String(sel.estacion)] = c;
    pintarSeleccion();
    orden("vista", { color: c }, true);
  }

  function pintarSeleccion() {
    const activo = estado && (estado.maquina.automatico || estado.maquina.una_vez) &&
      estado.maquina.seleccion_activa;
    const s = activo ? estado.maquina.seleccion_activa : sel;
    const mapa = activo ? s.colores : colores;
    for (const b of $("estaciones").querySelectorAll("[data-valor]")) {
      const c = mapa[b.dataset.valor];
      const small = b.querySelector("small");
      small.innerHTML = "";
      small.appendChild(muestra(c));
      small.appendChild(document.createTextNode(c));
    }
    radio($("estaciones"), s.estacion);
    radio($("colores"), s.color);
    radio($("acciones"), s.accion);
    radio($("modos"), s.modo);
    for (const id of ["estaciones", "colores", "acciones", "modos"]) {
      for (const b of $(id).querySelectorAll("button")) b.disabled = Boolean(activo);
    }
    $("nombre-estacion").textContent = "estación " + s.estacion;
  }

  // ------------------------------------------------------------------ pintar estado
  function pintar(e) {
    estado = e;
    const m = e.maquina;
    if (!sel) {
      sel = { estacion: e.seleccion.estacion, color: e.seleccion.color,
              accion: e.seleccion.accion, modo: e.seleccion.modo };
      colores = Object.assign({}, e.seleccion.colores);
    }
    pintarSeleccion();

    // indicadores
    const ib = $("ind-brazo");
    ib.className = "indicador " + (e.brazo.conectado ? "bien" : "mal");
    ib.querySelector("em").textContent = e.brazo.conectado
      ? (e.brazo.torque ? "conectado" : "torque suelto") : "desconectado";
    ib.title = e.brazo.error || "";
    const ic = $("ind-camara");
    ic.className = "indicador " + (e.camara.conectada ? "bien" : "mal");
    ic.querySelector("em").textContent = e.camara.conectada ? fijo(e.camara.fps, 0) + " fps" : "sin imagen";
    ic.title = e.camara.error || "";
    $("ind-simulado").hidden = !e.simulado;
    $("pie-color").textContent = "Detectando " + e.camara.color +
      (e.calibracion.lista ? "" : "  (cámara sin calibrar)");
    $("pie-fps").textContent = e.camara.error || (e.camara.conectada ? "visión " + fijo(e.camara.vision_ms, 0) + " ms" : "");

    // coordenadas y joints
    const c = e.brazo.coords;
    $("x").textContent = c ? fijo(c[0], 1) : "—";
    $("y").textContent = c ? fijo(c[1], 1) : "—";
    $("z").textContent = c ? fijo(c[2], 1) : "—";
    $("rx").textContent = c ? fijo(c[3], 1) : "—";
    $("ry").textContent = c ? fijo(c[4], 1) : "—";
    $("rz").textContent = c ? fijo(c[5], 1) : "—";
    $("edad").textContent = !e.brazo.conectado ? (e.brazo.error || "Brazo desconectado")
      : (e.brazo.edad_s !== null && e.brazo.edad_s > 1.5 ? "Lectura de hace " + fijo(e.brazo.edad_s, 1) + " s" : "");
    const filas = $("barras").children;
    const ang = e.brazo.angulos;
    for (let i = 0; i < 7; i++) {
      const v = i < 6 ? (ang ? ang[i] : null) : e.brazo.pinza;
      const [lo, hi] = i < 6 ? LIMITES[i] : [0, 100];
      const pos = (x) => ((x - lo) / (hi - lo)) * 100;
      const base = i < 6 ? pos(0) : 0;
      const fila = filas[i];
      fila.querySelector(".cero").style.left = base + "%";
      const llena = fila.querySelector(".llena");
      if (v === null || v === undefined) {
        llena.style.width = "0";
        fila.querySelector(".valor").textContent = "—";
      } else {
        const p = Math.max(0, Math.min(100, pos(v)));
        llena.style.left = Math.min(base, p) + "%";
        llena.style.width = Math.abs(p - base) + "%";
        fila.querySelector(".valor").textContent = i < 6 ? fijo(v, 1) + "°" : String(v);
      }
    }

    // ajuste de joints: los campos siguen la lectura salvo que el usuario esté escribiendo
    for (let i = 0; i < 6; i++) {
      const campo = campoJoint(i);
      if (document.activeElement !== campo && !campo.classList.contains("editado")) {
        campo.value = ang ? Number(ang[i]).toFixed(1) : "";
      }
    }

    // saturación
    const re = e.realce;
    if (re && !satTocando) {
      const g = re.gamma_saturacion === undefined ? 1 : re.gamma_saturacion;
      const k = re.ganancia_saturacion === undefined ? 1 : re.ganancia_saturacion;
      $("sat-gamma").value = String(g);
      $("sat-ganancia").value = String(k);
      $("sat-valor").textContent = "gamma " + Number(g).toFixed(1) +
        " · ganancia " + Number(k).toFixed(1);
    }

    // velocidad
    const vel = e.velocidad;
    if (vel) {
      const deslizador = $("vel");
      deslizador.max = String(vel.max);
      if (!velTocando) {
        deslizador.value = String(vel.general);
        pintarVelocidad(vel.general);
      }
    }

    // estado de la máquina
    const caja = document.querySelector(".estado");
    let clase = "pantalla estado";
    if (["PARADO", "ERROR"].includes(m.estado)) clase += " falla";
    else if (m.estado === "MARGEN_SEGURIDAD") clase += " margen-activo";
    else if (ACCION.includes(m.estado)) clase += " accion";
    else if (ESPERA.includes(m.estado)) clase += " espera";
    caja.className = clase;
    $("estado-nombre").textContent = (NOMBRE_ESTADO[m.estado] || m.estado) +
      (m.automatico ? "  (automático)" : m.una_vez ? "  (manual)" : "");
    $("estado-detalle").textContent = m.estado === "ERROR" && m.error ? m.error
      : (m.detalle ? capital(m.detalle) + ". " : "") + m.descripcion;
    const margen = $("margen");
    if (m.margen_restante !== null) {
      margen.hidden = false;
      const frac = 1 - m.margen_restante / (m.margen_total || 2);
      $("margen-relleno").style.width = Math.max(0, Math.min(1, frac)) * 100 + "%";
      $("margen-texto").textContent = fijo(m.margen_restante, 1) + " s";
    } else {
      margen.hidden = true;
    }
    const faltan = $("faltan");
    faltan.innerHTML = "";
    if (!m.ocupado && m.estado === "INACTIVO") {
      for (const f of e.faltantes) {
        const li = document.createElement("li");
        li.textContent = capital(f);
        faltan.appendChild(li);
      }
    }
    $("btn-liberar").hidden = !m.esperando_liberar;

    // botones
    const bloqueado = ["PARADO", "ERROR"].includes(m.estado) || e.brazo.detenido;
    const auto = $("btn-auto");
    auto.textContent = m.automatico ? "Detener automático" : "Automatizar";
    auto.classList.toggle("activo", m.automatico);
    auto.disabled = bloqueado || (m.ocupado && !m.automatico);
    $("btn-manual").disabled = bloqueado || m.ocupado;
    $("btn-rearmar").hidden = !bloqueado;
    for (const b of document.querySelectorAll("#calibracion button, #btn-vaciar, #btn-reponer")) {
      b.disabled = m.ocupado || (bloqueado && b.id !== "btn-reconectar");
    }
    const sinMover = m.ocupado || bloqueado || !e.brazo.conectado || !e.brazo.torque;
    for (const b of document.querySelectorAll("#ajuste button")) b.disabled = sinMover;
    for (const b of $("pasos").querySelectorAll("button")) b.disabled = false;
    $("btn-copiar").disabled = false;

    // stock
    const st = e.stock;
    const cuerpo = $("stock-filas");
    cuerpo.innerHTML = "";
    const actual = String((m.seleccion_activa || sel).estacion);
    const mapa = (m.seleccion_activa || {}).colores || colores;
    for (const n of ["1", "2", "3", "4"]) {
      const tr = document.createElement("tr");
      if (n === actual) tr.className = "actual";
      const nombre = document.createElement("td");
      nombre.className = "nombre";
      nombre.append(muestra(mapa[n]), document.createTextNode(" Id" + n + " " + mapa[n]));
      const huecos = document.createElement("td");
      const fila = document.createElement("div");
      fila.className = "huecos";
      for (let i = 0; i < st.capacidad; i++) {
        const h = document.createElement("i");
        if (i < st.estaciones[n]) { h.className = "lleno"; h.style.background = COLOR[mapa[n]]; }
        fila.appendChild(h);
      }
      huecos.appendChild(fila);
      const cuenta = document.createElement("td");
      cuenta.className = "cuenta";
      cuenta.textContent = st.estaciones[n] + "/" + st.capacidad;
      tr.append(nombre, huecos, cuenta);
      cuerpo.appendChild(tr);
    }
    $("reposicion").textContent = "Fila de reposición: " + st.reposicion_restantes + " de " +
      st.reposicion_total + " cubos " + st.color_reposicion;

    // calibración
    for (const li of $("poses").children) {
      const hecha = e.poses[li.dataset.pose];
      const marca = li.querySelector(".marca-pose");
      marca.textContent = hecha ? "guardada" : "pendiente";
      marca.className = "marca-pose " + (hecha ? "hecha" : "pendiente");
    }
    $("cal-estado").textContent = e.calibracion.lista
      ? "calibrada (" + (e.calibracion.fecha || "") + ")" : "sin calibrar: el modo fijo recoge en el punto enseñado, sin corrección";
    const roi = e.roi;
    for (let i = 0; i < 4; i++) {
      const campo = $("roi" + i);
      if (document.activeElement !== campo) campo.value = Math.round(roi[i] * 100);
    }

    // registro
    const lista = $("eventos");
    const alFinal = lista.scrollTop + lista.clientHeight >= lista.scrollHeight - 8;
    for (const ev of e.eventos) {
      if (ev.n <= ultimoEvento) continue;
      ultimoEvento = ev.n;
      const li = document.createElement("li");
      li.className = "nivel-" + ev.nivel;
      const t = document.createElement("time");
      t.textContent = hora(ev.t);
      const s = document.createElement("span");
      s.textContent = ev.texto;
      li.append(t, s);
      lista.appendChild(li);
    }
    while (lista.children.length > 200) lista.removeChild(lista.firstChild);
    if (alFinal) lista.scrollTop = lista.scrollHeight;
  }

  async function sondear() {
    try {
      const r = await fetch("/api/estado?desde=" + ultimoEvento, { cache: "no-store" });
      pintar(await r.json());
      setTimeout(sondear, 300);
    } catch (e) {
      $("estado-nombre").textContent = "Sin conexión con el Jetson";
      $("estado-detalle").textContent = "Revise que panel.py siga abierto en la terminal.";
      setTimeout(sondear, 1000);
    }
  }

  // ------------------------------------------------------------------ botones
  function seleccionCompleta() {
    return { estacion: sel.estacion, color: sel.color, accion: sel.accion, modo: sel.modo };
  }

  $("btn-parar").addEventListener("click", () => orden("parar"));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { ev.preventDefault(); orden("parar"); }
  });
  $("btn-rearmar").addEventListener("click", () => orden("rearmar"));
  $("btn-auto").addEventListener("click", () => {
    if (estado && estado.maquina.automatico) orden("automatizar", { activar: false });
    else orden("automatizar", Object.assign({ activar: true }, seleccionCompleta()));
  });
  $("btn-manual").addEventListener("click", () => orden("manual", seleccionCompleta()));
  $("btn-liberar").addEventListener("click", () => orden("liberar"));
  $("btn-vaciar").addEventListener("click", () => {
    const n = sel.estacion;
    if (confirm("¿Vaciar el almacén de la estación " + n + "? Su stock vuelve a 0. Retire antes los cubos."))
      orden("stock", { accion: "vaciar", estacion: n });
  });
  $("btn-reponer").addEventListener("click", () => {
    if (confirm("¿La fila de reposición está completa otra vez?")) orden("stock", { accion: "reponer" });
  });
  $("btn-soltar").addEventListener("click", () => {
    if (confirm("Sostenga el brazo: sin torque puede caer por su peso. ¿Soltar el torque?"))
      orden("torque", { activo: false });
  });
  $("btn-bloquear").addEventListener("click", () => orden("torque", { activo: true }));
  $("btn-abrir").addEventListener("click", () => orden("pinza", { abrir: true }));
  $("btn-cerrar").addEventListener("click", () => orden("pinza", { abrir: false }));
  $("btn-calibrar").addEventListener("click", () => {
    if (confirm("¿Hay un cubo " + sel.color + " en el punto de agarre del carro? El brazo se moverá."))
      orden("calibrar_camara");
  });
  $("btn-roi").addEventListener("click", () => {
    const roi = [0, 1, 2, 3].map((i) => Number($("roi" + i).value) / 100);
    orden("roi", { roi });
  });
  $("btn-ref").addEventListener("click", () => {
    const nombre = $("sel-ref").value;
    if (confirm("¿Mover el brazo a la pose " + nombre.replace(/_/g, " ") + "? Revise que el camino esté libre."))
      orden("ir_pose", { nombre });
  });
  $("btn-home").addEventListener("click", () => orden("ir_pose", { nombre: "home" }));
  $("btn-reconectar").addEventListener("click", () => orden("reconectar"));

  // velocidad: se ve al arrastrar y se envía al soltar
  const deslizador = $("vel");
  deslizador.addEventListener("input", () => {
    velTocando = true;
    pintarVelocidad(Number(deslizador.value));
  });
  async function enviarVelocidad(valor) {
    velTocando = true;
    deslizador.value = String(valor);
    pintarVelocidad(valor);
    await orden("velocidad", { valor }, true);
    velTocando = false;
  }
  deslizador.addEventListener("change", () => enviarVelocidad(Number(deslizador.value)));

  // saturación: dos deslizadores, se envían al soltar
  const satGamma = $("sat-gamma"), satGanancia = $("sat-ganancia");
  function pintarSaturacion(gamma, ganancia) {
    $("sat-valor").textContent = "gamma " + Number(gamma).toFixed(1) +
      " · ganancia " + Number(ganancia).toFixed(1);
  }
  async function enviarSaturacion(gamma, ganancia) {
    satTocando = true;
    satGamma.value = String(gamma);
    satGanancia.value = String(ganancia);
    pintarSaturacion(gamma, ganancia);
    await orden("saturacion", { gamma: Number(gamma), ganancia: Number(ganancia) }, true);
    satTocando = false;
  }
  for (const s of [satGamma, satGanancia]) {
    s.addEventListener("input", () => {
      satTocando = true;
      pintarSaturacion(satGamma.value, satGanancia.value);
    });
    s.addEventListener("change", () =>
      enviarSaturacion(Number(satGamma.value), Number(satGanancia.value)));
  }
  for (const b of document.querySelectorAll(".vel-atajos [data-sat]")) {
    b.addEventListener("click", () => {
      const [g, k] = b.dataset.sat.split(",");
      enviarSaturacion(Number(g), Number(k));
    });
  }
  for (const b of document.querySelectorAll(".vel-atajos [data-vel]")) {
    b.addEventListener("click", () => enviarVelocidad(Number(b.dataset.vel)));
  }

  // ajuste de joints
  $("btn-copiar").addEventListener("click", () => {
    soltarCampos();
    aviso("Campos con la pose actual del brazo");
  });
  $("btn-mover-todo").addEventListener("click", () => {
    const angulos = [];
    for (let i = 0; i < 6; i++) {
      const v = Number(campoJoint(i).value);
      const [lo, hi] = LIMITES[i];
      if (campoJoint(i).value === "" || !Number.isFinite(v) || v < lo || v > hi) {
        aviso("J" + (i + 1) + " debe estar entre " + lo + "° y " + hi + "°.", true);
        return;
      }
      angulos.push(v);
    }
    if (!confirm("¿Mover el brazo a " + angulos.map((a) => a.toFixed(1)).join(", ") +
                 "? Revise que el camino esté libre.")) return;
    soltarCampos();
    orden("mover_angulos", { angulos });
  });

  // video: si se corta, se reintenta
  const video = $("video");
  video.addEventListener("error", () => {
    $("sin-video").hidden = false;
    setTimeout(() => { video.src = "/video.mjpg?r=" + Date.now(); }, 2000);
  });
  video.addEventListener("load", () => { $("sin-video").hidden = true; });

  // ------------------------------------------------------------------ inicio
  fetch("/api/opciones", { cache: "no-store" })
    .then((r) => r.json())
    .then((o) => { opciones = o; construir(); sondear(); })
    .catch(() => aviso("No se pudo cargar el panel: revise que panel.py esté abierto.", true));
})();
