"""Con los dos procesos de verdad: lo que se escribe en disco, lo que sale por la red y lo que pasa si el lector muere."""

from __future__ import annotations

import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from statistics import quantiles

import pytest
from capturas_sinteticas import dibujar_effi, inventar
from pila import SIN_STRACE, Pila, hay_lector

pytestmark = [pytest.mark.ocr, pytest.mark.skipif(not hay_lector(), reason="faltan los modelos (ORDENES_MODELOS)")]
DIA = date(2026, 12, 15)


def captura(n: int = 3, semilla: int = 5):
    azar = random.Random(semilla)
    hecha = dibujar_effi(inventar(n, azar, DIA), azar)
    salida = BytesIO()
    hecha.imagen.save(salida, "PNG")
    return salida.getvalue(), hecha.ordenes


@pytest.mark.skipif(SIN_STRACE, reason="hace falta strace")
def prueba_centinela_de_fugas(tmp_path):
    """Todo lo que los dos procesos abren para escribir y toda conexión que hacen, vistos desde fuera del programa."""
    imagen, ordenes = captura()
    with Pila(tmp_path, rastrear=True) as pila:
        c = pila.cliente()
        r = c.leer(imagen)
        assert len(r.json()["ordenes"]) == 3
        # Leer no guarda: ni la imagen ni un solo nombre, en ningún archivo de la app.
        secretos = [o[k].encode() for o in ordenes for k in ("cliente", "numero")]
        todo = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".strace")
        assert not [s for s in (*secretos, imagen[:64], imagen[2000:2064]) if s in todo]
        assert c.leer(b"\x89PNG\r\n\x1a\n" + b"no es una imagen").status_code == 422
        assert c.leer(imagen[:5000]).status_code == 422
        cuerpo = [{k: o[k] for k in ("campos", "impuestos", "dudas")} for o in r.json()["ordenes"]]
        hecho = c.post("/api/ordenes/registrar", json={"dia": str(DIA), "envio": "0" * 36, "ordenes": cuerpo})
        assert hecho.status_code == 200 and c.get("/api/ordenes/libro/2026-12").status_code == 200
        registros = pila.registros()
        assert "captura leída: 3 órdenes" in registros
    valores = [str(o[k]).split(".")[0] for o in ordenes for k in ("bruto", "subtotal", "neto") if o[k]]
    assert not [s for s in (*(s.decode() for s in secretos), *valores) if s in registros]

    trazas = {n: (pila.registro / f"{n}.strace").read_text("utf-8", "replace") for n in ("app", "lector")}
    escritos = {n: abiertos_para_escribir(t) for n, t in trazas.items()}
    assert escritos["lector"] == set()
    assert escritos["app"] and all(str(pila.datos) in a for a in escritos["app"]), escritos["app"]
    for nombre, traza in trazas.items():
        assert "AF_INET" in traza or nombre == "lector" or "AF_UNIX" in traza  # la traza sí ve conexiones
        salidas = [x for x in traza.splitlines() if re.search(r"\b(connect|sendto|sendmsg)\(", x) and "sin_addr" in x]
        assert not [x for x in salidas if not re.search(r'inet_addr\("127\.0\.0\.\d+"\)', x)], salidas
        assert not re.search(r"connect\([^)]*AF_INET6?", traza) or nombre == "app"


def abiertos_para_escribir(traza: str) -> set[str]:
    abiertos = set()
    for linea in traza.splitlines():
        m = re.search(r'(?:openat|open|creat)\((?:[^,"]*, )?"([^"]+)", ([A-Z_|0-9]+)', linea)
        if m and re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_TMPFILE", m[2]) and " = -1 " not in linea and not m[1].startswith("/dev/"):
            abiertos.add(m[1])
        if re.search(r"\b(memfd_create|rename\w*|link\w*)\(", linea):
            abiertos.add(linea)
    return abiertos


@pytest.mark.skipif(SIN_STRACE, reason="hace falta strace")
def prueba_el_centinela_si_ve_una_fuga(tmp_path):
    """El control: si alguien escribiera la captura o llamara afuera, la prueba de arriba lo vería."""
    import subprocess
    import sys

    codigo = f"import socket; open({str(tmp_path / 'fuga.png')!r}, 'wb').write(b'x'); s = socket.socket(); s.settimeout(1)\n"
    codigo += "try: s.connect(('192.0.2.1', 9))\nexcept OSError: pass"
    traza = tmp_path / "t"
    subprocess.run(["strace", "-f", "-qq", "-e", "trace=openat,connect", "-o", str(traza), sys.executable, "-c", codigo], check=True)
    assert str(tmp_path / "fuga.png") in abiertos_para_escribir(traza.read_text())
    assert 'inet_addr("192.0.2.1")' in traza.read_text()


