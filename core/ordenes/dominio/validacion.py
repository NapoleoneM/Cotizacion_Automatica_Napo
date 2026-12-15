"""Las reglas que dicen qué debe mirar una persona. Cada regla es una entrada de REGLAS.

Los cuadres salen de 10.219 órdenes de EFFI (Napo_Core_ERP, documento 36): bruto − descuentos = subtotal en
todas, y subtotal + impuestos = neto en todas menos 9. Por eso el primero que falle es casi siempre una mala
lectura, y el segundo puede ser un caso raro de EFFI: los dos avisan y ninguno corrige solo.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .dinero import CENTAVO, escribir_dinero
from .fechas import fecha_larga
from .modelos import CAMPOS, CAMPOS_DINERO, ROTULOS, Alerta, Orden
from .numero import es_numero

IVA = Decimal("0.19")
# EFFI no dice la moneda. Las órdenes de la tienda de Estados Unidos van en dólares y rondan 600; en pesos, una
# orden por debajo de este valor es rarísima. Es un aviso, no un cálculo.
PISO_PESOS = Decimal(5000)


@dataclass(frozen=True, slots=True)
class Contexto:
    """Lo que rodea a la orden y no se guarda con ella."""

    dia: date | None = None
    impuestos: Decimal | None = None


def _faltantes(orden: Orden, _: Contexto) -> Iterable[Alerta]:
    for campo in CAMPOS:
        if getattr(orden, campo) in (None, ""):
            yield Alerta(f"falta_{campo}", (campo,), f"{ROTULOS[campo]}: no se pudo leer")


def _numero(orden: Orden, _: Contexto) -> Iterable[Alerta]:
    if orden.numero and not es_numero(orden.numero):
        yield Alerta("numero", ("numero",), "La orden debe ser ORA- y seis dígitos")


def _negativos(orden: Orden, _: Contexto) -> Iterable[Alerta]:
    for campo in CAMPOS_DINERO:
        valor = getattr(orden, campo)
        if valor is not None and valor < 0:
            yield Alerta("negativo", (campo,), f"{ROTULOS[campo]}: no puede ser negativo")


def _cuadre_subtotal(orden: Orden, _: Contexto) -> Iterable[Alerta]:
    if None in (orden.bruto, orden.descuento, orden.subtotal):
        return
    esperado = orden.bruto - orden.descuento
    if esperado != orden.subtotal:
        yield Alerta(
            "cuadre_subtotal",
            ("bruto", "descuento", "subtotal"),
            f"Bruto menos descuento da {escribir_dinero(esperado)}, no {escribir_dinero(orden.subtotal)}",
        )


def _cuadre_neto(orden: Orden, contexto: Contexto) -> Iterable[Alerta]:
    if None in (orden.subtotal, orden.neto):
        return
    if contexto.impuestos is not None:
        esperado = orden.subtotal + contexto.impuestos
        if abs(esperado - orden.neto) > CENTAVO:
            yield Alerta(
                "cuadre_neto",
                ("subtotal", "neto"),
                f"Subtotal más impuestos da {escribir_dinero(esperado)}, no {escribir_dinero(orden.neto)}",
            )
        return
    # Sin los impuestos solo se puede saber si el neto es posible: entre el subtotal y el subtotal con todo el IVA.
    if not orden.subtotal <= orden.neto <= orden.subtotal * (1 + IVA) + 1:
        yield Alerta("cuadre_neto", ("subtotal", "neto"), "El neto no está entre el subtotal y el subtotal con IVA")


def _otro_dia(orden: Orden, contexto: Contexto) -> Iterable[Alerta]:
    if orden.fecha and contexto.dia and orden.fecha != contexto.dia:
        yield Alerta("otro_dia", ("fecha",), f"La orden es del {fecha_larga(orden.fecha)}, no del día elegido")


def _moneda(orden: Orden, _: Contexto) -> Iterable[Alerta]:
    if orden.neto is not None and 0 < orden.neto < PISO_PESOS:
        yield Alerta("moneda", ("neto",), "Valor muy bajo: ¿la orden es en dólares?")


REGLAS: tuple[Callable[[Orden, Contexto], Iterable[Alerta]], ...] = (
    _faltantes,
    _numero,
    _negativos,
    _cuadre_subtotal,
    _cuadre_neto,
    _otro_dia,
    _moneda,
)


def validar(orden: Orden, contexto: Contexto | None = None) -> tuple[Alerta, ...]:
    contexto = contexto or Contexto()
    return tuple(alerta for regla in REGLAS for alerta in regla(orden, contexto))
