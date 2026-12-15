"""Lo que devuelve el motor de lectura: trozos de texto con su lugar en la captura."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Caja:
    texto: str
    x0: float
    y0: float
    x1: float
    y1: float
    confianza: float = 1.0

    @property
    def alto(self) -> float:
        return self.y1 - self.y0

    @property
    def centro_y(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def centro_x(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass(frozen=True, slots=True)
class Vista:
    """Todo lo que se sabe de la captura. Nada de esto sale de suponer: lo mide el lector sobre la imagen."""

    cajas: tuple[Caja, ...]
    ancho: float
    alto: float
    lineas: tuple[float, ...] = ()  # alturas de las líneas horizontales que separan las filas
    sin_leer: tuple[Caja, ...] = ()  # lugares con tinta donde el lector no sacó texto


def en_orden(cajas: Iterable[Caja]) -> list[Caja]:
    """De arriba abajo y, dentro del mismo renglón, de izquierda a derecha."""
    renglones: list[list[Caja]] = []
    for caja in sorted(cajas, key=lambda c: c.centro_y):
        if renglones and abs(caja.centro_y - renglones[-1][0].centro_y) <= min(caja.alto, renglones[-1][0].alto) * 0.5:
            renglones[-1].append(caja)
        else:
            renglones.append([caja])
    return [c for renglon in renglones for c in sorted(renglon, key=lambda c: c.x0)]


def unir_intervalos(intervalos: Iterable[tuple[float, float]], holgura: float = 0) -> list[tuple[float, float]]:
    """Junta los que se tocan o quedan a menos de `holgura`. Lo que queda entre ellos son los espacios en blanco."""
    unidos: list[list[float]] = []
    for a, b in sorted(intervalos):
        if unidos and a - unidos[-1][1] <= holgura:
            unidos[-1][1] = max(unidos[-1][1], b)
        else:
            unidos.append([a, b])
    return [(a, b) for a, b in unidos]
