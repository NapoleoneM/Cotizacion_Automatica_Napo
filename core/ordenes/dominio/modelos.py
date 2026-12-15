"""Las piezas del programa: una orden, y la fila de la hoja que la guarda."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from enum import StrEnum


class Estado(StrEnum):
    PENDIENTE = "Pendiente por revisar"
    REVISADO = "Revisado"


class Moneda(StrEnum):
    COP = "COP"
    USD = "USD"


@dataclass(frozen=True, slots=True)
class Orden:
    """Los ocho datos que se sacan de la captura. None: no se leyó, y no se inventa."""

    fecha: date | None = None
    hora: time | None = None
    numero: str | None = None
    cliente: str | None = None
    bruto: Decimal | None = None
    descuento: Decimal | None = None
    subtotal: Decimal | None = None
    neto: Decimal | None = None
    moneda: Moneda | None = None  # la que dice la tienda o escogió una persona. None: se deduce del valor


CAMPOS = ("fecha", "hora", "numero", "cliente", "bruto", "descuento", "subtotal", "neto")
CAMPOS_DINERO = ("bruto", "descuento", "subtotal", "neto")
EDITABLES = (*CAMPOS, "moneda")
ROTULOS = {
    "fecha": "Fecha",
    "hora": "Hora",
    "numero": "Orden",
    "cliente": "Cliente",
    "bruto": "Total bruto",
    "descuento": "Descuento",
    "subtotal": "Subtotal",
    "neto": "Total neto",
}


@dataclass(frozen=True, slots=True)
class Alerta:
    """Algo que una persona debe mirar. `campos` dice qué celdas se resaltan."""

    codigo: str
    campos: tuple[str, ...]
    mensaje: str


@dataclass(frozen=True, slots=True)
class Fila:
    orden: Orden
    operador: str
    estado: Estado = Estado.PENDIENTE
    revisado_por: str | None = None
    revisado_el: datetime | None = None
    alertas: tuple[Alerta, ...] = field(default=())
