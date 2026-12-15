// Mide lo que se ve: contraste de cada texto contra su fondo, textos cortados y piezas que se montan o se salen.
() => {
  const rgb = c => { const m = c.match(/[\d.]+/g).map(Number); return { r: m[0], g: m[1], b: m[2], a: m[3] ?? 1 }; };
  const sobre = (f, g) => ({ r: f.r * f.a + g.r * (1 - f.a), g: f.g * f.a + g.g * (1 - f.a), b: f.b * f.a + g.b * (1 - f.a), a: 1 });
  const luz = c => { const l = v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; return .2126 * l(c.r) + .7152 * l(c.g) + .0722 * l(c.b); };
  const fondo = e => {
    const capas = [];
    for (let n = e; n; n = n.parentElement) {
      const s = getComputedStyle(n), c = rgb(s.backgroundColor); if (c.a) capas.push(c); if (c.a === 1) break;
      if (n.tagName === 'DIALOG') { capas.push(rgb(getComputedStyle(document.body).backgroundColor)); break; }
    }
    return capas.reverse().reduce((g, f) => sobre(f, g), { r: 255, g: 255, b: 255, a: 1 });
  };
  const dialogo = [...document.querySelectorAll('dialog[open]')].pop(), raiz = dialogo || document.body, malos = []; let textos = 0;
  for (const e of raiz.querySelectorAll('*')) {
    if (['SCRIPT', 'STYLE', 'OPTION', 'CANVAS', 'PATH', 'SVG'].includes(e.tagName.toUpperCase())) continue;
    const campo = ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName);
    const propio = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join('').trim() || (campo && (e.value || e.placeholder)) || '';
    if (!propio) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (!r.width || !r.height || s.visibility === 'hidden' || r.bottom < 0 || r.top > innerHeight) continue;
    let opacidad = 1; for (let n = e; n; n = n.parentElement) opacidad *= +getComputedStyle(n).opacity;
    if (opacidad < .05 || e.disabled || e.closest('[disabled]')) continue;
    textos++;
    const atras = fondo(e), vacio = campo && !e.value && e.placeholder, tinta = rgb(vacio ? getComputedStyle(e, '::placeholder').color : s.color);
    const a = luz(sobre({ ...tinta, a: tinta.a * opacidad }, atras)), b = luz(atras), razon = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    const px = parseFloat(s.fontSize), grande = px >= 24 || (px >= 18.66 && +s.fontWeight >= 700);
    const quien = `${e.tagName.toLowerCase()}.${e.className} «${propio.slice(0, 40)}»`;
    if (razon < (grande ? 3 : 4.5)) malos.push(`contraste ${razon.toFixed(2)} en ${quien}`);
    const enOrdenes = e.closest('#vista-ordenes, dialog, .o-aviso'); if (!enOrdenes) continue;
    // En la captura de la pantalla nada se corta: ni con puntos suspensivos ni por el borde de su caja.
    if (e.scrollWidth > e.clientWidth + 1 && s.overflow !== 'visible' && !e.matches('.o-rueda, .o-foto, .dialogo') && !campo) malos.push(`cortado ${quien}`);
    if (e.tagName === 'INPUT' && e.scrollWidth > e.clientWidth + 1 && !e.matches('[data-campo=cliente]')) malos.push(`no cabe ${quien}`);
    if (r.right > innerWidth + 1 || r.left < -1) malos.push(`se sale ${quien}`);
  }
  if (document.documentElement.scrollWidth > innerWidth) malos.push(`barra horizontal de ${document.documentElement.scrollWidth - innerWidth} px`);
  const v = document.querySelector('#vista-ordenes'), p = document.querySelector('.panel-turnos');
  if (v.offsetWidth && p) { const x = v.getBoundingClientRect(), y = p.getBoundingClientRect();
    if (x.right > y.left && x.left < y.right && x.top < y.bottom && x.bottom > y.top) malos.push(`Órdenes se monta ${Math.round(x.right - y.left)} px sobre Turnos`); }
  const rueda = document.querySelector('.o-rueda'); if (rueda && rueda.scrollWidth > rueda.clientWidth + 1) malos.push(`la hoja se corre ${rueda.scrollWidth - rueda.clientWidth} px a un lado`);
  return { textos, malos };
}
