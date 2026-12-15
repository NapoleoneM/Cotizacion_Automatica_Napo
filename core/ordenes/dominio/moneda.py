"""¿La orden está en pesos o en dólares? EFFI muestra las dos con «$» y no lo dice en ninguna columna.

Manda la tienda, que sale junto al número de la orden: «Joyas USA» vende en dólares y «Joyas Colombia» en pesos. Si no se
ve, decide el valor. Y una persona siempre la puede cambiar.
"""

from __future__ import annotations

from decimal import Decimal

from .modelos import Moneda, Orden

# En dólares las órdenes rondan 600; en pesos, la más baja que se ha medido es de 20.000. Entre los dos no se sabe.
PISO_PESOS = Decimal(5000)
TECHO_DOLARES = Decimal(20000)


def valor_guia(orden: Orden) -> tuple[str, Decimal] | None:
    """El valor que sirve para mirar la moneda. Un regalo (neto 0) se mira por su bruto."""
    for campo in ("neto", "subtotal", "bruto"):
        valor = getattr(orden, campo)
        if valor:
            return campo, valor
    return None


def moneda_de(orden: Orden) -> Moneda:
    if orden.moneda:
        return orden.moneda
    guia = valor_guia(orden)
    return Moneda.USD if guia and guia[1] < PISO_PESOS else Moneda.COP


def duda_de_moneda(orden: Orden) -> tuple[str, str] | None:
    """(campo, mensaje) si una persona debe mirar la moneda."""
    guia = valor_guia(orden)
    if guia is None:
        return None
    campo, valor = guia
    if orden.moneda is Moneda.USD:
        return (campo, "Valor muy alto para dólares: revisa la moneda") if valor >= TECHO_DOLARES else None
    if orden.moneda is Moneda.COP:
        return (campo, "Valor muy bajo para pesos: revisa la moneda") if valor < PISO_PESOS else None
    if valor < PISO_PESOS:
        return campo, "No se ve la tienda y el valor es bajo: se cuenta en dólares (USD). Si es en pesos, cámbiala en la hoja"
    if valor < TECHO_DOLARES:
        return campo, "No se ve la tienda y el valor sirve para las dos monedas: se cuenta en pesos (COP). Revísala en la hoja"
    return None
