"""La API de Órdenes. Toda ruta pasa por `persona_actual` (o es una de las dos que sirven para entrar)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time as reloj
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi import Path as Ruta
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException

from . import libro
from .acceso import Acceso, EsJefa, NombreInvalido, Persona
from .almacen import Almacen, Cambio, DiaLleno, Guardada, NoExiste, Repetida
from .base import Base
from .cliente_lector import CapturaRechazada, ClienteLector, LectorCaido
from .cuerpos import MAX_ID, Activar, Anular, Borrar, CambiarEstado, Editar, Leida, NuevaLlave, Registrar
from .dominio.dinero import leer_dinero
from .dominio.dudas import leer_dudas
from .dominio.estados import FaltaConfirmar, devolver, editar, nueva, revisar
from .dominio.fechas import leer_fecha, leer_hora, nombre_libro
from .dominio.misma import numeros_repetidos
from .dominio.modelos import CAMPOS, CAMPOS_DINERO, Alerta, Estado, Fila, Moneda, Orden
from .dominio.moneda import moneda_de
from .dominio.numero import es_numero
from .dominio.validacion import Contexto, validar
from .errores import donde
from .fila import DemasiadasSuyas, FilaDeCapturas, FilaLlena
from .lectura.limites import MAX_BYTES, TIPOS
from .tiempo import ahora, mes_por_borrar, primer_dia_guardado

log = logging.getLogger("calculadora_napo.ordenes")
PREFIJO = "/api/ordenes"
CABECERA = "x-ordenes"
MAX_CLIENTE = 160
VIDA_COOKIE = 400 * 24 * 3600  # el máximo que aceptan los navegadores; se renueva con el uso
FALLOS_PERMITIDOS, VENTANA_FALLOS = 10, 300


class Negado(Exception):
    def __init__(self, estado: int, error: str, **mas: object) -> None:
        self.estado, self.cuerpo = estado, {"error": error, **mas}


class Servicio:
    """Lo que las rutas necesitan, armado una vez al arrancar."""

    def __init__(self, carpeta: Path, lector: Path, ip: Callable[[Request], str], segura: bool) -> None:
        base = Base(carpeta / "ordenes.sqlite3")
        self.acceso, self.almacen = Acceso(base), Almacen(base)
        self.fila = FilaDeCapturas(ClienteLector(lector).leer)
        self.ip = ip
        self.segura = segura
        self.cookie = "__Host-ordenes" if segura else "ordenes_dev"
        self._fallos: dict[str, list[float]] = {}

    def demasiados_fallos(self, ip: str) -> bool:
        limite = reloj.monotonic() - VENTANA_FALLOS
        for otra in [k for k, v in self._fallos.items() if v[-1] < limite]:
            del self._fallos[otra]
        return len([t for t in self._fallos.get(ip, ()) if t >= limite]) >= FALLOS_PERMITIDOS

    def anotar_fallo(self, ip: str) -> None:
        self._fallos[ip] = [*self._fallos.get(ip, ())[-FALLOS_PERMITIDOS:], reloj.monotonic()]


# ---------- quién pide


def _misma_pagina(request: Request) -> None:
    """Solo la página de la calculadora puede llamar. Un subdominio hermano cuenta como «el mismo sitio» para las
    cookies, así que no basta con SameSite: se exige una cabecera que otro origen no puede poner y el origen exacto."""
    origen = request.headers.get("origin")
    esperado = f"{'https' if _servicio(request).segura else request.url.scheme}://{request.headers.get('host', '')}"
    if (
        request.headers.get(CABECERA) != "1"
        or (origen is None and request.method != "GET")
        or (origen is not None and origen != esperado)
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        log.warning("petición de otro origen rechazada en %s", request.scope["route"].path)
        raise Negado(403, "origen")


def _servicio(request: Request) -> Servicio:
    return request.app.state.ordenes


def persona_actual(request: Request) -> Persona:
    _misma_pagina(request)
    servicio = _servicio(request)
    persona = servicio.acceso.quien(request.cookies.get(servicio.cookie))
    if persona is None:
        raise Negado(401, "Este equipo no está activado.", requiere_llave=True)
    return persona


def solo_jefa(request: Request, persona: Annotated[Persona, Depends(persona_actual)]) -> Persona:
    if not persona.es_jefa:
        # 404 y no 403: al asesor no se le cuenta qué más existe.
        _servicio(request).almacen.anotar(persona.nombre, "negado", request.scope["route"].path)
        raise Negado(404, "No existe.")
    return persona


Servicios = Annotated[Servicio, Depends(_servicio)]
Quien = Annotated[Persona, Depends(persona_actual)]
Jefa = Annotated[Persona, Depends(solo_jefa)]


# ---------- lo que llega


_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")


def _dia(texto: str) -> date:
    """Un día que se puede usar: ni futuro ni más viejo que lo que se conserva."""
    try:
        dia = date.fromisoformat(texto) if _FECHA.fullmatch(texto) else None
    except ValueError:
        dia = None
    hoy = ahora().date()
    if dia is None or not primer_dia_guardado(hoy) <= dia <= hoy:
        raise Negado(422, "Elige un día entre hoy y los dos meses anteriores.")
    return dia


class ValorInvalido(ValueError):
    pass


def leer_valor(campo: str, texto: str | None) -> object:
    """Lo escrito por una persona o por el lector, al tipo del campo. Vacío es None."""
    texto = " ".join("".join(c if c.isprintable() else " " for c in texto or "").split())
    if not texto:
        return None
    if campo in CAMPOS_DINERO:
        valor = leer_dinero(texto)
    elif campo == "fecha":
        valor = leer_fecha(texto)
    elif campo == "hora":
        valor = leer_hora(texto)
    elif campo == "moneda":
        valor = Moneda(texto) if texto in set(Moneda) else None
    elif campo == "numero":
        valor = texto.upper() if es_numero(texto.upper()) else None
    else:
        valor = texto if len(texto) <= MAX_CLIENTE else None
    if valor is None:
        raise ValorInvalido(campo)
    return valor


_COMO_ES = {
    "fecha": "Escribe la fecha así: 2026-12-15",
    "hora": "Escribe la hora así: 16:42",
    "numero": "La orden es ORA- y seis dígitos",
    "cliente": "El nombre es demasiado largo",
    "moneda": "La moneda es COP o USD",
}


def _leida(o: Leida, dia: date, leer: Callable[[str, str | None], object] = leer_valor) -> tuple[Orden, Contexto, tuple[Alerta, ...]]:
    valores = {c: leer(c, o.campos.get(c)) for c in CAMPOS}
    impuestos = leer_dinero(o.impuestos) if o.impuestos else None
    return (
        Orden(**valores, moneda=Moneda(o.moneda) if o.moneda else None),
        Contexto(dia, impuestos),
        leer_dudas((d.codigo, d.campos) for d in o.dudas),
    )


def _lo_que_sirva(campo: str, texto: str | None) -> object:
    """Para lo que manda el lector: un dato que no se entiende queda vacío y con alerta, y los demás se entregan."""
    try:
        return leer_valor(campo, texto)
    except ValorInvalido:
        return None


def _leidas(ordenes: list[Leida], dia: date) -> list[tuple[Orden, Contexto, tuple[Alerta, ...]]]:
    try:
        return [_leida(o, dia) for o in ordenes]
    except ValorInvalido as error:
        raise _mal_escrito(error.args[0]) from None


def _mal_escrito(campo: str) -> Negado:
    return Negado(422, _COMO_ES.get(campo, "Escribe un valor positivo, así: 1.234.567,89"), campo=campo)


_NUMERO_DOBLE = Alerta("numero_doble", ("numero",), "Orden: otra fila de esta captura trae el mismo número; corrige el que esté mal")


def _todas_con_alertas(leidas: list[tuple[Orden, Contexto, tuple[Alerta, ...]]]) -> list[dict]:
    """Cada fila con sus alertas. Un número repetido en la misma captura se marca en las dos: una de ellas está mal."""
    dobles = numeros_repetidos(orden for orden, _, _ in leidas)
    return [_con_alertas(o, c, (*d, _NUMERO_DOBLE) if o.numero in dobles else d) for o, c, d in leidas]


def _con_alertas(orden: Orden, contexto: Contexto, dudas: tuple[Alerta, ...]) -> dict:
    return {"campos": _campos(orden), "dolares": moneda_de(orden) is Moneda.USD, "alertas": _alertas((*dudas, *validar(orden, contexto)))}


# ---------- lo que sale


def _alertas(alertas: tuple[Alerta, ...]) -> list[dict]:
    return [{"campos": list(a.campos), "mensaje": a.mensaje} for a in alertas]


def _campos(orden: Orden) -> dict[str, str | None]:
    return {c: None if (v := getattr(orden, c)) is None else str(v) for c in CAMPOS}


def _vista(g: Guardada, persona: Persona) -> dict:
    f = g.fila
    salida = {
        "id": g.id,
        "version": g.version,
        "campos": _campos(f.orden),
        "dolares": moneda_de(f.orden) is Moneda.USD,
        "revisado": f.estado is Estado.REVISADO,
        "revisado_por": f.revisado_por,
        "revisado_el": f.revisado_el.isoformat() if f.revisado_el else None,
        "alertas": _alertas(f.alertas),
    }
    return {**salida, "asesor": f.operador} if persona.es_jefa else salida


# ---------- rutas


class RutaSinFugas(APIRoute):
    """Un fallo inesperado se registra por su tipo y su lugar. El mensaje no: podría traer un nombre o un valor."""

    def get_route_handler(self) -> Callable:
        seguir = super().get_route_handler()

        async def atender(request: Request) -> Response:
            try:
                return await seguir(request)
            except (Negado, RequestValidationError, HTTPException):
                raise
            except Exception as error:
                log.error("fallo en %s: %s en %s", self.path, type(error).__name__, donde(error))
                return JSONResponse({"error": "Algo falló y no se guardó nada. Vuelve a intentar."}, status_code=500)

        return atender


router = APIRouter(prefix=PREFIJO, route_class=RutaSinFugas)


@router.get("/sesion")
def sesion(request: Request, s: Servicios) -> Response:
    _misma_pagina(request)
    equipo = request.cookies.get(s.cookie)
    persona = s.acceso.quien(equipo)
    hoy = ahora().date()
    if persona is None:
        return JSONResponse({"activo": False})
    respuesta = JSONResponse(
        {"activo": True, "nombre": persona.nombre, "jefa": persona.es_jefa, "hoy": hoy.isoformat(),
         "desde": primer_dia_guardado(hoy).isoformat(), "borrado": _aviso_de_borrado(s, persona, hoy)}
    )  # fmt: skip
    _poner_cookie(respuesta, s, equipo)
    return respuesta


def _aviso_de_borrado(s: Servicio, persona: Persona, hoy: date) -> dict | None:
    """A la jefa, una semana antes de que se borre un mes que todavía tiene órdenes."""
    porborrar = mes_por_borrar(hoy) if persona.es_jefa else None
    if not porborrar:
        return None
    desde, cuando = porborrar
    hasta = _fin_de_mes(desde)
    hay = sum(d["total"] for d in s.almacen.dias(persona, desde, hasta))
    return {"mes": f"{desde:%Y-%m}", "cuando": cuando.isoformat(), "ordenes": hay} if hay else None


@router.post("/activar")
def activar(cuerpo: Activar, request: Request, s: Servicios) -> Response:
    _misma_pagina(request)
    ip = s.ip(request)
    if s.demasiados_fallos(ip):
        raise Negado(429, "Demasiados intentos. Espera cinco minutos.")
    hecho = s.acceso.activar(cuerpo.llave.strip(), request.cookies.get(s.cookie))
    if hecho is None:
        s.anotar_fallo(ip)
        s.almacen.anotar("sin identificar", "llave_rechazada")
        log.warning("llave de Órdenes rechazada")
        raise Negado(400, "Esa llave no sirve: ya se usó, venció o está incompleta. Pídele otra a la jefa.")
    persona, equipo = hecho
    log.info("equipo de Órdenes activado (persona %d)", persona.id)
    respuesta = JSONResponse({"activo": True, "nombre": persona.nombre, "jefa": persona.es_jefa})
    _poner_cookie(respuesta, s, equipo)
    return respuesta


@router.post("/desactivar")
def desactivar(request: Request, s: Servicios, persona: Quien) -> Response:
    """Para un computador que se comparte o se entrega: este navegador deja de estar ligado."""
    s.acceso.desactivar(request.cookies.get(s.cookie), persona.nombre)
    respuesta = JSONResponse({"activo": False})
    respuesta.delete_cookie(s.cookie, path="/", httponly=True, secure=s.segura, samesite="strict")
    return respuesta


def _poner_cookie(respuesta: Response, s: Servicio, equipo: str | None) -> None:
    respuesta.set_cookie(s.cookie, equipo or "", max_age=VIDA_COOKIE, path="/", httponly=True, secure=s.segura, samesite="strict")


@router.post("/leer", status_code=202)
async def leer(request: Request, s: Servicios, persona: Quien) -> dict:
    """Pone la captura en la fila y da un turno.

    La imagen llega como cuerpo directo y nunca como formulario: el formulario la escribiría en disco."""
    if request.headers.get("content-type", "") not in TIPOS:
        raise Negado(415, "La captura debe ser una imagen PNG, JPG o WEBP.")
    try:
        turno = s.fila.entrar(persona.id, await _recibir(request))
    except DemasiadasSuyas:
        raise Negado(409, "Ya tienes dos capturas en fila. Espera a que termine una.") from None
    except FilaLlena:
        raise Negado(503, "La fila está llena. Espera unos segundos y vuelve a intentar.") from None
    return {"turno": turno.id, **s.fila.espera(turno)}


@router.get("/leer/{turno_id}")
async def mirar_turno(turno_id: str, request: Request, s: Servicios, persona: Quien) -> dict:
    """Cuánto falta o, si ya se leyó, las órdenes. El resultado se entrega una vez y se borra."""
    dia = _dia(request.headers.get("x-dia", ""))
    turno = s.fila.mirar(persona.id, turno_id)
    if turno is None:
        raise Negado(404, "Esa captura ya no está en la fila. Vuelve a traerla.")
    if not turno.listo:
        return {"listo": False, **s.fila.espera(turno)}
    try:
        if turno.error:
            raise turno.error
        leido = turno.leido
        vistas = _todas_con_alertas([_leida(o, dia, _lo_que_sirva) for o in leido.ordenes])
        ordenes = [{**o.model_dump(), **v} for o, v in zip(leido.ordenes, vistas, strict=True)]
    except CapturaRechazada as error:
        raise Negado(422, str(error)) from None
    except LectorCaido as error:
        log.error("el lector no contestó bien: %s", type(error).__name__)
        raise Negado(503, "El lector se está reiniciando. Vuelve a intentar en unos segundos.") from None
    log.info("captura leída: %d órdenes (persona %d)", len(ordenes), persona.id)
    return {"listo": True, "ancho": leido.ancho, "alto": leido.alto, "avisos": leido.avisos, "ordenes": ordenes}


@router.post("/leer/{turno_id}/cancelar")
async def cancelar_turno(turno_id: str, s: Servicios, persona: Quien) -> dict:
    return {"ok": s.fila.salir(persona.id, turno_id)}


async def _recibir(request: Request) -> bytes:
    anunciado = request.headers.get("content-length", "")
    if anunciado.isdigit() and int(anunciado) > MAX_BYTES:
        raise Negado(413, "La captura pesa demasiado.")
    partes, total = [], 0
    try:
        async with asyncio.timeout(20):
            async for parte in request.stream():
                total += len(parte)
                if total > MAX_BYTES:
                    raise Negado(413, "La captura pesa demasiado.")
                partes.append(parte)
    except TimeoutError:
        raise Negado(408, "La captura tardó demasiado en llegar.") from None
    return b"".join(partes)


@router.post("/validar")
def revalidar(cuerpo: Registrar, persona: Quien) -> dict:
    """Las alertas de lo leído después de corregirlo, antes de pasarlo a la hoja. No guarda nada."""
    return {"ordenes": _todas_con_alertas(_leidas(cuerpo.ordenes, _dia(cuerpo.dia)))}


@router.post("/registrar")
def registrar(cuerpo: Registrar, s: Servicios, persona: Quien) -> dict:
    dia = _dia(cuerpo.dia)
    leidas = _leidas(cuerpo.ordenes, dia)
    if numeros_repetidos(orden for orden, _, _ in leidas):
        raise Negado(409, "Dos filas traen el mismo número de orden. Corrige el que esté mal y vuelve a pasarlas.")
    filas = [(nueva(orden, persona.nombre, contexto, dudas), contexto) for orden, contexto, dudas in leidas]
    try:
        return {"resultado": s.almacen.registrar(persona, dia, filas, cuerpo.envio)}
    except DiaLleno:
        raise Negado(409, "Ese día ya tiene demasiadas órdenes.") from None


@router.get("/hoja/{dia}")
def hoja(dia: str, s: Servicios, persona: Quien) -> dict:
    d = _dia(dia)
    return {
        "hoy": ahora().date().isoformat(),
        "dia": d.isoformat(),
        "ordenes": [_vista(g, persona) for g in s.almacen.entre(persona, d, d)],
        "dias": s.almacen.dias(persona, d.replace(day=1), _fin_de_mes(d)),
    }


IdOrden = Annotated[int, Ruta(ge=1, le=MAX_ID)]


@router.post("/{orden_id}/editar")
def editar_orden(orden_id: IdOrden, cuerpo: Editar, s: Servicios, persona: Quien) -> dict:
    try:
        valor = leer_valor(cuerpo.campo, cuerpo.valor)
    except ValorInvalido:
        raise _mal_escrito(cuerpo.campo) from None

    def como(g: Guardada) -> Fila:
        return editar(g.fila, cuerpo.campo, valor, Contexto(g.dia))

    return _cambiar(s, persona, orden_id, cuerpo.version, como, f"editada {cuerpo.campo}")


@router.post("/{orden_id}/estado")
def cambiar_estado(orden_id: IdOrden, cuerpo: CambiarEstado, s: Servicios, persona: Quien) -> dict:
    def como(g: Guardada) -> Fila:
        return revisar(g.fila, persona.nombre, ahora(), confirma=cuerpo.confirma) if cuerpo.revisado else devolver(g.fila)

    return _cambiar(s, persona, orden_id, cuerpo.version, como, "revisada" if cuerpo.revisado else "devuelta")


def _cambiar(s: Servicio, persona: Persona, orden_id: int, version: int, como: Callable[[Guardada], Fila], accion: str) -> dict:
    try:
        return _vista(s.almacen.cambiar(persona, orden_id, version, como, accion), persona)
    except NoExiste:
        raise _no_existe(s, persona) from None
    except Cambio as choque:
        raise Negado(409, "Alguien cambió esta orden. Te muestro cómo quedó.", actual=_vista(choque.actual, persona)) from None
    except Repetida:
        raise Negado(409, "Esa orden ya está registrada.") from None
    except FaltaConfirmar:
        raise Negado(409, "Esta orden tiene datos por revisar.", confirmar=True) from None


@router.post("/{orden_id}/borrar")
def borrar(orden_id: IdOrden, cuerpo: Borrar, s: Servicios, persona: Quien) -> dict:
    try:
        s.almacen.borrar(persona, orden_id, cuerpo.version)
    except NoExiste:
        raise _no_existe(s, persona) from None
    except Cambio as choque:
        raise Negado(409, "Alguien cambió esta orden. Te muestro cómo quedó.", actual=_vista(choque.actual, persona)) from None
    return {"ok": True}


def _no_existe(s: Servicio, persona: Persona) -> Negado:
    s.almacen.anotar(persona.nombre, "negado", "orden ajena o inexistente")
    return Negado(404, "Esa orden ya no está en la hoja: alguien la quitó.")


@router.get("/libro/{mes}")
def descargar_libro(mes: str, s: Servicios, persona: Quien) -> Response:
    if not re.fullmatch(r"\d{4}-\d{2}", mes):
        raise Negado(422, "Ese mes no existe.")
    hoy = ahora().date()
    try:
        desde = date.fromisoformat(f"{mes}-01")
    except ValueError:
        raise Negado(422, "Ese mes no existe.") from None
    if not primer_dia_guardado(hoy) <= desde <= hoy:
        raise Negado(422, "Solo se conservan el mes en curso y los dos anteriores.")
    ordenes = s.almacen.entre(persona, desde, _fin_de_mes(desde))
    s.almacen.anotar(persona.nombre, "libro_descargado", f"{mes}: {len(ordenes)} órdenes")
    nombre = nombre_libro(desde.year, desde.month)
    return Response(
        libro.hacer_libro(ordenes, con_asesor=persona.es_jefa),
        media_type=libro.TIPO,
        headers={"Content-Disposition": f'attachment; filename="{nombre.replace("Ó", "O")}"'},
    )


@router.get("/llaves")
def llaves(s: Servicios, persona: Jefa) -> dict:
    return {"personas": [{**p, "yo": p["id"] == persona.id} for p in s.acceso.listar()]}


@router.post("/llaves/crear")
def crear_llave(cuerpo: NuevaLlave, s: Servicios, persona: Jefa) -> dict:
    """Desde aquí solo salen llaves de asesor. Las de jefa, desde la consola del servidor."""
    try:
        duena, llave = s.acceso.crear_llave(cuerpo.nombre, "asesor", persona.nombre)
    except EsJefa:
        raise Negado(409, "Esa persona es jefa: su llave sale de la consola del servidor.") from None
    except NombreInvalido:
        raise Negado(422, "Escribe el nombre de la persona (hasta 40 letras).") from None
    return {"nombre": duena.nombre, "llave": llave}


@router.post("/llaves/anular")
def anular(cuerpo: Anular, s: Servicios, persona: Jefa) -> dict:
    if cuerpo.persona == persona.id:
        raise Negado(409, "No puedes anular tu propio acceso desde aquí.")
    if not s.acceso.anular(cuerpo.persona, persona.nombre):
        raise Negado(404, "Esa persona ya no está en la lista.")
    return {"ok": True}


def _fin_de_mes(d: date) -> date:
    siguiente = date(d.year + d.month // 12, d.month % 12 + 1, 1)
    return date.fromordinal(siguiente.toordinal() - 1)


# ---------- lo que el resto de la app le pide a Órdenes


def salio_del_equipo(app: FastAPI, nombre: str) -> bool:
    """Quitar a alguien del Equipo le corta también Órdenes (operador, 2026-12-15). Sus órdenes se conservan.

    Si algo falla aquí se registra y se avisa, pero la persona sale del Equipo igual."""
    try:
        return app.state.ordenes.acceso.anular_por_nombre(nombre, "gestión del equipo")
    except Exception as error:
        log.error("no se pudo anular la llave al quitar a alguien del Equipo: %s en %s", type(error).__name__, donde(error))
        raise


# ---------- arranque


def instalar(app: FastAPI, *, ip: Callable[[Request], str], segura: bool, carpeta: Path) -> None:
    app.include_router(router)

    apagando = threading.Event()

    @app.on_event("startup")
    def _abrir() -> None:
        lector = Path(os.environ.get("ORDENES_LECTOR", "/run/lector/lector.sock"))
        app.state.ordenes = Servicio(carpeta, lector, ip, segura)
        apagando.clear()
        argumentos = (app.state.ordenes.almacen, apagando)
        threading.Thread(target=_purgar_cada_hora, args=argumentos, daemon=True, name="purga-ordenes").start()

    @app.on_event("shutdown")
    def _cerrar() -> None:
        apagando.set()

    @app.exception_handler(Negado)
    async def _negado(_: Request, error: Negado) -> JSONResponse:
        return JSONResponse(error.cuerpo, status_code=error.estado)

    @app.exception_handler(RequestValidationError)
    async def _mal_formado(request: Request, error: RequestValidationError) -> Response:
        if not request.url.path.startswith(PREFIJO):
            return await request_validation_exception_handler(request, error)
        # Sin repetir lo que llegó: podría traer datos de un cliente.
        return JSONResponse({"error": "Los datos no llegaron bien. Recarga la página."}, status_code=422)


def _purgar_cada_hora(almacen: Almacen, apagando: threading.Event) -> None:
    while not apagando.is_set():
        try:
            if borradas := almacen.purgar():
                log.info("purga de Órdenes: %d", borradas)
        except Exception as error:
            log.error("falló la purga de Órdenes: %s", type(error).__name__)
        apagando.wait(3600)
