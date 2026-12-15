from datetime import date, time

import pytest

from core.ordenes.dominio.fechas import dias_del_mes, fecha_larga, leer_fecha, leer_hora, nombre_libro, nombre_pestana
from core.ordenes.dominio.numero import donde_termina, es_numero, leer_numero, parece_numero


@pytest.mark.parametrize(
    ("texto", "fecha", "hora"),
    [
        ("2026-12-15 16:42:33", date(2026, 12, 15), time(16, 42, 33)),
        ("2026-12-1516:42:33", date(2026, 12, 15), time(16, 42, 33)),
        ("Creación: 15/12/2026 4:42 p. m.", date(2026, 12, 15), time(16, 42)),
        ("12:05 a.m.", None, time(0, 5)),
        ("12:05 PM", None, time(12, 5)),
        ("2028-02-29", date(2028, 2, 29), None),
        ("2026-02-29", None, None),
        ("31/04/2026 25:10", None, None),
        ("13:00 p. m.", None, None),
        ("1999-01-01", None, None),
        ("sin fecha", None, None),
    ],
)
def prueba_fecha_y_hora(texto, fecha, hora):
    assert (leer_fecha(texto), leer_hora(texto)) == (fecha, hora)


def prueba_nombres_del_libro():
    assert nombre_libro(2026, 1) == "Órdenes 2026-01.ods"
    assert nombre_pestana(date(2026, 1, 5)) == "05"
    assert fecha_larga(date(2026, 12, 31)) == "31 de diciembre de 2026"
    assert (dias_del_mes(2028, 2), dias_del_mes(2026, 2)) == (29, 28)


@pytest.mark.parametrize("texto", ["ORA-264739", "0RA-264739", "ORA 264739", "ORA264739", "ORA–264739", "orden ORA-264739 vigente"])
def prueba_numero_bien_leido(texto):
    assert leer_numero(texto) == "ORA-264739"


@pytest.mark.parametrize("texto", ["ORA-26473", "ORA-2647391", "ORA-26B739", "ORA-2647S9"])
def prueba_numero_dudoso_no_se_adivina_pero_la_fila_existe(texto):
    assert leer_numero(texto) is None
    assert parece_numero(texto)


def prueba_el_numero_pegado_al_nombre_sigue_siendo_una_fila():
    for pegado in ("ORA-272190Sarah McIntyre", "ORA-272190Óscar Ríos", "ORA-272190 Sarah McIntyre"):
        assert parece_numero(pegado) and pegado[: donde_termina(pegado)] == "ORA-272190", pegado
    assert donde_termina("ORA-272190") is None and donde_termina("ORA-272190l") is None


def prueba_numero_valido():
    assert es_numero("ORA-264739")
    assert not any(es_numero(x) for x in (None, "", "ORA-26473", "ora-264739", "ORA-264739 ", "ORA-٢٦٤٧٣٩"))
