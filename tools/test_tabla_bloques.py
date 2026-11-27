# Prueba de como se arman los bloques de la "Tabla de precios", SIN red.
#
# La banda de abajo de la hoja Tablas (Joyerias, Mayoristas, Mayoristas USA...)
# se arma con un bloque por cada TITULO COMBINADO de su primera fila. Nace del
# 27/11/2026: el CORE agrego "MAYORISTAS USA - v.23.11.26" y no se veia porque
# los bloques eran fijos.
#
# Importa app.py, asi que necesita las dependencias del servidor:
#   .venv/Scripts/python tools/test_tabla_bloques.py
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("APP_PIN", "prueba")

from app import FILA_BANDA_INFERIOR, _componer_bloques  # noqa: E402

fallos = 0


def chk(cond, msg):
    global fallos
    print(("[OK] " if cond else "[X]  ") + msg)
    if not cond:
        fallos += 1


def celda(r, c, texto, cs=1):
    return {"r": r, "c": c, "rs": 1, "cs": cs, "texto": texto,
            "bg": "#FFFFFF", "fg": "#000000", "bold": False, "tam": 10, "align": "CENTER"}


def hoja(titulos_abajo, extras=()):
    """Hoja minima: CLIENTE y DOLAR arriba, NEOROS, y la banda de abajo con un
    titulo combinado por tabla y dos filas de datos debajo de cada una."""
    celdas = [celda(1, 1, "ITALIANO", 8), celda(1, 19, "ITALIANO", 8), celda(1, 29, "NEOROS", 5)]
    for col, texto in titulos_abajo:
        celdas += [celda(FILA_BANDA_INFERIOR, col, texto, 3),
                   celda(FILA_BANDA_INFERIOR + 1, col, "Tipo"),
                   celda(FILA_BANDA_INFERIOR + 2, col, "Corriente"),
                   celda(FILA_BANDA_INFERIOR + 2, col + 1, "$410.000")]
    celdas += list(extras)
    return {"col_px": [80] * 34, "row_px": [22] * 46, "celdas": celdas}


def titulos(bloques):
    return [next(c["texto"] for c in sorted(b["cells"], key=lambda x: (x["r"], x["c"])) if c["texto"])
            for b in bloques]


HOY = [(6, "JOYERÍAS - v28.10.26"), (15, "MAYORISTAS - v.28.10.26"),
       (24, "MAYORISTAS USA - v.23.11.26")]

b = _componer_bloques(hoja(HOY))
chk(titulos(b) == ["ITALIANO", "ITALIANO", "JOYERÍAS - v28.10.26", "MAYORISTAS - v.28.10.26",
                   "MAYORISTAS USA - v.23.11.26", "NEOROS"],
    f"Arma un bloque por tabla de abajo, en orden, mas CLIENTE, DOLAR y NEOROS: {titulos(b)}")
usa = b[4]
chk(len(usa["col_px"]) == 3, "El ancho del bloque es el de su titulo combinado (3 columnas)")
chk(len(usa["row_px"]) == 3, "El alto llega hasta la ultima fila con texto")
chk(any(c["texto"] == "$410.000" for c in usa["cells"]), "El bloque trae sus precios")

# Una tabla nueva en la banda aparece sola, sin tocar codigo
b2 = _componer_bloques(hoja(HOY[:2] + [(24, "MAYORISTAS USA"), (29, "OTRA TABLA NUEVA")]))
chk("OTRA TABLA NUEVA" in titulos(b2), "Una tabla futura con titulo combinado se muestra sola")

# Una celda suelta (sin combinar) en la fila de titulos no arma un bloque
b3 = _componer_bloques(hoja(HOY, extras=[celda(FILA_BANDA_INFERIOR, 33, "nota suelta")]))
chk("nota suelta" not in titulos(b3) and len(b3) == 6,
    "Un texto suelto en esa fila no se confunde con una tabla")

# Si no hay titulos en esa fila, se usan los bloques fijos de siempre
b4 = _componer_bloques(hoja([]))
chk(len(b4) == 5, f"Sin titulos en la banda, cae a los bloques fijos (5 bloques): {len(b4)}")

print("\nRESULTADO:", "[X] HAY FALLOS" if fallos else "[OK] TODO CORRECTO")
sys.exit(1 if fallos else 0)
