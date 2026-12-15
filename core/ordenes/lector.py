"""El proceso que lee las capturas. Vive aparte de la calculadora: sin red, con su propio tope de memoria.

Recibe la imagen por un socket del mismo equipo, la lee en memoria y devuelve las órdenes en JSON. No abre archivos para
escribir, no guarda nada y sus registros solo llevan conteos y tiempos.
  python -m core.ordenes.lector              atiende hasta que lo detengan
  python -m core.ordenes.lector --revisar    pregunta si está vivo (para el healthcheck)
"""

from __future__ import annotations

import faulthandler
import json
import logging
import os
import resource
import signal
import socket
import sys
import time
from pathlib import Path

log = logging.getLogger("lector_ordenes")
RUTA = Path(os.environ.get("ORDENES_LECTOR", "/run/lector/lector.sock"))
MODELOS = Path(os.environ.get("ORDENES_MODELOS", Path(__file__).resolve().parents[2] / "modelos"))
ESPERA_DATOS = 10  # segundos para que termine de llegar la imagen
ESPERA_LECTURA = 40  # si una captura tarda más, el proceso se cierra y el contenedor lo levanta limpio


def recibir(conexion: socket.socket, cuantos: int) -> bytes:
    partes, faltan = [], cuantos
    while faltan:
        parte = conexion.recv(min(faltan, 65536))
        if not parte:
            raise ConnectionError("se cortó")
        partes.append(parte)
        faltan -= len(parte)
    return b"".join(partes)


def enviar(conexion: socket.socket, respuesta: dict) -> None:
    cuerpo = json.dumps(respuesta, ensure_ascii=False).encode("utf-8")
    conexion.sendall(len(cuerpo).to_bytes(4, "big") + cuerpo)


def leer(lector, datos: bytes) -> dict:
    from .lectura.listado import leer_listado, lugares_por_leer

    abierta = lector.leer(datos, lugares_por_leer)
    lectura = leer_listado(abierta.vista, abierta.releer)
    return {
        "ancho": round(abierta.vista.ancho),
        "alto": round(abierta.vista.alto),
        "avisos": list(lectura.avisos),
        "ordenes": [_orden(o) for o in lectura.ordenes],
    }


def _orden(leida) -> dict:
    from .dominio.modelos import CAMPOS

    return {
        "campos": {c: None if (v := getattr(leida.orden, c)) is None else str(v) for c in CAMPOS},
        "impuestos": None if leida.impuestos is None else str(leida.impuestos),
        "dudas": [{"codigo": d.codigo, "campos": list(d.campos)} for d in leida.dudas],
        "franja": [round(y) for y in leida.franja],
    }


def atender(conexion: socket.socket, lector) -> None:
    from .lectura.imagen import MAX_BYTES, ImagenInvalida

    conexion.settimeout(ESPERA_DATOS)
    largo = int.from_bytes(recibir(conexion, 4), "big")
    if largo == 0:
        enviar(conexion, {"vivo": True})
        return
    if largo > MAX_BYTES:
        enviar(conexion, {"error": "La captura pesa demasiado"})
        return
    datos = recibir(conexion, largo)
    inicio = time.monotonic()
    # Lo vigila un hilo en C: corta aunque el motor se quede pegado sin volver a Python. Solo escribe nombres de archivo y líneas.
    faulthandler.dump_traceback_later(ESPERA_LECTURA, exit=True)
    try:
        respuesta = leer(lector, datos)
        log.info("lectura: %d órdenes en %.1f s", len(respuesta["ordenes"]), time.monotonic() - inicio)
    except ImagenInvalida as error:
        respuesta = {"error": str(error)}
        log.info("captura rechazada")
    except Exception as error:
        # El mensaje de la excepción podría traer un pedazo de lo leído: solo se registra su tipo y el lugar.
        lugar = error.__traceback__
        while lugar and lugar.tb_next:
            lugar = lugar.tb_next
        donde = f"{Path(lugar.tb_frame.f_code.co_filename).name}:{lugar.tb_lineno}" if lugar else "?"
        log.error("fallo al leer: %s en %s", type(error).__name__, donde)
        respuesta = {"fallo": True}
    finally:
        faulthandler.cancel_dump_traceback_later()
        del datos
    enviar(conexion, respuesta)


def abrir_socket() -> socket.socket:
    RUTA.parent.mkdir(parents=True, exist_ok=True)
    RUTA.unlink(missing_ok=True)
    servidor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    anterior = os.umask(0o177)  # solo el mismo usuario puede hablarle
    try:
        servidor.bind(str(RUTA))
    finally:
        os.umask(anterior)
    servidor.listen(8)
    return servidor


def revisar() -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(ESPERA_LECTURA + 5)  # si está leyendo, contesta al terminar
            s.connect(str(RUTA))
            s.sendall(bytes(4))
            return bool(json.loads(recibir(s, int.from_bytes(recibir(s, 4), "big"))).get("vivo"))
    except (OSError, ValueError):
        return False


def main() -> None:
    if "--revisar" in sys.argv:
        raise SystemExit(0 if revisar() else 1)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # si se cae, no deja la memoria escrita en disco
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    from .lectura.ocr import Lector

    lector = Lector(MODELOS)
    with abrir_socket() as servidor:
        log.info("lector listo")
        while True:
            conexion, _ = servidor.accept()
            with conexion:
                try:
                    atender(conexion, lector)
                except OSError as error:
                    log.warning("conexión perdida: %s", type(error).__name__)


if __name__ == "__main__":
    main()
