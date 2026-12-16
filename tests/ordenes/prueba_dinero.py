import time
from decimal import Decimal

import pytest

from core.ordenes.dominio.dinero import MAXIMO, cifras_decimales, escribir_dinero, leer_dinero


@pytest.mark.parametrize(
    ("texto", "valor"),
    [
        ("$ 1.234.567,00", "1234567"),
        ("1,234,567.00", "1234567"),
        ("1.234.567", "1234567"),
        ("1.234", "1234"),
        ("557,14", "557.14"),
        ("557.1", "557.1"),
        ("$0", "0"),
        ("COP 12.000", "12000"),
        ("l.234,5O", "1234.50"),
        ("1234567,89", "1234567.89"),
    ],
)
def prueba_lee_los_formatos_de_effi(texto, valor):
    assert leer_dinero(texto) == Decimal(valor)


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "$",
        "-5.000",
        "1.23.456",
        "1.234.56",
        "1.234,567",
        "1.2S4",
        "1.2B4",
        "abc",
        "1..234",
        ",50",
        "٣٤٥",
        "1.234.567.890.123",
    ],
)
def prueba_lo_dudoso_queda_vacio(texto):
    assert leer_dinero(texto) is None


def prueba_ida_y_vuelta():
    for centavos in (0, 1, 99, 100, 99999, 100000, 123456789, int(MAXIMO * 100)):
        valor = Decimal(centavos) / 100
        assert leer_dinero(escribir_dinero(valor)) == valor
    assert escribir_dinero(None) == ""
    assert escribir_dinero(Decimal("1234567.5")) == "1.234.567,50"


@pytest.mark.parametrize("texto", ["9" * 200, "9" * 200 + ",99", "1" + ".000" * 60, "100000000000"])
def prueba_un_numero_descomunal_se_rechaza_sin_fallar(texto):
    assert leer_dinero(texto) is None


@pytest.mark.parametrize(
    ("texto", "valor"),
    [("5 2.000.000", None), ("$ 5 2.000.000", None), ("1 234 567", None), ("$ 1.153, 78", "1153.78"), ("$ 1.234 .567", "1234567"),
     ("$ 1.234,50", "1234.50"), ("1.234.567 COP", "1234567")],
)  # fmt: skip
def prueba_las_cifras_separadas_por_un_espacio_no_se_juntan(texto, valor):
    """«$ 2.000.000» con el signo leído como 5 daría 52 millones si se borraran los espacios."""
    assert leer_dinero(texto) == (None if valor is None else Decimal(valor))


@pytest.mark.parametrize(("texto", "cifras"), [("4.501.771,0", 1), ("4.501.771", 0), ("$ 557,14", 2), ("1.234", 0), ("abc", None)])
def prueba_cuantos_decimales_se_ven(texto, cifras):
    assert cifras_decimales(texto) == cifras


def prueba_un_valor_larguisimo_no_frena_el_servidor():
    """Un texto largo con «$» en medio tardaba segundos, y mientras tanto la calculadora no contestaba."""
    inicio = time.perf_counter()
    assert leer_dinero("1" + "$" * 16000 + "2") is None and cifras_decimales("$" * 16000 + "1") is None
    assert time.perf_counter() - inicio < 0.2
