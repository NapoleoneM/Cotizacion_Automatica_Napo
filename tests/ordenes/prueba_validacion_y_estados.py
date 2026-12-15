from dataclasses import replace
from datetime import date, datetime, time
from decimal import Decimal as D

import pytest

from core.ordenes.dominio.dudas import leer_dudas
from core.ordenes.dominio.estados import FaltaConfirmar, editar, nombre_operador, nueva, revisar
from core.ordenes.dominio.modelos import CAMPOS, Alerta, Estado, Orden
from core.ordenes.dominio.validacion import Contexto, validar

DIA = date(2026, 12, 15)
BUENA = Orden(DIA, time(9, 30), "ORA-270001", "Iñaki Peñaranda", D("100000"), D("10000"), D("90000"), D("107100"))
CTX = Contexto(dia=DIA, impuestos=D("17100"))
AHORA = datetime(2026, 12, 15, 10, 0, 0, 999)


def codigos(orden, contexto=CTX):
    return {a.codigo for a in validar(orden, contexto)}


def prueba_una_orden_buena_no_tiene_alertas():
    assert codigos(BUENA) == set()
    assert codigos(BUENA, Contexto(DIA)) == set()


@pytest.mark.parametrize("campo", CAMPOS)
def prueba_cada_campo_vacio_avisa(campo):
    assert f"falta_{campo}" in codigos(replace(BUENA, **{campo: None}))


@pytest.mark.parametrize(
    ("cambio", "codigo"),
    [
        ({"bruto": D("100000.01")}, "cuadre_subtotal"),
        ({"descuento": D("1000")}, "cuadre_subtotal"),
        ({"neto": D("107101")}, "cuadre_neto"),
        ({"fecha": date(2026, 12, 14)}, "otro_dia"),
        ({"numero": "ORA-27000"}, "numero"),
        ({"descuento": D("-1")}, "negativo"),
    ],
)
def prueba_cada_regla_avisa(cambio, codigo):
    assert codigo in codigos(replace(BUENA, **cambio))


@pytest.mark.parametrize(("neto", "avisa"), [(D("89999.99"), True), (D("90000"), False), (D("107101"), False), (D("107101.01"), True)])
def prueba_sin_los_impuestos_el_neto_solo_puede_estar_entre_el_subtotal_y_el_subtotal_con_iva(neto, avisa):
    """Los límites son el subtotal y el subtotal más 19 % y un peso de holgura; fuera de ahí, a revisar."""
    assert ("cuadre_neto" in codigos(replace(BUENA, neto=neto), Contexto(DIA))) is avisa


def prueba_un_digito_mal_en_cualquier_valor_siempre_avisa():
    """Lo que sostiene RF-04: con los impuestos leídos, ningún error en un solo valor pasa callado."""
    for campo in ("bruto", "descuento", "subtotal", "neto"):
        original = str(getattr(BUENA, campo))
        for i in range(len(original)):
            for cifra in "0123456789":
                malo = D(original[:i] + cifra + original[i + 1 :])
                if malo != D(original):
                    assert codigos(replace(BUENA, **{campo: malo})), (campo, malo)


def prueba_total_en_cero_y_descuento_completo_son_validos():
    regalo = replace(BUENA, bruto=D(50000), descuento=D(50000), subtotal=D(0), neto=D(0))
    assert codigos(regalo, Contexto(DIA, D(0))) == set()


def prueba_valor_en_dolares_avisa():
    dolares = replace(BUENA, bruto=D(600), descuento=D(0), subtotal=D(600), neto=D(600))
    assert codigos(dolares, Contexto(DIA, D(0))) == {"moneda"}


def prueba_nace_pendiente_y_se_revisa():
    fila = nueva(BUENA, "Ana", CTX)
    assert fila.estado is Estado.PENDIENTE
    lista = revisar(fila, "Berta", AHORA)
    assert (lista.estado, lista.revisado_por, lista.revisado_el) == (
        Estado.REVISADO,
        "Berta",
        AHORA.replace(microsecond=0),
    )


def prueba_doble_clic_no_cambia_quien_reviso():
    lista = revisar(nueva(BUENA, "Ana", CTX), "Berta", AHORA)
    assert revisar(lista, "Carlos", AHORA) is lista


def prueba_con_alerta_pide_confirmar():
    fila = nueva(replace(BUENA, hora=None), "Ana", CTX)
    with pytest.raises(FaltaConfirmar):
        revisar(fila, "Ana", AHORA)
    assert revisar(fila, "Ana", AHORA, confirma=True).estado is Estado.REVISADO


