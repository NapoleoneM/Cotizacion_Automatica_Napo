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
            assert del_libro[1][:5] == de_la_hoja[1] and del_libro[8] == de_la_hoja[8] and del_libro[9].startswith(de_la_hoja[10])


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
    for escrito, queda in (("1500000", 1500000), ("", 0)):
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


def traer(g, archivo):
    g.set_input_files("#o-archivo", str(archivo))
    g.wait_for_selector(".o-foto")


def escribir(g, texto, **como):
    g.keyboard.press("Control+A")
    g.keyboard.type(texto, **como)


def prueba_corregir_rapido_en_la_tarjeta_no_mezcla_ni_pierde_letras(abrir, tmp_path):
    """Con la red lenta, la respuesta de un dato llega mientras se escribe el siguiente."""
    g = abrir("Vilma")
    elegir_dia(g, 7, "diciembre")
    traer(g, captura(tmp_path, 2, 390)[0])
    demoras = iter((700, 50, 400, 50, 300))

    def demorar(ruta):
        g.wait_for_timeout(next(demoras, 100))
        ruta.continue_()

    g.route("**/validar", demorar)
    caja = {c: g.locator(f".o-leida.activa input[data-campo={c}]") for c in ("cliente", "bruto", "descuento", "subtotal")}
    caja["cliente"].click()
    escribir(g, "Pedro Páramo Rulfo")
    g.keyboard.press("Tab")
    escribir(g, "1500000", delay=120)
    g.keyboard.press("Tab")
    escribir(g, "150000", delay=120)
    expect(caja["cliente"]).to_have_value("Pedro Páramo Rulfo")
    caja["subtotal"].click()
    escribir(g, "1350000")
    pasar(g)  # sin salir del último cuadro: también va
    fila = next(f for f in hoja(g) if f[3] == "Pedro Páramo Rulfo")
    assert [numero(x) for x in fila[4:7]] == [1500000, 150000, 1350000] and len(hoja(g)) == 2


def prueba_un_valor_que_no_sirve_no_arrastra_al_siguiente(abrir, tmp_path):
    g = abrir("Wendy")
    elegir_dia(g, 8, "diciembre")
    traer(g, captura(tmp_path, 1, 391)[0])
    g.route("**/validar", lambda r: (g.wait_for_timeout(300), r.continue_()))
    cliente, bruto = (g.locator(f".o-leida.activa input[data-campo={c}]") for c in ("cliente", "bruto"))
    era = bruto.input_value()
    bruto.click()
    escribir(g, "doce mil")
    cliente.click()
    escribir(g, "Este Sí Queda")
    g.keyboard.press("Tab")
    expect(g.locator(".o-aviso")).to_contain_text("Total bruto: Escribe un valor positivo")
    expect(bruto).to_have_value(era)
    expect(cliente).to_have_value("Este Sí Queda")
    bruto.click()
    escribir(g, "otra vez mal")
    g.get_by_role("button", name="Pasar 1 a la hoja").click()
    g.wait_for_timeout(900)
    assert g.locator(".o-foto").count() == 1 and not hoja(g)  # no pasa con algo mal escrito
    pasar(g)
    assert hoja(g)[0][3] == "Este Sí Queda"


def prueba_dos_cambios_seguidos_en_la_misma_orden_no_chocan(abrir, tmp_path):
    g = abrir("Ximena")
    elegir_dia(g, 9, "diciembre")
    traer(g, captura(tmp_path, 1, 392)[0])
    pasar(g)
    g.route("**/editar", lambda r: (g.wait_for_timeout(400), r.continue_()))
    g.route("**/estado", lambda r: (g.wait_for_timeout(200), r.continue_()))
    celda = {c: g.locator(f".o-hoja tbody tr [data-campo={c}]") for c in ("bruto", "descuento", "subtotal", "neto")}
    for campo, valor in (("bruto", "900000"), ("descuento", "100000"), ("subtotal", "800000"), ("neto", "800000")):
        celda[campo].click()
        escribir(g, valor)
    g.keyboard.press("Enter")
    g.locator(".o-estado").click()
    g.get_by_role("button", name="Sí, está bien").click()  # la fecha de la captura es de otro día
    expect(g.locator(".o-estado.si")).to_have_count(1)
    assert "Alguien cambió" not in g.locator(".o-aviso").inner_text()
    assert [numero(x) for x in hoja(g)[0][4:8]] == [900000, 100000, 800000, 800000]


