"""La página de verdad en Chromium, con los dos procesos de verdad: lo que hace una persona, de principio a fin."""

from __future__ import annotations

import json
import random
import re
import shutil
from base64 import b64encode
from datetime import date
from pathlib import Path

import pytest
from capturas_sinteticas import dibujar_effi, inventar
from disposicion import ANCHOS, entrar, identificarse
from pila import Pila, hay_lector
from playwright.sync_api import expect, sync_playwright
from prueba_libro import abrir_con_libreoffice, numero

pytestmark = [pytest.mark.navegador, pytest.mark.ocr, pytest.mark.skipif(not hay_lector(), reason="faltan los modelos (ORDENES_MODELOS)")]
FOTOS = Path(__file__).resolve().parents[2] / ".local" / "pantallas"

# Entrega una imagen por un evento de pegar o de soltar, como lo hace el sistema.
TRAER = """([como, base64]) => {
  const archivo = new File([Uint8Array.from(atob(base64), c => c.charCodeAt(0))], 'captura.png', { type: 'image/png' });
  const datos = new DataTransfer(); datos.items.add(archivo);
  if (como === 'pegar') document.dispatchEvent(new ClipboardEvent('paste', { clipboardData: datos, bubbles: true, cancelable: true }));
  else for (const tipo of ['dragover', 'drop'])
    document.querySelector('.o-bandeja').dispatchEvent(new DragEvent(tipo, { dataTransfer: datos, bubbles: true, cancelable: true }));
}"""
CONTRASTE = (Path(__file__).parent / "contraste.js").read_text("utf-8")


@pytest.fixture(scope="module")
def pila(tmp_path_factory):
    with Pila(tmp_path_factory.mktemp("pila")) as p:
        yield p


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        yield navegador
        navegador.close()


def captura(carpeta: Path, n: int, semilla: int, nombre: str = "captura.png"):
    azar = random.Random(semilla)
    hecha = dibujar_effi(inventar(n, azar, date(2026, 12, 15)), azar)
    hecha.imagen.save(carpeta / nombre)
    return carpeta / nombre, hecha.ordenes


@pytest.fixture
def abrir(pila, chromium, request):
    """Abre una pestaña activada. Al final comprueba que nada falló en la consola y que nada salió de la máquina."""
    abiertas, quejas, afuera = [], [], []

    def nueva(nombre: str = "Elena", ancho: int = 1366, alto: int = 768, llave: str | None = None):
        contexto = chromium.new_context(viewport={"width": ancho, "height": alto}, reduced_motion="reduce", accept_downloads=True)
        contexto.set_default_timeout(20_000)
        contexto.on("request", lambda r: afuera.append(r.url) if not r.url.startswith((pila.url, "blob:", "data:")) else None)
        contexto.on("weberror", lambda e: quejas.append(str(e.error)))
        contexto.on("console", lambda m: quejas.append(m.text) if m.type in ("error", "warning") and "status of" not in m.text else None)
        pagina = contexto.new_page()
        entrar(pagina, pila.url, "4821")
        identificarse(pagina)
        pagina.click("[data-vista=ordenes]")
        pagina.fill("#o-llave", llave or pila.llave(nombre))
        pagina.locator("#vista-ordenes").get_by_role("button", name="Activar").click()
        pagina.wait_for_selector(".o-bandeja")
        abiertas.append(contexto)
        return pagina

    yield nueva
    for c in abiertas:
        c.close()
    assert not quejas and not afuera, (quejas, afuera)


def elegir_dia(pagina, dia: int, mes: str):
    for rotulo, valor in (("Mes", mes), ("Día", str(dia))):
        pagina.locator(".o-cab .o-campo", has_text=rotulo).locator("select").select_option(label=valor)
        pagina.wait_for_timeout(150)
    expect(pagina.locator(".o-arriba h2")).to_have_text(f"{dia} de {mes} de 2026")


