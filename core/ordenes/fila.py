"""La fila de capturas: se atienden de a una y en orden, para que el lector nunca tenga más trabajo del que puede.

Cada captura recibe un turno y la página pregunta por él. Todo vive en memoria: la imagen se suelta apenas se lee y el
resultado apenas se entrega. Si nadie vuelve a preguntar (se cerró la pestaña), el turno se borra sin leerse.

Se usa siempre desde el bucle de eventos de la app, en un solo hilo; por eso no lleva candados.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .cliente_lector import CapturaRechazada, LectorAusente, LectorCaido
from .cuerpos import RespuestaLector
from .errores import donde, soltar

log = logging.getLogger("calculadora_napo.ordenes")
TOPE = 60  # capturas en fila; a 1 MB como mucho, son 60 MB
POR_PERSONA = 2  # una por pestaña: nadie llena la fila de los demás
ABANDONO = 90  # segundos sin preguntar. Una pestaña de fondo puede pasar un minuto sin correr
PREGUNTAR_MAX = 15  # cada cuánto pregunta quien está lejos: con 50 en fila son unas 5 preguntas por segundo


class FilaLlena(Exception):
    pass


class DemasiadasSuyas(Exception):
    pass


@dataclass(slots=True, eq=False)
class Turno:
    persona: int
    datos: bytes | None  # None cuando ya se leyó
    visto: float
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    leido: RespuestaLector | None = None
    error: Exception | None = None

    @property
    def listo(self) -> bool:
        return self.leido is not None or self.error is not None


class FilaDeCapturas:
    def __init__(self, leer: Callable[[bytes], Awaitable[RespuestaLector]], reloj: Callable[[], float] = time.monotonic) -> None:
        self._leer, self._reloj = leer, reloj
        self._turnos: dict[str, Turno] = {}  # en orden de llegada
        self._obrero: asyncio.Task | None = None
        self._por_captura = 4.0  # segundos, se ajusta con lo que tardan de verdad

    def entrar(self, persona: int, datos: bytes) -> Turno:
        self._limpiar()
        pendientes = self._pendientes()
        if sum(t.persona == persona for t in self._turnos.values()) >= POR_PERSONA:  # también las leídas sin recoger
            raise DemasiadasSuyas
        if len(pendientes) >= TOPE:
            raise FilaLlena
        turno = Turno(persona, datos, self._reloj())
        self._turnos[turno.id] = turno
        if self._obrero is None or self._obrero.done():
            self._obrero = asyncio.create_task(self._atender())
        return turno

    def mirar(self, persona: int, turno_id: str) -> Turno | None:
        """El turno de esa persona. Si ya está listo, se entrega y se borra."""
        self._limpiar()
        turno = self._turnos.get(turno_id)
        if turno is None or turno.persona != persona:
            return None
        turno.visto = self._reloj()
        if turno.listo:
            del self._turnos[turno_id]
        return turno

    def salir(self, persona: int, turno_id: str) -> bool:
        turno = self._turnos.get(turno_id)
        if turno is None or turno.persona != persona:
            return False
        del self._turnos[turno_id]
        return True

    def espera(self, turno: Turno) -> dict[str, int]:
        """Cuántas van antes, cuánto falta más o menos y en cuánto vale la pena volver a preguntar."""
        pendientes = self._pendientes()
        antes = pendientes.index(turno) if turno in pendientes else 0
        return {
            "antes": antes,
            "segundos": max(1, round((antes + 1) * self._por_captura)),
            "vuelve_en": min(PREGUNTAR_MAX, max(1, round(antes * 1.5))),
        }

    def _pendientes(self) -> list[Turno]:
        return [t for t in self._turnos.values() if not t.listo]

    def _limpiar(self) -> None:
        limite = self._reloj() - ABANDONO
        for turno in [t for t in self._turnos.values() if t.visto < limite]:
            del self._turnos[turno.id]

    async def _atender(self) -> None:
        while True:
            self._limpiar()
            turno = next(iter(self._pendientes()), None)
            if turno is None:
                return
            inicio, datos, turno.datos = self._reloj(), turno.datos, None
            try:
                turno.leido = await self._leer(datos)
                self._por_captura += (self._reloj() - inicio - self._por_captura) * 0.2
            except LectorAusente as error:
                # No hay lector. Se les dice a todos de una vez, en vez de hacerlos esperar uno por uno.
                for otro in self._pendientes():
                    otro.error, otro.datos = soltar(error), None
            except (LectorCaido, CapturaRechazada) as error:
                turno.error = soltar(error)
            except Exception as error:
                log.error("fallo al leer: %s en %s", type(error).__name__, donde(error))
                turno.error = soltar(error)
            finally:
                del datos
