"""Dibuja listados de órdenes como los de EFFI, con datos inventados y su respuesta correcta.

Sirve para probar la lectura sin datos de clientes. La forma sale de la documentación de Napo_Core_ERP
(24_EFFI_INTERFAZ_Y_MODELO_MENTAL.md, §4.2), no de una captura real: es INFERIDA hasta que el piloto la compare.
  python3 herramientas/capturas_sinteticas.py <carpeta>      escribe varias capturas y sus respuestas en JSON
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

NOMBRES = (
    "Iñaki Peñaranda Güiza", "Lucía Ocampo Nuñez", "JHON FREDY MUÑOZ CAÑÓN", "Ana Sofía Villaquirán",
    "Distribuciones El Ñandú SAS", "O'Neill Bárcenas", "María José Echeverry de la Pava", "Zoé Ibáñez",
    "Wilmer Andrés Quiñónez Yépez", "Comercializadora Áurea & Cía Ltda", "Óscar Iván Ríos", "Berta Lilia Güecha",
)  # fmt: skip
FUENTES = ("LiberationSans-Regular.ttf", "DejaVuSans.ttf")


@dataclass(frozen=True)
class Estilo:
    letra: int = 13
    fuente: str = FUENTES[0]
    rotulos: bool = True
    oscuro: bool = False
    ancla_abajo: bool = False
    creacion_y_entrega: bool = True
    recorte: tuple[int, int, int, int] = (0, 0, 0, 0)  # izquierda, arriba, derecha, abajo
    formato: str = "co"  # «co» 1.234,00 · «us» 1,234.00


@dataclass
class Sintetica:
    imagen: Image.Image
    ordenes: list[dict]
    cajas: list[tuple[str, float, float, float, float]] = field(default_factory=list)
    lineas: list[float] = field(default_factory=list)


def inventar(n: int, azar: random.Random, dia: date) -> list[dict]:
    consecutivo = azar.randint(270000, 290000)
    momento = datetime.combine(dia, time(17, 40, 11))
    filas = []
    for i in range(n):
        bruto = Decimal(azar.randint(20000, 9000000)) + Decimal(azar.choice((0, 0, 21, 79, 14))) / 100
        descuento = azar.choice((Decimal(0), Decimal(0), (bruto * azar.randint(5, 40) / 100).quantize(Decimal("0.01")), bruto))
        subtotal = bruto - descuento
        impuestos = azar.choice((Decimal(0), (subtotal * Decimal("0.19")).quantize(Decimal("0.01"))))
        momento -= timedelta(seconds=azar.randint(40, 1500))
        filas.append(
            {
                "fecha": momento.date(), "hora": momento.time(), "numero": f"ORA-{consecutivo - i}",
                "cliente": azar.choice(NOMBRES), "bruto": bruto, "descuento": descuento,
                "subtotal": subtotal, "impuestos": impuestos, "neto": subtotal + impuestos,
            }
        )  # fmt: skip
    return filas


def _plata(valor: Decimal, formato: str) -> str:
    texto = f"{valor:,.2f}"
    return "$ " + (texto.translate(str.maketrans(",.", ".,")) if formato == "co" else texto)


def dibujar(filas: list[dict], azar: random.Random, estilo: Estilo | None = None, ancho: int = 1600) -> Sintetica:
    e = estilo or Estilo()
    letra = ImageFont.truetype(e.fuente, e.letra)
    negrilla = ImageFont.truetype(e.fuente.replace("-Regular", "-Bold").replace("DejaVuSans.", "DejaVuSans-Bold."), e.letra)
    renglon, relleno = round(e.letra * 1.4), round(e.letra * 0.7)
    fondo, tinta, linea = ("#1d2126", "#d7dade", "#3a3f45") if e.oscuro else ("#ffffff", "#333333", "#dddddd")
    columnas = [
        ("", 0.03),
        ("ID", 0.09),
        ("Fechas", 0.17),
        ("Cliente", 0.24),
        ("Ubicación", 0.2),
        ("Totales", 0.19),
        ("Estado", 0.08),
    ]
    xs, x = [], 0.0
    for _, parte in columnas:
        xs.append(round(x * ancho) + relleno)
        x += parte
    alto_fila = renglon * 6 + relleno * 2
    alto = 90 + renglon + relleno * 2 + alto_fila * len(filas) + 60
    imagen = Image.new("RGB", (ancho, alto), fondo)
    lapiz = ImageDraw.Draw(imagen)
    cajas: list[tuple[str, float, float, float, float]] = []

    def escribir(px: float, py: float, texto: str, color: str = tinta, fuente: ImageFont.FreeTypeFont = letra) -> None:
        lapiz.text((px, py), texto, fill=color, font=fuente)
        cajas.append((texto, *lapiz.textbbox((px, py), texto, font=fuente)))

    escribir(relleno, 20, "Solo se visualizan los registros desde el 2026-12-01. Aplique todos los filtros de búsqueda")
    escribir(relleno, 52, f"{len(filas) * 37} órdenes de venta encontradas.")
    y = 90
    lapiz.rectangle((0, y, ancho, y + renglon + relleno), fill="#2a6ea6")
    for (titulo, _), px in zip(columnas, xs, strict=True):
        if titulo:
            escribir(px, y + relleno // 2, titulo, "#ffffff", negrilla)
    y += renglon + relleno
    lineas: list[float] = []
    for fila in filas:
        lapiz.line((0, y, ancho, y), fill=linea)
        lineas.append(y)
        base = y + relleno
        entrega = fila["fecha"] + timedelta(days=azar.randint(1, 9))
        momento = f"{fila['fecha']} {fila['hora']}"
        fechas = [f"Creación: {momento}", f"Entrega: {entrega}"] if e.creacion_y_entrega else [momento]
        rotulos = ("Total bruto", "Descuento", "Subtotal", "Impuestos", "Total neto", "Pendiente")
        valores = [fila[c] for c in ("bruto", "descuento", "subtotal", "impuestos", "neto", "neto")]
        totales = [(f"{r}: " if e.rotulos else "") + _plata(v, e.formato) for r, v in zip(rotulos, valores, strict=True)]
        documento = f"CC {azar.randint(10**7, 10**9)}"
        celdas = [
            [], [fila["numero"]], fechas,
            [fila["cliente"], documento, f"30{azar.randint(10**7, 10**8 - 1)}", f"Calle {azar.randint(1, 99)} # {azar.randint(1, 99)} - 14"],  # noqa: E501
            ["PRINCIPAL", "Mostrador 424", "Principal 422", "Pedido Pendiente"], totales, ["Vigente"],
        ]  # fmt: skip
        for px, textos, (titulo, _) in zip(xs, celdas, columnas, strict=True):
            salto = renglon * 5 if titulo == "ID" and e.ancla_abajo else 0
            for i, texto in enumerate(textos):
                escribir(px, base + i * renglon + salto, texto)
        y += alto_fila
    lapiz.line((0, y, ancho, y), fill=linea)
    lineas.append(y)
    escribir(relleno, y + 24, "« 1 2 3 4 5 6 7 8 »")
    izq, arr, der, aba = e.recorte
    marco = (izq, arr, ancho - der, alto - aba)
    visibles = [v for c in cajas if (v := _recortar(c, marco))]
    return Sintetica(imagen.crop(marco), filas, visibles, [y - arr for y in lineas if marco[1] < y < marco[3]])


# El último renglón de la columna de ubicaciones es la tienda. None: una venta de mostrador, sin tienda.
TIENDAS = {"COP": "Joyas Colombia", "USD": "Joyas USA", None: "Sin facturar"}


def en_dolares(filas: list[dict], cuales: set[int], moneda: str | None = "USD") -> list[dict]:
    """Las órdenes `cuales` pasan a valores de una tienda de Estados Unidos: cientos, con centavos."""
    for i in cuales:
        f = filas[i]
        for campo in ("bruto", "descuento", "subtotal", "impuestos", "neto"):
            f[campo] = (f[campo] / 4000).quantize(Decimal("0.01"))
        f["subtotal"] = f["bruto"] - f["descuento"]
        f["neto"] = f["subtotal"] + f["impuestos"]
        f["moneda"] = moneda
    return filas


def dibujar_effi(
    filas: list[dict], azar: random.Random, *, letra: int = 15, encabezado: bool = False, partida: bool = True,
    lineas: bool = True, oscuro: bool = False, margen: int = 8,
) -> Sintetica:  # fmt: skip
    """La forma real, contada en 5 capturas del operador (2026-12-15): sin ver su contenido, solo qué hay en cada lugar.

    Fechas · sucursal · orden · cliente · entrega · totales, con la orden arriba, la fecha partida en el guion y sin los
    renglones de totales que valen cero.
    """
    ancho = round(1400 * max(1, letra / 17))  # como en el navegador: con más zoom las columnas crecen, no se montan
    fuente = ImageFont.truetype(FUENTES[0], letra)
    negrilla = ImageFont.truetype(FUENTES[0].replace("-Regular", "-Bold"), letra)
    renglon = round(letra * 1.33)
    fondo, tinta, raya = ("#1d2126", "#d7dade", "#3a3f45") if oscuro else ("#ffffff", "#333333", "#d5d5d5")
    xs = [round(ancho * f) for f in (0.06, 0.16, 0.302, 0.378, 0.71, 0.85)]
    celdas_por_fila = []
    for f in filas:
        entrega = f["fecha"] + timedelta(days=azar.randint(1, 9))
        hora = f"{f['hora']}"
        if partida:
            fechas = [
                f"Creación: {f['fecha']:%Y}-",
                f"{f['fecha']:%m-%d} {hora}",
                f"Entrega: {entrega:%Y-%m}-",
                f"{entrega:%d} Vigente",
            ]
        else:
            fechas = [f"{f['fecha']}", hora]
        totales = [("Total bruto", "bruto"), ("Descuento", "descuento")] if f["descuento"] else []
        totales += [("Subtotal", "subtotal")] + ([("Impuestos", "impuestos")] if f["impuestos"] else []) + [("Total neto", "neto")]
        ancho_nombre = xs[4] - xs[3] - 60
        celdas_por_fila.append([
            fechas,
            ["Principal 424", "Centro 12 ventas", "Mostrador", "Bodega 3 sur", "Local 18 sur", "Pendiente", "Tienda Napoleone", TIENDAS[f.get("moneda", "COP")]],  # noqa: E501
            [f["numero"]],
            [*_partir(f["cliente"], negrilla, ancho_nombre), f"CC {azar.randint(10**7, 10**9)}", f"Tel: 30{azar.randint(10**7, 10**8 - 1)}", "Medellín"],  # noqa: E501
            ["Cartagena de", "Indias"],
            [f"{r}: {_plata(f[c], 'co')}" for r, c in totales],
        ])  # fmt: skip
    altos = [max(len(c) for c in celdas) * renglon + 2 * margen for celdas in celdas_por_fila]
    cabeza = renglon + 2 * margen if encabezado else 0
    imagen = Image.new("RGB", (ancho, cabeza + sum(altos)), fondo)
    lapiz = ImageDraw.Draw(imagen)
    cajas: list[tuple[str, float, float, float, float]] = []

    def escribir(px: float, py: float, texto: str, color: str = tinta, fuente_: ImageFont.FreeTypeFont = fuente) -> None:
        lapiz.text((px, py), texto, fill=color, font=fuente_)
        cajas.append((texto, *lapiz.textbbox((px, py), texto, font=fuente_)))

    if encabezado:
        lapiz.rectangle((0, 0, ancho, cabeza), fill="#2a6ea6")
        for px, titulo in zip(xs, ("Fechas", "Ubicación", "ID", "Cliente", "Ciudad", "Totales"), strict=True):
            escribir(px, margen, titulo, "#ffffff", negrilla)
    y, rayas = cabeza, []
    for celdas, alto in zip(celdas_por_fila, altos, strict=True):
        if lineas:
            lapiz.line((0, y, ancho, y), fill=raya)
            rayas.append(y)
        for px, textos in zip(xs, celdas, strict=True):
            for i, texto in enumerate(textos):
                escribir(px, y + margen + i * renglon, texto)
        y += alto
    return Sintetica(imagen, filas, cajas, rayas)


def _partir(texto: str, fuente: ImageFont.FreeTypeFont, ancho: float) -> list[str]:
    renglones = [""]
    for palabra in texto.split():
        prueba = f"{renglones[-1]} {palabra}".strip()
        if fuente.getlength(prueba) > ancho and renglones[-1]:
            renglones.append(palabra)
        else:
            renglones[-1] = prueba
    return renglones


# La forma real, con lo que cambia de una captura a otra.
VARIANTES_EFFI: dict[str, dict] = {
    "effi_una_fila": {},
    "effi_sin_lineas": {"lineas": False},
    "effi_fecha_entera": {"partida": False, "lineas": False},
    "effi_encabezado": {"encabezado": True},
    "effi_chica": {"letra": 12},
    "effi_oscuro": {"oscuro": True},
}


def _recortar(caja: tuple[str, float, float, float, float], marco: tuple[int, int, int, int]):
    """Lo que un lector vería de un texto partido por el borde: menos letras, y nada si se ve menos de medio alto."""
    texto, x0, y0, x1, y1 = caja
    a, b, c, d = max(x0, marco[0]), max(y0, marco[1]), min(x1, marco[2]), min(y1, marco[3])
    if c <= a or d - b < (y1 - y0) / 2:
        return None
    letra = (x1 - x0) / len(texto)
    visible = texto[round((a - x0) / letra) : len(texto) - round((x1 - c) / letra)]
    return (visible, a - marco[0], b - marco[1], c - marco[0], d - marco[1]) if visible.strip() else None


def variantes() -> dict[str, Estilo]:
    return {
        "normal": Estilo(),
        "letra_chica": Estilo(letra=11),
        "zoom_125": Estilo(letra=16),
        "dejavu": Estilo(fuente=FUENTES[1], letra=12),
        "sin_rotulos": Estilo(rotulos=False),
        "ancla_abajo": Estilo(ancla_abajo=True),
        "una_fecha": Estilo(creacion_y_entrega=False),
        "oscuro": Estilo(oscuro=True),
        "formato_us": Estilo(formato="us"),
    }


def main() -> None:
    carpeta = Path(sys.argv[1])
    carpeta.mkdir(parents=True, exist_ok=True)
    for i, (nombre, estilo) in enumerate(variantes().items()):
        azar = random.Random(i)
        hoja = dibujar(inventar(6, azar, date(2026, 12, 15)), azar, estilo)
        hoja.imagen.save(carpeta / f"{nombre}.png")
        (carpeta / f"{nombre}.json").write_text(json.dumps(hoja.ordenes, default=str, ensure_ascii=False, indent=1), "utf-8")
        (carpeta / f"{nombre}.estilo.json").write_text(json.dumps(asdict(estilo)), "utf-8")
    print(f"{len(variantes())} capturas en {carpeta}")


if __name__ == "__main__":
    main()
