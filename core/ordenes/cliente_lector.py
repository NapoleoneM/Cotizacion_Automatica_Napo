"""Cómo le habla la calculadora al lector: el socket, el formato y qué hacer si no contesta. La fila la lleva `fila`."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from .cuerpos import RespuestaLector

ESPERA = 45  # un poco más que el tope del lector
MAX_RESPUESTA = 2_000_000
VOLVER = 15  # lo que se le da al lector para levantarse si justo se estaba reiniciando


class LectorCaido(Exception):
    """Se cortó a la mitad o contestó algo sin sentido. Esa captura se perdió y hay que volver a mandarla."""


class LectorAusente(LectorCaido):
    """No hay nadie en el socket, ni esperando un rato."""


class CapturaRechazada(Exception):
    """La imagen no sirve. El mensaje es para la persona."""


class ClienteLector:
    def __init__(self, ruta: Path) -> None:
        self._ruta = ruta

    async def leer(self, datos: bytes) -> RespuestaLector:
        respuesta = await self._pedir(datos)
        if isinstance(respuesta, dict) and "error" in respuesta:
            raise CapturaRechazada(str(respuesta["error"])[:200])
        try:
            return RespuestaLector.model_validate_json(json.dumps(respuesta))
        except ValidationError:
            # Lo que sale de leer una imagen es dato de fuera: si no tiene la forma acordada, no se usa.
            raise LectorCaido from None

    async def _pedir(self, datos: bytes) -> object:
        entra, sale = await self._conectar()
        try:
            async with asyncio.timeout(ESPERA):
                sale.write(len(datos).to_bytes(4, "big"))
                sale.write(datos)
                await sale.drain()
                largo = int.from_bytes(await entra.readexactly(4), "big")
                if largo > MAX_RESPUESTA:
                    raise LectorCaido
                return json.loads(await entra.readexactly(largo))
        except (OSError, TimeoutError, asyncio.IncompleteReadError, ValueError):
            raise LectorCaido from None
        finally:
            sale.close()

    async def _conectar(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        bucle = asyncio.get_running_loop()
        limite = bucle.time() + VOLVER
        while True:
            try:
                return await asyncio.open_unix_connection(self._ruta)
            except OSError:
                if bucle.time() >= limite:
                    raise LectorAusente from None
                await asyncio.sleep(0.3)
