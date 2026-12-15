"""El libro del mes en formato ODF (.ods): una pestaña por día. Lo abren LibreOffice y Excel.

Se escribe a mano porque son cuatro archivos XML dentro de un zip, y así no hace falta otra dependencia. Los textos van
siempre como texto: un cliente que empiece por «=» no se convierte en fórmula.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from itertools import groupby
from xml.sax.saxutils import escape, quoteattr

from .almacen import Guardada
from .dominio.dinero import escribir_dinero
from .dominio.fechas import nombre_pestana
from .dominio.modelos import CAMPOS, CAMPOS_DINERO, ROTULOS
from .dominio.moneda import moneda_de
from .dominio.totales import Totales, sumar_por_moneda

TIPO = "application/vnd.oasis.opendocument.spreadsheet"
_PREFIJOS = {"office": "office", "table": "table", "text": "text", "style": "style", "number": "datastyle", "fo": "xsl-fo-compatible"}
_ESPACIOS = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{u}:1.0"' for p, u in _PREFIJOS.items())
_MANIFIESTO = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">
<manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="{TIPO}"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""
_ANCHOS = {
    "fecha": 2.4,
    "hora": 2.2,
    "numero": 2.8,
    "cliente": 7.5,
    "moneda": 2.2,
    "estado": 4.6,
    "revisado_por": 3.6,
    "revisado_el": 3.8,
    "asesor": 3.6,
}
_ESTILOS = (
    '<number:date-style style:name="nF"><number:day number:style="long"/><number:text>/</number:text><number:month number:style="long"/>'
    '<number:text>/</number:text><number:year number:style="long"/></number:date-style>'
    '<number:time-style style:name="nH"><number:hours number:style="long"/><number:text>:</number:text>'
    '<number:minutes number:style="long"/><number:text>:</number:text><number:seconds number:style="long"/></number:time-style>'
    '<number:number-style style:name="nD"><number:number number:decimal-places="2" number:min-decimal-places="2"'
    ' number:min-integer-digits="1" number:grouping="true"/></number:number-style>'
    + "".join(f'<style:style style:name="c{n}" style:family="table-cell" style:data-style-name="n{n}"/>' for n in "FHD")
    + "".join(
        f'<style:style style:name="{nombre}" style:family="table-cell"{numero}><style:table-cell-properties fo:background-color="#f5b81f"/>'
        '<style:text-properties fo:font-weight="bold" fo:color="#241800"/></style:style>'
        for nombre, numero in (("cT", ""), ("cS", ' style:data-style-name="nD"'))
    )
)


def hacer_libro(ordenes: Sequence[Guardada], *, con_asesor: bool) -> bytes:
    """`ordenes` llega ordenada por día. Sin órdenes, el libro trae una pestaña vacía: un .ods sin hojas no abre."""
    columnas = [*CAMPOS, "moneda", "estado", "revisado_por", "revisado_el", *(["asesor"] if con_asesor else [])]
    hojas = [_hoja(nombre_pestana(dia), columnas, suyas) for dia, suyas in groupby(ordenes, key=lambda g: g.dia)]
    anchos = "".join(
        f'<style:style style:name="a{i}" style:family="table-column"><style:table-column-properties'
        f' style:column-width="{_ANCHOS.get(c, 3.4)}cm"/></style:style>'
        for i, c in enumerate(columnas)
    )
    contenido = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {_ESPACIOS} office:version="1.3">'
        f"<office:automatic-styles>{anchos}{_ESTILOS}</office:automatic-styles><office:body><office:spreadsheet>"
        f"{''.join(hojas) or _hoja('Sin órdenes', columnas, ())}</office:spreadsheet></office:body></office:document-content>"
    )
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", TIPO, zipfile.ZIP_STORED)  # el primero y sin comprimir, como manda el formato
        z.writestr("content.xml", contenido)
        z.writestr("META-INF/manifest.xml", _MANIFIESTO)
    return salida.getvalue()


def _hoja(nombre: str, columnas: Sequence[str], ordenes: Iterable[Guardada]) -> str:
    ordenes = list(ordenes)
    rotulos = {
        **ROTULOS,
        "moneda": "Moneda",
        "estado": "Estado",
        "revisado_por": "Revisado por",
        "revisado_el": "Revisado el",
        "asesor": "Asesor",
    }
    titulo = "".join(_celda(rotulos[c], estilo="cT") for c in columnas)
    filas = "".join(f"<table:table-row>{''.join(_celda(_valor(g, c)) for c in columnas)}</table:table-row>" for g in ordenes)
    filas += _totales(columnas, ordenes) if ordenes else ""
    anchos = "".join(f'<table:table-column table:style-name="a{i}"/>' for i in range(len(columnas)))
    return f"<table:table table:name={quoteattr(nombre)}>{anchos}<table:table-row>{titulo}</table:table-row>{filas}</table:table>"


def _totales(columnas: Sequence[str], ordenes: Sequence[Guardada]) -> str:
    """Las últimas filas de la pestaña. Son valores y no fórmulas: el libro es una copia de lo que hay en la hoja."""
    pesos, dolares = sumar_por_moneda(g.fila for g in ordenes)
    if not dolares.ordenes:
        return _total(columnas, "Total del día", pesos)
    return (_total(columnas, "Total en pesos", pesos) if pesos.ordenes else "") + _total(columnas, "Total en dólares", dolares)


def _total(columnas: Sequence[str], titulo: str, t: Totales) -> str:
    dice = {"fecha": titulo, "numero": f"{t.ordenes} {'orden' if t.ordenes == 1 else 'órdenes'}", **t.valores}
    if t.incompletas:
        dice["cliente"] = f"Faltan valores en {t.incompletas}"
    celdas = (_celda(dice.get(c), estilo="cS" if c in CAMPOS_DINERO else "cT") for c in columnas)
    return f"<table:table-row>{''.join(celdas)}</table:table-row>"


def _valor(g: Guardada, columna: str) -> object:
    if columna in CAMPOS or columna in CAMPOS_DINERO:
        return getattr(g.fila.orden, columna)
    if columna == "moneda":
        return str(moneda_de(g.fila.orden))
    if columna == "asesor":
        return g.fila.operador
    if columna == "revisado_el":
        return f"{g.fila.revisado_el:%d/%m/%Y %H:%M}" if g.fila.revisado_el else None
    return str(getattr(g.fila, columna) or "") or None


def _celda(valor: object, estilo: str = "") -> str:
    if valor is None:
        return f'<table:table-cell table:style-name="{estilo}"/>' if estilo else "<table:table-cell/>"
    if isinstance(valor, Decimal):
        return _tipo(estilo or "cD", "float", f'office:value="{valor:f}"', escribir_dinero(valor))
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return _tipo("cF", "date", f'office:date-value="{valor.isoformat()}"', f"{valor:%d/%m/%Y}")
    if isinstance(valor, time):
        return _tipo("cH", "time", f'office:time-value="PT{valor.hour:02d}H{valor.minute:02d}M{valor.second:02d}S"', f"{valor:%H:%M:%S}")
    return _tipo(estilo, "string", "", escape(_imprimible(str(valor))))


def _tipo(estilo: str, tipo: str, atributo: str, texto: str) -> str:
    con_estilo = f' table:style-name="{estilo}"' if estilo else ""
    return f'<table:table-cell{con_estilo} office:value-type="{tipo}" {atributo}><text:p>{texto}</text:p></table:table-cell>'


def _imprimible(texto: str) -> str:
    """XML no admite controles ni sustitutos sueltos: con uno solo, el libro entero no abriría."""
    return "".join(c for c in texto if c.isprintable())