def hoja(pagina) -> list[list[str]]:
    return pagina.locator(".o-hoja tbody tr[data-id]").evaluate_all("fs => fs.map(f => [...f.cells].map(c => c.innerText.trim()))")


def pasar(pagina):
    pagina.get_by_role("button", name=re.compile(r"Pasar \d+ a la hoja")).click()
    pagina.wait_for_selector(".o-bandeja")


def prueba_el_recorrido_completo(abrir, pila, tmp_path):
    g = abrir("Elena")
    elegir_dia(g, 14, "diciembre")
    leidas = []
    for i, como in enumerate(("pegar", "soltar", "elegir")):  # los tres caminos, cada uno con su captura
        archivo, ordenes = captura(tmp_path, 2, 100 + i, f"c{i}.png")
        if como == "elegir":
            g.set_input_files("#o-archivo", str(archivo))
        else:
            g.evaluate(TRAER, [como, b64encode(archivo.read_bytes()).decode()])
        g.wait_for_selector(".o-foto")
        assert g.locator(".o-leida").count() == 2, como
        if i == 2:  # corregir antes de pasar
            g.locator(".o-leida input[data-campo=cliente]").fill("Corregido A Mano SAS")
            g.locator(".o-leida input[data-campo=cliente]").press("Tab")
            expect(g.locator(".o-leida input[data-campo=cliente]")).to_have_value("Corregido A Mano SAS")
        pasar(g)
        leidas += ordenes
    filas = hoja(g)
    assert sorted(f[2] for f in filas) == sorted(o["numero"] for o in leidas)
    assert sum("Corregido A Mano SAS" in f[3] for f in filas) == 1
    # todas son del 15 y el día elegido es el 14: marcar revisada pide confirmar
    g.locator(".o-estado").first.click()
    g.get_by_role("button", name="Sí, está bien").click()
    expect(g.locator(".o-estado.si")).to_have_count(1)
    # editar una celda de la hoja la guarda, con Enter
    celda = g.locator(".o-hoja tbody tr").nth(1).locator("[data-campo=cliente]")
    celda.click()
    g.keyboard.press("Control+A")
    g.keyboard.type("Editado En La Hoja")
    g.keyboard.press("Enter")
    expect(g.locator(".o-hoja tbody tr").nth(1).locator("[data-campo=cliente]")).to_have_text("Editado En La Hoja")
    g.wait_for_timeout(300)
    antes = hoja(g)
    with g.expect_download() as bajada:
        g.get_by_role("button", name="Libro del mes").click()
    libro = Path(bajada.value.path()).read_bytes()
    assert bajada.value.suggested_filename == "Órdenes 2026-12.ods"
    # recargar: los mismos datos y sin volver a pedir la llave
    g.reload()
    g.locator("#panel-yo-sel option").nth(1).wait_for(state="attached")
    identificarse(g)
    g.click("[data-vista=ordenes]")
    elegir_dia(g, 14, "diciembre")
    assert hoja(g) == antes
    if shutil.which("soffice"):
        pestana = next(v for k, v in abrir_con_libreoffice(libro, tmp_path).items() if "14" in k)
        assert len(pestana) - 2 == len(antes)  # sin el título y sin el total
        en_pantalla = [numero(x.inner_text()) for x in g.locator(".o-total .o-num").all()]
        assert [numero(x) for x in pestana[-1][4:8]] == en_pantalla and pestana[-1][0] == "Total del día"
        for del_libro, de_la_hoja in zip(pestana[1:-1], antes, strict=True):
            assert del_libro[2] == de_la_hoja[2] and del_libro[3] == " ".join(de_la_hoja[3].split())
            assert [numero(x) for x in del_libro[4:8]] == [numero(x) for x in de_la_hoja[4:8]]
            assert del_libro[1][:5] == de_la_hoja[1] and del_libro[8].startswith(de_la_hoja[9])


