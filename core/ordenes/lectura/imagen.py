"""De los bytes de la captura a una imagen lista para leer. Todo en memoria: aquí no se abre ni se escribe un archivo."""

from __future__ import annotations

import io
import itertools

import cv2
import numpy as np
from PIL import Image

from .cajas import Caja, unir_intervalos
from .limites import ANCHO_MAXIMO, FORMATOS, LADO_MAXIMO, LADO_MINIMO, MAX_BYTES, MAX_PUNTOS


class ImagenInvalida(ValueError):
    """Lo que llegó no se puede leer como captura. El mensaje es para la persona y nunca trae contenido."""


def abrir(datos: bytes) -> np.ndarray:
    if not datos:
        raise ImagenInvalida("No llegó ninguna imagen")
    if len(datos) > MAX_BYTES:
        raise ImagenInvalida("La captura pesa demasiado")
    try:
        with Image.open(io.BytesIO(datos), formats=FORMATOS) as foto:
            ancho, alto = foto.size
            # Se mira el tamaño antes de descomprimir: un archivo chico puede ocupar gigas al abrirse.
            if ancho * alto > MAX_PUNTOS or max(ancho, alto) > LADO_MAXIMO or ancho > ANCHO_MAXIMO:
                raise ImagenInvalida("La captura es demasiado grande. Recorta solo el listado")
            if min(ancho, alto) < LADO_MINIMO:
                raise ImagenInvalida("La captura es demasiado pequeña")
            if getattr(foto, "n_frames", 1) > 1:
                raise ImagenInvalida("La imagen tiene animación. Usa una captura normal")
            rgba = foto.convert("RGBA")
    except ImagenInvalida:
        raise
    except Exception:  # Pillow lanza de todo según lo dañado que venga; nada de eso le sirve a la persona
        raise ImagenInvalida("El archivo no es una imagen PNG, JPG o WEBP que se pueda leer") from None
    fondo = Image.new("RGBA", rgba.size, "white")
    fondo.alpha_composite(rgba)
    return cv2.cvtColor(np.asarray(fondo.convert("RGB")), cv2.COLOR_RGB2BGR)


def lineas_horizontales(gris: np.ndarray, parte: float = 0.5, minimo: int = 5) -> tuple[float, ...]:
    """Alturas donde más de la mitad del ancho cambia de tono a la vez: bordes de fila, o el cambio de una franja a otra."""
    cambio = np.diff(gris.astype(np.int16), axis=0)
    fuerza = np.maximum((cambio >= minimo).mean(axis=1), (cambio <= -minimo).mean(axis=1))
    alturas = np.flatnonzero(fuerza >= parte) + 1
    return tuple(a for a, _ in unir_intervalos([(float(y), float(y)) for y in alturas], holgura=4))


BLOQUE = 64


def mascara_de_tinta(gris: np.ndarray) -> np.ndarray:
    """Lo que contrasta con su propio fondo, en tema claro u oscuro.

    El fondo se toma renglón por renglón de píxeles y por tramos: una línea de la tabla o la franja de un encabezado
    ocupan el tramo entero, así que son fondo y no tinta.
    """
    alto, ancho = gris.shape
    sobra = -ancho % BLOQUE
    tramos = np.pad(gris, ((0, 0), (0, sobra)), mode="edge").reshape(alto, -1, BLOQUE)
    fondo = np.repeat(np.median(tramos, axis=2).astype(np.uint8), BLOQUE, axis=1)[:, :ancho]
    tinta = (cv2.absdiff(gris, fondo) > 45).astype(np.uint8)
    verticales = cv2.morphologyEx(tinta, cv2.MORPH_OPEN, np.ones((40, 1), np.uint8))  # bordes de celda
    return tinta & (1 - verticales)


def franjas(tinta: np.ndarray, alto_ideal: int) -> list[tuple[int, int]]:
    """Parte la captura por renglones en blanco, para que ninguna letra quede cortada entre dos franjas."""
    alto = tinta.shape[0]
    blancos = np.flatnonzero(tinta.sum(axis=1) == 0)
    cortes, y = [0], 0
    while alto - y > alto_ideal * 1.4:
        candidatos = blancos[(blancos > y + alto_ideal * 0.5) & (blancos < y + alto_ideal * 1.4)]
        y = int(candidatos[np.abs(candidatos - (y + alto_ideal)).argmin()]) if candidatos.size else y + alto_ideal
        cortes.append(y)
    cortes.append(alto)
    return list(itertools.pairwise(cortes))


def tinta_sin_texto(tinta: np.ndarray, cajas: list[Caja]) -> tuple[Caja, ...]:
    """Grupos de letras que el lector no devolvió. Sin esto, un dato que no se detecta desaparece en silencio."""
    juntas = cv2.dilate(tinta, np.ones((3, 11), np.uint8))
    cubierto = np.zeros(tinta.shape, np.uint8)
    for c in cajas:
        cubierto[max(0, int(c.y0) - 2) : int(c.y1) + 3, max(0, int(c.x0) - 4) : int(c.x1) + 5] = 1
    total, _, medidas, _ = cv2.connectedComponentsWithStats(juntas, connectivity=8)
    perdidos = []
    for x, y, w, h, _area in medidas[1:total]:
        zona = tinta[y : y + h, x : x + w]
        if not (6 <= h <= 60 and w >= 14 and zona.sum() >= 12):
            continue
        if (zona & cubierto[y : y + h, x : x + w]).sum() < 0.5 * zona.sum():
            perdidos.append(Caja("", float(x), float(y), float(x + w), float(y + h), 0.0))
    return tuple(perdidos)
