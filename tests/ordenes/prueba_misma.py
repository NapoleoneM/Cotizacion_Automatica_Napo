"""La misma orden en dos capturas que se solapan: no se suma dos veces, se completa, y un número ajeno no la borra."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, time
from decimal import Decimal

from conftest import HOY, leida

from core.ordenes.dominio.dudas import duda
from core.ordenes.dominio.misma import compatibles, confirmar, es_otra, juntar, numeros_repetidos, se_reconocen
from core.ordenes.dominio.modelos import CAMPOS, Alerta, Estado, Fila, Orden
from core.ordenes.dominio.validacion import Contexto

DIA = date(2026, 12, 15)
ENTERA = Orden(
    fecha=DIA, hora=time(16, 42, 33), numero="ORA-278001", cliente="Iñaki Peñaranda Güiza",
    bruto=Decimal(100000), descuento=Decimal(10000), subtotal=Decimal(90000), neto=Decimal(107100),
)  # fmt: skip
CORTADA = duda("fila_cortada", CAMPOS)


def fila(orden: Orden, *alertas: Alerta) -> Fila:
    return Fila(orden=orden, operador="Ana", alertas=alertas)


# ---------- dominio


def prueba_lo_que_falta_no_contradice_y_el_nombre_puede_verse_a_medias():
    pedazo = Orden(subtotal=Decimal(90000), neto=Decimal(107100))
    assert compatibles(ENTERA, pedazo) and compatibles(ENTERA, replace(ENTERA, cliente="iñaki peñaranda"))
    assert not compatibles(ENTERA, replace(pedazo, neto=Decimal(107101)))
    assert not compatibles(replace(ENTERA, moneda="COP"), replace(pedazo, moneda="USD"))


def prueba_la_reconoce_la_hora_o_un_valor_que_no_sea_cero():
    assert se_reconocen(ENTERA, Orden(hora=ENTERA.hora))
    assert se_reconocen(ENTERA, Orden(neto=ENTERA.neto))
    assert not se_reconocen(replace(ENTERA, descuento=Decimal(0)), Orden(descuento=Decimal(0)))
    assert not se_reconocen(ENTERA, Orden(fecha=DIA, cliente=ENTERA.cliente))


def prueba_es_otra_solo_si_la_hora_y_el_neto_dicen_otra_cosa():
    assert es_otra(ENTERA, replace(ENTERA, hora=time(9, 0), neto=Decimal(5)))
    assert not es_otra(ENTERA, replace(ENTERA, hora=time(9, 0)))  # un dato mal leído no la vuelve otra
    assert not es_otra(ENTERA, replace(ENTERA, hora=None, neto=Decimal(5)))  # sin la hora no se puede decir


def prueba_numeros_repetidos_en_la_captura():
    assert numeros_repetidos([ENTERA, replace(ENTERA, hora=None), Orden(), Orden(numero="ORA-278002")]) == {"ORA-278001"}
    assert numeros_repetidos([Orden(), Orden()]) == set()


def prueba_juntar_toma_solo_lo_que_falta_y_la_otra_lectura_despeja_las_dudas():
    abajo = fila(replace(ENTERA, neto=None), CORTADA)
    junta = juntar(abajo, fila(ENTERA), Contexto(DIA, Decimal(17100)))
    assert junta.orden == ENTERA and junta.alertas == () and junta.estado is Estado.PENDIENTE
    # Lo que la otra lectura no ve sigue en duda; lo que trae llega con sus propias dudas.
    pedazo = fila(Orden(subtotal=Decimal(90000), neto=Decimal(107100)), CORTADA)
    junta = juntar(abajo, pedazo, Contexto(DIA))
    assert junta.orden.neto == ENTERA.neto and {a.codigo for a in junta.alertas} == {"fila_cortada"}
    assert juntar(fila(ENTERA), fila(ENTERA), Contexto(DIA)) is None  # no agrega nada
    assert juntar(abajo, fila(replace(ENTERA, subtotal=Decimal(1))), Contexto(DIA)) is None  # se contradicen


def prueba_juntar_no_cambia_lo_que_escribio_una_persona():
    corregida = fila(replace(ENTERA, cliente="Iñaki Peñaranda", neto=None))
    junta = juntar(corregida, fila(replace(ENTERA, cliente="Iñaki")), Contexto(DIA))
    assert junta.orden.cliente == "Iñaki Peñaranda" and junta.orden.neto == ENTERA.neto


def prueba_confirmar_quita_las_dudas_despejadas_y_deja_la_revision():
    revisada = replace(fila(ENTERA, CORTADA), estado=Estado.REVISADO, revisado_por="Elena")
    firme = confirmar(revisada, fila(ENTERA))
    assert firme.alertas == () and firme.estado is Estado.REVISADO and firme.orden == ENTERA
    assert confirmar(revisada, fila(ENTERA, CORTADA)) is None  # la otra también duda: nada que despejar


def prueba_una_tilde_no_la_vuelve_otra_orden():
    assert compatibles(replace(ENTERA, cliente="Inaki Penaranda Guiza"), ENTERA)


def prueba_un_nombre_mas_largo_solo_completa_el_que_aun_esta_en_duda():
    leido = fila(replace(ENTERA, cliente="Iñaki Peñaranda"), duda("cortado", ("cliente",)))
    assert juntar(leido, fila(ENTERA), Contexto(DIA)).orden.cliente == ENTERA.cliente
    escrito = fila(replace(ENTERA, cliente="Iñaki Peñaranda"))  # sin duda: lo escribió o lo corrigió una persona
    assert juntar(escrito, fila(ENTERA), Contexto(DIA)) is None


def prueba_la_fila_juntada_avisa_una_sola_vez_que_estaba_cortada():
    abajo = fila(replace(ENTERA, neto=None), CORTADA)
    pedazo = fila(Orden(subtotal=Decimal(90000), neto=Decimal(107100)), CORTADA)
    [cortada] = [a for a in juntar(abajo, pedazo, Contexto(DIA)).alertas if a.codigo == "fila_cortada"]
    assert set(cortada.campos) == set(CAMPOS)


# ---------- registrar


def _pedazo(**cambios) -> dict:
    """Lo que queda de una fila cortada arriba: sin número, fecha, hora ni cliente."""
    valores = {"fecha": None, "hora": None, "cliente": None, "bruto": None, "descuento": None} | cambios
    return {**leida(None, **valores), "dudas": [{"codigo": "fila_cortada", "campos": list(CAMPOS)}]}


def prueba_al_bajar_la_pagina_el_pedazo_no_se_suma_otra_vez(ana):
    assert ana.registrar(leida()).json()["resultado"][0]["que"] == "nueva"
    assert ana.registrar(_pedazo()).json()["resultado"] == [{"que": "parecida", "dia": HOY}]
    assert [o["campos"]["neto"] for o in ana.hoja()] == ["107100"]


def prueba_la_fila_cortada_abajo_se_completa_con_la_captura_siguiente(ana):
    sin_neto = {**leida(neto=None), "dudas": [{"codigo": "fila_cortada", "campos": list(CAMPOS)}]}
    [primera] = ana.registrar(sin_neto).json()["resultado"]
    assert ana.registrar(leida()).json()["resultado"] == [{"que": "completada", "id": primera["id"]}]
    [o] = ana.hoja()
    assert o["campos"]["neto"] == "107100" and o["alertas"] == [] and o["version"] == 2


def prueba_al_subir_la_pagina_el_pedazo_recibe_su_numero(ana):
    [pedazo] = ana.registrar(_pedazo()).json()["resultado"]
    assert ana.registrar(leida()).json()["resultado"] == [{"que": "completada", "id": pedazo["id"]}]
    [o] = ana.hoja()
    assert o["campos"]["numero"] == "ORA-278001" and o["campos"]["cliente"] == "Iñaki Peñaranda Güiza"


def prueba_cada_fila_guardada_responde_por_una_sola_de_la_captura(ana):
    """Dos pedazos iguales en la misma captura son dos órdenes: el segundo no puede esconderse detrás del primero."""
    ana.registrar(leida(neto=None))
    assert [r["que"] for r in ana.registrar(_pedazo(), _pedazo()).json()["resultado"]] == ["completada", "nueva"]


def prueba_un_numero_mal_leido_que_ya_es_de_otra_orden_entra_sin_numero(ana):
    ana.registrar(leida())
    otra = leida(hora="09:15:00", cliente="Zoe Arango", bruto="900000", descuento="0", subtotal="900000", neto="900000")
    otra["impuestos"] = "0"
    [r] = ana.registrar(otra).json()["resultado"]
    assert r["que"] == "choque"
    nueva = next(o for o in ana.hoja() if o["id"] == r["id"])
    assert nueva["campos"]["numero"] is None and nueva["campos"]["neto"] == "900000"
    assert "Orden: el número leído ya es de otra orden; escribe el correcto" in [a["mensaje"] for a in nueva["alertas"]]
    assert ana.registrar(otra).json()["resultado"] == [{"que": "parecida", "dia": HOY}]  # pasarla otra vez no la duplica
    assert len(ana.hoja()) == 2


def prueba_dos_filas_con_el_mismo_numero_no_pasan_y_las_dos_avisan(ana, lector):
    una, otra = leida(), leida(hora="09:15:00", neto="900000")
    r = ana.registrar(una, otra)
    assert r.status_code == 409 and "mismo número" in r.json()["error"] and ana.hoja() == []
    validadas = ana.post("/validar", {"dia": HOY, "envio": str(uuid.uuid4()), "ordenes": [una, otra, leida("ORA-278002")]}).json()
    marcadas = [any(a["campos"] == ["numero"] and "otra fila" in a["mensaje"] for a in o["alertas"]) for o in validadas["ordenes"]]
    assert marcadas == [True, True, False]
    lector.respuesta = lector.con([una, otra])
    assert all(any("otra fila" in a["mensaje"] for a in o["alertas"]) for o in ana.leer().json()["ordenes"])


def prueba_lo_de_otro_dia_o_de_otra_persona_no_se_completa(equipo):
    sin_neto = leida(neto=None)
    equipo["ana"].registrar(sin_neto, dia="2026-12-14")
    assert equipo["ana"].registrar(leida()).json()["resultado"] == [{"que": "repetida", "dia": "2026-12-14"}]
    assert equipo["beto"].registrar(leida()).json()["resultado"] == [{"que": "repetida", "dia": None}]
    assert equipo["ana"].hoja("2026-12-14")[0]["campos"]["neto"] is None


def prueba_el_nombre_que_corrigio_una_persona_no_se_pisa_ni_pierde_la_revision(ana, jefa):
    con_ciudad = {**leida(cliente="Iñaki Peñaranda Güiza Medellín"), "dudas": [{"codigo": "cliente_largo", "campos": ["cliente"]}]}
    ana.registrar(con_ciudad)
    [o] = ana.hoja()
    o = ana.post(f"/{o['id']}/editar", {"campo": "cliente", "valor": "Iñaki Peñaranda Güiza", "version": o["version"]}).json()
    assert jefa.post(f"/{o['id']}/estado", {"version": o["version"], "revisado": True, "confirma": True}).status_code == 200
    assert ana.registrar(con_ciudad).json()["resultado"] == [{"que": "repetida", "dia": HOY}]
    [o] = ana.hoja()
    assert o["campos"]["cliente"] == "Iñaki Peñaranda Güiza" and o["revisado"] is True


def prueba_corregir_una_tilde_no_hace_que_el_pedazo_se_sume_otra_vez(ana):
    ana.registrar(leida(cliente="Iñaki Peñaranda Guiza"))
    [o] = ana.hoja()
    corregida = ana.post(f"/{o['id']}/editar", {"campo": "cliente", "valor": "Iñaki Peñaranda Güiza", "version": o["version"]})
    assert corregida.status_code == 200
    assert ana.registrar(_pedazo(cliente="Guiza")).json()["resultado"] == [{"que": "parecida", "dia": HOY}]
    assert [x["campos"]["neto"] for x in ana.hoja()] == ["107100"]
