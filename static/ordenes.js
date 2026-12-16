// Órdenes: de la captura de EFFI a la hoja del día. Usa $, $$, el(), _fetch y mostrarGate de app.js.
// Todo lo que viene del servidor se pinta con textContent: nada de lo leído se interpreta como HTML.
"use strict";
(() => {
  const VISTA = $("#vista-ordenes");
  const TIPOS = ["image/png", "image/jpeg", "image/webp"];
  const MAX_BYTES = 1_000_000;
  const REFRESCO_MS = 20_000;
  const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
  const DINERO = ["bruto", "descuento", "subtotal", "neto"];
  const ROTULOS = { fecha: "Fecha", hora: "Hora", numero: "Orden", cliente: "Cliente", bruto: "Total bruto", descuento: "Descuento", subtotal: "Subtotal", neto: "Total neto" };
  const CAMPOS = Object.keys(ROTULOS);
  const LIBRE = "contentEditable" in document.body && (() => { const d = el("div"); try { d.contentEditable = "plaintext-only"; return true; } catch { return false; } })();

  let yo = null;                 // quién es este navegador; null si no está activado
  let dia = "";                  // AAAA-MM-DD
  let hoja = { ordenes: [], dias: [] };
  let filtro = "todas";
  const MONEDAS = { COP: "Venta de Colombia, en pesos", USD: "Venta de Estados Unidos, en dólares" };
  let moneda = "ambas";          // «ambas», «cop» o «usd»: ventas de Colombia y de Estados Unidos
  let lectura = null;            // lo leído que todavía no está en la hoja. Aquí vive la imagen, y solo aquí
  let leyendo = null;            // la captura que está en la fila: { turno, antes, segundos, cancelada }
  let nota = null;
  let pedidoHoja = 0;            // para descartar respuestas que llegan tarde
  let cambios = 0;               // cuántas filas han cambiado: una hoja pedida antes de un cambio ya viene vieja
  let repintando = false;
  const turnos = new Map();      // los cambios de una misma orden van de a uno, en el orden en que se hicieron
  const porGuardar = new Map();  // «id campo» → lo escrito que todavía no confirma el servidor

  // ---------- utilidades
  const plata = v => {
    if (v == null || v === "") return "";
    const [entero, centavos = ""] = String(v).split(".");
    const miles = entero.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    return /^0*$/.test(centavos) ? miles : `${miles},${centavos.padEnd(2, "0").slice(0, 2)}`;
  };
  // Lo que se ve (corto) y lo que se edita (completo)
  const entero = (campo, v) => DINERO.includes(campo) ? plata(v) : v || "";
  const mostrar = (campo, v) => campo === "hora" ? (v || "").slice(0, 5) : campo === "fecha" && v ? `${+v.slice(8)} ${MESES[+v.slice(5, 7) - 1].slice(0, 3)}` : entero(campo, v);
  const ordenes = n => n === 1 ? "1 orden" : `${n} órdenes`;
  const diaLargo = d => { const [a, m, n] = d.split("-").map(Number); return `${n} de ${MESES[m - 1]} de ${a}`; };
  const dosCifras = n => String(n).padStart(2, "0");
  const diasDelMes = (a, m) => new Date(a, m, 0).getDate();
  const boton = (clase, icono, texto, alOprimir) => {
    const b = el("button", "b " + clase, texto);
    b.type = "button"; if (icono) b.dataset.i = icono;
    b.onclick = async () => { if (b.disabled) return; b.disabled = true; try { await alOprimir(b); } finally { b.disabled = false; } };
    return b;
  };
  const forma = icono => {       // la galleta de Material 3
    const f = el("div", "o-forma"), ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
    let d = "";
    for (let i = 0; i <= 180; i++) { const t = i / 90 * Math.PI, r = 46 * (1 + .065 * Math.cos(9 * t)); d += `${i ? "L" : "M"}${(50 + r * Math.cos(t)).toFixed(1)} ${(50 + r * Math.sin(t)).toFixed(1)}`; }
    s.setAttribute("viewBox", "0 0 100 100"); p.setAttribute("d", d + "Z"); s.append(p); f.append(s); f.dataset.i = icono; return f;
  };
  const avisador = el("div", "o-aviso"); avisador.setAttribute("role", "status"); document.body.append(avisador);
  let relojAviso;
  const avisar = texto => { avisador.textContent = texto; avisador.classList.add("si"); clearTimeout(relojAviso); relojAviso = setTimeout(() => avisador.classList.remove("si"), 3600); };

  // ---------- hablar con el servidor
  class Rechazo extends Error { constructor(estado, cuerpo) { super(cuerpo.error || "No se pudo. Vuelve a intentar."); this.estado = estado; this.cuerpo = cuerpo; } }
  async function pedir(ruta, { metodo = "POST", json, cuerpo, cabeceras = {}, blob = false } = {}) {
    let r;
    try {
      r = await _fetch("/api/ordenes" + ruta, {
        method: json === undefined && cuerpo === undefined ? "GET" : metodo, credentials: "same-origin", cache: "no-store",
        headers: { "X-Ordenes": "1", ...(json !== undefined && { "Content-Type": "application/json" }), ...cabeceras },
        body: json !== undefined ? JSON.stringify(json) : cuerpo,
      });
    } catch { throw new Rechazo(0, { error: "Sin conexión con el servidor. Vuelve a intentar." }); }
    if (r.ok) return blob ? r.blob() : r.json();
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.requiere_pin) mostrarGate();   // y la vista se vacía: ver «cuándo se actualiza»
    if (r.status === 401 && d.requiere_llave) { yo = null; soltarLectura(); pintar(); }
    throw new Rechazo(r.status, d);
  }

  // ---------- entrar
  async function entrar() {
    try {
      const s = await pedir("/sesion");
      yo = s.activo ? s : null;
      if (yo) {
        if (yo.borrado) nota = { texto: `El ${diaLargo(yo.borrado.cuando)} se ${yo.borrado.ordenes === 1 ? "borra" : "borran"} ${ordenes(yo.borrado.ordenes)} de ${MESES[+yo.borrado.mes.slice(5) - 1]}. Descarga ese libro antes.`, mes: yo.borrado.mes };
        await traerHoja(!dia || dia > yo.hoy || dia < yo.desde ? yo.hoy : dia);
      }
      pintar();
    } catch (e) { if (e.estado !== 401) { VISTA.replaceChildren(tarjetaDeError(e.message)); } }
  }
  function tarjetaDeError(texto) {
    const t = el("div", "o-tarjeta o-llave"), p = el("p", "o-sub", texto);
    t.append(el("h2", "", "No pude abrir Órdenes"), p, el("br"), boton("oro grande", "", "Volver a intentar", entrar)); return t;
  }
  function pantallaLlave() {
    const t = el("form", "o-tarjeta o-llave"), c = el("label", "o-campo"), i = el("input"), e = el("p", "o-error");
    i.type = "password"; i.placeholder = "Pega aquí la llave que te dio la jefa"; i.autocomplete = "off"; i.maxLength = 200; i.id = "o-llave";
    c.append(el("small", "", "Llave personal"), i); e.setAttribute("role", "alert");
    const b = boton("oro grande", "", "Activar", async () => {
      e.textContent = ""; if (!i.value.trim()) { i.focus(); return; }
      try { await pedir("/activar", { json: { llave: i.value.trim() } }); i.value = ""; await entrar(); avisar("Listo: este equipo quedó activado"); } catch (x) { e.textContent = x.message; i.select(); }
    });
    t.onsubmit = ev => { ev.preventDefault(); b.click(); };
    t.append(forma("llave"), el("h2", "", "Activa Órdenes en este equipo"), el("p", "o-sub", "Se pega una sola vez. Este navegador queda ligado a ti y no la vuelve a pedir."), c, b, e);
    return t;
  }

  // ---------- la página
  function pintar() {
    if (!gate.hidden) { VISTA.replaceChildren(); return; }     // con la pantalla del PIN puesta no se dibuja nada detrás
    if (!yo) { VISTA.replaceChildren(pantallaLlave()); return; }
    if (!dia) return;                                          // todavía no llega la primera hoja
    const arriba = el("div"); arriba.id = "o-arriba"; const abajo = el("div"); abajo.id = "o-abajo";
    VISTA.replaceChildren(cabecera(), arriba, abajo); pintarArriba(); pintarHoja();
  }
  function cabecera() {
    const c = el("div", "o-cab"), t = el("div"), m = el("div", "o-mandos");
    const sub = el("p", "o-sub", `${yo.jefa ? "Las de todo el equipo" : "Las que registra " + yo.nombre} · `), fuera = el("button", "o-enlace", "Desactivar este equipo");
    fuera.type = "button"; fuera.onclick = desactivar; sub.append(fuera); t.append(el("h2", "", "Órdenes"), sub);
    m.append(selectorFecha(), boton("", "baja", "Libro del mes", () => descargar(dia.slice(0, 7))));
    if (yo.jefa) m.append(boton("", "llave", "Llaves", abrirLlaves));
    c.append(t, m); return c;
  }
  async function desactivar() {
    if (!await preguntar("¿Desactivo Órdenes en este equipo?", "Úsalo si el computador es compartido o lo vas a entregar. Para volver a entrar aquí te hará falta otra llave.", null, "Desactivar", "peligro")) return;
    try { await pedir("/desactivar", { json: {} }); yo = null; soltarLectura(); pintar(); } catch (e) { avisar(e.message); }
  }
  function selectorFecha() {
    const caja = el("div", "o-fecha"), [a, m, d] = dia.split("-").map(Number), [a0, m0] = yo.desde.split("-").map(Number), [a1, m1, d1] = yo.hoy.split("-").map(Number);
    const anios = []; for (let x = a0; x <= a1; x++) anios.push([x, x]);
    const meses = []; for (let x = a === a0 ? m0 : 1; x <= (a === a1 ? m1 : 12); x++) meses.push([x, MESES[x - 1]]);
    const dias = []; for (let x = 1; x <= (a === a1 && m === m1 ? d1 : diasDelMes(a, m)); x++) dias.push([x, x]);
    const campo = (rotulo, opciones, valor, ancho, cambia) => {
      const l = el("label", "o-campo"), s = el("select"); l.style.width = ancho + "px";
      opciones.forEach(([v, t]) => s.add(new Option(t, v, false, v === valor))); s.onchange = () => cambia(+s.value); l.append(el("small", "", rotulo), s); caja.append(l);
    };
    const ir = (aa, mm, dd) => {
      mm = Math.min(Math.max(mm, aa === a0 ? m0 : 1), aa === a1 ? m1 : 12);
      dd = Math.min(dd, aa === a1 && mm === m1 ? d1 : diasDelMes(aa, mm)); abrirDia(`${aa}-${dosCifras(mm)}-${dosCifras(dd)}`);
    };
    campo("Día", dias, d, 76, v => ir(a, m, v)); campo("Mes", meses, m, 134, v => ir(a, v, d)); campo("Año", anios, a, 88, v => ir(v, m, d));
    return caja;
  }
  async function abrirDia(d) { try { await traerHoja(d); } catch (e) { if (e.estado !== 401) avisar(e.message); } pintar(); }
  // El día y sus órdenes cambian juntos: si la hoja no llega, se sigue viendo el día de antes con las suyas.
  async function traerHoja(d = dia) {
    const turno = ++pedidoHoja, van = cambios, h = await pedir("/hoja/" + d);
    if (turno !== pedidoHoja) return;
    if (van !== cambios) return traerHoja(d);
    dia = d; hoja = h;
  }
  async function descargar(mes) {
    try {
      const url = URL.createObjectURL(await pedir("/libro/" + mes, { blob: true })), a = el("a");
      a.href = url; a.download = `Órdenes ${mes}.ods`; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) { avisar(e.message); }
  }

  // ---------- bandeja y lectura
  function pintarArriba() {
    const z = $("#o-arriba"); if (!z) return; z.replaceChildren();
    if (nota) {
      const n = el("div", "o-nota" + (nota.bien ? " bien" : "")), b = el("div", "o-mandos"), suya = nota; n.setAttribute("role", "status"); n.append(el("span", "", nota.texto));
      if (nota.mes) b.append(boton("oro", "baja", "Descargar", () => descargar(suya.mes)));
      b.append(boton("", "", "Entendido", () => { nota = null; pintarArriba(); })); n.append(b); z.append(n);
    }
    z.append(lectura ? tarjetaLectura() : bandeja());
  }
  function bandeja() {
    const b = el("div", "o-bandeja" + (leyendo ? " leyendo" : "")), m = el("div"), a = el("div");
    if (leyendo) {
      const { antes = 0, segundos = 0 } = leyendo, falta = segundos < 60 ? `${Math.max(5, Math.ceil(segundos / 5) * 5)} segundos` : `${Math.ceil(segundos / 60)} min`;
      m.append(el("h2", "", antes ? (antes === 1 ? "Hay 1 captura antes que la tuya" : `Hay ${antes} capturas antes que la tuya`) : "Leyendo la captura…"),
        el("p", "o-sub", `${falta.startsWith("1 ") ? "Falta" : "Faltan"} más o menos ${falta}. Puedes seguir trabajando en la hoja.`));
      m.setAttribute("role", "status"); a.append(boton("", "", "Cancelar", cancelarLectura));
    }
    else {
      const p = el("p", "o-sub"), i = el("input"); i.type = "file"; i.accept = "image/*"; i.hidden = true; i.id = "o-archivo";
      i.onchange = () => { if (i.files[0]) leer(i.files[0]); i.value = ""; };
      p.append("Pégala con ", el("kbd", "", "Ctrl + V"), ", arrástrala hasta aquí o elígela. No se guarda: se borra al pasar los datos a la hoja.");
      m.append(el("h2", "", "Trae la captura de EFFI"), p); a.append(i, boton("oro grande", "", "Elegir captura", () => i.click()));
    }
    b.append(forma("captura"), m, a);
    b.ondragover = e => { e.preventDefault(); b.classList.add("encima"); }; b.ondragleave = () => b.classList.remove("encima");
    b.ondrop = e => { e.preventDefault(); b.classList.remove("encima"); const f = e.dataTransfer.files[0]; if (f) leer(f); };
    return b;
  }
  // Soltar un archivo por fuera de la bandeja abriría la imagen en la pestaña y se perdería lo que haya sin guardar.
  for (const ev of ["dragover", "drop"]) window.addEventListener(ev, e => { if (activa() && [...(e.dataTransfer?.types || [])].includes("Files")) e.preventDefault(); });
  document.addEventListener("paste", e => {
    if (!activa() || !yo) return;
    const f = [...(e.clipboardData?.files || [])].find(x => x.type.startsWith("image/"));
    if (f) { e.preventDefault(); leer(f); }
  });
  const activa = () => VISTA.classList.contains("activa") && $("#gate").hidden && !$("#app-principal").classList.contains("bloqueado");

  async function preparar(archivo) {      // lo que pese más de 1 MB se comprime aquí, en el navegador
    if (!archivo.size) throw new Rechazo(0, { error: "Ese archivo está vacío. Usa una captura PNG, JPG o WEBP." });
    if (archivo.size <= MAX_BYTES && TIPOS.includes(archivo.type)) return archivo;
    let mapa; try { mapa = await createImageBitmap(archivo); } catch { throw new Rechazo(0, { error: "Ese archivo no es una imagen. Usa una captura PNG, JPG o WEBP." }); }
    const lienzo = document.createElement("canvas"); lienzo.width = mapa.width; lienzo.height = mapa.height; lienzo.getContext("2d").drawImage(mapa, 0, 0); mapa.close();
    for (const calidad of [.95, .85, .7]) {
      const b = await new Promise(s => lienzo.toBlob(s, "image/webp", calidad));
      if (b && b.size <= MAX_BYTES && TIPOS.includes(b.type)) return b;
    }
    throw new Rechazo(0, { error: "La captura pesa demasiado. Recorta solo el listado." });
  }
  async function leer(archivo) {
    if (leyendo) { avisar("Espera a que termine la captura anterior"); return; }
    if (lectura) { avisar("Primero pasa a la hoja o descarta lo que ya leíste"); return; }
    const mia = leyendo = {}; nota = null; const suDia = dia; pintarArriba();
    try {
      const imagen = await preparar(archivo), d = await esperarTurno(mia, imagen, suDia);
      if (!d || !yo) return;
      if (!d.ordenes.length) { nota = { texto: d.avisos[0] || "No encontré órdenes en esa captura." }; return; }
      const primera = d.ordenes.findIndex(o => o.alertas.length);
      lectura = { dia: suDia, url: URL.createObjectURL(imagen), ancho: d.ancho, alto: d.alto, avisos: d.avisos, activa: Math.max(0, primera), envio: crypto.randomUUID(),
                  ordenes: d.ordenes.map(o => ({ campos: o.campos, moneda: o.moneda, dolares: o.dolares, impuestos: o.impuestos, dudas: o.dudas, alertas: o.alertas, franja: o.franja })) };
    } catch (e) { if (e.estado !== 401 && !mia.cancelada) nota = { texto: e.message }; } finally { if (leyendo === mia) { leyendo = null; pintarArriba(); } }
  }
  // La captura se atiende por turnos. Preguntar cuesta poco y el servidor dice cada cuánto, para no gastar el
  // límite de peticiones que comparte toda la oficina. Un tropiezo de la red no hace perder el turno.
  const pausa = s => new Promise(r => setTimeout(r, s * 1000 * (.85 + Math.random() * .3)));
  async function insistir(veces, sirve, hacer) {
    for (let i = 1; ; i++) try { return await hacer(); } catch (e) { if (i >= veces || !sirve(e)) throw e; await pausa(2 * i); }
  }
  async function esperarTurno(mia, imagen, suDia) {
    Object.assign(mia, await insistir(6, e => [0, 429, 503].includes(e.estado), () => pedir("/leer", { cuerpo: imagen, cabeceras: { "Content-Type": imagen.type } })));
    if (mia.cancelada) { soltarTurno(mia); return null; }       // la canceló mientras subía
    let dicho = "";
    while (!mia.cancelada) {
      const ahora = `${mia.antes} ${mia.segundos}`;
      if (leyendo === mia && ahora !== dicho) { dicho = ahora; pintarArriba(); }
      await pausa(mia.vuelve_en); if (mia.cancelada) break;
      const d = await insistir(6, e => [0, 429, 502, 504].includes(e.estado), () => pedir("/leer/" + mia.turno, { cabeceras: { "X-Dia": suDia } }));
      if (d.listo) return mia.cancelada ? null : d;
      Object.assign(mia, d);
    }
    return null;
  }
  const soltarTurno = mia => pedir(`/leer/${mia.turno}/cancelar`, { json: {} }).catch(() => {});
  function cancelarLectura() {
    const mia = leyendo; if (!mia) return;
    mia.cancelada = true; leyendo = null; pintarArriba();
    if (mia.turno) soltarTurno(mia);
  }
  function soltarLectura() { if (lectura) URL.revokeObjectURL(lectura.url); lectura = null; }
  const paraEnviar = (L, i = -1, cambio = {}) => ({ dia: L.dia, envio: L.envio, ordenes: L.ordenes.map(({ campos, moneda, impuestos, dudas }, k) => ({ campos, moneda, impuestos, dudas, ...(k === i && cambio) })) });

  function tarjetaLectura() {
    const L = lectura, t = el("div", "o-tarjeta"), pie = el("div", "o-pie"), txt = el("div"), bot = el("div"), foto = el("div", "o-foto"), capa = el("div"), img = el("img"), marco = el("i"), lista = el("div");
    const n = L.ordenes.length, contar = () => L.ordenes.filter(o => o.alertas.length).length, sub = el("p", "o-sub");
    const resumen = () => { const c = contar(); sub.textContent = `Van a la hoja del ${diaLargo(L.dia)}. ` + (c ? `${c === 1 ? "1 orden trae" : c + " órdenes traen"} datos por revisar.` : "Todo cuadra.") + (n > 1 ? " Oprime una para verla en la captura." : ""); };
    txt.append(el("h2", "", n === 1 ? "1 orden leída" : `${n} órdenes leídas`), sub);
    bot.append(boton("", "", "Descartar", () => { soltarLectura(); pintarArriba(); }), boton("oro", "ok", `Pasar ${n} a la hoja`, pasar));
    img.src = L.url; img.alt = "La captura que acabas de traer"; capa.append(img, marco); foto.append(capa);
    let cerca = false;         // entera por defecto: así se ven el cliente y los totales a la vez
    foto.title = "Oprime para acercar o alejar";
    foto.onclick = e => { const x = e.offsetX / capa.clientWidth; cerca = !cerca; foto.classList.toggle("cerca", cerca); enfocar(); foto.scrollLeft = cerca ? x * capa.clientWidth - foto.clientWidth / 2 : 0; };
    const enfocar = () => {
      const [y0, y1] = L.ordenes[L.activa].franja, m = 10, a = Math.max(0, y0 - m), b = Math.min(L.alto, y1 + m), w = foto.clientWidth; if (!w) return;
      const ancho = cerca ? Math.max(w, L.ancho) * 1.15 : w, z = ancho / L.ancho, h = Math.min(L.alto * z, Math.max(90, (b - a) * z + 24));
      capa.style.width = ancho + "px"; marco.style.top = a / L.alto * 100 + "%"; marco.style.height = (b - a) / L.alto * 100 + "%"; foto.style.height = h + "px";
      capa.style.transform = `translateY(${-Math.min(Math.max(0, a * z - 12), Math.max(0, L.alto * z - h))}px)`;
    };
    const fila = i => {
      const o = L.ordenes[i], es = i === L.activa, f = el(es ? "div" : "button", "o-leida" + (es ? " activa" : "")), malos = new Set(o.alertas.flatMap(a => a.campos));
      CAMPOS.forEach(c => {
        const num = DINERO.includes(c) ? " o-num" : "", duda = malos.has(c) ? " duda" : "";
        if (!es) { f.append(el("span", (num + duda + (c === "cliente" ? " o-nombre" : "")).trim(), mostrar(c, o.campos[c]) || "—")); return; }
        const l = el("label", (num + " o-" + c).trim()), x = el("input", (num + duda).trim()); x.value = loEscrito(o, c); x.spellcheck = false; x.dataset.campo = c;
        x.onchange = () => corregir(i, c, x.value); x.onblur = () => { x.value = loEscrito(o, c); }; l.append(el("small", "", rotulo(o, c)), x); f.append(l);
      });
      if (es) { const p = el("p", "", o.alertas.map(a => a.mensaje).join(" · ")); p.hidden = !o.alertas.length; f.append(p); }
      if (!es) { f.type = "button"; f.onclick = () => { L.activa = i; pintarFilas(); enfocar(); }; }
      return f;
    };
    const rotulo = (o, c) => c === "neto" ? `${ROTULOS[c]} · ${o.dolares ? "USD" : "COP"}` : ROTULOS[c];
    const pintarFilas = () => { lista.replaceChildren(...L.ordenes.map((_, i) => fila(i))); resumen(); };
    // Lo que se ve en un cuadro: lo que la persona escribió y va en camino, o lo último que confirmó el servidor.
    const loEscrito = (o, c) => o.enCamino?.has(c) ? o.enCamino.get(c) : entero(c, o.campos[c]);
    // Los cuadros abiertos se ponen al día sin volver a crearlos: crearlos de nuevo borraba lo que se estaba escribiendo.
    function ponerAlDia(campo, escrito) {
      [...lista.children].forEach((f, i) => {
        if (i !== L.activa) { f.replaceWith(fila(i)); return; }
        const o = L.ordenes[i], malos = new Set(o.alertas.flatMap(a => a.campos)), p = f.querySelector("p");
        f.querySelectorAll("input").forEach(x => { x.classList.toggle("duda", malos.has(x.dataset.campo)); if (x !== document.activeElement || (x.dataset.campo === campo && x.value === escrito)) x.value = loEscrito(o, x.dataset.campo); });
        f.querySelector(".o-neto small").textContent = rotulo(o, "neto");
        p.textContent = o.alertas.map(a => a.mensaje).join(" · "); p.hidden = !o.alertas.length;
      });
      resumen();
    }
    // Las correcciones van de a una y en orden. Así una respuesta tardía no pisa la siguiente corrección.
    let enFila = Promise.resolve(), malas = 0;
    function corregir(i, campo, escrito) {
      const o = L.ordenes[i]; (o.enCamino ||= new Map()).set(campo, escrito);
      enFila = enFila.then(async () => {
        if (lectura !== L) return;
        const cambio = { campos: { ...o.campos, [campo]: escrito.trim() || null }, dudas: o.dudas.map(d => ({ ...d, campos: d.campos.filter(c => c !== campo) })).filter(d => d.campos.length) };
        try {
          const r = await pedir("/validar", { json: paraEnviar(L, i, cambio) });
          o.dudas = cambio.dudas; r.ordenes.forEach((v, k) => { Object.assign(L.ordenes[k], { campos: v.campos, alertas: v.alertas, dolares: v.dolares }); });
        } catch (e) { malas++; if (lectura === L && e.estado !== 401) avisar(`${ROTULOS[campo]}: ${e.message}`); }
        if (o.enCamino.get(campo) === escrito) o.enCamino.delete(campo);
        if (lectura === L) ponerAlDia(campo, escrito);
      });
    }
    async function pasar() {
      const d = L.dia, iban = malas;
      document.activeElement?.blur?.();
      await enFila; if (malas !== iban || lectura !== L) return;      // lo último que escribió no sirvió: se queda para que lo vea
      let nuevas;
      lista.inert = true;        // lo que se escriba mientras se registra ya no alcanzaría a entrar
      try {
        const { resultado } = await pedir("/registrar", { json: paraEnviar(L) });
        const cuantas = que => resultado.filter(r => r.que === que).length;
        const choques = cuantas("choque"), completadas = cuantas("completada"), parecidas = cuantas("parecida"), ya = resultado.filter(r => r.que === "repetida"), mias = ya.filter(r => r.dia), ajenas = ya.length - mias.length;
        nuevas = cuantas("nueva") + choques;
        soltarLectura(); moneda = "ambas"; if (filtro === "revisadas") filtro = "todas";      // que lo recién pasado se vea
        const partes = [];
        if (mias.length) partes.push(`${mias.length === 1 ? "1 ya estaba" : mias.length + " ya estaban"} en la hoja (${[...new Set(mias.map(r => diaLargo(r.dia)))].join(", ")})`);
        if (ajenas) partes.push(`${ajenas === 1 ? "1 ya la registró" : ajenas + " ya las registró"} otra persona`);
        const dobles = partes.length ? ` ${partes.join(" y ")}: no se ${ya.length === 1 ? "duplicó" : "duplicaron"}.` : "";
        const casi = parecidas ? ` ${parecidas === 1 ? "1 sin número coincide con una que ya está en la hoja y no se agregó. Si es otra orden, vuelve a leerla y escríbele el número." : `${parecidas} sin número coinciden con otras que ya están en la hoja y no se agregaron. Si son otras órdenes, vuelve a leerlas y escríbeles el número.`}` : "";
        const completo = completadas ? ` ${completadas === 1 ? "1 completó una orden que estaba cortada en la hoja." : `${completadas} completaron órdenes que estaban cortadas en la hoja.`}` : "";
        const ocupado = choques ? ` ${choques === 1 ? "1 trae un número que ya es de otra orden: entró sin número. Escríbele el correcto en la hoja." : `${choques} traen números que ya son de otras órdenes: entraron sin número. Escríbeles el correcto en la hoja.`}` : "";
        const entro = nuevas ? `${nuevas === 1 ? "Entró" : "Entraron"} ${ordenes(nuevas)}` : "No entró ninguna orden nueva";
        nota = dobles || casi || completo || ocupado ? { texto: `${entro}.${completo}${dobles}${casi}${ocupado}`, bien: !choques } : null;
        if (!nota) avisar(`${ordenes(nuevas)} en la hoja. La captura se borró`);
      } catch (e) { lista.inert = false; if (e.estado !== 401) avisar(e.message); return; }
      await abrirDia(d);
    }
    pie.append(txt, bot); t.append(pie);
    L.avisos.forEach(a => t.append(el("p", "o-error", a)));
    t.append(foto, lista); pintarFilas(); requestAnimationFrame(enfocar); new ResizeObserver(() => lectura === L && enfocar()).observe(t);
    return t;
  }

  // ---------- la hoja
  function pintarHoja() {
    const z = $("#o-abajo"); if (!z) return;
    const t = el("div", "o-tarjeta o-hoja"), arriba = el("div", "o-arriba"), todas = hoja.ordenes, mandos = el("div", "o-filtros");
    const grupo = (nombre, elegido, opciones, elegir) => {
      const g = el("div", "o-grupo"); g.setAttribute("role", "group"); g.setAttribute("aria-label", nombre);
      opciones.forEach(([k, x, dice]) => { const b = el("button", k === elegido ? "si" : "", x); b.type = "button"; if (dice) b.title = dice; b.setAttribute("aria-pressed", k === elegido); b.onclick = () => { elegir(k); pintarHoja(); }; g.append(b); });
      return g;
    };
    mandos.append(grupo("Moneda", moneda, monedas(), k => { moneda = k; }), grupo("Estado", filtro, cuentas(), k => { filtro = k; }));
    arriba.append(el("h2", "", diaLargo(dia)), mandos);
    const rueda = el("div", "o-rueda"), tabla = el("table"), cab = el("tr"), cuerpo = el("tbody"), H = el("thead"), previo = $(".o-rueda", z)?.scrollTop || 0;
    CAMPOS.forEach(c => cab.append(el("th", DINERO.includes(c) ? "o-num" : "", ROTULOS[c]))); cab.append(el("th", "moneda", "Moneda")); if (yo.jefa) cab.append(el("th", "", "Asesor")); cab.append(el("th", "", "Estado"), el("th"));
    const visibles = todas.filter(deLaMoneda).filter(o => filtro === "todas" || (filtro === "revisadas") === o.revisado);
    visibles.forEach(o => cuerpo.append(filaHoja(o)));
    if (!visibles.length) { const r = el("tr"), d = el("td", "vacia", todas.length ? "No hay órdenes con ese filtro" : "Todavía no hay órdenes de este día"); d.colSpan = CAMPOS.length + (yo.jefa ? 4 : 3); r.append(d); cuerpo.append(r); }
    H.append(cab); tabla.append(H, cuerpo); if (todas.length) tabla.append(totales(todas)); rueda.append(tabla);
    const D = el("div", "o-dias"), lista = new Map(hoja.dias.map(d => [d.dia, d])); if (!lista.has(dia)) lista.set(dia, { dia, pendientes: 0 });
    [...lista.values()].sort((a, b) => a.dia.localeCompare(b.dia)).forEach(d => {
      const b = el("button", (d.dia === dia ? "si" : "") + (d.pendientes ? " pendiente" : ""), String(+d.dia.slice(8))); b.type = "button";
      b.title = `${diaLargo(d.dia)}: ${ordenes(d.total || 0)}, ${d.pendientes === 1 ? "1 pendiente" : (d.pendientes || 0) + " pendientes"}`; b.onclick = () => abrirDia(d.dia); D.append(b);
    });
    D.append(el("span", "o-sub", "Cada cambio se guarda al instante"));
    t.append(arriba, rueda, D); repintando = true; z.replaceChildren(t); repintando = false; rueda.scrollTop = previo;
  }
  const deLaMoneda = o => moneda === "ambas" || (moneda === "usd") === o.dolares;
  const monedas = () => {
    const usd = hoja.ordenes.filter(o => o.dolares).length;
    return [["ambas", "Ambas", "Todas las órdenes"], ["cop", `COP ${hoja.ordenes.length - usd}`, MONEDAS.COP], ["usd", `USD ${usd}`, MONEDAS.USD]];
  };
  const cuentas = () => {            // las de la moneda elegida
    const suyas = hoja.ordenes.filter(deLaMoneda), todas = suyas.length, pen = suyas.filter(o => !o.revisado).length;
    return [["todas", `Todas ${todas}`], ["pendientes", `Pendientes ${pen}`], ["revisadas", `Revisadas ${todas - pen}`]];
  };
  // El total es siempre el del día completo, sin importar el filtro. Se suma en centavos enteros: sin decimales no hay redondeos.
  // EFFI pone «$» a los pesos y a los dólares: cada moneda se suma aparte. Con una moneda elegida, solo sale la suya.
  function totales(todas) {
    const pie = el("tfoot"), dolares = todas.filter(o => o.dolares), pesos = todas.filter(o => !o.dolares);
    if (moneda !== "ambas") { const suyas = moneda === "usd" ? dolares : pesos; if (suyas.length) pie.append(filaTotal(moneda === "usd" ? "Total en dólares" : "Total en pesos", suyas)); }
    else if (!dolares.length) pie.append(filaTotal("Total del día", pesos));
    else { if (pesos.length) pie.append(filaTotal("Total en pesos", pesos)); pie.append(filaTotal("Total en dólares", dolares)); }
    return pie;
  }
  function filaTotal(titulo, todas) {
    const r = el("tr", "o-total"), dice = el("td"), sobra = el("td");
    const centavos = v => { const [e, d = ""] = String(v).split("."); return BigInt(e + d.padEnd(2, "0").slice(0, 2)); };
    const pen = todas.filter(o => !o.revisado).length, faltan = todas.filter(o => DINERO.some(c => o.campos[c] == null)).length;
    const detalle = [ordenes(todas.length)]; if (pen) detalle.push(`${pen} por revisar`); if (faltan) detalle.push(`faltan valores en ${faltan}`);
    dice.colSpan = 4; dice.append(el("b", "", titulo), el("span", "", detalle.join(" · "))); r.append(dice);
    DINERO.forEach(c => {
      const suma = todas.reduce((s, o) => o.campos[c] == null ? s : s + centavos(o.campos[c]), 0n), t = String(suma).padStart(3, "0");
      r.append(el("td", "o-num", plata(`${t.slice(0, -2)}.${t.slice(-2)}`)));
    });
    sobra.colSpan = yo.jefa ? 4 : 3; r.append(sobra); return r;
  }
  function filaHoja(o) {
    const r = el("tr"), malos = new Map(); r.dataset.id = o.id;
    o.alertas.forEach(a => a.campos.forEach(c => malos.set(c, [...(malos.get(c) || []), a.mensaje])));
    CAMPOS.forEach(c => {
      const d = el("td", [DINERO.includes(c) ? "o-num" : c === "cliente" ? "cliente" : "", malos.has(c) && !o.revisado ? "duda" : ""].join(" ").trim(), porGuardar.get(`${o.id} ${c}`) ?? mostrar(c, o.campos[c]));
      d.contentEditable = LIBRE ? "plaintext-only" : "true"; d.spellcheck = false; d.dataset.campo = c; d.setAttribute("aria-label", ROTULOS[c]);
      if (malos.has(c)) d.title = malos.get(c).join("\n");
      let antes = "";
      d.onfocus = () => { antes = entero(c, o.campos[c]); if (d.textContent !== antes) d.textContent = antes; };
      d.onkeydown = e => {
        if (e.key === "Enter") { e.preventDefault(); const abajo = r.nextElementSibling?.querySelector(`[data-campo=${c}]`); d.blur(); abajo?.focus(); }
        if (e.key === "Escape") { d.textContent = antes; d.blur(); }
      };
      d.onblur = () => {
        if (repintando) return;       // salió del foco porque se repintó la hoja, no porque terminara de escribir
        const ahora = d.textContent.trim(); d.textContent = ahora === antes ? mostrar(c, o.campos[c]) : ahora;
        if (ahora !== antes) editar(o, c, ahora, d);
      };
      r.append(d);
    });
    const M = el("td", "moneda"), m = el("button", "o-moneda" + (o.dolares ? " usd" : ""), o.dolares ? "USD" : "COP"); m.type = "button";
    m.title = `${MONEDAS[o.dolares ? "USD" : "COP"]}. Oprime para cambiarla a ${o.dolares ? "COP" : "USD"}`;
    m.onclick = async () => { if (m.disabled) return; m.disabled = true; await editar(o, "moneda", o.dolares ? "COP" : "USD", m); m.disabled = false; };
    M.append(m); r.append(M);
    if (yo.jefa) { const d = el("td", "asesor", o.asesor); d.title = o.asesor; r.append(d); }
    const e = el("td"), b = el("button", "o-estado" + (o.revisado ? " si" : ""), o.revisado ? "Revisado" : "Pendiente"), q = el("td"), x = el("button", "o-quitar");
    b.type = x.type = "button"; b.dataset.i = o.revisado ? "ok" : "reloj"; x.dataset.i = "x"; x.title = "Quitar de la hoja"; x.setAttribute("aria-label", "Quitar de la hoja");
    b.title = o.revisado ? `Revisó ${o.revisado_por}. Oprime para devolverla a pendiente` : "Oprime para marcarla como revisada";
    b.onclick = async () => { if (b.disabled) return; b.disabled = true; await estado(o, !o.revisado); b.disabled = false; };
    x.onclick = () => quitar(o); e.append(b); q.append(x); r.append(e, q); return r;
  }
  function cambiarFila(nueva) {
    const i = hoja.ordenes.findIndex(x => x.id === nueva.id); if (i < 0) return;
    hoja.ordenes[i] = nueva; cambios++;
    const d = hoja.dias.find(x => x.dia === dia); if (d) d.pendientes = hoja.ordenes.filter(x => !x.revisado).length;
    const activo = document.activeElement, campo = activo?.dataset?.campo, id = activo?.closest?.("#o-abajo tr")?.dataset.id, escrito = activo?.textContent;
    if (id && campo && id !== String(nueva.id)) {     // está escribiendo en otra fila: no se le quita el cursor
      $(`#o-abajo tr[data-id="${nueva.id}"]`)?.replaceWith(filaHoja(nueva));
      $("#o-abajo tfoot")?.replaceWith(totales(hoja.ordenes));
      document.querySelectorAll("#o-abajo .o-grupo button").forEach((b, k) => { b.textContent = [...monedas(), ...cuentas()][k][1]; });
      return;
    }
    pintarHoja(); if (!id || !campo) return;
    // Si ya iba en otra celda de la misma fila, conserva lo que llevaba escrito y el cursor al final.
    const celda = $(`#o-abajo tr[data-id="${id}"] [data-campo=${campo}]`); if (!celda) return;
    celda.focus(); if (celda.textContent === escrito) return;
    celda.textContent = escrito; getSelection().selectAllChildren(celda); getSelection().collapseToEnd();
  }
  async function choque(e) {
    if (e.cuerpo?.actual) cambiarFila(e.cuerpo.actual); else if (e.estado === 404) { await traerHoja().catch(() => {}); pintarHoja(); }
    if (e.estado !== 401) avisar(e.message);
  }
  // Cada cambio espera al anterior de la misma orden. Si salieran juntos, el segundo llevaría la versión vieja y
  // parecería que otra persona cambió la orden.
  function enTurno(id, hacer) {
    const mio = (turnos.get(id) || Promise.resolve()).catch(() => {}).then(hacer).finally(() => { if (turnos.get(id) === mio) turnos.delete(id); });
    turnos.set(id, mio); return mio;
  }
  const laDeAhora = o => hoja.ordenes.find(x => x.id === o.id) || o;
  function editar(o, campo, valor, celda) {
    const clave = `${o.id} ${campo}`; porGuardar.set(clave, valor);
    const listo = () => { if (porGuardar.get(clave) === valor) porGuardar.delete(clave); };
    return enTurno(o.id, async () => {
      const actual = laDeAhora(o);
      if (campo in actual.campos && actual.campos[campo] !== o.campos[campo]) { listo(); cambiarFila(actual); avisar(`${ROTULOS[campo]}: alguien lo cambió mientras escribías. Te muestro cómo quedó.`); return; }
      try { const nueva = await pedir(`/${o.id}/editar`, { json: { version: actual.version, campo, valor } }); listo(); cambiarFila(nueva); }
      catch (e) { listo(); if (campo in actual.campos) celda.textContent = mostrar(campo, actual.campos[campo]); if (!e.cuerpo?.actual) cambiarFila(actual); await choque(e); }
    });
  }
  const estado = (o, revisado) => enTurno(o.id, () => cambiarEstado(o, revisado));
  async function cambiarEstado(o, revisado, confirma = false) {
    const actual = laDeAhora(o);
    try { cambiarFila(await pedir(`/${o.id}/estado`, { json: { version: actual.version, revisado, confirma } })); } catch (e) {
      if (!e.cuerpo?.confirmar) { await choque(e); return; }
      const ul = el("ul"); actual.alertas.forEach(a => ul.append(el("li", "", a.mensaje)));
      if (await preguntar("¿La marco como revisada?", "Esta orden tiene datos por revisar:", ul, "Sí, está bien", "oro")) await cambiarEstado(o, revisado, true);
    }
  }
  async function quitar(o) {
    const actual = laDeAhora(o);
    if (!await preguntar(`¿Quito ${actual.campos.numero || "esta orden"} de la hoja?`, "Se borra de la hoja y del libro. No se puede deshacer, pero puedes volver a leer la captura.", null, "Quitar", "peligro")) return;
    await enTurno(o.id, async () => {
      try { await pedir(`/${o.id}/borrar`, { json: { version: laDeAhora(o).version } }); await traerHoja(); pintarHoja(); avisar("Orden quitada"); } catch (e) { await choque(e); }
    });
  }

  // ---------- ventanas
  function ventana(...partes) {
    const d = el("dialog", "dialogo"); d.append(...partes); d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal(); return d;
  }
  function preguntar(titulo, texto, mas, si, clase) {
    return new Promise(listo => {
      let dijo = false; const a = el("div", "o-acciones"), d = ventana(el("h2", "", titulo), el("p", "o-sub", texto), ...(mas ? [mas] : []), a);
      a.append(boton("", "", "Volver", () => d.close()), boton(clase, "", si, () => { dijo = true; d.close(); })); d.addEventListener("close", () => listo(dijo));
    });
  }
  function abrirLlaves() {
    const f = el("form", "o-nueva"), c = el("label", "o-campo"), i = el("input"), sug = el("datalist"), clave = el("div"), lista = el("div"), e = el("p", "o-error"), a = el("div", "o-acciones");
    sug.id = "o-equipo"; [...$("#panel-yo-sel").options].filter(o => o.value).forEach(o => sug.append(new Option(o.value))); i.setAttribute("list", "o-equipo"); i.maxLength = 40; i.placeholder = "Nombre del asesor"; i.autocomplete = "off";
    c.append(el("small", "", "Llave para"), i, sug);
    const crear = boton("oro", "llave", "Crear llave", async () => {
      e.textContent = ""; if (!i.value.trim()) { i.focus(); return; }
      try {
        const r = await pedir("/llaves/crear", { json: { nombre: i.value.trim() } }), k = el("div", "o-clave"), cod = el("code", "", r.llave); i.value = "";
        k.append(el("b", "", `Llave de ${r.nombre}`), cod, el("span", "o-sub", "Cópiala y entrégasela ahora: no se vuelve a mostrar. Se usa una sola vez y dura 180 días sin estrenar."),
          boton("oro", "copiar", "Copiar llave", async b => { const ok = await copiarAlPortapapeles(r.llave); b.textContent = ok ? "Copiada" : "Selecciónala y cópiala"; }));
        clave.replaceChildren(k); await pintarLista();
      } catch (x) { e.textContent = x.message; }
    });
    f.onsubmit = ev => { ev.preventDefault(); crear.click(); }; f.append(c, crear);
    // Quitar a alguien del Equipo le anula la llave solo si los nombres son iguales: si no, aquí se ve.
    const plano = s => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim().replace(/\s+/g, " "), delEquipo = new Set([...sug.children].map(o => plano(o.value)));
    const pintarLista = async () => {
      const { personas } = await pedir("/llaves");
      lista.replaceChildren(...personas.map(p => {
        const r = el("div", "o-persona"), t = el("div"), dice = [p.rol === "jefa" ? "Jefa" : "Asesor", p.equipos ? `${p.equipos === 1 ? "1 equipo activo" : p.equipos + " equipos activos"}` : "sin equipos activos"];
        if (p.llave_vence) dice.push(`llave sin usar, vence el ${diaLargo(p.llave_vence.slice(0, 10))}`);
        if (p.rol !== "jefa" && (p.equipos || p.llave_vence) && !delEquipo.has(plano(p.nombre))) dice.push("ese nombre no está en el Equipo");
        t.append(el("b", "", p.nombre), el("span", "o-sub", dice.join(" · "))); r.append(t);
        if (!p.yo && (p.equipos || p.llave_vence)) r.append(boton("", "", "Anular", async () => {
          if (!await preguntar(`¿Anulo el acceso de ${p.nombre}?`, "Sus equipos dejan de entrar de inmediato. Sus órdenes se conservan.", null, "Anular", "peligro")) return;
          try { await pedir("/llaves/anular", { json: { persona: p.id } }); await pintarLista(); } catch (x) { e.textContent = x.message; }
        }));
        return r;
      }));
    };
    const d = ventana(el("h2", "", "Llaves del equipo"), el("p", "o-sub", "Cada asesor activa su navegador con su propia llave. Si alguien cambia de equipo, anula la anterior y crea otra."), f, e, clave, lista, a);
    a.append(boton("", "", "Cerrar", () => d.close())); pintarLista().catch(x => { e.textContent = x.message; });
  }

  // ---------- cuándo se actualiza
  let abierta = false;
  new MutationObserver(() => { const ahora = activa(); if (ahora && !abierta) entrar(); abierta = ahora; }).observe($("#app-principal"), { attributes: true, subtree: true, attributeFilter: ["class"] });
  // Si vence el PIN, detrás de la pantalla del PIN no queda ni un cliente escrito en la página.
  new MutationObserver(() => {
    if (gate.hidden) return;
    if (leyendo) cancelarLectura();
    soltarLectura(); document.querySelectorAll("dialog[open]").forEach(d => d.close()); yo = null; nota = null; hoja = { ordenes: [], dias: [] }; porGuardar.clear(); abierta = false; VISTA.replaceChildren();
  }).observe(gate, { attributes: true, attributeFilter: ["hidden"] });
  new MutationObserver(() => { if (gate.hidden && activa() && !abierta) { abierta = true; entrar(); } }).observe(gate, { attributes: true, attributeFilter: ["hidden"] });
  const ocupado = () => document.querySelector("dialog[open]") || document.activeElement?.isContentEditable;
  async function refrescar() {
    if (!activa() || !yo || document.hidden || ocupado()) return;
    const antes = JSON.stringify(hoja), suDia = dia;
    try {
      await traerHoja();
      // Cambió el día con la página abierta: quien estaba en «hoy» pasa al día nuevo, si no tiene nada a medias.
      if (hoja.hoy !== yo?.hoy && yo && !lectura && !leyendo && !ocupado()) { if (suDia === yo.hoy) dia = ""; await entrar(); return; }
      if (JSON.stringify(hoja) !== antes && !ocupado()) pintarHoja();
    } catch { /* se reintenta en el próximo ciclo */ }
  }
  setInterval(refrescar, REFRESCO_MS); document.addEventListener("visibilitychange", refrescar);
  // Si hay algo leído sin pasar a la hoja, cerrar la pestaña lo pierde: se avisa.
  window.addEventListener("beforeunload", e => { if (lectura) e.preventDefault(); });
})();
