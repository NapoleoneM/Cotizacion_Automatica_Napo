"""Cómo le habla la calculadora al lector: una captura a la vez, fila corta y sin quedarse esperando."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from .cuerpos import RespuestaLector

EN_FILA = 5
ESPERA = 45  # un poco más que el tope del lector
MAX_RESPUESTA = 2_000_000
REINTENTO = 1.5  # lo que tarda en volver el lector si justo se estaba reiniciando


class LectorOcupado(Exception):
    """Ya hay bastantes capturas esperando."""


class LectorCaido(Exception):
    """No contestó o se cortó a la mitad. La captura se perdió y hay que volver a mandarla."""


class CapturaRechazada(Exception):
    """La imagen no sirve. El mensaje es para la persona."""


class ClienteLector:
    def __init__(self, ruta: Path) -> None:
        self._ruta = ruta
        self._turno = asyncio.Semaphore(1)
        self._en_fila = 0

    async def leer(self, datos: bytes) -> RespuestaLector:
        if self._en_fila >= EN_FILA:
            raise LectorOcupado
        self._en_fila += 1
        try:
            async with self._turno:
                respuesta = await self._pedir(datos)
        finally:
            self._en_fila -= 1
        if isinstance(respuesta, dict) and "error" in respuesta:
            raise CapturaRechazada(str(respuesta["error"])[:200])
        try:
            return RespuestaLector.model_validate_json(json.dumps(respuesta))
        except ValidationError:
            # Lo que sale de leer una imagen es dato de fuera: si no tiene la forma acordada, no se usa.
            raise LectorCaido from None

    async def _pedir(self, datos: bytes) -> object:
        try:
            async with asyncio.timeout(ESPERA):
                entra, sale = await self._conectar()
                try:
                    sale.write(len(datos).to_bytes(4, "big"))
                    sale.write(datos)
                    await sale.drain()
                    largo = int.from_bytes(await entra.readexactly(4), "big")
                    if largo > MAX_RESPUESTA:
                        raise LectorCaido
                    return json.loads(await entra.readexactly(largo))
                finally:
                    sale.close()
        except (OSError, TimeoutError, asyncio.IncompleteReadError, ValueError):
            raise LectorCaido from None

    async def _conectar(self):
        try:
            return await asyncio.open_unix_connection(self._ruta)
        except OSError:
            await asyncio.sleep(REINTENTO)
            return await asyncio.open_unix_connection(self._ruta)
