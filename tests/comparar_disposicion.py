"""Compara dos mediciones de tests/disposicion.py: mismos elementos, mismo orden y mismo lugar relativo.

  python tests/comparar_disposicion.py antes.json despues.json

Los tamaños sí cambian (los botones de Material 3 son más altos), así que no se exigen los mismos píxeles sino que nada
cambie de sitio: lo que estaba arriba sigue arriba, lo que estaba al lado sigue al lado y en el mismo orden, y ningún
elemento se corre a lo ancho más de `CORRIMIENTO`.
"""

import json
import re
import sys
from pathlib import Path

CORRIMIENTO = 40  # px


def relacion(a, b):
    """Dónde está b respecto de a: (horizontal, vertical), con -1 antes, 0 a la misma altura o ancho, 1 después."""

    def eje(inicio_a, largo_a, inicio_b, largo_b):
        comparten = min(inicio_a + largo_a, inicio_b + largo_b) - max(inicio_a, inicio_b)
        if comparten >= min(largo_a, largo_b) * 0.3:
            return 0
        return 1 if inicio_b > inicio_a else -1

    return eje(a["x"], a["w"], b["x"], b["w"]), eje(a["y"], a["h"], b["y"], b["h"])


def se_movio(era, es):
    """Cambió de lado, o bajó o subió de renglón. Que dos cosas separadas ahora coincidan en altura no es moverse:
    pasa cuando una es más alta, si siguen una al lado de la otra."""
    (h0, v0), (h1, v1) = era, es
    if h0 * h1 < 0 or v0 * v1 < 0:
        return True
    if v0 == 0 and v1 != 0:
        return True
    return v0 != 0 and v1 == 0 and not (h0 == h1 != 0)


def _texto(t):
    """Sin la hora real de la corrida ni el «+» de los botones, que ahora es un ícono."""
    return re.sub(r"\d{1,2}:\d{2}", "h", re.sub(r"^\+ ", "", t))


def comparar(antes, despues):
    fallas = []
    for pantalla, viejos in antes.items():
        nuevos = despues.get(pantalla)
        if nuevos is None:
            fallas.append(f"{pantalla}: no se midió")
            continue
        lista = lambda es: [(e["quien"], _texto(e["texto"])) for e in es]  # noqa: E731
        if lista(viejos) != lista(nuevos):
            faltan = [x for x in lista(viejos) if x not in lista(nuevos)]
            sobran = [x for x in lista(nuevos) if x not in lista(viejos)]
            fallas.append(f"{pantalla}: faltan {faltan[:6]} sobran {sobran[:6]}")
            continue
        hojas = [(v, n) for v, n in zip(viejos, nuevos, strict=True) if v["hoja"]]
        for v, n in hojas:
            corrido = abs((v["x"] + v["w"] / 2) - (n["x"] + n["w"] / 2))
            # Las pestañas se reparten el mismo ancho: con «Órdenes» son cinco y cada una es más angosta. Se les exige el
            # mismo orden y el mismo renglón, abajo, pero no el mismo píxel.
            # Dentro de una fila que fluye (casilla, selector…) el ancho de la letra empuja a los de su derecha.
            if corrido > CORRIMIENTO and v["zona"] != "pestanas":
                fallas.append(f"{pantalla}: {n['quien']} «{n['texto'][:30]}» se corrió {corrido:.0f} px")
            if v["zona"] != n["zona"]:
                fallas.append(f"{pantalla}: {n['quien']} cambió de zona")
        for i, (v1, n1) in enumerate(hojas):
            for v2, n2 in hojas[i + 1 :]:
                if v1["zona"] != v2["zona"]:
                    continue
                era, es = relacion(v1, v2), relacion(n1, n2)
                if se_movio(era, es):
                    quien = f"{n2['quien']} «{n2['texto'][:24]}» respecto de {n1['quien']} «{n1['texto'][:24]}»"
                    fallas.append(f"{pantalla}: se movió {quien}: {era} → {es}")
    return fallas


if __name__ == "__main__":
    antes, despues = (json.loads(Path(r).read_text("utf-8")) for r in sys.argv[1:3])
    fallas = comparar(antes, despues)
    print(f"{len(antes)} pantallas, {sum(map(len, antes.values()))} elementos, {len(fallas)} diferencias de lugar")
    print(*fallas[:40], sep="\n")
    raise SystemExit(bool(fallas))
