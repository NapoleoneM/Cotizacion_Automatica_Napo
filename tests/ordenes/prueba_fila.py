"""La fila de capturas: orden, topes, entrega única, abandono y qué pasa si el lector falla."""

from __future__ import annotations

import asyncio
import gc
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Navegador, leida

from core.ordenes import fila as modulo
from core.ordenes.cliente_lector import CapturaRechazada, LectorAusente, LectorCaido
from core.ordenes.cuerpos import RespuestaLector
from core.ordenes.fila import DemasiadasSuyas, FilaDeCapturas, FilaLlena


class Banco:
    """Un lector que contesta cuando la prueba dice, y un reloj que se mueve a mano."""

    def __init__(self) -> None:
        self.t, self.leidas, self.paso, self.falla = 0.0, [], asyncio.Semaphore(0), {}
        self.a_la_vez = self.maximo = 0
        self.fila = FilaDeCapturas(self.leer, lambda: self.t)

    async def leer(self, datos: bytes) -> RespuestaLector:
        self.a_la_vez += 1
        self.maximo = max(self.maximo, self.a_la_vez)
        try:
            await self.paso.acquire()
            self.leidas.append(datos)
            if datos in self.falla:
                raise self.falla[datos]
            return RespuestaLector(ancho=1, alto=1, avisos=[datos.decode()], ordenes=[])
        finally:
            self.a_la_vez -= 1

    async def soltar(self, cuantas: int = 1) -> None:
        for _ in range(cuantas):
            self.paso.release()
            for _ in range(5):
                await asyncio.sleep(0)


def con_banco(prueba):
    def correr():
        async def dentro():
            await prueba(Banco())

        asyncio.run(dentro())

    correr.__name__, correr.__doc__ = prueba.__name__, prueba.__doc__
    return correr


@con_banco
async def prueba_se_atienden_de_a_una_y_en_orden(b):
    turnos = [b.fila.entrar(i, f"{i}".encode()) for i in range(10)]
    assert [b.fila.espera(t)["antes"] for t in turnos] == list(range(10))
    await b.soltar(4)
    assert b.leidas == [b"0", b"1", b"2", b"3"] and b.maximo == 1
    assert b.fila.espera(turnos[9])["antes"] == 5
    await b.soltar(6)
    assert [b.fila.mirar(i, t.id).leido.avisos for i, t in enumerate(turnos)] == [[f"{i}"] for i in range(10)]


@con_banco
async def prueba_el_resultado_se_entrega_una_vez_y_no_queda_nada(b):
    t = b.fila.entrar(1, b"x")
    await b.soltar()
    assert t.datos is None  # la imagen se soltó al leerla
    assert b.fila.mirar(2, t.id) is None and b.fila.mirar(1, t.id).listo
    assert b.fila.mirar(1, t.id) is None and not b.fila._turnos


@pytest.mark.parametrize("falla", [None, LectorCaido(), CapturaRechazada("no sirve"), RuntimeError("x"), LectorAusente()], ids=repr)
def prueba_al_terminar_nadie_se_queda_con_la_imagen(falla):
    """Ni el turno ni el rastro de un error. Sin ayuda del recolector: se suelta en el acto, no cuando Python limpie."""

    async def dentro():
        b = Banco()
        imagen = bytes(bytearray(b"una imagen"))
        antes = sys.getrefcount(imagen)
        b.falla = {imagen: falla} if falla else {}
        t = b.fila.entrar(1, imagen)
        await b.soltar()
        b.leidas.clear()
        b.falla.clear()
        assert b.fila.mirar(1, t.id).listo
        assert sys.getrefcount(imagen) == antes

    gc.disable()
    try:
        asyncio.run(dentro())
    finally:
        gc.enable()


@con_banco
async def prueba_topes_por_persona_y_de_la_fila(b):
    b.fila.entrar(1, b"a")
    segundo = b.fila.entrar(1, b"b")
    with pytest.raises(DemasiadasSuyas):
        b.fila.entrar(1, b"c")
    for persona in range(2, modulo.TOPE):
        b.fila.entrar(persona, b"x")
    with pytest.raises(FilaLlena):
        b.fila.entrar(999, b"x")
    assert b.fila.salir(1, segundo.id)  # al cancelar una, queda puesto
    b.fila.entrar(999, b"x")


@con_banco
async def prueba_cancelar_saca_de_la_fila_sin_leer(b):
    b.fila.entrar(1, b"a")
    t = b.fila.entrar(2, b"b")
    b.fila.entrar(3, b"c")
    assert not b.fila.salir(3, t.id) and b.fila.salir(2, t.id) and not b.fila.salir(2, t.id)
    await b.soltar(2)
    assert b.leidas == [b"a", b"c"]


