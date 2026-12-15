"""Mide la lectura real con las 9 variantes inventadas: aciertos, errores callados, tiempo y memoria.

ORDENES_MODELOS=… python tests/ordenes/medir_lectura.py [semillas] [procesos]
"""

from __future__ import annotations

import io
import os
import random
import resource
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
MODELOS = Path(os.environ.get("ORDENES_MODELOS", RAIZ / "modelos"))
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests" / "ordenes")]

from capturas_sinteticas import VARIANTES_EFFI, dibujar, dibujar_effi, en_dolares, inventar, variantes  # noqa: E402

from core.ordenes.dominio.modelos import CAMPOS  # noqa: E402
from core.ordenes.dominio.moneda import moneda_de  # noqa: E402
from core.ordenes.dominio.validacion import Contexto, validar  # noqa: E402
from core.ordenes.lectura.listado import leer_listado, lugares_por_leer  # noqa: E402
from core.ordenes.lectura.ocr import Lector  # noqa: E402

DIA = date(2026, 12, 15)
TOPE_SEGUNDOS = 10  # RNF-05


def comparar(lectura, verdad):
    """(bien, vacíos, con alerta, callados). Callado es lo único inaceptable: un valor malo que nadie marca."""
    por_numero = {v["numero"]: v for v in verdad}
    bien = vacios = avisados = 0
    callados = []
    for leida in lectura.ordenes:
        real = por_numero.get(leida.orden.numero) or max(
            verdad, key=lambda v: sum(getattr(leida.orden, c) == v[c] for c in ("cliente", "hora", "bruto", "neto"))
        )
        alertas = (*leida.dudas, *validar(leida.orden, Contexto(DIA, leida.impuestos)))
        marcados = {c for a in alertas for c in a.campos}
        for campo in CAMPOS:
            valor = getattr(leida.orden, campo)
            if valor is None:
                vacios += 1
            elif valor == real[campo]:
                bien += 1
            elif campo in marcados:
                avisados += 1
            else:
                callados.append((campo, valor, real[campo]))
        if "moneda" in real and moneda_de(leida.orden) != real["moneda"] and not any(a.codigo == "moneda" for a in alertas):
            callados.append(("moneda", moneda_de(leida.orden), real["moneda"]))
    return bien, vacios, avisados, callados


def medir(nombre: str, semillas: int) -> dict:
    lector = Lector(MODELOS)
    suma, dudas, perdidas, tiempos, callados = [0, 0, 0], Counter(), 0, [], []
    for semilla in range(semillas):
        azar = random.Random(semilla * 100 + len(nombre))
        if nombre in VARIANTES_EFFI:
            filas = [{**f, "moneda": "COP"} for f in inventar(1 + semilla % 3, azar, DIA)]
            hoja = dibujar_effi(en_dolares(filas, {0} if semilla % 2 else set()), azar, **VARIANTES_EFFI[nombre])
        else:
            hoja = dibujar(inventar(6, azar, DIA), azar, variantes()[nombre])
        salida = io.BytesIO()
        hoja.imagen.save(salida, "PNG")
        t = time.perf_counter()
        abierta = lector.leer(salida.getvalue(), lugares_por_leer)
        lectura = leer_listado(abierta.vista, abierta.releer)
        tiempos.append(time.perf_counter() - t)
        *partes, malos = comparar(lectura, hoja.ordenes)
        suma = [a + b for a, b in zip(suma, partes, strict=True)]
        perdidas += len(hoja.ordenes) - len(lectura.ordenes)
        dudas.update(d.codigo for o in lectura.ordenes for d in o.dudas)
        callados += malos
    memoria = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    return {
        "nombre": nombre,
        "suma": suma,
        "dudas": dict(dudas),
        "perdidas": perdidas,
        "peor": max(tiempos),
        "callados": callados,
        "memoria": memoria,
    }


def main() -> None:
    semillas = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    procesos = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    nombres = [*variantes(), *VARIANTES_EFFI]
    total = perdidas = 0
    peor = 0.0
    with ProcessPoolExecutor(procesos, mp_context=get_context("spawn")) as grupo:
        for r in grupo.map(medir, nombres, [semillas] * len(nombres)):
            bien, vacios, avisados = r["suma"]
            total, perdidas, peor = total + len(r["callados"]), perdidas + r["perdidas"], max(peor, r["peor"])
            print(
                f"{r['nombre']:18} bien {bien:4} vacíos {vacios:2} con alerta {avisados:2} callados {len(r['callados'])} "
                f"perdidas {r['perdidas']} peor {r['peor']:.1f} s {r['memoria']:.0f} MB {r['dudas']} {r['callados'][:6]}",
                flush=True,
            )
    print(f"valores equivocados sin alerta: {total} · órdenes perdidas: {perdidas} · la más lenta: {peor:.1f} s (tope {TOPE_SEGUNDOS})")
    raise SystemExit(1 if total or perdidas or peor > TOPE_SEGUNDOS else 0)


if __name__ == "__main__":
    main()
