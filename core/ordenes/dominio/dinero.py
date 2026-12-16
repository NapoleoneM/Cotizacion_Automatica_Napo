"""Leer y escribir valores en pesos, sin usar nunca números de coma flotante."""

from __future__ import annotations

import re
from decimal import Decimal

CENTAVO = Decimal("0.01")
MAXIMO = Decimal("99999999999.99")

# Confusiones del lector que no tienen otra lectura posible dentro de un número. Un 8 por una B o un 5 por una S
# no están: podrían ser cualquiera de los dos, y entonces es mejor dejar el valor vacío que adivinarlo.
_LETRA_POR_DIGITO = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1"})
# El signo y la moneda van en las puntas. Un espacio junto a un separador es del lector («1.153, 78») y se quita; uno
# entre dos cifras no: «5 2.000.000» puede ser un «$» mal leído, y juntarlas daría 52 millones.
_AL_COMIENZO = re.compile(r"(?i)(?:cop|usd|\$|\s)+")
# Lo del final se busca en el texto al revés, desde el comienzo: buscarlo con «$» al final prueba desde cada posición y
# tarda el cuadrado del largo.
_AL_FINAL = re.compile(r"(?i)(?:poc|dsu|\$|\s)+")
MAX_LARGO = 60  # «$ 99.999.999.999,99 COP» cabe holgado; algo más largo no es un valor
_CIFRAS_SEPARADAS = re.compile(r"\d\s+\d")
_MILES = re.compile(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*")


def leer_dinero(texto: str) -> Decimal | None:
    """«$ 1.234.567,00», «1,234,567.00», «1.234.567» o «557,14» → Decimal. Lo dudoso da None."""
    limpio = _limpio(texto)
    if not limpio or not re.fullmatch(r"[\d.,]+", limpio) or not limpio[0].isdigit() or not limpio.isascii():
        return None
    entero, decimales = _separar(limpio)
    if entero is None:
        return None
    valor = Decimal(f"{entero}.{decimales or '0'}")
    # El tope va primero: redondear un número de cientos de cifras lanza un error.
    return valor.quantize(CENTAVO) if valor <= MAXIMO else None


def cifras_decimales(texto: str) -> int | None:
    """Cuántos decimales se ven escritos: «4.501.771,0» tiene uno aunque valga lo mismo que «4.501.771». None si no se lee."""
    limpio = _limpio(texto)
    if not limpio or not re.fullmatch(r"[\d.,]+", limpio) or not limpio[0].isdigit() or not limpio.isascii():
        return None
    entero, decimales = _separar(limpio)
    return None if entero is None else len(decimales)


def _limpio(texto: str) -> str:
    """Sin signo, moneda ni espacios. Vacío si hay cifras separadas por un espacio: así no se juntan."""
    if len(texto) > MAX_LARGO:
        return ""
    limpio = _sin_puntas(texto).translate(_LETRA_POR_DIGITO)
    return "" if _CIFRAS_SEPARADAS.search(limpio) else re.sub(r"\s+", "", limpio)


def _sin_puntas(texto: str) -> str:
    if comienzo := _AL_COMIENZO.match(texto):
        texto = texto[comienzo.end() :]
    al_reves = texto[::-1]
    if final := _AL_FINAL.match(al_reves):
        al_reves = al_reves[final.end() :]
    return al_reves[::-1]


def _separar(limpio: str) -> tuple[str | None, str]:
    """Parte entera (sin separadores) y decimales. Un solo separador con tres cifras detrás es de miles."""
    if limpio.isdigit():
        return limpio, ""
    ultimo = max(limpio.rfind("."), limpio.rfind(","))
    cabeza, cola = limpio[:ultimo], limpio[ultimo + 1 :]
    if _MILES.fullmatch(limpio):
        return re.sub(r"[.,]", "", limpio), ""
    if len(cola) in (1, 2) and cola.isdigit():
        if cabeza.isdigit():
            return cabeza, cola
        miles = _MILES.fullmatch(cabeza)
        if miles and miles.group(1) != limpio[ultimo]:
            return re.sub(r"[.,]", "", cabeza), cola
    return None, ""


def escribir_dinero(valor: Decimal | None) -> str:
    """Decimal → «1.234.567,00», como se lee en Colombia."""
    if valor is None:
        return ""
    return f"{valor.quantize(CENTAVO):,.2f}".translate(str.maketrans(",.", ".,"))
