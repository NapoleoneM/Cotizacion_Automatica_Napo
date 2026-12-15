"""Llaves, equipos y permisos: quién entra, qué alcanza y qué pasa cuando no debe."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import timedelta

import pytest
from conftest import HOY, Navegador, leida

from core.ordenes import acceso, tiempo
from core.ordenes.acceso import VIDA_LLAVE, VIDA_SIN_USO, Acceso, EsJefa, NombreInvalido
from core.ordenes.base import Base


class Reloj:
    def __init__(self) -> None:
        self.t = tiempo.ahora()

    def __call__(self):
        return self.t


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def llaves(tmp_path, reloj):
    return Acceso(Base(tmp_path / "o.sqlite3"), reloj)


# ---------- la llave


def prueba_la_llave_tiene_256_bits_y_no_queda_guardada(llaves, tmp_path):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    _, equipo = llaves.activar(llave)
    assert len(llave) == len(equipo) == 43 and llave != equipo  # 32 bytes en base64
    crudo = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert llave.encode() not in crudo and equipo.encode() not in crudo


def prueba_la_llave_sirve_una_sola_vez(llaves):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    assert llaves.activar(llave)
    assert llaves.activar(llave) is None


def prueba_dos_a_la_vez_con_la_misma_llave_entra_uno(llaves):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    listos, salida = threading.Barrier(8), []

    def intentar():
        listos.wait()
        salida.append(llaves.activar(llave))

    hilos = [threading.Thread(target=intentar) for _ in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sum(r is not None for r in salida) == 1


def prueba_la_llave_sin_usar_vence(llaves, reloj):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    reloj.t += VIDA_LLAVE - timedelta(seconds=1)
    _, otra = llaves.crear_llave("Beto", "asesor", "x")
    assert llaves.activar(llave)
    reloj.t += VIDA_LLAVE
    assert llaves.activar(otra) is None


def prueba_una_llave_nueva_anula_la_anterior_sin_usar_y_no_los_equipos(llaves):
    _, primera = llaves.crear_llave("Ana", "asesor", "x")
    _, equipo = llaves.activar(primera)
    _, segunda = llaves.crear_llave("ana ", "asesor", "x")
    _, tercera = llaves.crear_llave("ÁNA", "asesor", "x")
    assert llaves.activar(segunda) is None
    assert llaves.quien(equipo).nombre == "Ana"
    assert llaves.activar(tercera)


@pytest.mark.parametrize("mala", ["", "x", "a" * 43, "ñ" * 43, "a" * 42 + "\n", "a" * 200, "' OR 1=1 --"])
def prueba_una_llave_mal_escrita_no_entra_ni_falla(llaves, mala):
    llaves.crear_llave("Ana", "asesor", "x")
    assert llaves.activar(mala) is None
    assert llaves.quien(mala) is None


def prueba_el_equipo_sigue_activo_tras_reiniciar_y_caduca_sin_uso(llaves, reloj, tmp_path):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    _, equipo = llaves.activar(llave)
    for _ in range(5):  # usándolo, no caduca nunca
        reloj.t += VIDA_SIN_USO - timedelta(days=1)
        assert Acceso(Base(tmp_path / "o.sqlite3"), reloj).quien(equipo)
    reloj.t += VIDA_SIN_USO
    assert llaves.quien(equipo) is None


def prueba_la_jefa_solo_ve_contados_los_equipos_que_siguen_activos(llaves, reloj):
    for _ in range(2):
        llaves.activar(llaves.crear_llave("Ana", "asesor", "x")[1])
        reloj.t += VIDA_SIN_USO - timedelta(days=1)
    assert llaves.listar()[0]["equipos"] == 1  # el primero ya pasó de su plazo; el segundo no
    reloj.t += timedelta(days=2)
    assert llaves.listar()[0]["equipos"] == 0


def prueba_anular_corta_en_el_acto_equipos_y_llaves(llaves):
    persona, una = llaves.crear_llave("Ana", "asesor", "x")
    _, equipo = llaves.activar(una)
    _, otra = llaves.crear_llave("Ana", "asesor", "x")
    assert llaves.anular(persona.id, "x")
    assert llaves.quien(equipo) is None and llaves.activar(otra) is None
    assert not llaves.anular(999, "x")


@pytest.mark.parametrize("como", ["Elena", "elena", " ÉLENA ", "Elena "])
def prueba_desde_la_pagina_nadie_le_quita_el_rol_a_una_jefa(llaves, como):
    _, llave = llaves.crear_llave("Elena", "jefa", "consola", desde_consola=True)
    _, equipo = llaves.activar(llave)
    with pytest.raises(EsJefa):
        llaves.crear_llave(como, "asesor", "otra jefa")
    assert llaves.quien(equipo).es_jefa


def prueba_cambiar_de_rol_por_consola_corta_los_equipos_de_antes(llaves):
    _, llave = llaves.crear_llave("Elena", "jefa", "consola", desde_consola=True)
    _, equipo = llaves.activar(llave)
    llaves.crear_llave("Elena", "asesor", "consola", desde_consola=True)
    assert llaves.quien(equipo) is None


def prueba_la_orden_de_consola_da_la_llave_y_con_anular_corta_lo_anterior(tmp_path, monkeypatch, capsys):
    from core.ordenes import llave_jefa

    monkeypatch.setenv("ESTADO_DIR", str(tmp_path))
    acceso = Acceso(Base(tmp_path / "ordenes.sqlite3"))

    def pedir(*argumentos: str) -> str:
        monkeypatch.setattr("sys.argv", ["llave_jefa", *argumentos])
        llave_jefa.main()
        return re.search(r"^  ([\w-]{43})$", capsys.readouterr().out, re.M)[1]

    persona, primero = acceso.activar(pedir("Elena"))
    assert persona.es_jefa
    _, segundo = acceso.activar(pedir("Elena"))  # sin --anular, el equipo de antes sigue
    assert acceso.quien(primero) and acceso.quien(segundo)
    _, tercero = acceso.activar(pedir("Elena", "--anular"))
    assert not acceso.quien(primero) and not acceso.quien(segundo) and acceso.quien(tercero).es_jefa


@pytest.mark.parametrize("malo", ["", "   ", "123", "a" * 41, "\x00\x01"])
def prueba_nombres_que_no_sirven(llaves, malo):
    with pytest.raises(NombreInvalido):
        llaves.crear_llave(malo, "asesor", "x")


def prueba_la_base_solo_la_abre_su_dueno(llaves, tmp_path):
    llaves.crear_llave("Ana", "asesor", "x")
    assert {oct(p.stat().st_mode & 0o777) for p in tmp_path.glob("o.sqlite3*")} == {"0o600"}


# ---------- la matriz: cada ruta con cada quien

RUTAS = [
    # método, ruta, cuerpo, (sin_pin, sin_llave, ana, beto, jefa). {id} es una orden de Ana
    ("get", "/hoja/" + HOY, None, (401, 401, 200, 200, 200)),
    ("get", "/libro/2026-12", None, (401, 401, 200, 200, 200)),
    ("get", "/llaves", None, (401, 401, 404, 404, 200)),
    ("post", "/llaves/crear", {"nombre": "Caro"}, (401, 401, 404, 404, 200)),
    ("post", "/llaves/anular", {"persona": 999}, (401, 401, 404, 404, 404)),
    ("post", "/validar", {"dia": HOY, "envio": "0" * 36, "ordenes": [leida()]}, (401, 401, 200, 200, 200)),
    ("post", "/{id}/editar", {"version": 1, "campo": "cliente", "valor": "Otro Nombre"}, (401, 401, 200, 404, 200)),
    ("post", "/{id}/estado", {"version": 1, "revisado": True}, (401, 401, 200, 404, 200)),
    ("post", "/{id}/borrar", {"version": 1}, (401, 401, 200, 404, 200)),
    ("post", "/desactivar", {}, (401, 401, 200, 200, 200)),
]


@pytest.mark.parametrize("quien", range(5), ids=["sin_pin", "sin_llave", "ana", "beto", "jefa"])
@pytest.mark.parametrize("metodo,ruta,cuerpo,esperado", RUTAS, ids=[r[1] for r in RUTAS])
def prueba_matriz_de_acceso(equipo, servicio, metodo, ruta, cuerpo, esperado, quien):
    nombre = list(equipo)[quien]
    equipo["ana"].registrar(leida("ORA-278001"))
    [suya] = equipo["ana"].hoja()
    antes = volcado(servicio)
    n, ruta = equipo[nombre], ruta.format(id=suya["id"])
    r = n.get(ruta) if metodo == "get" else n.post(ruta, cuerpo)
    assert r.status_code == esperado[quien], r.text
    if r.status_code in (401, 404):
        assert volcado(servicio) == antes  # no cambió nada
        assert "Peñaranda" not in r.text and "278001" not in r.text


@pytest.mark.parametrize("quien,esperado", [("sin_pin", 401), ("sin_llave", 401), ("ana", 200), ("jefa", 200)])
def prueba_matriz_para_leer_y_registrar(equipo, lector, servicio, quien, esperado):
    antes = volcado(servicio)
    assert equipo[quien].leer().status_code == esperado
    r = equipo[quien].pedir_turno()
    assert r.status_code == (202 if esperado == 200 else 401)
    if esperado == 200:
        assert equipo[quien].post(f"/leer/{r.json()['turno']}/cancelar", {}).json() == {"ok": True}
        lector.recibido = lector.recibido[:1]
    assert len(lector.recibido) == (esperado == 200)  # sin permiso, la captura ni llega al lector
    assert volcado(servicio) == antes
    assert equipo[quien].registrar().status_code == esperado


TURNOS = {("get", "/leer/{turno_id}"), ("post", "/leer/{turno_id}/cancelar")}


def prueba_el_turno_de_otro_no_se_ve_ni_se_cancela(equipo, lector):
    """Ni la jefa: una captura a medio leer es solo de quien la trajo."""
    seguir = threading.Event()
    lector.antes_de_contestar = lambda: seguir.wait(10)
    turno = equipo["ana"].pedir_turno().json()["turno"]
    for quien, estado in (("beto", 404), ("jefa", 404), ("sin_llave", 401), ("sin_pin", 401)):
        assert equipo[quien].mirar(turno).status_code == estado
        r = equipo[quien].post(f"/leer/{turno}/cancelar", {})
        assert (r.status_code, r.json().get("ok")) in ((200, False), (401, None))
    seguir.set()
    while not (r := equipo["ana"].mirar(turno).json())["listo"]:
        time.sleep(0.01)
    assert len(r["ordenes"]) == 1


def prueba_todas_las_rutas_estan_en_la_matriz():
    from core.ordenes.rutas import PREFIJO, router

    existen = {(next(iter(r.methods)).lower(), r.path.removeprefix(PREFIJO)) for r in router.routes}
    cubiertas = {(m, r.replace("{id}", "{orden_id}").replace(HOY, "{dia}").replace("2026-12", "{mes}")) for m, r, *_ in RUTAS}
    assert existen == cubiertas | {("get", "/sesion"), ("post", "/activar"), ("post", "/leer"), ("post", "/registrar"), *TURNOS}


def volcado(servicio) -> list[str]:
    """Todo lo guardado, menos la bitácora (que sí anota los intentos)."""
    with sqlite3.connect(servicio.almacen._base.archivo) as cx:
        return [linea for linea in cx.iterdump() if '"bitacora"' not in linea and "sqlite_sequence" not in linea and "visto" not in linea]


def prueba_cada_asesor_ve_solo_lo_suyo_y_la_jefa_todo(equipo):
    equipo["ana"].registrar(leida("ORA-278001", cliente="Cliente De Ana"))
    equipo["beto"].registrar(leida("ORA-278002", cliente="Cliente De Beto"))
    vistas = {n: {o["campos"]["cliente"] for o in equipo[n].hoja()} for n in ("ana", "beto", "jefa")}
    assert vistas == {"ana": {"Cliente De Ana"}, "beto": {"Cliente De Beto"}, "jefa": {"Cliente De Ana", "Cliente De Beto"}}
    [dia] = equipo["beto"].get("/hoja/" + HOY).json()["dias"]
    assert dia["total"] == 1  # tampoco el conteo cuenta lo ajeno
    assert "asesor" not in equipo["ana"].hoja()[0] and {o["asesor"] for o in equipo["jefa"].hoja()} == {"Ana", "Beto"}


def prueba_repetida_de_otro_asesor_no_dice_nada_suyo(equipo):
    equipo["ana"].registrar(leida("ORA-278001", fecha="2026-12-14"), dia="2026-12-14")
    de_beto = equipo["beto"].registrar(leida("ORA-278001")).json()["resultado"]
    de_ana = equipo["ana"].registrar(leida("ORA-278001")).json()["resultado"]
    assert de_beto == [{"que": "repetida", "dia": None}]
    assert de_ana == [{"que": "repetida", "dia": "2026-12-14"}]


def prueba_anular_desde_la_pagina_corta_la_sesion_abierta(equipo):
    assert equipo["ana"].get("/hoja/" + HOY).status_code == 200
    assert equipo["jefa"].post("/llaves/anular", {"persona": equipo["ana"].persona.id}).status_code == 200
    r = equipo["ana"].get("/hoja/" + HOY)
    assert r.status_code == 401 and r.json()["requiere_llave"] and "requiere_pin" not in r.json()
    assert equipo["jefa"].post("/llaves/anular", {"persona": equipo["jefa"].persona.id}).status_code == 409


def prueba_la_llave_creada_en_la_pagina_es_de_asesor_y_no_se_vuelve_a_mostrar(equipo, calculadora, servicio):
    r = equipo["jefa"].post("/llaves/crear", {"nombre": "Caro"}).json()
    caro = Navegador(calculadora.app, servicio)
    assert caro.post("/activar", {"llave": r["llave"]}).json() == {"activo": True, "nombre": "Caro", "jefa": False}
    assert r["llave"] not in equipo["jefa"].get("/llaves").text


def prueba_la_llave_vale_mas_que_el_pin_de_jefa(calculadora, servicio):
    """Con el PIN de la jefa y la llave de un asesor se ven solo las del asesor."""
    from servidor_prueba import PIN_JEFA

    n = Navegador(calculadora.app, servicio, "Ana", pin=PIN_JEFA)
    assert n.get("/llaves").status_code == 404


def prueba_diez_llaves_malas_y_toca_esperar(equipo, monkeypatch):
    n = equipo["sin_llave"]
    assert [n.post("/activar", {"llave": "a" * 43}).status_code for _ in range(11)] == [400] * 10 + [429]
    monkeypatch.setattr("core.ordenes.rutas.VENTANA_FALLOS", 0)
    assert n.post("/activar", {"llave": "a" * 43}).status_code == 400


# ---------- de dónde viene la petición


@pytest.mark.parametrize(
    "cambio",
    [
        {"X-Ordenes": ""},
        {"Origin": "http://otra.calculadora.test"},
        {"Origin": "https://n8n.napoleonejoyas.tech"},
        {"Origin": "null"},
        {"Origin": "http://calculadora.test.malo.test"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "none"},
    ],
    ids=str,
)
def prueba_desde_otro_origen_no_entra(ana, servicio, cambio):
    ana.registrar()
    [o] = ana.hoja()
    antes = volcado(servicio)
    assert ana.post(f"/{o['id']}/borrar", {"version": 1}, **cambio).status_code == 403
    assert ana.get("/hoja/" + HOY, **cambio).status_code == 403
    assert ana.get("/sesion", **cambio).status_code == 403
    assert ana.leer(**cambio).status_code == 403
    assert volcado(servicio) == antes


def prueba_un_post_sin_origen_no_entra(ana):
    sin = {k: v for k, v in ana.cabeceras.items() if k != "Origin"}
    assert ana.http.post("/api/ordenes/registrar", json={}, headers=sin).status_code == 403


def prueba_la_cookie_en_el_servidor_lleva_todas_sus_defensas(calculadora, servicio):
    servicio.segura, servicio.cookie = True, "__Host-ordenes"
    n = Navegador(calculadora.app, servicio)
    n.http.base_url = "https://calculadora.test"
    n.http.post("/api/acceso", json={"pin": "4821"})
    _, llave = servicio.acceso.crear_llave("Ana", "asesor", "x")
    r = n.post("/activar", {"llave": llave}, Origin="https://calculadora.test")
    galleta = r.headers["set-cookie"].lower()
    assert galleta.startswith("__host-ordenes=")
    for parte in ("httponly", "secure", "samesite=strict", "path=/"):
        assert parte in galleta
    assert "domain" not in galleta
    assert n.post("/activar", {"llave": llave}, Origin="http://calculadora.test").status_code == 403  # sin cifrar, no


def prueba_el_servicio_seguro_arma_la_cookie_con_prefijo_host_y_ruta_raiz(calculadora, servicio, tmp_path):
    """El nombre y la ruta salen de `Servicio`, no de la prueba. `__Host-` exige Path=/ exacto: «path=/api» no vale."""
    from core.ordenes.rutas import Servicio

    seguro = Servicio(tmp_path / "seguro", tmp_path / "s.sock", calculadora._ip_cliente, segura=True)
    assert seguro.cookie == "__Host-ordenes" and servicio.cookie == "ordenes_dev"
    calculadora.app.state.ordenes, seguro.bucle = seguro, servicio.bucle
    n = Navegador(calculadora.app, seguro)
    n.http.base_url = "https://calculadora.test"
    _, llave = seguro.acceso.crear_llave("Ana", "asesor", "x")
    partes = [
        p.strip() for p in n.post("/activar", {"llave": llave}, Origin="https://calculadora.test").headers["set-cookie"].lower().split(";")
    ]
    assert partes[0].startswith("__host-ordenes=") and "path=/" in partes


def prueba_el_tiempo_de_vida_no_depende_del_navegador():
    assert acceso.VIDA_SIN_USO.days == 180 and acceso.VIDA_LLAVE.days == 180


def prueba_el_nombre_de_una_persona_llega_hasta_cuarenta_letras(llaves):
    assert llaves.crear_llave("a" * 40, "asesor", "x")[0].nombre == "a" * 40
    with pytest.raises(NombreInvalido):
        llaves.crear_llave("a" * 41, "asesor", "x")


def prueba_el_ultimo_uso_se_renueva_pasada_una_hora_y_no_antes(llaves, reloj):
    _, llave = llaves.crear_llave("Ana", "asesor", "x")
    _, equipo = llaves.activar(llave)
    inicio = reloj.t

    def visto():
        return llaves.listar()[0]["visto_el"]

    for minutos, esperado in ((59, inicio), (60, inicio), (90, inicio + timedelta(minutes=90))):
        reloj.t = inicio + timedelta(minutes=minutos)
        assert llaves.quien(equipo)
        assert visto() == esperado.isoformat(), minutos
