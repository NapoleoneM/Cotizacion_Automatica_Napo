"""Capturas cortadas por la derecha, a mitad de un valor, con el motor de verdad.

El motor lee «4.501» donde decía «4.501.771» y lo da por bueno. Las primeras semillas son las que lo hicieron fallar sin
aviso antes de revisar el borde (2026-12-15).
"""

from __future__ import annotations

import io
import os
import random
from pathlib import Path

import pytest
from capturas_sinteticas import dibujar_effi, inventar
from pila import hay_lector
from prueba_listado import DIA, callados

from core.ordenes.lectura.listado import leer_listado, lugares_por_leer

pytestmark = [pytest.mark.ocr, pytest.mark.skipif(not hay_lector(), reason="faltan los modelos (ORDENES_MODELOS)")]
PLATA = ("Total bruto", "Descuento", "Subtotal", "Impuestos", "Total neto")


@pytest.fixture(scope="module")
def lector():
    from core.ordenes.lectura.ocr import Lector

    return Lector(Path(os.environ["ORDENES_MODELOS"]))


def recorte(semilla: int):
    azar = random.Random(semilla)
    hoja = dibujar_effi(inventar(azar.choice((1, 1, 2)), azar, DIA), azar, letra=azar.choice((13, 15, 17)), lineas=azar.random() < 0.6)
    alto = hoja.imagen.size[1]
    valor = azar.choice([c for c in hoja.cajas if c[0].split(":")[0] in PLATA])
    derecha = round(azar.uniform(valor[1] + (valor[3] - valor[1]) * 0.45, valor[3] + 6))
    lado = azar.random()
    arriba = azar.randint(0, 30) if lado < 0.2 else 0
    abajo = azar.randint(0, 45) if 0.2 < lado < 0.4 else 0
    salida = io.BytesIO()
    hoja.imagen.crop((0, arriba, derecha, alto - abajo)).save(salida, "PNG")
    return salida.getvalue(), hoja.ordenes


@pytest.mark.parametrize("semilla", [2, 9, 20, 45, 62, 101, 104, 117, 145, 410, 432])
def prueba_un_valor_cortado_por_la_derecha_no_pasa_callado(lector, semilla):
    imagen, ordenes = recorte(semilla)
    abierta = lector.leer(imagen, lugares_por_leer)
    assert callados(leer_listado(abierta.vista, abierta.releer), ordenes) == []


@pytest.mark.parametrize("ancho", [1265, 1268, 1289, 1307, 1316, 1358, 1367, 1400])
def prueba_el_digito_del_numero_no_se_pega_al_nombre_sin_avisar(lector, ancho):
    """Con estos anchos la caja del nombre se monta sobre la del número y sale «4 Lucía Ocampo» (revisión del 2026-12-15)."""
    azar = random.Random(4)
    hoja = dibujar_effi(inventar(3, azar, DIA), azar, encabezado=True)
    salida = io.BytesIO()
    hoja.imagen.crop((0, 0, ancho, hoja.imagen.size[1])).save(salida, "PNG")
    abierta = lector.leer(salida.getvalue(), lugares_por_leer)
    assert callados(leer_listado(abierta.vista, abierta.releer), hoja.ordenes) == []


@pytest.mark.parametrize(("letra", "semilla", "encabezado"), [(15, 4, True), (16, 3, False), (17, 2, True), (20, 1, False), (22, 5, True)])
def prueba_con_mas_zoom_tampoco_se_pierde_el_cliente(lector, letra, semilla, encabezado):
    """El motor junta el número con el nombre cuando las columnas quedan cerca (revisión del 2026-12-15)."""
    azar = random.Random(semilla)
    hoja = dibujar_effi(inventar(3, azar, DIA), azar, letra=letra, encabezado=encabezado)
    salida = io.BytesIO()
    hoja.imagen.save(salida, "PNG")
    abierta = lector.leer(salida.getvalue(), lugares_por_leer)
    lectura = leer_listado(abierta.vista, abierta.releer)
    assert callados(lectura, hoja.ordenes) == []
    assert [o.orden.cliente is not None for o in lectura.ordenes] == [True] * 3
