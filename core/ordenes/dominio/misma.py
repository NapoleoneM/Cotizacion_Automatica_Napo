"""¿La orden leída ya está en la hoja? Al bajar la página, dos capturas se solapan y la misma orden llega dos veces:
entera en una, cortada en la otra, o cortada en las dos. Aquí se decide, sin base de datos, si dos lecturas son la misma
orden y cómo se juntan. El almacén solo busca y guarda.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace

from .dudas import DUDAS, duda
from .modelos import CAMPOS, CAMPOS_DINERO, Alerta, Fila, Orden
from .validacion import Contexto, validar


def _nombre(texto: str) -> str:
    """Para comparar nombres: sin mayúsculas, tildes ni espacios de más. Quien corrige «Guiza» a «Güiza» no la vuelve
    otra orden para el pedazo que el lector sigue leyendo «Guiza»."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    return " ".join(sin_tildes.casefold().split())


def _iguales(campo: str, a: object, b: object) -> bool:
    if campo == "cliente":  # de una fila cortada puede verse solo un pedazo del nombre
        x, y = _nombre(str(a)), _nombre(str(b))
        return x in y or y in x
    return a == b


def compatibles(a: Orden, b: Orden) -> bool:
    """Nada de lo que se ve en las dos se contradice. Lo que falta en una no cuenta."""
    for campo in CAMPOS:
        x, y = getattr(a, campo), getattr(b, campo)
        if x is not None and y is not None and not _iguales(campo, x, y):
            return False
    return not (a.moneda and b.moneda and a.moneda != b.moneda)


def se_reconocen(a: Orden, b: Orden) -> bool:
    """Algo las identifica: la misma hora, o un mismo valor mayor que cero. La fecha y el cliente solos no bastan."""
    if a.hora is not None and a.hora == b.hora:
        return True
    return any((x := getattr(a, c)) and x == getattr(b, c) for c in CAMPOS_DINERO)


def es_otra(guardada: Orden, leida: Orden) -> bool:
    """El mismo número con otra hora y otro neto: el lector se equivocó en un dígito y dio con el número de otra orden."""
    return all(x is not None and y is not None and x != y for x, y in ((guardada.hora, leida.hora), (guardada.neto, leida.neto)))


def numeros_repetidos(ordenes: Iterable[Orden]) -> set[str]:
    """Los números que salen en más de una fila de la misma captura: en el listado cada orden ocupa una sola fila."""
    cuantos = Counter(o.numero for o in ordenes if o.numero)
    return {numero for numero, veces in cuantos.items() if veces > 1}


def juntar(guardada: Fila, leida: Fila, contexto: Contexto) -> Fila | None:
    """La guardada con lo que le faltaba, tomado de la leída. None si no son compatibles o si la leída no agrega nada.

    Lo guardado no se cambia: pudo escribirlo una persona. Si cambian los datos, vuelve a quedar pendiente."""
    if not compatibles(guardada.orden, leida.orden):
        return None
    nuevos = _lo_que_agrega(guardada, leida.orden)
    if not nuevos:
        return None
    orden = replace(guardada.orden, **{c: getattr(leida.orden, c) for c in nuevos}, moneda=guardada.orden.moneda or leida.orden.moneda)
    alertas = validar(orden, contexto)
    # Como al editar: sin los impuestos de la captura, el cuadre exacto del neto no se puede repetir.
    if contexto.impuestos is None and not {"subtotal", "neto"} & set(nuevos):
        codigos = {a.codigo for a in alertas}
        alertas += tuple(a for a in guardada.alertas if a.codigo == "cuadre_neto" and a.codigo not in codigos)
    return Fila(orden=orden, operador=guardada.operador, alertas=(*_dudas_juntas(guardada, leida, nuevos), *alertas))


def confirmar(guardada: Fila, leida: Fila) -> Fila | None:
    """Los mismos datos leídos otra vez, ahora sin duda: esas dudas se quitan. Los datos y la revisión no cambian.
    None si no son compatibles o si no se despeja nada."""
    if not compatibles(guardada.orden, leida.orden):
        return None
    alertas = (*_dudas_juntas(guardada, leida, ()), *(a for a in guardada.alertas if a.codigo not in DUDAS))
    return None if alertas == guardada.alertas else replace(guardada, alertas=alertas)


def _lo_que_agrega(guardada: Fila, leida: Orden) -> tuple[str, ...]:
    """Los datos que trae la leída y a la guardada le faltan. Un nombre más largo que contiene al guardado también, si
    del guardado aún duda el lector: el que escribió una persona no se cambia."""
    alargar = any(a.codigo in DUDAS and "cliente" in a.campos for a in guardada.alertas)
    campos = []
    for campo in CAMPOS:
        g, n = getattr(guardada.orden, campo), getattr(leida, campo)
        if n is not None and (g is None or (campo == "cliente" and alargar and len(_nombre(n)) > len(_nombre(g)))):
            campos.append(campo)
    return tuple(campos)


def _dudas_juntas(guardada: Fila, leida: Fila, nuevos: tuple[str, ...]) -> tuple[Alerta, ...]:
    """Cada dato lleva las dudas de la lectura de donde salió. Si las dos vieron el mismo valor y la leída no duda de
    él, la otra lectura lo confirma y queda firme."""
    salida = []
    for a in guardada.alertas:
        quedan = tuple(c for c in a.campos if c not in nuevos and not _confirmado(guardada, leida, c))
        if a.codigo in DUDAS and quedan:
            salida.append(a if quedan == a.campos else duda(a.codigo, quedan))
    for a in leida.alertas:
        quedan = tuple(c for c in a.campos if c in nuevos)
        if a.codigo in DUDAS and quedan:
            salida.append(duda(a.codigo, quedan))
    return _sin_repetir(salida)


def _sin_repetir(alertas: list[Alerta]) -> tuple[Alerta, ...]:
    """Dos alertas con el mismo texto salen como una, con los campos de las dos: «La fila llega al borde…» una vez."""
    juntas: dict[tuple[str, str], Alerta] = {}
    for a in alertas:
        antes = juntas.get(clave := (a.codigo, a.mensaje))
        juntas[clave] = a if antes is None else replace(antes, campos=(*antes.campos, *(c for c in a.campos if c not in antes.campos)))
    return tuple(juntas.values())


def _confirmado(guardada: Fila, leida: Fila, campo: str) -> bool:
    valor = getattr(guardada.orden, campo)
    dudado = any(a.codigo in DUDAS and campo in a.campos for a in leida.alertas)
    return valor is not None and valor == getattr(leida.orden, campo) and not dudado
