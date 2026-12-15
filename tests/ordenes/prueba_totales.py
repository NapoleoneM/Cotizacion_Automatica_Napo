"""El total del día, en la hoja y en el libro."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from core.ordenes.dominio.modelos import CAMPOS_DINERO, Estado, Fila, Moneda, Orden
from core.ordenes.dominio.moneda import PISO_PESOS, TECHO_DOLARES, duda_de_moneda, moneda_de
from core.ordenes.dominio.totales import sumar, sumar_por_moneda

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


@given(st.lists(st.fixed_dictionaries(dict.fromkeys(CAMPOS_DINERO, VALORES)), max_size=12))
def prueba_pesos_y_dolares_se_reparten_sin_perder_ni_repetir(filas):
    todas = [fila(**f) for f in filas]
    pesos, dolares = sumar_por_moneda(todas)
    assert pesos.ordenes + dolares.ordenes == len(todas) and pesos.incompletas + dolares.incompletas == sumar(todas).incompletas
    assert all(pesos.valores[c] + dolares.valores[c] == sumar(todas).valores[c] for c in CAMPOS_DINERO)


D, COP, USD = Decimal, Moneda.COP, Moneda.USD


@pytest.mark.parametrize(
    ("valores", "moneda", "duda"),
    [
        # Con la tienda a la vista, manda la tienda; solo avisa si el valor no tiene sentido en esa moneda.
        ({"moneda": USD, "neto": D("573.45")}, USD, None), ({"moneda": USD, "neto": D(5200)}, USD, None),
        ({"moneda": USD, "neto": TECHO_DOLARES - D("0.01")}, USD, None), ({"moneda": USD, "neto": TECHO_DOLARES}, USD, "neto"),
        ({"moneda": COP, "neto": D(576000)}, COP, None), ({"moneda": COP, "neto": PISO_PESOS}, COP, None),
        ({"moneda": COP, "neto": PISO_PESOS - D("0.01")}, COP, "neto"),
        # Sin la tienda, decide el valor, y avisa cuando sirve para las dos.
        ({"neto": D("573.45")}, USD, "neto"), ({"neto": PISO_PESOS - D("0.01")}, USD, "neto"), ({"neto": PISO_PESOS}, COP, "neto"),
        ({"neto": TECHO_DOLARES - D("0.01")}, COP, "neto"), ({"neto": TECHO_DOLARES}, COP, None),
        # Un regalo se mira por su bruto; sin ningún valor no hay nada que dudar.
        ({"neto": D(0), "subtotal": D(0), "bruto": D(80)}, USD, "bruto"), ({"neto": D(0), "bruto": D(80000)}, COP, None),
        ({"subtotal": D(90)}, USD, "subtotal"), ({}, COP, None),
        ({"moneda": USD}, USD, None), ({"neto": D(900000), "descuento": D(10)}, COP, None),
    ],
)  # fmt: skip
def prueba_la_tienda_manda_y_si_no_se_ve_decide_el_valor(valores, moneda, duda):
    orden = Orden(**valores)
    assert moneda_de(orden) is moneda and (duda_de_moneda(orden) or (None,))[0] == duda
