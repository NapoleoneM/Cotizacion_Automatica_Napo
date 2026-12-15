"""¿La orden está en pesos o en dólares? EFFI muestra las dos con «$» y no lo dice en ninguna parte."""

from __future__ import annotations

from decimal import Decimal

from .modelos import Orden

# Las órdenes de la tienda de Estados Unidos van en dólares y rondan 600; en pesos, una orden por debajo de este valor
# es rarísima. Por eso, además de contarse aparte, la orden queda con un aviso para que una persona lo confirme.
PISO_PESOS = Decimal(5000)


def valor_en_dolares(orden: Orden) -> str | None:
    """El dato que delata que la orden está en dólares, o None si está en pesos. Un regalo (neto 0) se mira por su bruto."""
    for campo in ("neto", "subtotal", "bruto"):
        valor = getattr(orden, campo)
        if valor:
            return campo if valor < PISO_PESOS else None
    return None