def prueba_si_otra_persona_cambio_el_mismo_dato_no_se_le_pisa(abrir, pila, tmp_path):
    g = abrir("Yolanda")
    elegir_dia(g, 10, "diciembre")
    traer(g, captura(tmp_path, 1, 393)[0])
    pasar(g)
    jefa = pila.cliente("Rebeca")
    orden = next(o for o in jefa.get("/api/ordenes/hoja/2026-12-10").json()["ordenes"] if o["asesor"] == "Yolanda")
    celda = g.locator(".o-hoja tbody tr [data-campo=cliente]")
    celda.click()
    escribir(g, "Lo Mío")
    cambio = {"version": orden["version"], "campo": "cliente", "valor": "Lo De La Jefa"}
    assert jefa.post(f"/api/ordenes/{orden['id']}/editar", json=cambio).status_code == 200
    g.keyboard.press("Enter")
    expect(g.locator(".o-aviso")).to_contain_text("Alguien cambió esta orden")
    expect(celda).to_have_text("Lo De La Jefa")


def prueba_sin_red_el_dia_y_sus_ordenes_no_se_separan(abrir, tmp_path):
    g = abrir("Zoraida")
    elegir_dia(g, 11, "diciembre")
    traer(g, captura(tmp_path, 1, 394)[0])
    pasar(g)
    antes = hoja(g)
    g.route("**/hoja/2026-12-12", lambda r: r.fulfill(status=503, json={"error": "Sin servicio"}))
    g.locator(".o-cab .o-campo", has_text="Día").locator("select").select_option(label="12")
    expect(g.locator(".o-aviso")).to_contain_text("Sin servicio")
    expect(g.locator(".o-arriba h2")).to_have_text("11 de diciembre de 2026")
    assert hoja(g) == antes and g.locator(".o-cab .o-campo", has_text="Día").locator("select").input_value() == "11"


def prueba_con_la_pagina_abierta_se_pasa_al_dia_nuevo(abrir):
    g = abrir("Amalia")
    expect(g.locator(".o-arriba h2")).to_have_text("15 de diciembre de 2026")

    def manana(ruta):
        if ruta.request.url.endswith("/hoja/2026-12-16"):
            ruta.fulfill(json={"hoy": "2026-12-16", "dia": "2026-12-16", "ordenes": [], "dias": []})
        else:
            r = ruta.fetch()
            ruta.fulfill(response=r, json={**r.json(), "hoy": "2026-12-16"})

    g.route(re.compile(r"/api/ordenes/(sesion|hoja/.*)$"), manana)
    g.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(g.locator(".o-arriba h2")).to_have_text("16 de diciembre de 2026")
    elegir_dia(g, 14, "diciembre")  # quien está mirando otro día se queda donde está
    g.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    g.wait_for_timeout(500)
    expect(g.locator(".o-arriba h2")).to_have_text("14 de diciembre de 2026")


def prueba_dolares_y_pesos_se_suman_aparte(abrir, tmp_path):
    g = abrir("Berta")
    elegir_dia(g, 13, "diciembre")
    traer(g, captura(tmp_path, 2, 395)[0])
    pasar(g)
    expect(g.locator(".o-total")).to_have_count(1)
    moneda = g.locator(".o-hoja tbody tr").first.locator(".o-moneda")
    expect(moneda).to_have_text("COP")  # la tienda de la captura es «Joyas Colombia»
    moneda.click()
    expect(g.locator(".o-hoja tbody tr").first.locator(".o-moneda")).to_have_text("USD")
    expect(g.locator(".o-total")).to_have_count(2)
    pesos, dolares = g.locator(".o-total").all()
    expect(pesos).to_contain_text("Total en pesos1 orden")
    expect(dolares).to_contain_text("Total en dólares1 orden")
    assert numero(dolares.locator(".o-num").last.inner_text()) == numero(hoja(g)[0][7])
    assert numero(pesos.locator(".o-num").last.inner_text()) == numero(hoja(g)[1][7])
    # El filtro deja las órdenes de una moneda, su total y sus cuentas (operador: «para ver USD y COP»).
    botones = g.locator(".o-grupo button")
    assert botones.all_inner_texts() == ["Ambas", "COP 1", "USD 1", "Todas 2", "Pendientes 2", "Revisadas 0"]
    peso, dolar = hoja(g)[1], hoja(g)[0]
    for boton, queda, titulo in (("USD 1", dolar, "Total en dólares"), ("COP 1", peso, "Total en pesos")):
        g.get_by_role("button", name=boton).click()
        assert hoja(g) == [queda] and g.locator(".o-total").count() == 1
        expect(g.locator(".o-total")).to_contain_text(titulo)
        assert numero(g.locator(".o-total .o-num").last.inner_text()) == numero(queda[7])
        assert botones.all_inner_texts()[3:] == ["Todas 1", "Pendientes 1", "Revisadas 0"]
    g.get_by_role("button", name="Revisadas 0").click()
    expect(g.locator(".o-hoja td.vacia")).to_have_text("No hay órdenes con ese filtro")
    traer(g, captura(tmp_path, 1, 398)[0])
    pasar(g)  # lo recién pasado se ve, aunque hubiera un filtro puesto
    assert len(hoja(g)) == 3


