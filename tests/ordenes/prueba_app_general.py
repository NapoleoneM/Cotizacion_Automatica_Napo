"""Lo que se reforzó en la parte que ya existía: PIN, cabeceras, registros y la base de Turnos."""

from __future__ import annotations

import logging
import re
import subprocess
import sys

import pytest
from conftest import HOY, Navegador, leida
from servidor_prueba import PIN, RAIZ


@pytest.fixture
def web(calculadora, servicio):
    return Navegador(calculadora.app, servicio).http


def prueba_el_401_de_la_puerta_y_un_error_500_salen_con_cabeceras(calculadora, servicio, web, caplog, monkeypatch):
    sin_pin = Navegador(calculadora.app, servicio, pin=None).http.get("/api/tabla")

    secreto = "la cliente Iñaki " + "Peña" + "randa"

    def romper(*_, **__):
        raise RuntimeError(secreto)

    monkeypatch.setattr(calculadora, "calcular_cotizacion", romper)
    with caplog.at_level(logging.DEBUG):
        roto = web.post("/api/retail", json={"joyas": [{"nombre": "Cadena", "valor": "1"}]})
    assert (sin_pin.status_code, roto.status_code) == (401, 500)
    for r in (sin_pin, roto):
        assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["cache-control"] == "no-store"
    assert "RuntimeError" in caplog.text and "prueba_app_general.py" in caplog.text and "Peñaranda" not in caplog.text + roto.text


def prueba_la_espera_del_pin_no_se_esquiva_inventando_la_ip(calculadora, servicio):
    web = Navegador(calculadora.app, servicio, pin=None).http
    estados = [
        web.post("/api/acceso", json={"pin": "0"}, headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.7"}).status_code for i in range(5)
    ]
    assert estados == [401, 401, 401, 429, 429]
    otra = web.post("/api/acceso", json={"pin": "0"}, headers={"X-Forwarded-For": "203.0.113.8"})  # otra persona no paga por esa
    assert otra.status_code == 401


def prueba_la_cookie_del_pin_en_el_servidor(tmp_path):
    """Como corre allá (`PIN_COOKIE_SECURE=1`), en un proceso aparte porque se decide al arrancar."""
    codigo = (
        "import sys; sys.path[:0] = ['tests', '.']\n"
        "from servidor_prueba import PIN, crear\n"
        "from starlette.testclient import TestClient\n"
        "app = crear(sys.argv[1], PIN_COOKIE_SECURE='1').app\n"
        "web = TestClient(app, base_url='https://calculadora.test')\n"
        "print(web.post('/api/acceso', json={'pin': PIN}).headers['set-cookie'])\n"
        "print(web.get('/api/equipo').status_code, web.get('/').headers['strict-transport-security'])\n"
        "print(web.post('/api/salir').headers['set-cookie'])\n"
        "print(web.get('/api/equipo').status_code)\n"
    )
    hecho = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", codigo, str(tmp_path)], cwd=RAIZ, capture_output=True, text=True, check=True
    )
    pone, dentro, quita, fuera = hecho.stdout.strip().splitlines()[-4:]
    for galleta in (pone, quita):  # sin Secure, el navegador ni siquiera la borraría
        partes = [x.strip().lower() for x in galleta.split(";")]
        assert partes[0].startswith("__host-sesion=") and {"secure", "httponly", "path=/", "samesite=lax"} <= set(partes)
        assert not any(x.startswith("domain") for x in partes)
    assert dentro == "200 max-age=31536000; includeSubDomains" and fuera == "401"


def prueba_volver_a_entrar_corta_la_sesion_anterior(web):
    vieja = web.cookies["sesion"]
    web.post("/api/acceso", json={"pin": PIN})
    nueva = web.cookies["sesion"]
    assert nueva != vieja and web.get("/api/equipo").status_code == 200
    web.cookies.clear()
    assert web.get("/api/equipo", headers={"Cookie": f"sesion={vieja}"}).status_code == 401


@pytest.mark.parametrize(
    "cambio", [{"tipo": "x\n2026 [INFO] Acceso concedido"}, {"tipo": ""}, {"desde": "ayer"}, {"hasta": "25:00"}], ids=str
)
def prueba_una_novedad_inventada_se_rechaza(web, caplog, cambio):
    with caplog.at_level(logging.DEBUG):
        r = web.post("/api/turnos/novedad", json={"nombre": "Marta", "tipo": "Permiso", **cambio})
    assert r.json() == {"error": "Esa novedad no es válida."} and "concedido" not in caplog.text


def prueba_el_registro_no_dice_quien_tiene_una_incapacidad(web, caplog):
    with caplog.at_level(logging.DEBUG):
        r = web.post("/api/turnos/novedad", json={"nombre": "Marta", "tipo": "Incapacidad", "desde": "08:00", "reportado_por": "Pablo"})
    assert r.json()["ok"]
    propio = "\n".join(x.getMessage() for x in caplog.records if x.name.startswith("calculadora_napo"))
    assert "Novedad registrada" in propio and "Marta" not in propio and "Incapacidad" not in propio
    web.post("/api/turnos/novedad/quitar", json={"nombre": "Marta", "tipo": "Incapacidad"})


def prueba_la_gestion_negada_queda_en_el_registro(web, caplog):
    with caplog.at_level(logging.WARNING):
        assert web.get("/api/equipo/gestion").status_code == 403
    assert "Gestión negada en /api/equipo/gestion" in caplog.text


