"""Qué le puede pasar a una fila: nace pendiente, se revisa, y si se edita vuelve a pendiente."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from .dudas import DUDAS
from .modelos import EDITABLES, Alerta, Estado, Fila, Orden
from .validacion import Contexto, validar


class FaltaConfirmar(Exception):
    """La fila tiene alertas y nadie ha dicho «sí, está bien así»."""


def nombre_operador(texto: str) -> str | None:
    """El nombre limpio, o None si no sirve: vacío, sin letras o larguísimo."""
    limpio = " ".join("".join(c if c.isprintable() else " " for c in texto).split())
    return limpio if any(c.isalpha() for c in limpio) and len(limpio) <= 80 else None


def nueva(orden: Orden, operador: str, contexto: Contexto, dudas: tuple[Alerta, ...] = ()) -> Fila:
    return Fila(orden=orden, operador=operador, alertas=(*dudas, *validar(orden, contexto)))


def revisar(fila: Fila, quien: str, cuando: datetime, *, confirma: bool = False) -> Fila:
    if fila.estado is Estado.REVISADO:
        return fila  # doble clic: queda quien la revisó primero
    if fila.alertas and not confirma:
        raise FaltaConfirmar
    return replace(fila, estado=Estado.REVISADO, revisado_por=quien, revisado_el=cuando.replace(microsecond=0))


def devolver(fila: Fila) -> Fila:
    return replace(fila, estado=Estado.PENDIENTE, revisado_por=None, revisado_el=None)


def editar(fila: Fila, campo: str, valor: Any, contexto: Contexto) -> Fila:
    """Cambia un dato. Si de verdad cambió, se valida otra vez y la revisión anterior ya no vale."""
    if campo not in EDITABLES:
        raise ValueError(f"campo desconocido: {campo}")
    if getattr(fila.orden, campo) == valor:
        return fila
    orden = replace(fila.orden, **{campo: valor})
    alertas = validar(orden, contexto)
    # El cuadre con los impuestos solo se pudo hacer con la captura delante. Si lo editado no es el neto ni el
    # subtotal, esa alerta sigue en pie aunque ahora falte el dato para repetirla.
    if contexto.impuestos is None and campo not in ("subtotal", "neto"):
        codigos = {a.codigo for a in alertas}
        alertas += tuple(a for a in fila.alertas if a.codigo == "cuadre_neto" and a.codigo not in codigos)
    return replace(devolver(fila), orden=orden, alertas=(*_dudas_vivas(fila, campo), *alertas))


def _dudas_vivas(fila: Fila, corregido: str) -> tuple[Alerta, ...]:
    """Lo que dudó el lector sigue en duda, menos el dato que una persona acaba de escribir."""
    vivas = []
    for a in fila.alertas:
        quedan = tuple(c for c in a.campos if c != corregido)
        if a.codigo in DUDAS and quedan:
            vivas.append(replace(a, campos=quedan))
    return tuple(vivas)
