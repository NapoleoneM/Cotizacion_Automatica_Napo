"""El libro .ods abierto por LibreOffice y comparado celda por celda con lo que hay en la hoja."""

from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
import zipfile
from decimal import Decimal
from xml.etree import ElementTree

import pytest
from conftest import HOY, leida

RAROS = ["=1+1", "+57 Ñandú & Cía <SAS>", "\"Comillas\" 'dobles'", "@SUM(A1)", "-3", "  Áé  ", "0012", "日本 Joyas", "a" * 160]
con_libreoffice = pytest.mark.skipif(not shutil.which("soffice"), reason="hace falta LibreOffice para abrir el libro")


def abrir_con_libreoffice(ods: bytes, carpeta) -> dict[str, list[list[str]]]:
    """Cada pestaña a CSV, tal como se ve. Con un perfil propio, para no tocar el del equipo."""
    (carpeta / "libro.ods").write_bytes(ods)
    filtro = "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1"
    subprocess.run(
        ["soffice", f"-env:UserInstallation=file://{carpeta}/perfil", "--headless", "--convert-to", filtro, "--outdir", f"{carpeta}/csv",
         str(carpeta / "libro.ods")], check=True, capture_output=True, timeout=120)  # fmt: skip
    return {
        p.stem.removeprefix("libro-"): list(csv.reader(io.StringIO(p.read_text("utf-8")))) for p in sorted((carpeta / "csv").glob("*.csv"))
    }


@con_libreoffice
def prueba_libreoffice_lee_lo_mismo_que_la_hoja(equipo, tmp_path):
    ana, jefa = equipo["ana"], equipo["jefa"]
    ana.registrar(*[leida(f"ORA-2780{i:02d}", cliente=c) for i, c in enumerate(RAROS)])
    ana.registrar(
        leida("ORA-278050", fecha="2026-12-14", bruto="1234567.89", descuento="0", subtotal="1234567.89", neto="1234567.89"),
        dia="2026-12-14",
    )
    ana.registrar(leida("ORA-278051", cliente=None, hora=None, descuento=None), dia="2026-12-14")
    equipo["beto"].registrar(leida("ORA-278060", hora="07:05:09"))
    o = next(x for x in ana.hoja() if x["campos"]["numero"] == "ORA-278000")
    ana.post(f"/{o['id']}/estado", {"version": 1, "revisado": True})
    hojas = abrir_con_libreoffice(jefa.get("/libro/2026-12").content, tmp_path)
    assert len(hojas) == 2
    comparadas = 0
    for dia, filas in zip(("2026-12-14", HOY), (hojas[k] for k in sorted(hojas)), strict=True):
        titulo, *datos, total = filas
        assert titulo == ["Fecha", "Hora", "Orden", "Cliente", "Total bruto", "Descuento", "Subtotal", "Total neto",
                          "Moneda", "Estado", "Revisado por", "Revisado el", "Asesor"]  # fmt: skip
        en_la_hoja = jefa.hoja(dia)
        assert len(datos) == len(en_la_hoja)
        for fila, orden in zip(datos, en_la_hoja, strict=True):
            c = orden["campos"]
            fecha = "/".join(reversed(c["fecha"].split("-")))
            cuando = "15/12/2026 13:04" if orden["revisado"] else ""
            plata = [c[k] or "" for k in ("bruto", "descuento", "subtotal", "neto")]
            estado = "Revisado" if orden["revisado"] else "Pendiente por revisar"
            esperado = [fecha, c["hora"] or "", c["numero"], c["cliente"] or "", *plata]
            esperado += ["USD" if orden["dolares"] else "COP", estado, orden["revisado_por"] or "", cuando, orden["asesor"]]
            for k, (dice, debe) in enumerate(zip(fila, esperado, strict=True)):
                assert (numero(dice) == numero(debe)) if 4 <= k <= 7 else dice == debe, (titulo[k], dice, debe)
                comparadas += 1
        assert total[0] == "Total del día" and total[2] == f"{len(datos)} órdenes"
        for k, campo in enumerate(("bruto", "descuento", "subtotal", "neto"), start=4):
            debe = sum(Decimal(o["campos"][campo] or 0) for o in en_la_hoja)
            assert Decimal(str(numero(total[k]))) == debe, (campo, total[k], debe)
        assert total[3] == ("Faltan valores en 1" if dia == "2026-12-14" else "")
    assert comparadas == 12 * 13


def numero(texto: str) -> float | None:
    """«1.234,50» o «1,234.50», según el idioma del equipo: el último signo separa los centavos."""
    if not texto:
        return None
    partes = re.split(r"[.,]", texto)
    return float("".join(partes[:-1]) + "." + partes[-1]) if len(partes) > 1 and len(partes[-1]) < 3 else float("".join(partes))


@con_libreoffice
def prueba_el_libro_suma_pesos_y_dolares_aparte(ana, tmp_path):
    dolar = {"bruto": "573.45", "descuento": "0", "subtotal": "573.45", "neto": "573.45"}
    ana.registrar(leida("ORA-270501"), leida("ORA-270502", **dolar), leida("ORA-270503", **dolar))
    ana.registrar(leida("ORA-270504", **dolar), dia="2026-12-14")
    hojas = abrir_con_libreoffice(ana.get("/libro/2026-12").content, tmp_path)
    quince = next(v for k, v in hojas.items() if "15" in k)
    catorce = next(v for k, v in hojas.items() if "14" in k)
    assert [f[0] for f in quince[-2:]] == ["Total en pesos", "Total en dólares"] and [f[2] for f in quince[-2:]] == ["1 orden", "2 órdenes"]
    assert [numero(f[7]) for f in quince[-2:]] == [107100, 1146.90]
    assert catorce[-1][0] == "Total en dólares" and len(catorce) == 3  # sin órdenes en pesos no hay fila de pesos


def prueba_un_mes_vacio_tambien_abre(ana, tmp_path):
    hojas = abrir_con_libreoffice(ana.get("/libro/2026-11").content, tmp_path)
    assert [len(h) for h in hojas.values()] == [1]


def prueba_el_libro_del_asesor_solo_trae_lo_suyo(equipo):
    equipo["ana"].registrar(leida("ORA-278001", cliente="Cliente De Ana"))
    equipo["beto"].registrar(leida("ORA-278002", cliente="Cliente De Beto"))
    de_beto = contenido(equipo["beto"].get("/libro/2026-12").content)
    assert "Cliente De Beto" in de_beto and "Cliente De Ana" not in de_beto and "Asesor" not in de_beto


def prueba_no_hay_formulas_ni_controles(ana):
    ana.registrar(*[leida(f"ORA-2780{i:02d}", cliente=c) for i, c in enumerate(["=HYPERLINK(1)", "a\x07b", "]]>", "<x/>"])])
    xml = contenido(ana.get("/libro/2026-12").content)
    ElementTree.fromstring(xml)
    assert "formula" not in xml


def prueba_el_zip_cumple_el_formato(ana):
    z = zipfile.ZipFile(io.BytesIO(ana.get("/libro/2026-12").content))
    primero = z.infolist()[0]
    assert primero.filename == "mimetype" and primero.compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype") == b"application/vnd.oasis.opendocument.spreadsheet"


def contenido(ods: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(ods)).read("content.xml").decode()