def prueba_el_total_del_dia_cambia_al_corregir_y_al_quitar(abrir, tmp_path):
    g = abrir("Pilar")
    elegir_dia(g, 5, "diciembre")
    expect(g.locator(".o-total")).to_have_count(0)  # sin órdenes no hay nada que sumar
    archivo, ordenes = captura(tmp_path, 3, 360)
    g.set_input_files("#o-archivo", str(archivo))
    g.wait_for_selector(".o-foto")
    pasar(g)

    def totales() -> list[float]:
        return [numero(x) for x in g.locator(".o-total .o-num").all_inner_texts()]

    suma = [float(sum(o[c] for o in ordenes)) for c in ("bruto", "descuento", "subtotal", "neto")]
    assert totales() == pytest.approx(suma)
    expect(g.locator(".o-total")).to_contain_text("3 órdenes · 3 por revisar")
    g.get_by_role("button", name="Revisadas 0").click()
    assert totales() == pytest.approx(suma)  # el filtro no cambia el total: es el del día
    g.get_by_role("button", name="Todas 3").click()
    celda = g.locator(".o-hoja tbody tr").first.locator("[data-campo=neto]")
    antes = numero(celda.inner_text())
    for escrito, queda in (("1000", 1000), ("", 0)):
        celda.click()
        g.keyboard.press("Control+A")
        g.keyboard.type(escrito) if escrito else g.keyboard.press("Delete")
        g.keyboard.press("Enter")
        g.wait_for_timeout(400)
        assert totales()[3] == pytest.approx(suma[3] - antes + queda)
    expect(g.locator(".o-total")).to_contain_text("faltan valores en 1")
    g.locator(".o-quitar").first.click()
    g.get_by_role("button", name="Quitar", exact=True).click()
    expect(g.locator(".o-total")).to_contain_text("2 órdenes")
    assert totales()[3] == pytest.approx(suma[3] - antes)


def prueba_seguir_escribiendo_mientras_se_guarda_no_pierde_nada(abrir, tmp_path):
    """Corrige el bruto, pasa con Tab al descuento y sigue escribiendo; la respuesta del servidor llega a mitad."""
    g = abrir("Sonia")
    elegir_dia(g, 6, "diciembre")
    g.set_input_files("#o-archivo", str(captura(tmp_path, 1, 370)[0]))
    g.wait_for_selector(".o-foto")
    pasar(g)
    enviados = []

    def demorar(ruta):
        enviados.append((ruta.request.post_data_json["campo"], ruta.request.post_data_json["valor"]))
        g.wait_for_timeout(500)
        ruta.continue_()

    g.route("**/editar", demorar)
    fila = g.locator(".o-hoja tbody tr").first
    fila.locator("[data-campo=bruto]").click()
    g.keyboard.press("Control+A")
    g.keyboard.type("777000")
    g.keyboard.press("Tab")
    g.keyboard.press("Control+A")
    g.keyboard.type("123456", delay=180)  # tarda más que la respuesta
    expect(fila.locator("[data-campo=descuento]")).to_have_text("123456")
    g.keyboard.press("Enter")
    g.wait_for_timeout(1200)
    assert enviados == [("bruto", "777000"), ("descuento", "123456")]
    g.reload()
    g.locator("#panel-yo-sel option").nth(1).wait_for(state="attached")
    identificarse(g)
    g.click("[data-vista=ordenes]")
    elegir_dia(g, 6, "diciembre")
    assert [numero(x) for x in hoja(g)[0][4:6]] == [777000, 123456]


def prueba_los_tres_caminos_leen_lo_mismo(abrir, tmp_path):
    g = abrir("Irma")
    archivo, _ = captura(tmp_path, 2, 300)
    vistos = []
    for como in ("pegar", "soltar", "elegir"):
        if como == "elegir":
            g.set_input_files("#o-archivo", str(archivo))
        else:
            g.evaluate(TRAER, [como, b64encode(archivo.read_bytes()).decode()])
        g.wait_for_selector(".o-foto")
        vistos.append(g.locator(".o-leida").all_inner_texts())
        g.get_by_role("button", name="Descartar").click()
    assert vistos[0] == vistos[1] == vistos[2] and len(vistos[0]) == 2


