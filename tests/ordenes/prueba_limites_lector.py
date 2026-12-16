"""Una captura enorme o llena de texto se rechaza con un mensaje, antes de que el lector se quede sin memoria o sin tiempo.

Sin el motor de verdad: un lector falso que «encuentra» los textos que la prueba le diga.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from core.ordenes.lectura import ocr
from core.ordenes.lectura.cajas import Caja
from core.ordenes.lectura.imagen import ImagenInvalida, abrir


def png(ancho: int, alto: int) -> bytes:
    salida = io.BytesIO()
    imagen = Image.new("L", (ancho, alto), 255)
    imagen.putpixel((5, 5), 0)  # un punto de tinta: así hay al menos una franja
    imagen.save(salida, "PNG")
    return salida.getvalue()


class LectorFalso(ocr.Lector):
    def __init__(self, por_franja: int) -> None:  # sin modelos
        self._hasta, self.por_franja, self.tandas = float("inf"), por_franja, []
        self._reconocer = self._contar

    def buscar(self, imagen: np.ndarray, arriba: int, abajo: int) -> list[Caja]:
        return [Caja("", 10, arriba + 1, 40, arriba + 9) for _ in range(self.por_franja)]

    def _contar(self, entrada):
        self.tandas.append(len(entrada.img))
        return SimpleNamespace(txts=["x"] * len(entrada.img), scores=[1.0] * len(entrada.img))


@pytest.mark.parametrize(("ancho", "alto"), [(1366, 400), (1920, 400), (2560, 300), (3840, 200), (5000, 160), (800, 400)])
def prueba_la_franja_de_busqueda_baja_cuando_la_captura_es_ancha(ancho, alto):
    assert ocr.alto_de_franja(ancho) == alto


@pytest.mark.parametrize(("ancho", "alto", "pasa"), [(3840, 2160, True), (1920, 4320, True), (4000, 2100, False), (5001, 100, False)])
def prueba_lo_demasiado_grande_se_rechaza_antes_de_abrirlo(ancho, alto, pasa):
    if pasa:
        assert abrir(png(ancho, alto)).shape[:2] == (alto, ancho)
    else:
        with pytest.raises(ImagenInvalida, match="demasiado grande"):
            abrir(png(ancho, alto))


def prueba_demasiados_textos_se_rechazan_antes_de_reconocerlos():
    lector = LectorFalso(por_franja=ocr.MAX_CAJAS + 1)
    with pytest.raises(ImagenInvalida, match="demasiado texto"):
        lector.leer(png(1920, 1080))
    assert lector.tandas == []
    assert len(LectorFalso(por_franja=ocr.MAX_CAJAS).leer(png(1920, 300)).vista.cajas) == ocr.MAX_CAJAS


def prueba_se_reconoce_por_tandas_y_el_plazo_corta_entre_una_y_otra(monkeypatch):
    lector = LectorFalso(por_franja=ocr.TANDA * 2 + 1)
    assert lector.reconocer([np.zeros((8, 30, 3), np.uint8)] * (ocr.TANDA * 2 + 1)) and lector.tandas == [ocr.TANDA, ocr.TANDA, 1]
    monkeypatch.setattr(ocr, "PLAZO", -1)
    with pytest.raises(ImagenInvalida, match="tardó demasiado"):
        LectorFalso(por_franja=1).leer(png(1920, 300))
