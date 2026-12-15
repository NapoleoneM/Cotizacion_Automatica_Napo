"""La hora de Colombia, sin depender de la zona del servidor. No tiene horario de verano."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

COLOMBIA = timezone(timedelta(hours=-5), "COT")
MESES_GUARDADOS = 3  # el mes en curso y los dos anteriores (operador, 2026-12-15)
DIAS_DE_AVISO = 7


def ahora() -> datetime:
    return datetime.now(COLOMBIA).replace(microsecond=0)


def primer_dia_guardado(hoy: date) -> date:
    """El primer día que todavía se conserva: lo anterior se borra."""
    meses = hoy.year * 12 + hoy.month - 1 - (MESES_GUARDADOS - 1)
    return date(meses // 12, meses % 12 + 1, 1)


def proximo_borrado(hoy: date) -> date:
    return (hoy.replace(day=1) + timedelta(days=32)).replace(day=1)


def mes_por_borrar(hoy: date) -> tuple[date, date] | None:
    """(primer día del mes que se va, cuándo se borra), solo en la semana anterior al borrado."""
    cuando = proximo_borrado(hoy)
    return (primer_dia_guardado(hoy), cuando) if (cuando - hoy).days <= DIAS_DE_AVISO else None