def prueba_la_captura_no_queda_en_el_navegador(abrir, tmp_path):
    g = abrir("Julia")
    g.evaluate("() => { window.vivas = new Set(); const c = URL.createObjectURL, r = URL.revokeObjectURL;"
               " URL.createObjectURL = b => { const u = c.call(URL, b); vivas.add(u); return u; };"
               " URL.revokeObjectURL = u => { vivas.delete(u); r.call(URL, u); }; }")  # fmt: skip
    g.set_input_files("#o-archivo", str(captura(tmp_path, 1, 310)[0]))
    g.wait_for_selector(".o-foto")
    assert g.evaluate("vivas.size") == 1
    pasar(g)
    assert g.evaluate("vivas.size") == 0 and g.locator(".o-foto").count() == 0
    guardado = g.evaluate(
        "async () => JSON.stringify([{...localStorage}, {...sessionStorage}, await indexedDB.databases(), await caches.keys()])"
    )
    assert "ORA-" not in guardado and "image" not in guardado and json.loads(guardado)[2:] == [[], []]


def prueba_un_nombre_con_html_se_ve_como_texto(abrir, tmp_path):
    g = abrir("Karen")
    elegir_dia(g, 3, "diciembre")
    g.set_input_files("#o-archivo", str(captura(tmp_path, 1, 320)[0]))
    g.wait_for_selector(".o-foto")
    malo = '<img src=x onerror="window.paso=1"><b>Ana</b>'
    g.locator("input[data-campo=cliente]").fill(malo)
    g.locator("input[data-campo=cliente]").press("Tab")
    g.wait_for_timeout(400)
    pasar(g)
    assert malo in hoja(g)[0][3] and g.locator(".o-hoja tbody img, .o-hoja tbody b").count() == 0
    assert g.evaluate("window.paso") is None


def prueba_doble_clic_y_dos_pestanas(abrir, pila, tmp_path):
    g = abrir("Laura")
    elegir_dia(g, 4, "diciembre")
    g.set_input_files("#o-archivo", str(captura(tmp_path, 2, 330)[0]))
    g.wait_for_selector(".o-foto")
    g.get_by_role("button", name="Pasar 2 a la hoja").dblclick()
    g.wait_for_selector(".o-bandeja")
    assert len(hoja(g)) == 2
    otra = g.context.new_page()  # la misma persona, en otra pestaña del mismo navegador: no pide llave
    otra.goto(pila.url)
    otra.locator("#panel-yo-sel option").nth(1).wait_for(state="attached")
    identificarse(otra)
    otra.click("[data-vista=ordenes]")
    elegir_dia(otra, 4, "diciembre")
    celda = ".o-hoja tbody tr:first-child [data-campo=cliente]"
    for pagina, texto in ((g, "Primero Que Guarda"), (otra, "Segundo Con Datos Viejos")):
        pagina.locator(celda).click()
        pagina.keyboard.press("Control+A")
        pagina.keyboard.type(texto)
        pagina.keyboard.press("Enter")
        pagina.wait_for_timeout(400)
    expect(otra.locator(celda)).to_have_text("Primero Que Guarda")  # no pisó: muestra cómo quedó
    expect(otra.locator(".o-aviso.si")).to_contain_text("Alguien cambió esta orden")


