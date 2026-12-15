"""La app real con datos inventados, una base nueva por prueba y un lector falso que habla el mismo protocolo."""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import pytest
from servidor_prueba import PIN, PIN_JEFA, congelar_hora, crear
from starlette.testclient import TestClient

congelar_hora()
HOY = "2026-12-15"
BIEN = {"fecha": HOY, "hora": "16:42:33", "cliente": "Iñaki Peñaranda Güiza", "bruto": "100000", "descuento": "10000"}
BIEN |= {"subtotal": "90000", "neto": "107100"}


def leida(numero: str = "ORA-278001", **cambios) -> dict:
    """Una orden como la manda el lector. Cuadra: 90.000 + 17.100 de IVA = 107.100."""
    return {"campos": {**BIEN, "numero": numero, **cambios}, "impuestos": "17100", "dudas": []}


class LectorFalso:
    """Mismo socket y mismo formato que `core.ordenes.lector`; contesta lo que la prueba le diga."""

    def __init__(self, ruta: Path) -> None:
        self.ruta, self.recibido, self.respuesta = ruta, [], self.con([leida()])
        self.antes_de_contestar = lambda: None
        self._servidor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._servidor.bind(str(ruta))
        self._servidor.listen(8)
        threading.Thread(target=self._atender, daemon=True).start()

    @staticmethod
    def con(ordenes: list[dict], avisos: tuple[str, ...] = ()) -> bytes:
        cuerpo = {"ancho": 1400, "alto": 700, "avisos": list(avisos), "ordenes": [{**o, "franja": [10, 90]} for o in ordenes]}
        return json.dumps(cuerpo).encode()

    def _atender(self) -> None:
        while True:
            try:
                cx, _ = self._servidor.accept()
            except OSError:
                return
            with cx:
                try:
                    largo, datos = int.from_bytes(cx.recv(4), "big"), b""
                    while len(datos) < largo:
                        datos += cx.recv(65536)
                    self.recibido.append(datos)
                    self.antes_de_contestar()
                    if self.respuesta is not None:
                        cx.sendall(len(self.respuesta).to_bytes(4, "big") + self.respuesta)
                except OSError:
                    continue

    def cerrar(self) -> None:
        self._servidor.close()


@pytest.fixture(scope="session")
def calculadora(tmp_path_factory):
    return crear(tmp_path_factory.mktemp("datos"))


@pytest.fixture
def servicio(calculadora, tmp_path):
    """Una base y un lector nuevos para cada prueba."""
    from core.ordenes.rutas import Servicio

    with TestClient(calculadora.app) as arranque:  # corre el arranque de verdad
        nuevo = Servicio(tmp_path / "datos", tmp_path / "l.sock", calculadora._ip_cliente, segura=False)
        calculadora.app.state.ordenes = nuevo
        nuevo.bucle = arranque.portal  # todos los navegadores en un solo bucle de eventos, como en el servidor
        calculadora._intentos.clear()
        yield nuevo


@pytest.fixture
def lector(servicio, tmp_path):
    falso = LectorFalso(tmp_path / "l.sock")
    yield falso
    falso.cerrar()


class Navegador:
    """Un navegador con su PIN y, si se quiere, su llave. Manda las cabeceras que manda la página."""

    def __init__(self, app, servicio, nombre: str | None = None, rol: str = "asesor", pin: str | None = PIN) -> None:
        self.http = TestClient(app, base_url="http://calculadora.test", raise_server_exceptions=False)
        self.servicio, self.http.portal = servicio, servicio.bucle
        if pin:
            assert self.http.post("/api/acceso", json={"pin": pin}).status_code == 200
        if nombre:
            self.persona, llave = servicio.acceso.crear_llave(nombre, rol, "prueba", desde_consola=True)
            assert self.post("/activar", {"llave": llave}).status_code == 200

    @property
    def cabeceras(self) -> dict[str, str]:
        return {"X-Ordenes": "1", "Origin": "http://calculadora.test", "Sec-Fetch-Site": "same-origin"}

    def get(self, ruta: str, **mas):
        return self.http.get("/api/ordenes" + ruta, headers={**self.cabeceras, **mas})

    def post(self, ruta: str, cuerpo: dict, **mas):
        return self.http.post("/api/ordenes" + ruta, json=cuerpo, headers={**self.cabeceras, **mas})

    def pedir_turno(self, datos: bytes = b"\x89PNG", tipo: str = "image/png", **mas):
        return self.http.post("/api/ordenes/leer", content=datos, headers={**self.cabeceras, "Content-Type": tipo, **mas})

    def mirar(self, turno: str, dia: str = HOY):
        return self.get("/leer/" + turno, **{"X-Dia": dia})

    def leer(self, datos: bytes = b"\x89PNG", tipo: str = "image/png", dia: str = HOY, **mas):
        """Toma turno y espera, como la página. Devuelve la última respuesta."""
        r = self.pedir_turno(datos, tipo, **mas)
        if r.status_code != 202:
            return r
        turno, fin = r.json()["turno"], time.monotonic() + 20
        while time.monotonic() < fin:
            r = self.mirar(turno, dia)
            if r.status_code != 200 or r.json()["listo"]:
                return r
            time.sleep(0.01)
        raise TimeoutError("la captura nunca salió de la fila")

    def registrar(self, *ordenes: dict, dia: str = HOY, envio: str | None = None):
        return self.post("/registrar", {"dia": dia, "envio": envio or str(uuid.uuid4()), "ordenes": list(ordenes) or [leida()]})

    def hoja(self, dia: str = HOY) -> list[dict]:
        return self.get("/hoja/" + dia).json()["ordenes"]


@pytest.fixture
def equipo(calculadora, servicio):
    """Los cinco de la matriz de acceso."""
    nuevo = lambda *a, **k: Navegador(calculadora.app, servicio, *a, **k)  # noqa: E731
    return {
        "sin_pin": nuevo(pin=None),
        "sin_llave": nuevo(),
        "ana": nuevo("Ana"),
        "beto": nuevo("Beto"),
        "jefa": nuevo("Elena", "jefa", pin=PIN_JEFA),
    }


@pytest.fixture
def ana(calculadora, servicio):
    return Navegador(calculadora.app, servicio, "Ana")


@pytest.fixture
def jefa(calculadora, servicio):
    return Navegador(calculadora.app, servicio, "Elena", "jefa", pin=PIN_JEFA)


DIA = date(2026, 12, 15)
