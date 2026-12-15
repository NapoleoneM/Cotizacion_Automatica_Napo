"""El total del día: cuánto suman sus órdenes y a cuántas les falta un valor. Pesos y dólares nunca se suman juntos."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from .modelos import CAMPOS_DINERO, Estado, Fila, Moneda
from .moneda import moneda_de


@dataclass(frozen=True, slots=True)
class Totales:
    ordenes: int
    pendientes: int
    incompletas: int  # órdenes a las que les falta algún valor: sin ellas, el total es menor que el real
    valores: dict[str, Decimal]


def sumar(filas: Iterable[Fila]) -> Totales:
    filas = list(filas)
    return Totales(
        ordenes=len(filas),
        pendientes=sum(f.estado is Estado.PENDIENTE for f in filas),
        incompletas=sum(any(getattr(f.orden, c) is None for c in CAMPOS_DINERO) for f in filas),
        valores={c: sum((getattr(f.orden, c) or Decimal(0) for f in filas), Decimal(0)) for c in CAMPOS_DINERO},
    )


def sumar_por_moneda(filas: Iterable[Fila]) -> tuple[Totales, Totales]:
    """(en pesos, en dólares). Una orden sin ningún valor y sin tienda cuenta con las de pesos."""
    filas = list(filas)
    return tuple(sumar(f for f in filas if moneda_de(f.orden) is m) for m in (Moneda.COP, Moneda.USD))
