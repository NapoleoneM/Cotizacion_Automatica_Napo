"""Mide dónde queda cada elemento de la calculadora, pestaña por pestaña, para comparar una versión con otra.

python tests/disposicion.py <url> <salida.json> [carpeta de capturas]
"""

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

# La app se usa solo en computador (operador, 2026-12-15).
ANCHOS = {"chica": (1280, 720), "portatil": (1366, 768), "grande": (1920, 1080)}
PESTANAS = ("retail", "mayorista", "tienda", "tabla")
EMOJIS = re.compile("[←-⯿️\U0001f000-\U0001faff]")

MEDIR = """() => {
  const visibles = [];
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('#gate') || e.closest('svg') || ['SCRIPT', 'OPTION', 'BR'].includes(e.tagName)) continue;
    if (e.closest('#vista-ordenes') || e.dataset.vista === 'ordenes') continue;
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(e).visibility === 'hidden') continue;
    const propio = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join(' ').trim();
    const control = ['BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'CANVAS', 'IMG', 'PRE'].includes(e.tagName);
    if (!propio && !control && !e.id) continue;
    visibles.push({ quien: e.tagName.toLowerCase() + (e.id ? '#' + e.id : '.' + (e.className || '').toString().split(' ')[0]),
      texto: e.tagName === 'PRE' ? '' : propio, hoja: !!propio || control,
      zona: e.closest('.panel-turnos') ? 'turnos' : e.closest('.cabecera') ? 'cabecera' : e.closest('.tabs') ? 'pestanas' : 'centro',
      x: Math.round(r.x), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height) });
  }
  return visibles;
}"""


def entrar(pagina, url, pin):
    pagina.goto(url)
    pagina.locator("#gate-pin").wait_for(state="visible")
    pagina.locator("#gate-pin").press_sequentially(pin)
    pagina.locator("#gate").wait_for(state="hidden")
    pagina.locator("#panel-yo-sel option").nth(1).wait_for(state="attached")
    pagina.locator("#panel-sello").wait_for()  # el reloj es una imagen: sin cargar no ocupa lugar


def identificarse(pagina, nombre="Marta"):
    pagina.select_option("#panel-yo-sel", nombre)
    pagina.select_option("#mi-estado", "en_chat")
    pagina.locator("#app-principal:not(.bloqueado)").wait_for()


def llenar(pagina):
    """El mismo contenido siempre, para que lo único que cambie sea el estilo."""
    pagina.fill("#filas-retail .nombre", "Cadena tejido cubano 60 cm")
    pagina.fill("#filas-retail .dinero", "1850000")
    pagina.click("#add-retail")
    pagina.locator("#filas-retail .nombre").nth(1).fill("Topos bola 5 mm")
    pagina.locator("#filas-retail .dinero").nth(1).fill("320000")
    pagina.check("#ret-envio-chk")
    pagina.click("[data-vista=mayorista]")
    pagina.fill("#filas-mayorista .nombre", "Pulso barbada")
    pagina.fill("#filas-mayorista .peso", "12,5")
    pagina.select_option("#filas-mayorista select >> nth=0", "Nacional")
    pagina.click("#add-otro")
    pagina.fill("#filas-otros .nombre", "Estuche")
    pagina.fill("#filas-otros .dinero", "15000")
    pagina.click("[data-vista=tienda]")
    pagina.fill("#tienda-peso", "2,5")
    pagina.click("[data-vista=retail]")


def medir(url, capturas=None):
    salida = {}
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        for rol, pin in (("asesor", "4821"), ("jefa", "9173")):
            for nombre, (ancho, alto) in ANCHOS.items():
                contexto = navegador.new_context(viewport={"width": ancho, "height": alto}, reduced_motion="reduce")
                pagina = contexto.new_page()
                entrar(pagina, url, pin)
                if rol == "asesor":
                    salida[f"{rol} {nombre} bloqueada"] = pagina.evaluate(MEDIR)
                    identificarse(pagina)
                llenar(pagina)
                for formulario in ("#btn-abrir-ajuste", "#btn-abrir-novedad"):
                    pagina.click(formulario)
                for vista in PESTANAS:
                    pagina.click(f"[data-vista={vista}]")
                    pagina.wait_for_timeout(700)
                    salida[f"{rol} {nombre} {vista}"] = pagina.evaluate(MEDIR)
                    if capturas:
                        for tema in ("dark", "light"):
                            pagina.click(f"#toggle-tema [data-tema={tema}]")
                            pagina.wait_for_timeout(350)
                            pagina.screenshot(path=str(Path(capturas) / f"{rol}-{nombre}-{vista}-{tema}.png"), full_page=ancho < 1300)
                contexto.close()
        navegador.close()
    for elementos in salida.values():
        for e in elementos:
            e["texto"] = " ".join(EMOJIS.sub("", e["texto"]).split()).lower()
    return salida


if __name__ == "__main__":
    carpeta = sys.argv[3] if len(sys.argv) > 3 else None
    if carpeta:
        Path(carpeta).mkdir(parents=True, exist_ok=True)
    datos = medir(sys.argv[1], carpeta)
    Path(sys.argv[2]).write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print({k: len(v) for k, v in datos.items()})
