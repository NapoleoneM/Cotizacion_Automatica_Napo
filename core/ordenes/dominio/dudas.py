"""Lo que el lector puede dudar de un dato. Un solo lugar para los códigos y para lo que lee la persona.

La página devuelve los códigos al guardar; el mensaje siempre sale de aquí, nunca de lo que mande el navegador.
"""

from __future__ import annotations

from collections.abc import Iterable

from .modelos import CAMPOS, ROTULOS, Alerta

# Con {campo}, la duda es de un dato; sin él, de toda la fila.
DUDAS: dict[str, str] = {
    "cortado": "{campo}: está cortado por el borde de la captura",
    "borde": "{campo}: está pegado al borde de la captura y puede faltarle el final",
    "repetido": "{campo}: aparece dos veces con valores distintos",
    "dudoso": "{campo}: se leyó con poca seguridad",
    "dos_lecturas": "{campo}: dos lecturas dieron distinto",
    "sin_rotulo": "{campo}: no tiene rótulo y su lugar no es seguro",
    "varias_fechas": "{campo}: hay varias en la fila; se tomó la primera",
    "cliente_solo": "{campo}: no se ve el documento debajo del nombre",
    "cliente_largo": "{campo}: ocupa varios renglones; revisa que no traiga otro dato",
    "cliente_mezclado": "{campo}: trae números; revisa que no sean de otra columna",
    "cliente_partido": "{campo}: hay un texto suelto al lado; revisa que el nombre esté completo",
    "cliente_raro": "{campo}: trae una letra o un signo que no es usual",
    "cliente_letras": "{campo}: trae una I o una l, que se dibujan igual; compara cómo se escribe",
    "numero_ocupado": "{campo}: el número leído ya es de otra orden; escribe el correcto",
    "numero_lejano": "{campo}: muy lejos de las demás de la captura",
    "sin_signo": "{campo}: se leyó sin el signo $; revisa que el valor esté bien",
    "sin_descuento": "{campo}: EFFI no lo muestra en esta orden; se puso 0 y el bruto igual al subtotal",
    "fila_insegura": "No se ve dónde empieza y termina esta fila: compárala completa",
    "fila_cortada": "La fila llega al borde de la captura: puede faltarle algo",
    "sin_leer": "Hay texto en la captura que no se pudo leer",
}


def duda(codigo: str, campos: Iterable[str]) -> Alerta:
    campos = tuple(campos)
    plantilla = DUDAS[codigo]
    nombre = ROTULOS.get(campos[0], campos[0].capitalize()) if campos else ""
    return Alerta(codigo, campos, plantilla.format(campo=nombre))


def leer_dudas(pares: Iterable[tuple[str, Iterable[str]]]) -> tuple[Alerta, ...]:
    """De códigos que llegan de fuera a alertas. Lo que no se conoce se ignora."""
    salida = []
    for codigo, campos in pares:
        validos = tuple(c for c in campos if c in CAMPOS)
        if codigo in DUDAS and validos:
            salida.append(duda(codigo, validos))
    return tuple(salida)
