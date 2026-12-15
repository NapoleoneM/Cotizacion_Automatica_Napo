"""El total del día, en la hoja y en el libro."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from core.ordenes.dominio.modelos import CAMPOS_DINERO, Estado, Fila, Orden
from core.ordenes.dominio.totales import sumar

VALORES = st.none() | st.decimals(min_value=0, max_value=10**9, places=2)


def fila(estado: Estado = Estado.PENDIENTE, **valores) -> Fila:
    return Fila(orden=Orden(**valores), operador="Ana", estado=estado)


def prueba_suma_cada_columna_al_centavo():
    t = sumar([fila(bruto=Decimal("0.10"), neto=Decimal("0.20")), fila(Estado.REVISADO, bruto=Decimal("0.20"), neto=Decimal("0.10"))])
    assert t.valores["bruto"] == t.valores["neto"] == Decimal("0.30") and (t.ordenes, t.pendientes) == (2, 1)


def prueba_un_dia_sin_ordenes_da_cero():
    t = sumar([])
    assert (t.ordenes, t.pendientes, t.incompletas) == (0, 0, 0) and set(t.valores.values()) == {Decimal(0)}


def prueba_avisa_cuantas_estan_incompletas_y_el_cero_no_cuenta_como_faltante():
    completa = dict.fromkeys(CAMPOS_DINERO, Decimal(0))
    assert sumar([fila(**completa), fila(**{**completa, "neto": None}), fila()]).incompletas == 2


@given(st.lists(st.fixed_dictionaries(dict.fromkeys(CAMPOS_DINERO, VALORES)), max_size=12))
def prueba_el_total_no_depende_del_orden_ni_de_como_se_parta(filas):
    todas = [fila(**f) for f in filas]
    mitad = len(todas) // 2
    a, b, junto, alreves = sumar(todas[:mitad]), sumar(todas[mitad:]), sumar(todas), sumar(todas[::-1])
    assert junto == alreves and junto.incompletas == a.incompletas + b.incompletas
    assert all(junto.valores[c] == a.valores[c] + b.valores[c] for c in CAMPOS_DINERO)
