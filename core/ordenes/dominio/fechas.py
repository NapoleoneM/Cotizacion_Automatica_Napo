"""Fechas y horas como las escribe EFFI, y los nombres del libro y de sus pestañas."""

from __future__ import annotations

import calendar
import re
from datetime import date, time

MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip
ANIO_MINIMO, ANIO_MAXIMO = 2015, 2099

_ISO = re.compile(r"(?<!\d)(20\d{2})\s?[-/.]\s?(\d{1,2})\s?[-/.]\s?(\d{1,2})(?!\d{3})")
_LATINA = re.compile(r"(?<!\d)(\d{1,2})\s?[-/.]\s?(\d{1,2})\s?[-/.]\s?(20\d{2})(?!\d{3})")
_PEGADAS = re.compile(r"(20\d{2}[-/.]\d{2}[-/.]\d{2})(?=\d)")
_HORA = re.compile(r"(?<![\d:])(\d{1,2})\s?:\s?(\d{2})(?:\s?:\s?(\d{2}))?(?![\d:])(?:\s*([ap])\.?\s?m\b)?", re.I)


def leer_fecha(texto: str) -> date | None:
    """«2026-12-15» o «15/12/2026» (día primero, como en Colombia). Una fecha imposible da None."""
    if m := _ISO.search(texto):
        anio, mes, dia = (int(x) for x in m.groups())
    elif m := _LATINA.search(texto):
        dia, mes, anio = (int(x) for x in m.groups())
    else:
        return None
    return hacer_fecha(anio, mes, dia)


def hacer_fecha(anio: int, mes: int, dia: int) -> date | None:
    if not ANIO_MINIMO <= anio <= ANIO_MAXIMO:
        return None
    try:
        return date(anio, mes, dia)
    except ValueError:
        return None


def leer_hora(texto: str) -> time | None:
    """«16:42:33», «4:42 p. m.» o «16:42». Una hora imposible da None."""
    # «2026-12-1516:42:33»: el lector a veces pega la hora a la fecha.
    m = _HORA.search(_PEGADAS.sub(r"\1 ", texto))
    if not m:
        return None
    hora, minuto, segundo = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if mitad := (m.group(4) or "").lower():
        if not 1 <= hora <= 12:
            return None
        hora = hora % 12 + (12 if mitad == "p" else 0)
    try:
        return time(hora, minuto, segundo)
    except ValueError:
        return None


def dias_del_mes(anio: int, mes: int) -> int:
    return calendar.monthrange(anio, mes)[1]


def nombre_libro(anio: int, mes: int) -> str:
    return f"Órdenes {anio:04d}-{mes:02d}.ods"


def nombre_pestana(dia: date) -> str:
    return f"{dia.day:02d}"


def fecha_larga(dia: date) -> str:
    return f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}"