@con_banco
async def prueba_quien_cierra_la_pestana_no_gasta_lector(b):
    b.fila.entrar(1, b"a")
    se_fue, sigue = b.fila.entrar(2, b"b"), b.fila.entrar(3, b"c")
    await asyncio.sleep(0)  # la primera ya se está leyendo
    b.t = modulo.ABANDONO - 1
    b.fila.mirar(3, sigue.id)
    b.t = modulo.ABANDONO + 1
    await b.soltar(2)
    assert b.leidas == [b"a", b"c"] and b.fila.mirar(2, se_fue.id) is None


@con_banco
async def prueba_un_resultado_que_nadie_recoge_se_borra(b):
    t = b.fila.entrar(1, b"a")
    await b.soltar()
    b.t = modulo.ABANDONO + 1
    assert b.fila.mirar(1, t.id) is None and not b.fila._turnos


@con_banco
async def prueba_si_una_falla_las_demas_siguen(b):
    b.falla = {b"1": LectorCaido(), b"2": RuntimeError("x")}
    turnos = [b.fila.entrar(i, f"{i}".encode()) for i in range(4)]
    await b.soltar(4)
    assert [type(b.fila.mirar(i, t.id).error).__name__ for i, t in enumerate(turnos)] == [
        "NoneType",
        "LectorCaido",
        "RuntimeError",
        "NoneType",
    ]


@con_banco
async def prueba_sin_lector_se_les_dice_a_todos_de_una(b):
    b.falla = {b"0": LectorAusente()}
    turnos = [b.fila.entrar(i, f"{i}".encode()) for i in range(5)]
    await b.soltar(1)
    assert all(isinstance(b.fila.mirar(i, t.id).error, LectorAusente) for i, t in enumerate(turnos))
    otro = b.fila.entrar(9, b"9")  # y la fila sigue sirviendo después
    await b.soltar(1)
    assert b.fila.mirar(9, otro.id).leido


@con_banco
async def prueba_las_leidas_sin_recoger_tambien_cuentan_para_el_tope(b):
    for i in range(modulo.POR_PERSONA):
        b.fila.entrar(1, f"{i}".encode())
    await b.soltar(modulo.POR_PERSONA)  # ya se leyeron, pero nadie las ha recogido
    with pytest.raises(DemasiadasSuyas):
        b.fila.entrar(1, b"otra")
    b.fila.entrar(2, b"de otra persona")


@con_banco
async def prueba_con_lecturas_muy_rapidas_la_espera_dice_un_segundo(b):
    for i in range(40):
        t = b.fila.entrar(i, b"x")
        await b.soltar()  # el reloj no se mueve: cada lectura «tarda» cero
        b.fila.mirar(i, t.id)
    assert b.fila.espera(b.fila.entrar(1, b"x")) == {"antes": 0, "segundos": 1, "vuelve_en": 1}


@con_banco
async def prueba_la_espera_se_calcula_con_lo_que_tarda_de_verdad(b):
    for i in range(30):
        t = b.fila.entrar(i, b"x")
        await asyncio.sleep(0)
        b.t += 10
        await b.soltar()
        b.fila.mirar(i, t.id)
    turnos = [b.fila.entrar(i, b"x") for i in range(50)]
    assert 95 <= b.fila.espera(turnos[9])["segundos"] <= 101  # diez capturas de 10 segundos
    cada_cuanto = [b.fila.espera(t)["vuelve_en"] for t in turnos]
    assert cada_cuanto[0] == 1 and max(cada_cuanto) == modulo.PREGUNTAR_MAX
    assert sum(1 / c for c in cada_cuanto) < 8  # preguntas por segundo de toda la oficina; Traefik corta en 10


def prueba_cincuenta_a_la_vez_cada_quien_recibe_lo_suyo(calculadora, servicio, lector):
    """El lector falso devuelve lo mismo que recibió: si la fila cruzara dos turnos, se vería."""
    lector.antes_de_contestar = lambda: setattr(lector, "respuesta", lector.con([leida(cliente=f"Cliente {lector.recibido[-1].decode()}")]))
    personas = [Navegador(calculadora.app, servicio, f"Persona {chr(65 + i // 26)}{chr(65 + i % 26)}") for i in range(50)]
    with ThreadPoolExecutor(50) as hilos:
        rs = list(hilos.map(lambda i: personas[i].leer(f"n{i}x".encode()), range(50)))
    assert [r.json()["ordenes"][0]["campos"]["cliente"] for r in rs] == [f"Cliente n{i}x" for i in range(50)]
    assert not servicio.fila._turnos
