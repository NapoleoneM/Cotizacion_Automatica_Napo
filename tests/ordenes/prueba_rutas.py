"""Lo que hacen las rutas con datos buenos, malos, repetidos y a la vez."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pytest
from conftest import HOY, leida
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from core.ordenes import tiempo
from core.ordenes.rutas import leer_valor
from core.ordenes.tiempo import COLOMBIA, mes_por_borrar, primer_dia_guardado

RARAS = [
    "\x00",
    "\ud800",
    "<script>alert(1)</script>",
    "../../etc/passwd",
    "=1+1",
    "' OR 1=1 --",
    "ａ" * 50,
    "‮abc",
    "9" * 200,
    "-1",
    "NaN",
    "1e400",
]


# ---------- el recorrido bueno


def prueba_registrar_editar_revisar_y_volver_a_pendiente(ana):
    r = ana.registrar(leida("ORA-278001"))
    assert [x["que"] for x in r.json()["resultado"]] == ["nueva"]
    [o] = ana.hoja()
    assert o["alertas"] == [] and not o["revisado"]
    o = ana.post(f"/{o['id']}/estado", {"version": o["version"], "revisado": True}).json()
    assert o["revisado"] and o["revisado_por"] == "Ana" and o["revisado_el"].startswith(HOY)
    o = ana.post(f"/{o['id']}/editar", {"version": o["version"], "campo": "bruto", "valor": "100.001"}).json()
    assert not o["revisado"] and o["revisado_por"] is None and o["campos"]["bruto"] == "100001"
    assert any("Bruto menos descuento" in a["mensaje"] for a in o["alertas"])


def prueba_revisar_con_alertas_pide_confirmar(ana):
    ana.registrar(leida(subtotal="80000"))
    [o] = ana.hoja()
    r = ana.post(f"/{o['id']}/estado", {"version": 1, "revisado": True})
    assert r.status_code == 409 and r.json()["confirmar"]
    assert ana.post(f"/{o['id']}/estado", {"version": 1, "revisado": True, "confirma": True}).json()["revisado"]


def prueba_las_dudas_del_lector_llegan_a_la_hoja_con_su_texto_y_no_el_del_navegador(ana):
    mala = leida() | {"dudas": [{"codigo": "dudoso", "campos": ["cliente"]}, {"codigo": "<b>inventada</b>", "campos": ["bruto"]}]}
    ana.registrar(mala)
    assert [a["mensaje"] for a in ana.hoja()[0]["alertas"]] == ["Cliente: se leyó con poca seguridad"]


def prueba_validar_no_guarda_nada(ana):
    r = ana.post("/validar", {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida(neto="1")]})
    assert r.json()["ordenes"][0]["alertas"] and ana.hoja() == []


def prueba_leer_devuelve_lo_leido_con_sus_alertas(ana, lector):
    lector.respuesta = lector.con([leida("ORA-278001"), leida("ORA-278002", fecha="2026-12-14")], avisos=("La captura es pequeña",))
    r = ana.leer(b"una imagen").json()
    assert lector.recibido == [b"una imagen"]
    assert [bool(o["alertas"]) for o in r["ordenes"]] == [False, True] and r["avisos"] == ["La captura es pequeña"]
    assert ana.hoja() == []  # leer no guarda


def prueba_borrar(ana):
    ana.registrar()
    [o] = ana.hoja()
    assert ana.post(f"/{o['id']}/borrar", {"version": 1}).json() == {"ok": True}
    assert ana.hoja() == [] and ana.post(f"/{o['id']}/borrar", {"version": 1}).status_code == 404


# ---------- a la vez


def prueba_doble_clic_al_pasar_a_la_hoja_no_duplica(ana):
    envio = str(uuid.uuid4())
    with ThreadPoolExecutor(6) as hilos:
        rs = list(hilos.map(lambda _: ana.registrar(leida("ORA-278001"), leida(None), envio=envio), range(6)))
    assert {r.status_code for r in rs} == {200} and len({r.text for r in rs}) == 1
    assert len(ana.hoja()) == 2  # también la que no trae número, que no tiene con qué compararse


def prueba_dos_personas_con_la_misma_orden_queda_una(equipo):
    with ThreadPoolExecutor(8) as hilos:
        rs = list(hilos.map(lambda i: equipo[("ana", "beto")[i % 2]].registrar(leida("ORA-278001")), range(8)))
    ques = [r.json()["resultado"][0]["que"] for r in rs]
    assert ques.count("nueva") == 1 and len(equipo["jefa"].hoja()) == 1


def prueba_dos_pestanas_no_se_pisan(ana, jefa):
    ana.registrar()
    [o] = ana.hoja()
    assert ana.post(f"/{o['id']}/editar", {"version": 1, "campo": "cliente", "valor": "Uno"}).status_code == 200
    for ruta, cuerpo in (("editar", {"campo": "cliente", "valor": "Dos"}), ("estado", {"revisado": True}), ("borrar", {})):
        r = jefa.post(f"/{o['id']}/{ruta}", {"version": 1, **cuerpo})
        assert r.status_code == 409 and r.json()["actual"]["campos"]["cliente"] == "Uno"
    assert ana.hoja()[0]["campos"]["cliente"] == "Uno"


def prueba_muchas_ediciones_a_la_vez_gana_una_por_version(ana):
    ana.registrar()
    [o] = ana.hoja()
    with ThreadPoolExecutor(10) as hilos:
        rs = list(hilos.map(lambda i: ana.post(f"/{o['id']}/editar", {"version": 1, "campo": "cliente", "valor": f"N {i}"}), range(10)))
    assert sorted(r.status_code for r in rs) == [200] + [409] * 9 and ana.hoja()[0]["version"] == 2


def prueba_cambiar_el_numero_por_uno_que_ya_existe(equipo):
    equipo["ana"].registrar(leida("ORA-278001"))
    equipo["beto"].registrar(leida("ORA-278002"))
    [o] = equipo["beto"].hoja()
    r = equipo["beto"].post(f"/{o['id']}/editar", {"version": 1, "campo": "numero", "valor": "ORA-278001"})
    assert r.status_code == 409 and "Peñaranda" not in r.text
    assert equipo["beto"].hoja()[0]["campos"]["numero"] == "ORA-278002"


# ---------- datos que no sirven


@pytest.mark.parametrize("dia", ["2026-12-16", "2026-09-30", "2026-02-30", "hoy", "", "2026-12-15T00", "٢٠٢٦-١٢-١٥", "0000-00-00"])
def prueba_dias_que_no_se_pueden_usar(ana, lector, dia):
    if dia.isascii():
        assert ana.leer(dia=dia).status_code == 422
    assert ana.registrar(dia=dia).status_code == 422
    assert ana.get(f"/hoja/{dia or '-'}").status_code == 422


@pytest.mark.parametrize("mes", ["2026-13", "2026-09", "2027-01", "2026-00", "x", "2026-12-01"])
def prueba_meses_que_no_se_pueden_bajar(ana, mes):
    assert ana.get(f"/libro/{mes}").status_code == 422


@pytest.mark.parametrize("campo", ["fecha", "hora", "numero", "cliente", "bruto", "descuento", "subtotal", "neto"])
@pytest.mark.parametrize("valor", RARAS, ids=repr)
def prueba_entradas_raras_en_cada_campo(ana, campo, valor):
    """O se guarda limpio o se rechaza con un mensaje. Nunca un error 500 ni un cambio a medias."""
    ana.registrar()
    [o] = ana.hoja()
    cuerpo = json.dumps({"version": 1, "campo": campo, "valor": valor})  # así un sustituto suelto viaja escapado, como en la página
    r = ana.http.post(f"/api/ordenes/{o['id']}/editar", content=cuerpo, headers={**ana.cabeceras, "Content-Type": "application/json"})
    assert r.status_code in (200, 422), r.text
    [despues] = ana.hoja()
    if r.status_code == 422:
        assert despues == o
    elif despues["campos"][campo]:
        assert despues["campos"][campo].isprintable() and len(despues["campos"][campo]) <= 160
    assert ana.get("/libro/2026-12").status_code == 200


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"dia": HOY, "envio": "x", "ordenes": [leida()]},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": []},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida()] * 61},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida()], "persona_id": 1},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida() | {"estado": "revisado"}]},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida(bruto="abc")]},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [leida(numero="ORA-1")]},
        {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": "Iñaki Peñaranda"},
    ],
    ids=range(9),
)
def prueba_cuerpos_mal_hechos(ana, cuerpo):
    r = ana.post("/registrar", cuerpo)
    assert r.status_code == 422 and ana.hoja() == []
    assert "Peñaranda" not in r.text  # el error no repite lo que llegó


@pytest.mark.parametrize("crudo", [b"", b"{", b"null", b"[]", b"\xff\xfe", b"[" * 5000])
def prueba_json_roto(ana, crudo):
    r = ana.http.post("/api/ordenes/registrar", content=crudo, headers={**ana.cabeceras, "Content-Type": "application/json"})
    assert r.status_code == 422


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(campo=st.sampled_from(["fecha", "hora", "numero", "cliente", "bruto", "neto"]), texto=st.text(max_size=200))
def prueba_leer_valor_nunca_falla_de_otra_forma(campo, texto):
    try:
        valor = leer_valor(campo, texto)
    except ValueError:
        return
    assert valor is None or campo != "cliente" or (valor.isprintable() and valor == " ".join(valor.split()))


def prueba_un_dia_tiene_tope(ana, monkeypatch):
    monkeypatch.setattr("core.ordenes.almacen.TOPE_POR_DIA", 3)
    assert ana.registrar(*[leida(f"ORA-27800{i}") for i in range(3)]).status_code == 200
    assert ana.registrar(leida("ORA-278009")).status_code == 409 and len(ana.hoja()) == 3


# ---------- la captura y el lector

_FORMA = b'{"ancho":1,"alto":1,"avisos":[],"ordenes":[{"campos":%s,"impuestos":null,"dudas":[],"franja":[0,1]}]}'
DATO_MALO = _FORMA % b'{"cliente":"Secreto Uno","bruto":"abc"}'


@pytest.mark.parametrize("tipo", ["multipart/form-data; boundary=x", "application/json", "text/html", "image/svg+xml", "image/gif", ""])
def prueba_solo_imagenes_y_nunca_formularios(ana, lector, tipo):
    assert ana.leer(tipo=tipo).status_code == 415 and lector.recibido == []


def prueba_captura_muy_pesada(ana, lector):
    assert ana.leer(b"x" * 1_000_001).status_code == 413
    r = ana.http.post("/api/ordenes/leer", content=(b"x" * 100_000 for _ in range(11)),
                      headers={**ana.cabeceras, "Content-Type": "image/png", "X-Dia": HOY})  # fmt: skip
    assert r.status_code == 413 and lector.recibido == []  # sin decir cuánto pesa, también se corta
    assert ana.leer(b"x" * 1_000_000).status_code == 200


def prueba_sin_lector_lo_demas_sigue(ana, monkeypatch):
    monkeypatch.setattr("core.ordenes.cliente_lector.VOLVER", 0.5)
    r = ana.leer()  # no hay nadie en el socket
    assert r.status_code == 503 and "vuelve" in r.json()["error"].lower()
    assert ana.registrar().status_code == 200 and len(ana.hoja()) == 1


@pytest.mark.parametrize(
    "respuesta,estado",
    [
        (None, 503),
        (b"", 503),
        (b"no es json", 503),
        (b'{"fallo": true}', 503),
        (b"[]", 503),
        (b'{"error": "La imagen esta danada"}', 422),
        (DATO_MALO, 200),
        (b'{"ancho":1,"alto":1,"avisos":[],"ordenes":[{"campos":{"cliente":5},"impuestos":null,"dudas":[],"franja":[0,1]}]}', 503),
        (b'{"ancho":1,"alto":1,"avisos":[],"ordenes":[{}]}', 503),
    ],
    ids=range(9),
)  # fmt: skip
def prueba_el_lector_contesta_mal(ana, lector, caplog, respuesta, estado):
    lector.respuesta = respuesta
    with caplog.at_level(logging.DEBUG):
        r = ana.leer()
    assert r.status_code == estado, r.text
    assert "Secreto" not in caplog.text + (r.text if estado != 200 else "")


def prueba_un_dato_que_no_se_entiende_no_tumba_los_demas(ana, lector):
    """Antes toda la captura salía con «el lector se está reiniciando», y volvía a pasar cada vez."""
    lector.respuesta = lector.con([leida("ORA-278001", cliente="x" * 400, bruto="ilegible"), leida("ORA-278002")])
    mala, buena = ana.leer().json()["ordenes"]
    assert mala["campos"]["cliente"] is None and mala["campos"]["bruto"] is None and mala["campos"]["neto"] == "107100.00"
    assert {"cliente", "bruto"} <= {c for a in mala["alertas"] for c in a["campos"]} and not buena["alertas"]


# ---------- lo que no debe salir


def prueba_un_fallo_inesperado_no_cuenta_nada(ana, servicio, caplog, monkeypatch):
    def romper(*_, **__):
        raise RuntimeError("cliente Iñaki Peñaranda 107100")

    monkeypatch.setattr(servicio.almacen, "registrar", romper)
    with caplog.at_level(logging.DEBUG):
        r = ana.registrar()
    assert r.status_code == 500 and "Peñaranda" not in r.text + caplog.text
    assert "RuntimeError en prueba_rutas.py:" in caplog.text


def prueba_la_bitacora_no_lleva_clientes_ni_ordenes_ni_valores(ana, servicio):
    ana.registrar()
    [o] = ana.hoja()
    ana.post(f"/{o['id']}/editar", {"version": 1, "campo": "cliente", "valor": "Zutano Centinela"})
    ana.post(f"/{o['id']}/estado", {"version": 2, "revisado": True})
    ana.get("/libro/2026-12")
    ana.post(f"/{o['id']}/borrar", {"version": 3})
    with sqlite3.connect(servicio.almacen._base.archivo) as cx:
        filas = cx.execute("SELECT quien, accion, detalle FROM bitacora").fetchall()
    acciones = [f[1] for f in filas]
    assert acciones == ["llave_creada", "equipo_activado", "registradas", "editada cliente", "revisada", "libro_descargado", "borrada"]
    assert not any(x in str(filas) for x in ("Centinela", "Peñaranda", "278001", "107100"))


def prueba_lo_borrado_no_queda_escrito_en_la_base(ana, servicio):
    ana.registrar(leida(cliente="Zutano Centinela"))
    [o] = ana.hoja()
    carpeta = servicio.almacen._base.archivo.parent
    assert b"Centinela" in b"".join(p.read_bytes() for p in carpeta.iterdir())
    ana.post(f"/{o['id']}/borrar", {"version": 1})
    servicio.almacen._base.vaciar_registro()
    assert b"Centinela" not in b"".join(p.read_bytes() for p in carpeta.iterdir())


def prueba_cabeceras_en_paginas_api_y_errores(ana):
    for r in (
        ana.http.get("/"),
        ana.http.get("/app.js"),
        ana.get("/hoja/" + HOY),
        ana.http.get("/api/ordenes/hoja/x"),
        ana.http.get("/no-existe"),
    ):
        h = r.headers
        assert "default-src 'none'" in h["content-security-policy"] and "unsafe-eval" not in h["content-security-policy"]
        assert "script-src 'self';" in h["content-security-policy"]
        assert (h["x-content-type-options"], h["x-frame-options"], h["referrer-policy"]) == ("nosniff", "DENY", "no-referrer")
    assert ana.get("/hoja/" + HOY).headers["cache-control"] == "no-store"
    assert ana.get("/libro/2026-12").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("ruta", ["/docs", "/redoc", "/openapi.json"])
def prueba_la_documentacion_no_es_publica(ana, ruta):
    assert ana.http.get(ruta).status_code == 404


@pytest.mark.parametrize("pin", ["ñ", "１２３４", "\u0000", "é" * 12])
def prueba_un_pin_con_tildes_se_rechaza_sin_fallar(equipo, pin):
    r = equipo["sin_pin"].http.post("/api/acceso", json={"pin": pin})
    assert r.status_code == 401 and r.json()["error"] == "pin_incorrecto"


# ---------- tres meses


@pytest.mark.parametrize(
    "hoy,primero", [("2026-12-15", "2026-10-01"), ("2027-01-01", "2026-11-01"), ("2027-02-28", "2026-12-01"), ("2028-02-29", "2027-12-01")]
)
def prueba_se_guardan_el_mes_en_curso_y_los_dos_anteriores(hoy, primero):
    assert primer_dia_guardado(date.fromisoformat(hoy)) == date.fromisoformat(primero)


def prueba_purga_justo_en_el_limite(ana, servicio):
    for dia, numero in (("2026-10-01", "ORA-278001"), ("2026-10-31", "ORA-278002"), ("2026-11-01", "ORA-278003"), (HOY, "ORA-278004")):
        assert ana.registrar(leida(numero), dia=dia).status_code == 200
    assert servicio.almacen.purgar() == 0
    servicio.almacen._reloj = lambda: datetime(2026, 12, 31, 23, 59, tzinfo=COLOMBIA)
    assert servicio.almacen.purgar() == 0
    servicio.almacen._reloj = lambda: datetime(2027, 1, 1, 0, 0, tzinfo=COLOMBIA)
    assert servicio.almacen.purgar() == 2
    with sqlite3.connect(servicio.almacen._base.archivo) as cx:
        assert [n for (n,) in cx.execute("SELECT numero FROM ordenes ORDER BY numero")] == ["ORA-278003", "ORA-278004"]


@pytest.mark.parametrize("hoy,avisa", [("2026-12-24", False), ("2026-12-25", True), ("2026-12-31", True), ("2027-01-01", False)])
def prueba_el_aviso_sale_la_ultima_semana(hoy, avisa):
    assert (mes_por_borrar(date.fromisoformat(hoy)) is not None) == avisa


def prueba_el_aviso_es_para_la_jefa_y_solo_si_hay_que_borrar(equipo, monkeypatch):
    equipo["ana"].registrar(leida("ORA-278001"), dia="2026-10-20")
    assert equipo["jefa"].get("/sesion").json()["borrado"] is None
    monkeypatch.setattr("core.ordenes.rutas.ahora", lambda: datetime(2026, 12, 28, 9, tzinfo=COLOMBIA))
    assert equipo["jefa"].get("/sesion").json()["borrado"] == {"mes": "2026-10", "cuando": "2027-01-01", "ordenes": 1}
    assert equipo["ana"].get("/sesion").json()["borrado"] is None


def prueba_la_hora_es_la_de_colombia():
    assert tiempo.COLOMBIA.utcoffset(None).total_seconds() == -5 * 3600


def prueba_la_bitacora_cuenta_las_nuevas_y_las_repetidas(ana, servicio):
    ana.registrar(leida("ORA-278001"))
    ana.registrar(leida("ORA-278001"), leida("ORA-278002"))  # una ya estaba
    with sqlite3.connect(servicio.almacen._base.archivo) as cx:
        assert [d for (d,) in cx.execute("SELECT detalle FROM bitacora WHERE accion = 'registradas' ORDER BY id")] == ["1 de 1", "1 de 2"]


def prueba_la_purga_respeta_cada_plazo_y_borra_lo_viejo(ana, servicio):
    """Envíos a los 2 días; bitácora, llaves vencidas y equipos sin uso a los 180. Un plazo al revés borraría todo o nada."""
    ana.registrar()
    base = tiempo.ahora()

    def cuentas() -> list[int]:
        with sqlite3.connect(servicio.almacen._base.archivo) as cx:
            return [cx.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("envios", "bitacora", "llaves", "equipos")]

    # A los 179 días la orden ya pasó de tres meses: su purga deja una línea en la bitácora (la cuarta).
    for dias, esperado in ((1, [1, 3, 1, 1]), (3, [0, 3, 1, 1]), (179, [0, 4, 1, 1]), (181, [0, 1, 0, 0])):
        servicio.almacen._reloj = lambda dias=dias: base + timedelta(days=dias)
        servicio.almacen.purgar()
        assert cuentas() == esperado, dias


def prueba_la_purga_deja_el_registro_en_cero_aunque_otra_conexion_siga_abierta(ana, servicio):
    """Con otra conexión abierta, SQLite no borra el -wal solo: lo borrado seguiría escrito ahí si la purga no lo vacía."""
    ana.registrar(leida(cliente="Zutano Centinela"), dia="2026-10-01")
    archivo = servicio.almacen._base.archivo
    otra = sqlite3.connect(archivo)
    try:
        otra.execute("SELECT count(*) FROM ordenes").fetchone()
        servicio.almacen._reloj = lambda: datetime(2027, 1, 1, 0, 0, tzinfo=COLOMBIA)
        assert servicio.almacen.purgar() == 1
        wal = archivo.with_name(archivo.name + "-wal")
        assert not wal.exists() or b"Centinela" not in wal.read_bytes()
        assert b"Centinela" not in archivo.read_bytes()
    finally:
        otra.close()


def prueba_un_aviso_de_peso_en_la_cabecera_se_corta_sin_leer_el_cuerpo(ana, lector):
    r = ana.http.post("/api/ordenes/leer", content=b"x" * 10,
                      headers={**ana.cabeceras, "Content-Type": "image/png", "Content-Length": "2000000"})  # fmt: skip
    assert r.status_code == 413 and lector.recibido == []


@pytest.mark.parametrize(
    ("ruta", "cuerpo"),
    [
        ("/1/editar", {"version": "1", "campo": "cliente", "valor": "X"}),
        ("/1/estado", {"version": 1, "revisado": "true"}),
        ("/1/borrar", {"version": "1"}),
    ],
)
def prueba_los_cuerpos_no_convierten_tipos(ana, ruta, cuerpo):
    ana.registrar()
    assert ana.post(ruta, cuerpo).status_code == 422


def prueba_una_respuesta_del_lector_de_mas_de_dos_megas_no_se_lee(ana, lector):
    buena = lector.respuesta
    lector.respuesta = buena.ljust(2_000_001)  # un JSON válido, pero pasado del tope por un byte
    assert ana.leer().status_code == 503
    lector.respuesta = buena.ljust(2_000_000)  # justo en el tope sí pasa
    assert ana.leer().status_code == 200


def prueba_una_fila_sin_numero_no_se_duplica_al_repetir_la_captura(ana, jefa):
    """Una fila cortada llega sin número: si se pasa dos veces, el total no puede sumarla dos veces."""
    cortada = leida(None, hora="10:20:30", neto="4106510.44")
    assert ana.registrar(cortada).json()["resultado"][0]["que"] == "nueva"
    assert ana.registrar(cortada).json()["resultado"] == [{"que": "parecida", "dia": HOY}]
    otra = leida(None, hora="10:25:00", neto="4106510.44")
    assert ana.registrar(otra).json()["resultado"][0]["que"] == "nueva"  # otra hora: es otra orden
    assert ana.registrar(cortada, dia="2026-12-14").json()["resultado"][0]["que"] == "nueva"  # otro día también
    assert jefa.registrar(cortada).json()["resultado"][0]["que"] == "nueva"  # y lo de otra persona no se toca ni se cuenta
    # Sin hora, la reconoce un valor igual si nada se contradice: el pedazo de abajo de una fila cortada.
    solo_valores = leida(None, fecha=None, hora=None, cliente=None, bruto="555000", descuento="0", subtotal="555000", neto="555000")
    solo_valores["impuestos"] = "0"
    assert [ana.registrar(solo_valores).json()["resultado"][0]["que"] for _ in range(2)] == ["nueva", "parecida"]
    # Le escribieron el número en la hoja y vuelven a pasar la misma captura: sigue siendo la misma orden.
    mia = next(o for o in ana.hoja() if o["campos"]["hora"] == "10:20:30")
    assert ana.post(f"/{mia['id']}/editar", {"campo": "numero", "valor": "ORA-123456", "version": mia["version"]}).status_code == 200
    assert ana.registrar(cortada).json()["resultado"][0]["que"] == "parecida"
    # Las de un mismo envío son filas distintas: no se comparan entre sí.
    gemela = leida(None, hora="08:00:00", neto="777000")
    assert [r["que"] for r in ana.registrar(gemela, gemela).json()["resultado"]] == ["nueva", "nueva"]


def prueba_la_hoja_dice_que_dia_es_hoy_y_cuales_van_en_dolares(ana):
    ana.registrar(leida("ORA-279001"), leida("ORA-279002", bruto="600", descuento="0", subtotal="600", neto="600"))
    hoja = ana.get("/hoja/2026-12-15").json()
    assert hoja["hoy"] == "2026-12-15" and {o["campos"]["numero"]: o["dolares"] for o in hoja["ordenes"]} == {
        "ORA-279001": False,
        "ORA-279002": True,
    }


def prueba_la_moneda_llega_del_lector_se_guarda_y_se_cambia_a_mano(ana, lector):
    dolares = {"bruto": "5200", "descuento": "0", "subtotal": "5200", "neto": "5200"}
    lector.respuesta = lector.con(
        [{**leida("ORA-279101", **dolares), "impuestos": "0", "moneda": "USD"}, {**leida("ORA-279102"), "moneda": "COP"}]
    )
    leidas = ana.leer().json()["ordenes"]
    assert [(o["moneda"], o["dolares"], o["alertas"]) for o in leidas] == [("USD", True, []), ("COP", False, [])]
    ana.registrar(*[{k: o[k] for k in ("campos", "moneda", "impuestos", "dudas")} for o in leidas])
    hoja = {o["campos"]["numero"]: o for o in ana.hoja()}
    assert hoja["ORA-279101"]["dolares"] and not hoja["ORA-279102"]["dolares"]
    uno = hoja["ORA-279101"]
    r = ana.post(f"/{uno['id']}/editar", {"version": 1, "campo": "moneda", "valor": "COP"}).json()
    assert r["dolares"] is False and r["version"] == 2 and {o["dolares"] for o in ana.hoja()} == {False}
    for malo in ("cop", "EUR", "$", "1"):
        r = ana.post(f"/{uno['id']}/editar", {"version": 2, "campo": "moneda", "valor": malo})
        assert r.status_code == 422 and r.json()["error"] == "La moneda es COP o USD"
    assert ana.registrar({**leida("ORA-279103"), "moneda": "EUR"}).status_code == 422


def prueba_numeros_que_no_caben_en_la_base(ana, jefa):
    ana.registrar()
    for n in (2**63, 10**30):
        assert ana.post(f"/{n}/editar", {"version": 1, "campo": "cliente", "valor": "x"}).status_code == 422
        assert ana.post(f"/{n}/borrar", {"version": 1}).status_code == 422
        assert ana.post("/1/borrar", {"version": n}).status_code == 422
        assert jefa.post("/llaves/anular", {"persona": n}).status_code == 422
    assert ana.post(f"/{2**63 - 1}/borrar", {"version": 1}).status_code == 404 and len(ana.hoja()) == 1


def prueba_el_mismo_envio_de_dos_personas_no_se_cruza(ana, jefa):
    envio = str(uuid.uuid4())
    assert ana.registrar(leida("ORA-279201"), envio=envio).json()["resultado"][0]["que"] == "nueva"
    assert jefa.registrar(leida("ORA-279202"), envio=envio).json()["resultado"][0]["que"] == "nueva"
    assert ana.registrar(leida("ORA-279201"), envio=envio).json()["resultado"][0]["que"] == "nueva"  # repetir devuelve lo mismo
    assert len(jefa.hoja()) == 2


def prueba_los_dias_del_mes_incluyen_el_primero_y_el_ultimo(ana):
    for dia in ("2026-10-31", "2026-11-01", "2026-11-30", "2026-12-01"):
        ana.registrar(leida("ORA-2790" + dia[-5:].replace("-", "")[1:][-2:]), dia=dia)
    assert [d["dia"] for d in ana.get("/hoja/2026-11-15").json()["dias"]] == ["2026-11-01", "2026-11-30"]


def prueba_desactivar_dice_que_quedo_sin_activar(ana):
    assert ana.post("/desactivar", {}).json() == {"activo": False}
    assert ana.get("/hoja/2026-12-15").status_code == 401
