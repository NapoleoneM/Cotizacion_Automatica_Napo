"""La forma exacta de lo que entra: del navegador y del lector. Lo que sobra o no cuadra se rechaza."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .dominio.modelos import CAMPOS, EDITABLES

MAX_LEIDAS = 60
MAX_ID = 2**63 - 1  # el entero más grande que cabe en la base


class _Cuerpo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Activar(_Cuerpo):
    llave: str = Field(max_length=200)


class Duda(_Cuerpo):
    codigo: str = Field(max_length=30)
    campos: list[str] = Field(max_length=len(CAMPOS))


class Leida(_Cuerpo):
    campos: dict[str, str | None] = Field(max_length=len(CAMPOS))
    moneda: Literal["COP", "USD"] | None = None
    impuestos: str | None = Field(None, max_length=30)
    dudas: list[Duda] = Field(default=[], max_length=40)


class Registrar(_Cuerpo):
    dia: str = Field(max_length=10)
    envio: str = Field(pattern=r"^[0-9a-f-]{36}$")
    ordenes: list[Leida] = Field(min_length=1, max_length=MAX_LEIDAS)


class Editar(_Cuerpo):
    version: int = Field(ge=1, le=MAX_ID)
    campo: Literal[*EDITABLES]
    valor: str = Field(max_length=200)


class CambiarEstado(_Cuerpo):
    version: int = Field(ge=1, le=MAX_ID)
    revisado: bool
    confirma: bool = False


class Borrar(_Cuerpo):
    version: int = Field(ge=1, le=MAX_ID)


class NuevaLlave(_Cuerpo):
    nombre: str = Field(max_length=80)


class Anular(_Cuerpo):
    persona: int = Field(ge=1, le=MAX_ID)


# ---------- del lector


class LeidaPorLector(Leida):
    franja: tuple[int, int]


class RespuestaLector(_Cuerpo):
    ancho: int = Field(ge=1, le=10_000)
    alto: int = Field(ge=1, le=10_000)
    avisos: list[Annotated[str, Field(max_length=200)]] = Field(max_length=10)
    ordenes: list[LeidaPorLector] = Field(max_length=MAX_LEIDAS)