def prueba_la_base_de_turnos_solo_la_abre_su_dueno(calculadora):
    from core import almacen

    almacen.equipo()
    assert oct(calculadora.Path(almacen._BD).stat().st_mode & 0o777) == "0o600"


def prueba_la_hora_de_los_registros_dice_su_zona():
    for archivo in ("app.py", "core/ordenes/lector.py"):
        assert re.search(r"datefmt=\"[^\"]*%z\"", (RAIZ / archivo).read_text("utf-8")), archivo


# ---------- la sesión de Órdenes


def prueba_una_llave_nueva_en_el_mismo_navegador_corta_el_acceso_anterior(ana, servicio):
    anterior = ana.http.cookies["ordenes_dev"]
    _, llave = servicio.acceso.crear_llave("Ana", "asesor", "x")
    assert ana.post("/activar", {"llave": llave}).status_code == 200
    assert servicio.acceso.quien(anterior) is None and servicio.acceso.quien(ana.http.cookies["ordenes_dev"]).nombre == "Ana"


def prueba_desactivar_desliga_solo_este_equipo(calculadora, servicio, ana):
    otro = Navegador(calculadora.app, servicio, "Ana")  # la misma Ana en otro computador
    ana.registrar(leida())
    r = ana.post("/desactivar", {})
    assert r.status_code == 200 and "max-age=0" in r.headers["set-cookie"].lower()
    assert ana.get("/hoja/" + HOY).status_code == 401
    assert len(otro.hoja()) == 1  # las órdenes no se pierden


def prueba_una_jefa_puede_anular_a_otra_jefa(jefa, servicio, calculadora):
    otra = Navegador(calculadora.app, servicio, "Irma", "jefa")
    lista = jefa.get("/llaves").json()["personas"]
    assert {p["nombre"]: p["yo"] for p in lista} == {"Elena": True, "Irma": False}
    assert jefa.post("/llaves/anular", {"persona": otra.persona.id}).status_code == 200
    assert otra.get("/hoja/" + HOY).status_code == 401


def prueba_quitar_del_equipo_corta_tambien_la_llave(calculadora, servicio, jefa):
    """Aunque el nombre se escriba distinto en cada lado. Las órdenes se quedan y volver al Equipo no revive el acceso."""
    from core import almacen

    almacen.guardar_persona("Íngrid", "Soporte", 1)
    ingrid, beto = (Navegador(calculadora.app, servicio, n) for n in ("ingrid ", "Beto"))
    _, sin_usar = servicio.acceso.crear_llave("Ingrid", "asesor", "x")
    ingrid.registrar(leida())
    r = jefa.http.post("/api/equipo/quitar", json={"nombre": "Íngrid"})
    assert r.json() == {"ok": True, "quitadas": 1, "llave_anulada": True}
    assert ingrid.get("/hoja/" + HOY).status_code == 401 and servicio.acceso.activar(sin_usar) is None
    assert beto.get("/hoja/" + HOY).status_code == 200 and len(jefa.hoja()) == 1
    jefa.http.post("/api/equipo/guardar", json={"nombre": "Íngrid", "rol": "Soporte", "turno": 1, "activa": True})
    assert ingrid.get("/hoja/" + HOY).status_code == 401
    jefa.http.post("/api/equipo/quitar", json={"nombre": "Íngrid"})


def prueba_quitar_del_equipo_no_deja_por_fuera_a_una_jefa_ni_lo_puede_hacer_un_asesor(calculadora, servicio, ana, jefa):
    assert ana.http.post("/api/equipo/quitar", json={"nombre": "Elena"}).status_code == 403
    assert jefa.http.post("/api/equipo/quitar", json={"nombre": "Elena"}).json()["llave_anulada"] is False
    assert jefa.get("/llaves").status_code == 200
    beto = Navegador(calculadora.app, servicio, "Beto")  # tiene llave, pero no está en el Equipo: por aquí no se le toca
    assert jefa.http.post("/api/equipo/quitar", json={"nombre": "Beto"}).json() == {"ok": True, "quitadas": 0, "llave_anulada": False}
    assert beto.get("/hoja/" + HOY).status_code == 200
    assert jefa.http.post("/api/equipo/quitar", json={"nombre": "Nadie Conocido"}).json() == {
        "ok": True,
        "quitadas": 0,
        "llave_anulada": False,
    }


def prueba_un_rol_inventado_no_entra_ni_falsea_el_registro(jefa, caplog):
    with caplog.at_level(logging.DEBUG):
        r = jefa.http.post("/api/equipo/guardar", json={"nombre": "Falsa", "rol": "x\n2026 [INFO] Acceso falso", "turno": 1})
    assert r.json() == {"error": "Ese rol no existe."} and "Acceso falso" not in caplog.text
    assert "Falsa" not in {p["nombre"] for p in jefa.http.get("/api/equipo").json()["personas"]}


@pytest.mark.parametrize("sitio", ["same-site", "cross-site"])
def prueba_un_post_nacido_en_otra_pagina_no_hace_nada(web, sitio):
    for ruta in ("/api/salir", "/api/actualizar-precios", "/api/retail"):
        assert web.post(ruta, json={}, headers={"Sec-Fetch-Site": sitio}).status_code == 403, ruta
    assert web.get("/api/equipo").status_code == 200  # la sesión sigue
    assert web.post("/api/salir", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def prueba_un_navegador_sin_activar_lo_dice_y_no_recibe_nada_mas(web):
    r = web.get("/api/ordenes/sesion", headers={"X-Ordenes": "1", "Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 200 and r.json() == {"activo": False} and "set-cookie" not in r.headers