def prueba_editar_devuelve_a_pendiente_y_revalida():
    lista = revisar(nueva(BUENA, "Ana", CTX), "Ana", AHORA)
    tocada = editar(lista, "descuento", D("20000"), Contexto(DIA))
    assert (tocada.estado, tocada.revisado_por, tocada.revisado_el) == (Estado.PENDIENTE, None, None)
    assert "cuadre_subtotal" in {a.codigo for a in tocada.alertas}
    assert editar(lista, "descuento", D("10000"), Contexto(DIA)) is lista


def prueba_la_alerta_del_neto_no_se_borra_al_editar_otro_dato():
    fila = nueva(replace(BUENA, neto=D("100000")), "Ana", CTX)
    otra = editar(fila, "cliente", "Iñaki P.", Contexto(DIA))
    assert "cuadre_neto" in {a.codigo for a in otra.alertas}
    assert "cuadre_neto" not in {a.codigo for a in editar(otra, "neto", D("107100"), Contexto(DIA)).alertas}


def prueba_nombre_del_operador():
    assert nombre_operador("  Ana\t María  ") == "Ana María"
    assert [nombre_operador(x) for x in ("", "   ", "123", "\x00", "a" * 81)] == [None] * 5


@pytest.mark.parametrize(("neto", "avisa"), [(D("0"), False), (D("0.01"), True), (D("1"), True), (D("4999.99"), True), (D("5000"), False)])
def prueba_el_aviso_de_dolares_va_de_un_centavo_a_cuatro_mil_novecientos_noventa_y_nueve(neto, avisa):
    assert ("moneda" in codigos(replace(BUENA, neto=neto))) is avisa


def prueba_editar_conserva_las_dudas_del_lector_salvo_el_dato_corregido():
    dudas = leer_dudas([("dudoso", ["subtotal", "neto"]), ("cortado", ["cliente"])])
    fila = nueva(BUENA, "Ana", CTX, dudas)

    def quedan(f):
        return [(a.codigo, a.campos) for a in f.alertas if a.codigo in ("dudoso", "cortado")]

    assert quedan(fila) == [("dudoso", ("subtotal", "neto")), ("cortado", ("cliente",))]
    assert quedan(editar(fila, "hora", time(10, 0), CTX)) == quedan(fila)  # otro dato: todo sigue en duda
    assert quedan(editar(fila, "cliente", "Otro Nombre", CTX)) == [("dudoso", ("subtotal", "neto"))]
    assert quedan(editar(fila, "neto", D("107101"), CTX)) == [("dudoso", ("subtotal",)), ("cortado", ("cliente",))]


def prueba_editar_no_arrastra_un_cuadre_viejo_cuando_se_puede_recalcular():
    viejo = Alerta("cuadre_neto", ("subtotal", "neto"), "viejo")
    malo = nueva(replace(BUENA, neto=D("107101")), "Ana", CTX)
    assert "cuadre_neto" in {a.codigo for a in malo.alertas}
    # Se corrige el propio neto, sin impuestos a la mano: se vuelve a calcular y la alerta se va.
    assert "cuadre_neto" not in {a.codigo for a in editar(malo, "neto", D("107100"), Contexto(DIA)).alertas}
    # Con los impuestos delante, editar otro dato tampoco deja una alerta que ya no corresponde.
    arrastrada = replace(nueva(BUENA, "Ana", CTX), alertas=(viejo,))
    assert editar(arrastrada, "cliente", "Otro Nombre", CTX).alertas == ()
    # Sin los impuestos, editar otro dato sí la conserva.
    assert [a.codigo for a in editar(arrastrada, "cliente", "Otro Nombre", Contexto(DIA)).alertas] == ["cuadre_neto"]


def prueba_el_nombre_de_quien_opera_llega_hasta_ochenta_caracteres():
    assert nombre_operador("a" * 80) == "a" * 80 and nombre_operador("a" * 81) is None


@pytest.mark.parametrize(
    ("neto", "avisa"), [(D("107100.01"), False), (D("107100.02"), True), (D("107099.99"), False), (D("107099.98"), True)]
)
def prueba_con_los_impuestos_se_perdona_un_centavo_y_no_dos(neto, avisa):
    assert ("cuadre_neto" in codigos(replace(BUENA, neto=neto), CTX)) is avisa


def prueba_editar_no_repite_la_alerta_del_cuadre():
    mala = nueva(replace(BUENA, neto=D("300000")), "Ana", CTX)
    despues = editar(mala, "cliente", "Otro Nombre", Contexto(DIA))
    assert [a.codigo for a in despues.alertas].count("cuadre_neto") == 1
    otra = replace(mala, alertas=(*mala.alertas, Alerta("moneda", ("neto",), "vieja")))  # solo se arrastra la del cuadre
    assert "moneda" not in {a.codigo for a in editar(otra, "cliente", "Otro Nombre", Contexto(DIA)).alertas}
