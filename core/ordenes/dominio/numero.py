"""El número de la orden: siempre `ORA-` y seis dígitos."""

from __future__ import annotations

import re

NUMERO = re.compile(r"ORA-\d{6}")
# El lector confunde la O de ORA con un cero, y la raya con otras rayas o con nada.
_LEIDO = re.compile(r"(?<![A-Za-z0-9])[O0o]RA\s?[-–—_.:]?\s?([0-9OoIl|]{6})(?![A-Za-z0-9])")
_PARECIDO = re.compile(r"(?<![A-Za-z0-9])[O0o]RA\s?[-–—_.:]?\s?(?:\d{6}(?=[^\W\d_])|[A-Za-z0-9|]{3,9}(?![A-Za-z0-9]))")


def leer_numero(texto: str) -> str | None:
    m = _LEIDO.search(texto)
    if not m:
        return None
    return "ORA-" + m.group(1).translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1"}))


def parece_numero(texto: str) -> bool:
    """Hay una orden ahí, aunque no se lea bien: la fila existe y va con alerta, no se pierde en silencio."""
    return bool(_PARECIDO.search(texto))


def donde_termina(texto: str) -> int | None:
    """Si el texto empieza por el número de la orden y sigue con letras, dónde termina el número. El motor a veces los junta."""
    m = _PARECIDO.match(texto.lstrip())
    fin = m.end() + len(texto) - len(texto.lstrip()) if m else 0
    return fin if m and sum(c.isalpha() for c in texto[fin:]) > 1 else None


def es_numero(texto: str | None) -> bool:
    return bool(texto and NUMERO.fullmatch(texto) and texto.isascii())
