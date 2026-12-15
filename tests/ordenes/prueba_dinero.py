from decimal import Decimal

import pytest

from core.ordenes.dominio.dinero import MAXIMO, escribir_dinero, leer_dinero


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