def prueba_la_fila_muestra_el_puesto_y_se_puede_cancelar(abrir, pila, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    g = abrir("Marcela")
    pesada = captura(tmp_path, 6, 340, "pesada.png")[0].read_bytes()
    clientes = [pila.cliente(f"Colega {x}") for x in "ABC"]
    with ThreadPoolExecutor(3) as hilos:
        pedidos = [hilos.submit(c.leer, pesada) for c in clientes]
        g.wait_for_timeout(700)
        g.set_input_files("#o-archivo", str(captura(tmp_path, 1, 341)[0]))
        expect(g.locator(".o-bandeja h2")).to_contain_text("antes que la tuya")
        expect(g.locator(".o-bandeja .o-sub")).to_contain_text("Falta más o menos")
        g.get_by_role("button", name="Cancelar").click()
        expect(g.locator(".o-bandeja h2")).to_have_text("Trae la captura de EFFI")
        g.set_input_files("#o-archivo", str(captura(tmp_path, 1, 342)[0]))  # y puede traer otra enseguida
        g.wait_for_selector(".o-foto", timeout=40_000)
        assert [p.result().status_code for p in pedidos] == [200] * 3


def prueba_lo_que_no_es_imagen_y_lo_que_no_trae_ordenes(abrir, tmp_path):
    from PIL import Image

    g = abrir("Nubia")
    (tmp_path / "hoja.csv").write_text("a,b")
    g.set_input_files("#o-archivo", str(tmp_path / "hoja.csv"))
    expect(g.locator(".o-nota")).to_contain_text("no es una imagen")
    Image.new("RGB", (900, 400), "white").save(tmp_path / "blanca.png")
    g.set_input_files("#o-archivo", str(tmp_path / "blanca.png"))
    expect(g.locator(".o-nota")).to_contain_text(re.compile("No encontré|ninguna orden", re.I))


def prueba_una_imagen_de_mas_de_un_mega_se_reduce_sola(abrir, tmp_path):
    from PIL import Image

    g = abrir("Olga")
    archivo, ordenes = captura(tmp_path, 2, 350)
    imagen = Image.open(archivo).convert("RGB")
    ruido = Image.effect_noise((imagen.width, 500), 90).convert("RGB")  # el ruido no comprime: pasa de 1 MB
    grande = Image.new("RGB", (imagen.width, imagen.height + 500), "white")
    grande.paste(imagen, (0, 0))
    grande.paste(ruido, (0, imagen.height))
    grande.save(tmp_path / "grande.png")
    assert (tmp_path / "grande.png").stat().st_size > 1_000_000
    with g.expect_request("**/api/ordenes/leer") as pedido:
        g.set_input_files("#o-archivo", str(tmp_path / "grande.png"))
    assert pedido.value.headers["content-type"] == "image/webp"
    g.wait_for_selector(".o-foto", timeout=40_000)
    assert {o["numero"] for o in ordenes} <= set(g.locator(".o-leida").evaluate_all(
        "fs => fs.map(f => f.querySelector('[data-campo=numero]')?.value || f.children[2].textContent)"))  # fmt: skip


def prueba_anular_el_acceso_saca_a_la_persona(abrir, pila):
    jefa = abrir("Elena")
    jefa.get_by_role("button", name="Llaves").click()
    jefa.get_by_placeholder("Nombre del asesor").fill("Rocío")
    jefa.get_by_role("button", name="Crear llave").click()
    llave = jefa.locator(".o-clave code").inner_text()
    assert re.fullmatch(r"[\w-]{43}", llave)
    asesora = abrir(llave=llave)
    assert asesora.get_by_role("button", name="Llaves").count() == 0
    jefa.locator(".o-persona", has_text="Rocío").get_by_role("button", name="Anular").click()
    jefa.locator("dialog").last.get_by_role("button", name="Anular").click()
    expect(jefa.locator(".o-persona", has_text="Rocío").get_by_role("button")).to_have_count(0)
    asesora.locator(".o-cab select").first.select_option(index=0)
    expect(asesora.locator("#o-llave")).to_be_visible()


def prueba_al_vencer_el_pin_no_queda_ningun_cliente_en_la_pagina(abrir, tmp_path):
    g = abrir("Teresa")
    elegir_dia(g, 1, "diciembre")
    for semilla, pasa in ((380, True), (381, False)):  # unas en la hoja y otra a medio revisar
        g.set_input_files("#o-archivo", str(captura(tmp_path, 1, semilla)[0]))
        g.wait_for_selector(".o-foto")
        if pasa:
            pasar(g)
    assert "ORA-" in g.locator("#vista-ordenes").inner_html()
    g.context.clear_cookies(name="sesion")
    g.locator(".o-cab select").first.select_option(label="2")
    g.locator("#gate-pin").wait_for()
    assert g.locator("#vista-ordenes").inner_html() == "" and g.locator("img[src^=blob]").count() == 0
    g.locator("#gate-pin").press_sequentially("4821")
    g.locator("#gate").wait_for(state="hidden")
    g.wait_for_timeout(500)
    if g.locator("#app-principal.bloqueado").count():
        identificarse(g)
    expect(g.locator(".o-bandeja")).to_be_visible()  # la llave no se pide otra vez


def prueba_desactivar_este_equipo(abrir):
    g = abrir("Ursula")
    g.get_by_role("button", name="Desactivar este equipo").click()
    g.get_by_role("button", name="Desactivar", exact=True).click()
    expect(g.locator("#o-llave")).to_be_visible()


# ---------- que se vea bien


@pytest.mark.parametrize("tema", ["dark", "light"])
@pytest.mark.parametrize("ancho", list(ANCHOS))
def prueba_nada_cortado_y_contraste_aa(abrir, tmp_path, ancho, tema):
    """Cada texto visible, contra lo que tiene detrás: 4,5 a 1, o 3 a 1 si es grande. Y nada se sale ni se monta."""
    w, h = ANCHOS[ancho]
    g = abrir("Elena", w, h)
    FOTOS.mkdir(parents=True, exist_ok=True)
    g.click(f"#toggle-tema [data-tema={tema}]")
    elegir_dia(g, {"chica": 7, "portatil": 8, "grande": 9}[ancho] + (tema == "light") * 10 - (tema == "light") * 7, "noviembre")
    malos, vistos = [], 0

    def revisar(momento: str):
        nonlocal vistos
        g.mouse.move(2, 2)
        g.wait_for_timeout(450)
        g.screenshot(path=str(FOTOS / f"{ancho}-{tema}-{momento}.png"))
        r = g.evaluate(CONTRASTE)
        vistos += r["textos"]
        malos.extend((momento, x) for x in r["malos"])

    revisar("1-bandeja")
    semilla = 400 + w + (tema == "light")
    g.set_input_files("#o-archivo", str(captura(tmp_path, 4, semilla)[0]))
    g.wait_for_selector(".o-foto", timeout=40_000)
    revisar("2-leida")
    pasar(g)
    g.locator(".o-estado").first.click()
    g.get_by_role("button", name="Sí, está bien").wait_for()
    revisar("3-confirmar")
    g.get_by_role("button", name="Sí, está bien").click()
    expect(g.locator(".o-estado.si")).to_have_count(1)
    g.wait_for_timeout(3800)  # que se vaya el aviso
    revisar("4-hoja")
    g.get_by_role("button", name="Llaves").click()
    g.wait_for_selector(".o-persona")
    revisar("5-llaves")
    g.get_by_role("button", name="Cerrar").click()
    for vista in ("retail", "mayorista", "tienda", "tabla"):
        g.click(f"[data-vista={vista}]")
        revisar(f"6-{vista}")
    assert vistos > 250  # de verdad había qué medir
    assert not malos, malos[:12]


@pytest.mark.parametrize("ancho", list(ANCHOS))
def prueba_la_pantalla_de_la_llave(pila, chromium, ancho):
    w, h = ANCHOS[ancho]
    contexto = chromium.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce")
    g = contexto.new_page()
    entrar(g, pila.url, "4821")
    identificarse(g)
    g.click("[data-vista=ordenes]")
    g.fill("#o-llave", "una-llave-mala")
    g.keyboard.press("Enter")
    expect(g.locator(".o-llave .o-error")).to_contain_text("Esa llave no sirve")
    for tema in ("dark", "light"):
        g.click(f"#toggle-tema [data-tema={tema}]")
        g.wait_for_timeout(400)
        g.screenshot(path=str(FOTOS / f"{ancho}-{tema}-0-llave.png"))
        assert not g.evaluate(CONTRASTE)["malos"]
    contexto.close()
