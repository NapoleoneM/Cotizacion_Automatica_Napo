"""La pila completa como en el servidor: la calculadora y el lector en procesos aparte, hablando por un socket.

El lector se levanta solo si se cae, como hace Docker con `restart: unless-stopped`.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
from servidor_prueba import PIN, RAIZ

MODELOS = Path(os.environ.get("ORDENES_MODELOS", RAIZ / "modelos"))


def hay_lector() -> bool:
    return (MODELOS / "PP-OCRv6_rec_small.mnn").is_file()


COTIZACIONES = [
    ("/api/retail", {"joyas": [{"nombre": "Cadena", "valor_unitario": "1850000"}], "aplicar_envio": True}),
    ("/api/mayorista", {"joyas": [{"nombre": "Pulso", "peso": "12,5", "tipo": "Nacional", "subtipo": "Corriente"}]}),
    ("/api/precio-tienda", {"peso": "2,5", "calidad": "Nacional Corriente"}),
]


class Pila:
    def __init__(self, carpeta: Path, *, rastrear: bool = False, espera_lectura: int | None = None) -> None:
        self.carpeta, self.rastrear, self._espera = carpeta, rastrear, espera_lectura
        self.datos, self.registro = carpeta / "datos", carpeta / "registros"
        self.socket = carpeta / "l" / "lector.sock"
        self.datos.mkdir()
        self.registro.mkdir()
        self.socket.parent.mkdir(mode=0o700)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.puerto = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.puerto}"
        self.entorno = {
            **os.environ,
            "ORDENES_LECTOR": str(self.socket),
            "ORDENES_MODELOS": str(MODELOS),
            "ESTADO_DIR": str(self.datos),
            "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": str(carpeta / "tmp"),
        }
        (carpeta / "tmp").mkdir()
        self.reinicios, self._viva = -1, True

    def __enter__(self) -> Pila:
        self.app = self._lanzar("app", [sys.executable, "tests/servidor_prueba.py", str(self.puerto), str(self.datos)])
        self._vigilante = threading.Thread(target=self._mantener_lector, daemon=True)
        self._vigilante.start()
        self.esperar(lambda: httpx.get(self.url + "/api/sesion").status_code == 200)
        self.esperar(self.socket.exists)
        return self

    def __exit__(self, *_) -> None:
        self._viva = False
        for p in (self.app, self.lector):
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
        for p in (self.app, self.lector):
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)

    def _lanzar(self, nombre: str, orden: list[str]) -> subprocess.Popen:
        if self.rastrear:
            traza = ["strace", "-f", "-qq", "-y", "-s", "96", "-o", str(self.registro / f"{nombre}.strace")]
            orden = [*traza, "-e", "trace=openat,open,creat,memfd_create,rename,renameat2,link,linkat,connect,sendto,sendmsg", *orden]
        with (self.registro / f"{nombre}.log").open("ab") as f:
            return subprocess.Popen(orden, cwd=RAIZ, env=self.entorno, stdout=f, stderr=f, start_new_session=True)

    def _mantener_lector(self) -> None:
        orden = [sys.executable, "-m", "core.ordenes.lector"]
        if self._espera:
            orden = [sys.executable, "-c", f"from core.ordenes import lector; lector.ESPERA_LECTURA = {self._espera}; lector.main()"]
        while self._viva:
            self.lector = self._lanzar("lector", orden)
            self.reinicios += 1
            self.lector.wait()

    def matar_lector(self) -> None:
        os.killpg(self.lector.pid, signal.SIGKILL)

    def llave(self, nombre: str = "Elena") -> str:
        hecho = subprocess.run(
            [sys.executable, "-m", "core.ordenes.llave_jefa", nombre],
            cwd=RAIZ,
            env=self.entorno,
            capture_output=True,
            text=True,
            check=True,
        )
        return re.search(r"^  ([\w-]{43})$", hecho.stdout, re.M)[1]

    def cliente(self, nombre: str = "Elena") -> Cliente:
        return Cliente(self.url, self.llave(nombre))

    def registros(self) -> str:
        return "".join(p.read_text("utf-8", "replace") for p in self.registro.glob("*.log"))

    @staticmethod
    def esperar(listo, tope: float = 40) -> None:
        fin = time.monotonic() + tope
        while True:
            try:
                if listo():
                    return
            except httpx.TransportError:
                pass
            if time.monotonic() > fin:
                raise TimeoutError("no arrancó")
            time.sleep(0.1)


class Cliente(httpx.Client):
    """Una persona con PIN y llave, que manda las cabeceras de la página."""

    def __init__(self, url: str, llave: str) -> None:
        super().__init__(base_url=url, timeout=30, headers={"X-Ordenes": "1", "Origin": url})
        self.paciencia = 0.2  # las pruebas preguntan seguido; `aguante` usa lo que diga el servidor
        assert self.post("/api/acceso", json={"pin": PIN}).status_code == 200
        assert self.post("/api/ordenes/activar", json={"llave": llave}).status_code == 200

    def leer(self, datos: bytes, dia: str = "2026-12-15") -> httpx.Response:
        """Toma turno y espera lo que el servidor diga, como la página. Guarda cuántas preguntas hizo."""
        r, self.preguntas = self.post("/api/ordenes/leer", content=datos, headers={"Content-Type": "image/png"}), 1
        if r.status_code != 202:
            return r
        turno = r.json()["turno"]
        while True:
            time.sleep(min(r.json()["vuelve_en"], self.paciencia))
            r, self.preguntas = self.get(f"/api/ordenes/leer/{turno}", headers={"X-Dia": dia}), self.preguntas + 1
            if r.status_code != 200 or r.json()["listo"]:
                return r


def memoria(pid: int) -> float:
    """MB en uso de un proceso (lo residente)."""
    for linea in Path(f"/proc/{pid}/status").read_text().splitlines():
        if linea.startswith("VmRSS"):
            return int(linea.split()[1]) / 1024
    return 0.0


SIN_STRACE = not shutil.which("strace")