def prueba_las_pestanas_de_los_dias_y_el_marco_sobre_la_captura(abrir, tmp_path):
    g = abrir("Carlota")
    for dia, semilla in ((1, 396), (2, 397)):
        elegir_dia(g, dia, "diciembre")
        archivo, ordenes = captura(tmp_path, 3, semilla)
        traer(g, archivo)
        for i in range(3):  # el marco cae sobre la orden que se está mirando
            if i:
                g.locator(".o-leida").nth(i).click()
            g.wait_for_timeout(350)
            marco, foto = g.locator(".o-foto i").bounding_box(), g.locator(".o-foto").bounding_box()
            alto = g.locator(".o-foto img").evaluate("x => x.getBoundingClientRect().height / x.naturalHeight")
            arriba = g.locator(".o-foto img").bounding_box()["y"]
            esta = g.locator(".o-leida.activa input[data-campo=numero]").input_value()
            assert esta == ordenes[i]["numero"]
            centro = (marco["y"] + marco["height"] / 2 - arriba) / alto  # en píxeles de la captura
            total = g.locator(".o-foto img").evaluate("x => x.naturalHeight")
            assert i * total / 3 - 25 < centro < (i + 1) * total / 3 + 25, (i, centro, total)
            assert foto["y"] - 1 <= marco["y"] and marco["y"] + marco["height"] <= foto["y"] + foto["height"] + 1
        pasar(g)
    dias = g.locator(".o-dias button")
    assert dias.all_inner_texts()[:2] == ["1", "2"] and "pendiente" in dias.first.get_attribute("class")
    assert dias.first.get_attribute("title") == "1 de diciembre de 2026: 3 órdenes, 3 pendientes"
    dias.first.click()
    expect(g.locator(".o-arriba h2")).to_have_text("1 de diciembre de 2026")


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
        abierta = g.locator(".o-leida.activa input").evaluate_all("xs => xs.map(x => x.value)")
        assert len(abierta) == 8 and all(abierta)
        vistos.append([*g.locator(".o-leida:not(.activa)").all_inner_texts(), abierta])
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
        expect(g.locator(".o-bandeja .o-sub")).to_contain_text("Faltan más o menos")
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
    # Con un nombre que no está en el Equipo, quitarlo de allá no le cortaría la llave: aquí se avisa. «marta» sí está.
    expect(jefa.locator(".o-persona", has_text="Rocío")).to_contain_text("ese nombre no está en el Equipo")
    jefa.get_by_placeholder("Nombre del asesor").fill("marta")
    jefa.get_by_role("button", name="Crear llave").click()
    expect(jefa.locator(".o-persona", has_text=re.compile("^marta", re.I))).to_contain_text("llave sin usar")
    expect(jefa.locator(".o-persona", has_text=re.compile("^marta", re.I))).not_to_contain_text("no está en el Equipo")
    asesora = abrir(llave=llave)
    assert asesora.get_by_role("button", name="Llaves").count() == 0
    jefa.locator(".o-persona", has_text="Rocío").get_by_role("button", name="Anular").click()
    jefa.locator("dialog").last.get_by_role("button", name="Anular").click()
    expect(jefa.locator(".o-persona", has_text="Rocío").get_by_role("button")).to_have_count(0)
    asesora.locator(".o-cab select").first.select_option(index=0)
    expect(asesora.locator("#o-llave")).to_be_visible()


def prueba_quitar_del_equipo_dice_que_paso_con_la_llave(pila, chromium):
    """Si la llave se creó con otro nombre sigue abierta, y la jefa tiene que saberlo (revisor final, 2026-12-15)."""
    contexto = chromium.new_context(viewport={"width": 1366, "height": 768}, reduced_motion="reduce")
    g = contexto.new_page()
    entrar(g, pila.url, "9173")
    identificarse(g)
    for nombre, en_la_llave, dice in (("Zulma", "ZULMA", "quedó anulada"), ("Yamile", "Yamile Torres", "No encontré una llave")):
        assert pila.cliente("Elena").post("/api/ordenes/llaves/crear", json={"nombre": en_la_llave}).status_code == 200
        g.fill("#per-nombre", nombre)
        g.click("#per-guardar")
        g.locator("#lista-equipo .panel-item", has_text=nombre).locator(".panel-quitar").click()
        expect(g.locator("#equipo-aviso")).to_contain_text(dice)
    contexto.close()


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
