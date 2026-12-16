"""Adaptador del motor de lectura (RapidOCR sobre MNN). Es el único archivo que lo conoce.

No se usa la tubería completa de RapidOCR sino sus dos mitades: encontrar dónde hay texto y reconocerlo. Así se busca
en una imagen más chica, que es lo que más memoria gasta, y se reconoce con la resolución original.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import cv2
import numpy as np

from .cajas import Caja, Vista
from .imagen import ImagenInvalida, abrir, franjas, lineas_horizontales, mascara_de_tinta, tinta_sin_texto

AUMENTO_BUSCAR = 1.25  # con esto encuentra letra de 11 px
AUMENTO_RELEER = 2.5  # la segunda lectura parte de otra imagen: si el dato es claro, las dos coinciden
ALTO_FRANJA = 400  # en px de la captura
# El motor gasta memoria según el área que busca de una vez. Con franjas de área fija, una captura ancha no gasta más:
# hasta 1920 px de ancho la franja es de 400 px de alto, como siempre; más ancha, más baja.
AREA_FRANJA = 1920 * ALTO_FRANJA
ALTO_MINIMO = 160  # más baja partiría renglones
# Segundos para toda la lectura. El vigilante de lector.py corta a los 40, sin aviso para la persona: los que sobran
# alcanzan para terminar la tanda o la franja en curso y armar la respuesta.
PLAZO = 34
MAX_CAJAS = 800  # textos hallados. 25 órdenes de EFFI dan unos 560; más es una captura con algo más que el listado
TANDA = 32  # se reconoce de a tantos textos, mirando el reloj entre una tanda y otra
DEMASIADO = "La captura tiene demasiado texto. Tómala en dos partes o recorta solo el listado de órdenes."
TARDO = "La captura tardó demasiado en leerse. Tómala en dos partes o recorta solo el listado de órdenes."
MODELOS = {
    "Det": "PP-OCRv6_det_small.mnn",
    "Rec": "PP-OCRv6_rec_small.mnn",
}
DICCIONARIO = "ppocrv6_dict.txt"

# Recibe lo que hay y lo ya leído; devuelve lo que vale la pena leer después, o nada si ya está.
Elegir = Callable[[Sequence[Caja], Sequence[Caja]], Sequence[Caja]]


def alto_de_franja(ancho: int) -> int:
    return max(ALTO_MINIMO, min(ALTO_FRANJA, AREA_FRANJA // ancho))


class Lector:
    def __init__(self, modelos: Path) -> None:
        from rapidocr import EngineType, RapidOCR  # tarda en cargar: solo lo paga quien lee

        # Con la ruta puesta y verificada, RapidOCR no tiene nada que descargar.
        rutas = {f"{parte}.model_path": str(modelos / archivo) for parte, archivo in MODELOS.items()}
        rutas["Rec.rec_keys_path"] = str(modelos / DICCIONARIO)
        faltan = [Path(r).name for r in rutas.values() if not Path(r).is_file()]
        if faltan:
            raise FileNotFoundError(f"Faltan los modelos de lectura: {', '.join(faltan)}")
        motor = RapidOCR(
            params={
                **rutas,
                **{f"{parte}.engine_type": EngineType.MNN for parte in MODELOS},
                "Global.log_level": "critical",
                "Det.limit_side_len": 32,  # sin reducir ni ampliar: el tamaño lo decide AUMENTO_BUSCAR
            }
        )
        self._buscar, self._reconocer = motor._load_det_model(), motor._load_rec_model()
        self._hasta = float("inf")
        # De a un texto y sin relleno: en un procesador es más rápido que en lotes y lee igual.
        self._reconocer.rec_image_shape, self._reconocer.rec_batch_num = [3, 48, 64], 1
        # Un solo hilo. Por defecto usa 4 que se esperan girando: con el servidor ocupado tarda hasta 5 veces más.
        for parte in (self._buscar.session, self._reconocer.session):
            parte.session = parte.interpreter.createSession({"backend": "CPU", "numThread": 1})
            parte.input_tensor = parte.interpreter.getSessionInput(parte.session)

    def leer(self, datos: bytes, elegir: Elegir | None = None) -> Lectura:
        self._hasta = time.monotonic() + PLAZO
        return Lectura(self, abrir(datos), elegir)

    def a_tiempo(self) -> None:
        """Pasado el plazo, la captura se rechaza con un mensaje, antes de que el vigilante cierre el proceso."""
        if time.monotonic() > self._hasta:
            raise ImagenInvalida(TARDO)

    def buscar(self, imagen: np.ndarray, arriba: int, abajo: int) -> list[Caja]:
        chica = cv2.resize(imagen[arriba:abajo], None, fx=AUMENTO_BUSCAR, fy=AUMENTO_BUSCAR, interpolation=cv2.INTER_CUBIC)
        hallado = self._buscar(chica)
        if hallado.boxes is None:
            return []
        esquinas = np.asarray(hallado.boxes, dtype=float) / AUMENTO_BUSCAR
        bajos, altos = esquinas.min(axis=1), esquinas.max(axis=1)
        return [
            Caja("", float(x0), float(y0) + arriba, float(x1), float(y1) + arriba, 0.0)
            for (x0, y0), (x1, y1) in zip(bajos, altos, strict=True)
        ]

    def reconocer(self, recortes: list[np.ndarray]) -> list[tuple[str, float]]:
        from rapidocr.ch_ppocr_rec.typings import TextRecInput

        salida: list[tuple[str, float]] = []
        for i in range(0, len(recortes), TANDA):
            self.a_tiempo()
            leido = self._reconocer(TextRecInput(img=recortes[i : i + TANDA]))
            salida += [(t, float(s)) for t, s in zip(leido.txts, leido.scores, strict=True)]
        return salida


class Lectura:
    """Una captura abierta. Vive lo que dura la petición y con ella se va la imagen."""

    def __init__(self, lector: Lector, imagen: np.ndarray, elegir: Elegir | None) -> None:
        self._lector, self._imagen = lector, imagen
        gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)
        tinta = mascara_de_tinta(gris)
        alto, ancho = gris.shape
        lugares: list[Caja] = []
        for arriba, abajo in franjas(tinta, alto_de_franja(ancho)):
            lector.a_tiempo()
            lugares += lector.buscar(imagen, arriba, abajo)
            if len(lugares) > MAX_CAJAS:  # se corta antes de gastar en reconocer
                raise ImagenInvalida(DEMASIADO)
        leidas = self._leer_todo(lugares, elegir)
        sin_leer = (*tinta_sin_texto(tinta, lugares), *(c for c in leidas if not c.texto.strip()))
        self.vista = Vista(tuple(c for c in leidas if c.texto.strip()), ancho, alto, lineas_horizontales(gris), sin_leer)

    def _leer_todo(self, lugares: list[Caja], elegir: Elegir | None) -> list[Caja]:
        if elegir is None:
            return self._textos(lugares)
        leidas: list[Caja] = []
        while siguientes := elegir(lugares, leidas):
            leidas += self._textos(siguientes)
        return leidas

    def _textos(self, lugares: Iterable[Caja]) -> list[Caja]:
        lugares = list(lugares)
        textos = self._lector.reconocer([self._recorte(c) for c in lugares])
        return [Caja(t, c.x0, c.y0, c.x1, c.y1, s) for c, (t, s) in zip(lugares, textos, strict=True)]

    def _recorte(self, c: Caja, margen: float = 0) -> np.ndarray:
        alto, ancho = self._imagen.shape[:2]
        y0, y1 = max(0, round(c.y0 - margen)), min(alto, round(c.y1 + margen))
        x0, x1 = max(0, round(c.x0 - margen)), min(ancho, round(c.x1 + margen))
        return self._imagen[y0 : max(y1, y0 + 1), x0 : max(x1, x0 + 1)]

    def releer(self, lugares: Sequence[Caja]) -> list[str]:
        """Segunda lectura, con otro tamaño y otro margen. Sirve para dudar, no para corregir."""
        recortes = [
            cv2.resize(self._recorte(c, 2), None, fx=AUMENTO_RELEER, fy=AUMENTO_RELEER, interpolation=cv2.INTER_LANCZOS4) for c in lugares
        ]
        return [t for t, _ in self._lector.reconocer(recortes)]
