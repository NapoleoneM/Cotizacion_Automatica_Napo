"""Pruebas largas de la pila completa, fuera de la suite.

ORDENES_MODELOS=… python tests/ordenes/aguante.py paralelas 50   capturas distintas a la vez, de personas distintas
ORDENES_MODELOS=… python tests/ordenes/aguante.py seguidas 200   una tras otra, vigilando la memoria
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, quantiles

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from pila import Cliente, Pila, memoria  # noqa: E402
from prueba_pila import captura  # noqa: E402

COTIZAR = {"joyas": [{"nombre": "Cadena", "valor": "1850000"}], "aplicar_envio": True}


def numeros(respuesta) -> list[str]:
    return [o["campos"]["numero"] for o in respuesta.json()["ordenes"]]


class Cotizador(threading.Thread):
    """Alguien que cotiza sin parar mientras los demás leen."""

    def __init__(self, cliente: Cliente) -> None:
        super().__init__(daemon=True)
        self.cliente, self.tiempos, self.seguir = cliente, [], True

    def run(self) -> None:
        while self.seguir:
            inicio = time.perf_counter()
            assert self.cliente.post("/api/retail", json=COTIZAR).status_code == 200
            self.tiempos.append((time.perf_counter() - inicio) * 1000)
            time.sleep(0.05)


def paralelas(cuantas: int) -> None:
    capturas = [captura(3, semilla) for semilla in range(cuantas)]
    with tempfile.TemporaryDirectory() as carpeta, Pila(Path(carpeta)) as pila:
        personas = [pila.cliente(f"Persona {chr(65 + i // 26)}{chr(65 + i % 26)}") for i in range(cuantas)]
        cotizador = Cotizador(pila.cliente("Cotizadora"))
        cotizador.start()
        listos = threading.Barrier(cuantas)

        def una(i: int) -> tuple[int, bool, float, int]:
            imagen, verdad = capturas[i]
            personas[i].paciencia = 99  # pregunta cuando el servidor diga, como la página
            listos.wait()
            inicio = time.perf_counter()
            r = personas[i].leer(imagen)
            bien = r.status_code == 200 and sorted(numeros(r)) == sorted(o["numero"] for o in verdad)
            return r.status_code, bien, time.perf_counter() - inicio, personas[i].preguntas

        inicio = time.perf_counter()
        with ThreadPoolExecutor(cuantas) as hilos:
            salida = list(hilos.map(una, range(cuantas)))
        total = time.perf_counter() - inicio
        esperas = sorted(t for *_, t, _ in salida)
        print(
            f"respuestas {dict(Counter(s for s, *_ in salida))} en {total:.0f} s · con sus propias órdenes {sum(b for _, b, *_ in salida)}"
        )
        print(f"espera: la primera {esperas[0]:.1f} s, mediana {median(esperas):.1f} s, la última {esperas[-1]:.1f} s")
        print(f"peticiones de todos: {sum(p for *_, p in salida)}, {sum(p for *_, p in salida) / total:.1f} por segundo")
        cotizador.seguir = False
        cotizador.join()
        print(f"cotizar mientras tanto: {len(cotizador.tiempos)} veces, p95 {quantiles(cotizador.tiempos, n=20)[-1]:.1f} ms, "
              f"máximo {max(cotizador.tiempos):.1f} ms")  # fmt: skip
        print(f"memoria: app {memoria(pila.app.pid):.0f} MB, lector {memoria(pila.lector.pid):.0f} MB · reinicios: {pila.reinicios}")


def seguidas(cuantas: int) -> None:
    capturas = [captura(1 + i % 6, i) for i in range(12)]
    with tempfile.TemporaryDirectory() as carpeta, Pila(Path(carpeta)) as pila:
        cliente, marcas, tiempos = pila.cliente(), [], []
        for i in range(cuantas):
            imagen, verdad = capturas[i % 12]
            inicio = time.perf_counter()
            r = cliente.leer(imagen)
            tiempos.append(time.perf_counter() - inicio)
            assert r.status_code == 200 and len(numeros(r)) == len(verdad), r.text
            if (i + 1) % 20 == 0:
                marcas.append((i + 1, memoria(pila.app.pid), memoria(pila.lector.pid)))
                print(f"tras {i + 1} lecturas: app {marcas[-1][1]:.0f} MB, lector {marcas[-1][2]:.0f} MB", flush=True)
        print(f"crecimiento desde la lectura 40: app {marcas[-1][1] - marcas[1][1]:+.1f} MB, lector {marcas[-1][2] - marcas[1][2]:+.1f} MB")
        print(f"tiempo: mediana {median(tiempos):.1f} s, máximo {max(tiempos):.1f} s · reinicios del lector: {pila.reinicios}")


if __name__ == "__main__":
    {"paralelas": paralelas, "seguidas": seguidas}[sys.argv[1]](int(sys.argv[2]))