def prueba_matar_el_lector_a_mitad_no_tumba_nada(tmp_path):
    imagen, _ = captura(6)
    with Pila(tmp_path) as pila, ThreadPoolExecutor(1) as hilo:
        c = pila.cliente()
        assert c.leer(captura(1)[0]).status_code == 200  # ya cargó
        pedido = hilo.submit(c.leer, imagen)
        time.sleep(0.8)
        assert not pedido.done()
        pila.matar_lector()
        r = pedido.result()
        assert r.status_code == 503 and "Vuelve a intentar" in r.json()["error"]
        assert c.post("/api/retail", json={"joyas": [{"nombre": "Cadena", "valor": "1850000"}]}).status_code == 200
        assert c.get("/api/ordenes/hoja/2026-12-15").status_code == 200
        pila.esperar(pila.socket.exists)
        assert c.leer(imagen).status_code == 200  # volvió solo
        assert pila.reinicios == 1


def prueba_una_captura_que_se_demora_demasiado_reinicia_el_lector(tmp_path):
    # 3 s: ocho órdenes pasan de ahí en cualquier equipo, y una sola cabe aunque esté ocupado.
    with Pila(tmp_path, espera_lectura=3) as pila:
        c = pila.cliente()
        assert c.leer(captura(8)[0]).status_code == 503
        pila.esperar(lambda: pila.reinicios == 1)
        assert "Timeout" in pila.registros()
        assert c.leer(captura(1)[0]).status_code == 200


def prueba_con_cinco_lecturas_en_fila_cotizar_sigue_rapido(tmp_path, capsys):
    imagen, _ = captura(6)
    cotizaciones = [
        ("/api/retail", {"joyas": [{"nombre": "Cadena", "valor": "1850000"}], "aplicar_envio": True}),
        ("/api/mayorista", {"joyas": [{"nombre": "Pulso", "peso": "12,5", "categoria": "Nacional", "tipo": "Corriente"}]}),
        ("/api/precio-tienda", {"peso": "2,5", "calidad": "Nacional Corriente"}),
    ]
    with Pila(tmp_path) as pila, ThreadPoolExecutor(5) as hilos:
        c = pila.cliente()
        c.leer(captura(1)[0])
        personas = [pila.cliente(f"Persona {x}") for x in "ABCDE"]
        lecturas = [hilos.submit(p.leer, imagen) for p in personas]
        tiempos = []
        while not all(x.done() for x in lecturas):
            ruta, cuerpo = cotizaciones[len(tiempos) % 3]
            inicio = time.perf_counter()
            assert c.post(ruta, json=cuerpo).status_code == 200
            tiempos.append((time.perf_counter() - inicio) * 1000)
            time.sleep(0.02)
        assert [x.result().status_code for x in lecturas] == [200] * 5
    p95 = quantiles(tiempos, n=20)[-1]
    with capsys.disabled():
        print(f"\n  cotizar con 5 lecturas en fila: {len(tiempos)} cotizaciones, p95 {p95:.1f} ms, máximo {max(tiempos):.1f} ms")
    assert len(tiempos) > 50 and p95 < 300


def prueba_el_lector_contesta_que_esta_vivo_y_rechaza_lo_que_no_es_imagen(tmp_path):
    import subprocess
    import sys

    from servidor_prueba import RAIZ

    with Pila(tmp_path) as pila:
        revisar = [sys.executable, "-m", "core.ordenes.lector", "--revisar"]
        assert subprocess.run(revisar, cwd=RAIZ, env=pila.entorno).returncode == 0
        assert oct(pila.socket.stat().st_mode & 0o777) == "0o600"
        c = pila.cliente()
        for malo in (b"", b"x", b"GIF89a" + b"\0" * 50, b"<svg/>", b"\x89PNG\r\n\x1a\n" + b"\0" * 500, b"RIFF\xff\xff\xff\xffWEBPVP8 "):
            assert c.leer(malo).status_code in (422, 503), malo
        assert pila.reinicios == 0
    assert subprocess.run(revisar, cwd=RAIZ, env=pila.entorno).returncode == 1
