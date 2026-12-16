import random
from dataclasses import replace
from datetime import date

import pytest
from capturas_sinteticas import VARIANTES_EFFI, Estilo, dibujar, dibujar_effi, en_dolares, inventar, variantes

from core.ordenes.dominio.modelos import CAMPOS
from core.ordenes.dominio.validacion import Contexto, validar
from core.ordenes.lectura.cajas import Caja, Vista
from core.ordenes.lectura.listado import _moneda_de_la_tienda, _ortografia, _separar_pegadas, leer_listado, lugares_por_leer

PLATA = ("Total bruto", "Descuento", "Subtotal", "Impuestos", "Total neto")
DIA = date(2026, 12, 15)


def captura(semilla, n=6, **estilo):
    azar = random.Random(semilla)
    return dibujar(inventar(n, azar, DIA), azar, Estilo(**estilo))


def cajas(hoja):
    return [Caja(*c) for c in hoja.cajas]


def vista(hoja, cajas_=None, *, lineas=True, sin_leer=()):
    ancho, alto = hoja.imagen.size
    return Vista(
        tuple(cajas(hoja) if cajas_ is None else cajas_),
        ancho,
        alto,
        tuple(hoja.lineas) if lineas else (),
        tuple(sin_leer),
    )


def callados(lectura, verdad):
    """Valores equivocados que nadie marcaría: lo único que esta lectura no puede permitirse."""
    por_numero = {v["numero"]: v for v in verdad}
    malos = []
    for leida in lectura.ordenes:
        # Sin número, se compara con la orden real que más se le parezca (la fila ya avisa que le falta).
        real = por_numero.get(leida.orden.numero) or max(
            verdad, key=lambda v: sum(getattr(leida.orden, c) == v[c] for c in ("cliente", "hora", "bruto", "neto"))
        )
        alertas = (*leida.dudas, *validar(leida.orden, Contexto(DIA, leida.impuestos)))
        marcados = {campo for a in alertas for campo in a.campos}
        for campo in CAMPOS:
            valor = getattr(leida.orden, campo)
            if valor is not None and valor != real[campo] and campo not in marcados:
                malos.append((leida.orden.numero, campo, valor, real[campo]))
    return malos


@pytest.mark.parametrize("nombre", list(variantes()))
def prueba_lee_todas_las_variantes_completas(nombre):
    for semilla in range(12):
        azar = random.Random(semilla)
        hoja = dibujar(inventar(azar.randint(1, 9), azar, DIA), azar, variantes()[nombre])
        lectura = leer_listado(vista(hoja))
        assert [{c: getattr(o.orden, c) for c in CAMPOS} for o in lectura.ordenes] == [{c: v[c] for c in CAMPOS} for v in hoja.ordenes]
        assert [o.impuestos for o in lectura.ordenes] == [v["impuestos"] for v in hoja.ordenes]
        assert not any(o.dudas for o in lectura.ordenes)


@pytest.mark.parametrize("lineas", [True, False])
def prueba_recortada_por_cualquier_lado_no_calla_errores(lineas):
    for semilla in range(400):
        azar = random.Random(semilla)
        corte = tuple(azar.choice((0, azar.randint(0, m))) for m in (600, 120, 700, 120))
        hoja = captura(semilla, azar.randint(1, 7), recorte=corte, rotulos=azar.random() < 0.6, ancla_abajo=azar.random() < 0.4)
        assert callados(leer_listado(vista(hoja, lineas=lineas)), hoja.ordenes) == [], (semilla, corte)


@pytest.mark.parametrize("lineas", [True, False])
def prueba_si_el_lector_pierde_trozos_no_calla_errores(lineas):
    for semilla in range(400):
        azar = random.Random(semilla)
        hoja = captura(semilla, azar.randint(1, 7), rotulos=azar.random() < 0.6, ancla_abajo=azar.random() < 0.4)
        quedan, perdidas = [], []
        for c in cajas(hoja):
            (quedan if azar.random() > 0.08 else perdidas).append(c)
        lectura = leer_listado(vista(hoja, quedan, lineas=lineas, sin_leer=perdidas))
        assert callados(lectura, hoja.ordenes) == [], semilla


def prueba_si_se_pierde_el_numero_la_fila_queda_sin_numero_y_no_se_mezcla():
    for semilla in range(60):
        hoja = captura(semilla, 5)
        perdido = hoja.ordenes[semilla % 5]["numero"]
        lectura = leer_listado(vista(hoja, [c for c in cajas(hoja) if c.texto != perdido]))
        assert [o.orden.numero for o in lectura.ordenes] == [None if v["numero"] == perdido else v["numero"] for v in hoja.ordenes]
        assert [o.orden.cliente for o in lectura.ordenes] == [v["cliente"] for v in hoja.ordenes]


def prueba_sin_lineas_y_con_la_orden_abajo_todas_las_filas_avisan():
    """Si la orden no abre su fila y no hay líneas, no hay cómo saber dónde empieza cada una."""
    lectura = leer_listado(vista(captura(1, ancla_abajo=True), lineas=False))
    assert all("fila_insegura" in {d.codigo for d in o.dudas} for o in lectura.ordenes)
    assert any("dónde empieza" in a for a in lectura.avisos)


def prueba_una_orden_ilegible_no_desaparece():
    hoja = captura(3)
    sucias = [Caja(c.texto.replace("ORA-2", "ORA-B"), c.x0, c.y0, c.x1, c.y1) for c in cajas(hoja)]
    lectura = leer_listado(vista(hoja, sucias))
    assert len(lectura.ordenes) == len(hoja.ordenes)
    assert all(o.orden.numero is None for o in lectura.ordenes)


def prueba_poca_confianza_y_numero_lejano_avisan():
    hoja = captura(5)
    numero = hoja.ordenes[2]["numero"]
    dudosas = []
    for c in cajas(hoja):
        if c.texto == numero:
            c = Caja("ORA-9" + numero[5:], c.x0, c.y0, c.x1, c.y1)
        elif c.texto == hoja.ordenes[0]["cliente"]:
            c = Caja(c.texto, c.x0, c.y0, c.x1, c.y1, 0.6)
        dudosas.append(c)
    lectura = leer_listado(vista(hoja, dudosas))
    assert "numero_lejano" in {d.codigo for d in lectura.ordenes[2].dudas}
    assert ("dudoso", ("cliente",)) in {(d.codigo, d.campos) for d in lectura.ordenes[0].dudas}


def prueba_captura_sin_ordenes_lo_dice():
    for vacia in ([], [Caja("Calculadora", 0, 0, 90, 20)], [Caja("   ", 0, 0, 9, 9)]):
        lectura = leer_listado(Vista(tuple(vacia), 100, 100))
        assert lectura.ordenes == () and lectura.avisos


def prueba_el_lugar_de_cada_dato_queda_para_resaltarlo():
    hoja = captura(8)
    for leida in leer_listado(vista(hoja)).ordenes:
        assert set(CAMPOS) <= set(leida.lugares)


def _con(condicion, **estilo):
    """La primera captura de una sola orden que cumpla la condición."""
    return next(h for s in range(500) if condicion((h := captura(s, 1, **estilo)).ordenes[0]))


def prueba_cinco_valores_sin_rotulo_cuadran_mal_y_avisan():
    """Sin descuento ni impuestos, perder el «0,00» del descuento deja cinco valores que también cuadran, corridos."""
    hoja = _con(lambda v: v["descuento"] == 0 and v["impuestos"] == 0, rotulos=False)
    quedan = cajas(hoja)
    quedan.remove(next(c for c in quedan if c.texto == "$ 0,00"))
    leida = leer_listado(vista(hoja, quedan)).ordenes[0]
    assert leida.orden.descuento == hoja.ordenes[0]["bruto"]  # el valor corrido: justo lo que nadie debe creer
    assert {"bruto", "descuento", "subtotal", "neto"} <= {c for d in leida.dudas for c in d.campos}


def prueba_la_fecha_de_entrega_no_reemplaza_a_la_de_creacion():
    hoja = captura(4, 1)
    leida = leer_listado(vista(hoja, [c for c in cajas(hoja) if not c.texto.startswith("Creación")])).ordenes[0]
    assert (leida.orden.fecha, leida.orden.hora) == (None, None)


def prueba_una_fila_que_llega_al_borde_avisa():
    completa = leer_listado(vista(captura(6, 3)))
    assert not any(o.dudas for o in completa.ordenes)
    abajo = leer_listado(vista(captura(6, 3, recorte=(0, 0, 0, 125))))
    arriba = leer_listado(vista(captura(6, 3, recorte=(0, 135, 0, 0))))
    assert [["fila_cortada" in {d.codigo for d in o.dudas} for o in x.ordenes] for x in (abajo, arriba)] == [
        [False, False, True],
        [True, False, False],
    ]


def prueba_una_direccion_suelta_no_pasa_por_cliente():
    hoja = captura(2, 1)
    orden = hoja.ordenes[0]
    direccion = next(c for c in cajas(hoja) if c.texto.startswith("Calle"))
    ajenas = [c for c in cajas(hoja) if not (abs(c.x0 - direccion.x0) < 5 and c.y0 > 100 and c.texto != "Cliente")]
    ajenas = [c for c in ajenas if c.texto != orden["cliente"]]
    ajenas.append(Caja("Manzana 3 casa 14", direccion.x0, direccion.y0, direccion.x1, direccion.y1))
    leida = leer_listado(vista(hoja, ajenas)).ordenes[0]
    assert "cliente" in {c for d in leida.dudas for c in d.campos}


def effi(semilla, n=1, **opciones):
    azar = random.Random(semilla)
    return dibujar_effi(inventar(n, azar, DIA), azar, **opciones)


@pytest.mark.parametrize("nombre", list(VARIANTES_EFFI))
def prueba_lee_la_forma_real_de_effi(nombre):
    for semilla in range(60):
        n = 1 + semilla % 4
        hoja = effi(semilla, n, **VARIANTES_EFFI[nombre])
        lectura = leer_listado(vista(hoja, lineas=VARIANTES_EFFI[nombre].get("lineas", True)))
        assert [{c: getattr(o.orden, c) for c in CAMPOS} for o in lectura.ordenes] == [{c: v[c] for c in CAMPOS} for v in hoja.ordenes], (
            semilla
        )
        assert not any(o.dudas for o in lectura.ordenes), semilla  # sin descuento EFFI no lo muestra, y eso no es una duda


def prueba_forma_real_recortada_o_con_trozos_perdidos_no_calla_errores():
    for semilla in range(600):
        azar = random.Random(semilla)
        hoja = effi(semilla, azar.randint(1, 4), encabezado=azar.random() < 0.3, partida=azar.random() < 0.7)
        ancho, alto = hoja.imagen.size
        arriba, abajo = (azar.choice((0, 0, azar.randint(0, 90))) for _ in range(2))
        quedan, perdidas = [], []
        for c in cajas(hoja):
            if c.y1 <= arriba + 5 or c.y0 >= alto - abajo - 5:
                continue
            c = Caja(c.texto, c.x0, max(c.y0, arriba) - arriba, c.x1, min(c.y1, alto - abajo) - arriba)
            (quedan if azar.random() > 0.05 else perdidas).append(c)
        rayas = tuple(y - arriba for y in hoja.lineas if arriba < y < alto - abajo) if azar.random() < 0.6 else ()
        lectura = leer_listado(Vista(tuple(quedan), ancho, alto - arriba - abajo, rayas, tuple(perdidas)))
        assert callados(lectura, hoja.ordenes) == [], (semilla, arriba, abajo)


def prueba_sin_descuento_solo_avisa_si_pudo_quedar_algo_por_fuera():
    """El operador confirmó (2026-12-15) que EFFI no muestra Bruto ni Descuento cuando no hay descuento."""
    vistas = 0
    for semilla in range(40):
        hoja = effi(semilla, 1)
        orden = hoja.ordenes[0]
        if orden["descuento"]:
            continue
        vistas += 1
        entera = leer_listado(vista(hoja)).ordenes[0]
        assert (entera.orden.bruto, entera.orden.descuento, entera.dudas) == (orden["subtotal"], 0, ())
        # Con un renglón encima del subtotal, la fila no empieza ahí.
        encima = Caja("Nota interna", 500, -14, 640, -2)
        abajo = [Caja(c.texto, c.x0, c.y0 + 20, c.x1, c.y1 + 20) for c in (*cajas(hoja), encima)]
        ancho, alto = hoja.imagen.size
        leida = leer_listado(Vista(tuple(abajo), ancho, alto + 20, (1.0,), ())).ordenes[0]
        assert "descuento" in {c for d in leida.dudas for c in d.campos}, semilla
        # Y si la fila se corta abajo, avisa completa.
        corta = leer_listado(Vista(tuple(c for c in cajas(hoja) if c.y1 < alto - 30), ancho, alto - 30, (), ())).ordenes
        assert all("descuento" in {c for d in o.dudas for c in d.campos} for o in corta if o.orden.descuento is not None), semilla
    assert vistas > 8


def _con_descuento():
    return next(h for h in (effi(s, 1) for s in range(200)) if h.ordenes[0]["descuento"] and h.ordenes[0]["bruto"] % 1)


@pytest.mark.parametrize("quita", [2, 3, 1])  # «567,89» → «567,», «567» y «567,8»
def prueba_si_el_borde_se_come_los_centavos_la_cuenta_los_da(quita):
    """Visto en una captura real: se leen los pesos del bruto y la coma queda en el borde (operador, 2026-12-15)."""
    hoja = _con_descuento()
    orden, (ancho, alto) = hoja.ordenes[0], hoja.imagen.size

    def cortada(rotulo, texto=None):
        return [Caja(texto or c.texto[:-quita], c.x0, c.y0, ancho - 0.4, c.y1) if c.texto.startswith(rotulo) else c for c in cajas(hoja)]

    for rotulo, campo in (("Total bruto", "bruto"), ("Subtotal", "subtotal"), ("Total neto", "neto")):
        leida = leer_listado(Vista(tuple(cortada(rotulo)), ancho, alto, tuple(hoja.lineas), ())).ordenes[0]
        if orden[campo] % 1:
            assert (getattr(leida.orden, campo), leida.dudas) == (orden[campo], ()), campo
    # Si lo que se ve no coincide con la cuenta, no se completa nada: vacío y con alerta.
    for otro in ("Total bruto: $ 1", "Total bruto: $ 99.999.999", f"Total bruto: $ {int(orden['bruto']) + 1}"):
        leida = leer_listado(Vista(tuple(cortada("Total bruto", otro)), ancho, alto, tuple(hoja.lineas), ())).ordenes[0]
        assert leida.orden.bruto is None and "cortado" in {d.codigo for d in leida.dudas}


@pytest.mark.parametrize(("blanco", "avisa"), [(2, True), (10, True), (30, False)])
def prueba_un_valor_pegado_al_borde_avisa_si_la_cuenta_no_lo_confirma(blanco, avisa):
    """«4.501» puede ser el comienzo de «4.501.771»: sin espacio a la derecha y sin cuenta que lo respalde, se avisa."""
    hoja = effi(4, 1)
    (ancho, alto), orden = hoja.imagen.size, hoja.ordenes[0]
    solo = [c for c in cajas(hoja) if not c.texto.startswith(PLATA)]
    neto = next(c for c in cajas(hoja) if c.texto.startswith("Total neto"))
    solo.append(Caja("Total neto: $ 4.501", neto.x0, neto.y0, ancho - blanco, neto.y1))
    leida = leer_listado(Vista(tuple(solo), ancho, alto, tuple(hoja.lineas), ())).ordenes[0]
    assert ("borde" in {d.codigo for d in leida.dudas}) is avisa
    # Pegados al borde, pero la cuenta cuadra: se aceptan sin molestar.
    pegadas = [Caja(c.texto, c.x0, c.y0, ancho - 4, c.y1) if c.texto.startswith("Total neto") else c for c in cajas(hoja)]
    leida = leer_listado(Vista(tuple(pegadas), ancho, alto, tuple(hoja.lineas), ())).ordenes[0]
    assert leida.orden.neto == orden["neto"] and not leida.dudas


@pytest.mark.parametrize("lineas", [True, False])
def prueba_una_primera_fila_sin_su_numero_no_desaparece(lineas):
    """El recorte le quitó el renglón de arriba, donde va el número: la fila entra igual, con alerta. Si no le quedó ni la
    hora ni un valor, no hay con qué reconocerla ni qué sumar: no se ofrece, y se avisa."""
    con_algo = 0
    for semilla in range(30):
        hoja = effi(semilla, 3)
        ancho, alto = hoja.imagen.size
        corte = 30
        quedan = [Caja(c.texto, c.x0, c.y0 - corte, c.x1, c.y1 - corte) for c in cajas(hoja) if c.y0 >= corte]
        rayas = tuple(y - corte for y in hoja.lineas if y > corte) if lineas else ()
        lectura = leer_listado(Vista(tuple(quedan), ancho, alto - corte, rayas, ()))
        ordenes = lectura.ordenes
        if len(ordenes) == 3:
            assert ordenes[0].orden.numero is None and ordenes[0].dudas, semilla
            con_algo += 1
        else:
            assert len(ordenes) == 2 and any("tan cortada" in a for a in lectura.avisos), semilla
        assert [o.orden.numero for o in ordenes[-2:]] == [v["numero"] for v in hoja.ordenes[1:]]
    assert con_algo >= 5  # 6 de 30: a las demás el corte les dejó el neto pegado al borde


def prueba_el_texto_de_la_pagina_por_encima_no_es_una_fila():
    hoja = effi(2, 2)
    ancho, alto = hoja.imagen.size
    baja = [Caja(c.texto, c.x0, c.y0 + 60, c.x1, c.y1 + 60) for c in cajas(hoja)]
    arriba = [Caja("Órdenes de venta", 20, 5, 180, 22), Caja("Buscar", 400, 5, 460, 22)]
    assert len(leer_listado(Vista((*arriba, *baja), ancho, alto + 60, (), ())).ordenes) == 2


@pytest.mark.parametrize(
    ("leido", "avisa"),
    [
        ("Wm. McIlroy", True),
        ("María Illán", True),
        ("ViIla Ríos", True),
        ("MARlA VILLA", False),
        ("Óscar lván", False),
        ("Sarah McIntyre", True),
        ("Sarah Mclntyre", True),
        ("AI Solutions SAS", True),
        ("TecnoIdeas SAS", True),
        ("AI SOLUTIONS", False),
        ("MigueI Ríos", False),
        ("Distribuciones EI Ñandú", False),
    ],
)
def prueba_una_i_junto_a_una_ele_se_avisa(leido, avisa):
    hoja = effi(4, 1)
    partes = [c for c in cajas(hoja) if c.texto in hoja.ordenes[0]["cliente"] and len(c.texto) > 4]
    quedan = [c for c in cajas(hoja) if c not in partes[1:]]
    quedan = [Caja(leido, c.x0, c.y0, c.x1, c.y1) if c == partes[0] else c for c in quedan]
    assert ("cliente_letras" in {d.codigo for d in leer_listado(vista(hoja, quedan)).ordenes[0].dudas}) is avisa


def prueba_un_renglon_de_totales_perdido_no_se_toma_por_cero():
    """Si el descuento existe y el lector no lo ve ni como mancha, el hueco entre renglones lo delata."""
    for semilla in range(80):
        hoja = effi(semilla, 1)
        if not hoja.ordenes[0]["descuento"]:
            continue
        for campo, rotulo in (("descuento", "Descuento"), ("bruto", "Total bruto")):
            leida = leer_listado(vista(hoja, [c for c in cajas(hoja) if not c.texto.startswith(rotulo)])).ordenes[0]
            assert getattr(leida.orden, campo) is None


def prueba_dos_lecturas_distintas_avisan_y_no_corrigen():
    hoja = effi(3, 2)
    bueno = hoja.ordenes[1]

    def otra(trozos):
        return [c.texto.replace(bueno["numero"], bueno["numero"][:-1] + "0").replace(f"{DIA:%m-%d}", "12-16") for c in trozos]

    assert bueno["numero"][-1] != "0"
    lectura = leer_listado(vista(hoja), otra)
    assert lectura.ordenes[1].orden.numero == bueno["numero"]
    assert {("dos_lecturas", ("numero",)), ("dos_lecturas", ("fecha",))} <= {(d.codigo, d.campos) for d in lectura.ordenes[1].dudas}
    iguales = leer_listado(vista(hoja), lambda trozos: [c.texto for c in trozos])
    assert not any(d.codigo == "dos_lecturas" for o in iguales.ordenes for d in o.dudas)


@pytest.mark.parametrize(
    ("leido", "queda"),
    [
        ("Óscar lván Ríos", "Óscar Iván Ríos"), ("MARlA DEL PlLAR MUÑOZ", "MARIA DEL PILAR MUÑOZ"), ("MigueI ViIla", "Miguel Villa"),
        ("Distribuciones EI Ñandú", "Distribuciones El Ñandú"), ("Gūiza", "Güiza"), ("Llanos Iriarte", "Llanos Iriarte"),
        ("Juan Pablo II", "Juan Pablo II"), ("luz elena", "luz elena"), ("INVERSIONES AI SAS", "INVERSIONES AI SAS"),
        ("Sarah McIntyre", "Sarah McIntyre"), ("Sarah Mclntyre", "Sarah McIntyre"), ("William Mcllroy", "William McIlroy"),
    ],
)  # fmt: skip
def prueba_la_i_y_la_ele_se_resuelven_por_la_palabra(leido, queda):
    assert _ortografia(leido) == queda


def prueba_letras_y_signos_raros_en_el_nombre_avisan():
    for nombre, raro in (
        ("Ana Łucia", True),
        ("Pe§aranda", True),
        ("Mar1a Ruiz", True),
        ("O'Neill & Cía. S.A.S.", False),
        ("@omercial Andina", True),
        ("Ana &imena", True),
        ("Müller", False),
    ):
        hoja = effi(4, 1)
        cambiadas = [
            Caja(nombre, c.x0, c.y0, c.x1, c.y1) if c.texto in hoja.ordenes[0]["cliente"] and len(c.texto) > 4 else c for c in cajas(hoja)
        ]
        codigos = {d.codigo for d in leer_listado(vista(hoja, cambiadas)).ordenes[0].dudas}
        assert bool(codigos & {"cliente_raro", "cliente_mezclado"}) is raro, nombre


@pytest.mark.parametrize(
    ("debajo", "cierra"),
    [
        ("CC:", True), ("cc", True), ("C.C.", True), ("NIT:", True), ("DIE:", True), ("DlE", True), ("PEP:", True), ("TI:", True),
        ("DIE AB12345", True), ("CCI10203040", True), ("TI", False), ("Tel:", False), ("Oc", False), ("SAS", False),
    ],
)  # fmt: skip
def prueba_el_rotulo_del_documento_sin_numero_tambien_cierra_el_nombre(debajo, cierra):
    hoja = effi(4, 1)
    nombre = hoja.ordenes[0]["cliente"]
    quedan = [Caja(debajo, c.x0, c.y0, c.x1, c.y1) if c.texto.startswith("CC ") else c for c in cajas(hoja)]
    leida = leer_listado(vista(hoja, quedan)).ordenes[0]
    assert ("cliente_solo" in {d.codigo for d in leida.dudas}) is not cierra
    if cierra or debajo == "Tel:":
        assert leida.orden.cliente == nombre  # «CC» no se pega al nombre


def prueba_no_se_leen_las_columnas_que_sobran():
    hoja = captura(2, 4)
    lugares, leidas = cajas(hoja), []
    while siguientes := lugares_por_leer(lugares, leidas):
        leidas += siguientes
    textos = {c.texto for c in leidas}
    assert not textos & {"Vigente"} and "PRINCIPAL" in textos  # la de ubicaciones trae la tienda, que dice la moneda
    assert {v["numero"] for v in hoja.ordenes} | {v["cliente"] for v in hoja.ordenes} <= textos
    sin_titulos = list(cajas(effi(2, 2)))
    leidas = []
    while siguientes := lugares_por_leer(sin_titulos, leidas):
        leidas += siguientes
    assert len(leidas) == len(sin_titulos)


def prueba_la_casilla_de_la_izquierda_no_es_un_dato_perdido():
    hoja = effi(5, 1)
    casilla = Caja("", 20, 12, 36, 28, 0.0)
    en_medio = Caja("", 900, 12, 960, 28, 0.0)
    assert "sin_leer" not in {d.codigo for d in leer_listado(vista(hoja, sin_leer=[casilla])).ordenes[0].dudas}
    assert "sin_leer" in {d.codigo for d in leer_listado(vista(hoja, sin_leer=[en_medio])).ordenes[0].dudas}


def prueba_la_tienda_dice_la_moneda_de_cada_orden():
    """«Joyas USA» vende en dólares y «Joyas Colombia» en pesos (visto en las capturas reales). Va por orden, no por captura."""
    for semilla in range(20):
        azar = random.Random(semilla)
        filas = en_dolares(inventar(3, azar, DIA), {1})
        filas = en_dolares(filas, {2}, None)
        hoja = dibujar_effi(filas, azar, lineas=semilla % 2 == 0)
        ordenes = leer_listado(vista(hoja, lineas=semilla % 2 == 0)).ordenes
        assert [o.orden.moneda for o in ordenes] == ["COP", "USD", None], semilla
        assert [o.orden.neto for o in ordenes] == [f["neto"] for f in filas]


@pytest.mark.parametrize(
    ("renglones", "moneda"),
    [
        (["Joyas USA"], "USD"), (["Joyas Colombia"], "COP"), (["Joyas US"], "USD"), (["JOYAS EEUU"], "USD"),
        (["Shopify US", "Joyas Colombia"], "COP"), (["Bogotá Colombia", "Joyas USA"], "USD"),  # manda la que dice «Joyas»
        (["Bogotá Colombia"], None), (["Envío US"], None), (["Joyas USA", "Joyas Colombia"], None), (["Mostrador"], None), ([], None),
        (["USA Principal"], None), (["Causa"], None), (["Colombiana"], None),
    ],
)  # fmt: skip
def prueba_que_renglon_dice_la_tienda(renglones, moneda):
    cajas_ = [Caja(t, 220, 20 * i, 300, 20 * i + 15) for i, t in enumerate(["Principal 424", *renglones])]
    assert _moneda_de_la_tienda(cajas_) == moneda


def prueba_un_usa_en_otra_columna_no_dice_la_moneda():
    """La ciudad de entrega, la del cliente o su nombre no dicen en qué moneda está la orden. Aquí la tienda no se ve."""
    hoja = effi(4, 1)
    otras = {"Cartagena de": "Miami USA", "Medellín": "Joyas USA", "Joyas Colombia": "Sin facturar"}
    cambiadas = [Caja(otras.get(c.texto, c.texto), c.x0, c.y0, c.x1, c.y1) for c in cajas(hoja)]
    assert leer_listado(vista(hoja, cambiadas)).ordenes[0].orden.moneda is None


def prueba_numeros_en_el_nombre_avisan():
    """Visto con el motor real: la caja del nombre se monta sobre la del número y trae su último dígito."""
    hoja = effi(4, 1)
    ancla = next(c for c in cajas(hoja) if c.texto.startswith("ORA-"))
    primero = next(c for c in cajas(hoja) if c.texto in hoja.ordenes[0]["cliente"] and len(c.texto) > 4)

    def con(texto, x0):
        quedan = [Caja(texto, x0, c.y0, c.x1, c.y1) if c == primero else c for c in cajas(hoja)]
        return {d.codigo for d in leer_listado(vista(hoja, quedan)).ordenes[0].dudas}

    assert "cliente_mezclado" in con("4 Lucía Ocampo", primero.x0)
    assert "cliente_mezclado" in con("Lucía Ocampo", ancla.x1 - 10)  # encima del número, aunque el dígito se lea como letra
    assert not con("Lucía Ocampo", primero.x0)


def _pegar(hoja, columnas):
    """Las cajas de dos columnas vecinas, en un mismo renglón, salen como una sola: así las entrega el motor a veces."""
    quedan = cajas(hoja)
    for izquierda, derecha in columnas:
        for una in [c for c in quedan if abs(c.x0 - izquierda) < 2]:
            otra = next((c for c in quedan if abs(c.x0 - derecha) < 2 and abs(c.y0 - una.y0) < 6), None)
            if otra:
                quedan = [c for c in quedan if c is not una and c is not otra]
                quedan.append(Caja(f"{una.texto} {otra.texto}", una.x0, min(una.y0, otra.y0), otra.x1, max(una.y1, otra.y1)))
    return quedan


@pytest.mark.parametrize("letra", [13, 15, 17, 20])
@pytest.mark.parametrize("pegadas", [("numero", "cliente"), ("fecha", "tienda")], ids="-".join)
def prueba_dos_columnas_pegadas_por_el_motor_se_separan(pegadas, letra):
    """Con las columnas cerca, el motor entrega «ORA-275405 Wilmer Andrés» en una sola caja y se perdía el cliente."""
    comienzo = {"numero": "ORA-", "cliente": "CC ", "fecha": "Creación", "tienda": "Principal"}
    for semilla in range(80):
        hoja = effi(semilla, 1 + semilla % 3, letra=letra)
        lados = [min(c.x0 for c in cajas(hoja) if c.texto.startswith(comienzo[cual])) for cual in pegadas]
        juntas = _pegar(hoja, [lados])
        assert len(juntas) < len(hoja.cajas)
        lectura = leer_listado(vista(hoja, juntas))
        leidas = [{c: getattr(o.orden, c) for c in CAMPOS} for o in lectura.ordenes]
        assert leidas == [{c: v[c] for c in CAMPOS} for v in hoja.ordenes], semilla
        assert {o.orden.moneda for o in lectura.ordenes} == {"COP"}, semilla


def prueba_un_nombre_normal_no_se_parte():
    """Lo que no está pegado a nada sale igual que entró."""
    for semilla in range(60):
        originales = cajas(effi(semilla, 1 + semilla % 4))
        assert _separar_pegadas(originales) == originales, semilla


def prueba_un_trozo_del_nombre_que_queda_suelto_avisa():
    """Si algo del nombre cae entre el número y el cliente, se dice: un nombre incompleto se ve igual a uno bueno."""
    for semilla in range(20):
        hoja = effi(semilla, 2)
        numero = next(c for c in cajas(hoja) if c.texto == hoja.ordenes[0]["numero"])
        suelto = Caja("María", numero.x1 - 34, numero.y0, numero.x1 + 1, numero.y1)
        una, otra = leer_listado(vista(hoja, [*cajas(hoja), suelto])).ordenes
        assert "cliente_partido" in {d.codigo for d in una.dudas} and not otra.dudas, semilla


def prueba_solo_se_parte_dentro_de_la_tabla_y_por_una_columna_de_verdad():
    """El texto de encima de la tabla no se toca, y un texto aislado no es una columna."""
    tabla = [Caja("ORA-275405", 420, 100, 520, 115), Caja("CC 84372478", 530, 120, 620, 135), Caja("Tel: 3029451115", 530, 140, 640, 155)]
    arriba = Caja("Filtrar las órdenes por Cliente", 350, 20, 590, 35)
    pegada = replace(arriba, y0=160, y1=175)
    assert _separar_pegadas([arriba, *tabla]) == [arriba, *tabla]
    assert [c.texto for c in _separar_pegadas([*tabla, pegada])][-2:] == ["Filtrar las órdenes por", "Cliente"]
    assert _separar_pegadas([*tabla[:2], pegada]) == [*tabla[:2], pegada]


def prueba_sin_lineas_y_sin_la_columna_de_fechas_los_totales_dicen_donde_empieza_la_fila():
    """Recortada por la izquierda: cada número va en el primer renglón, al lado del primero de los totales."""
    for semilla in range(20):
        hoja = effi(semilla, 3, lineas=False)
        sin_fecha = [c for c in cajas(hoja) if c.x0 > 200]
        ordenes = leer_listado(vista(hoja, sin_fecha, lineas=False)).ordenes
        assert [(o.orden.numero, o.orden.cliente, o.orden.neto) for o in ordenes] == [
            (v["numero"], v["cliente"], v["neto"]) for v in hoja.ordenes
        ]
        assert not any(d.codigo == "fila_insegura" for o in ordenes for d in o.dudas), semilla


def prueba_la_fecha_se_encuentra_aunque_su_titulo_sea_otro():
    for semilla in range(10):
        hoja = effi(semilla, 2, encabezado=True)
        otras = [Caja("Registro", c.x0, c.y0, c.x1, c.y1) if c.texto == "Fechas" else c for c in cajas(hoja)]
        ordenes = leer_listado(vista(hoja, otras)).ordenes
        assert [(o.orden.fecha, o.orden.hora) for o in ordenes] == [(v["fecha"], v["hora"]) for v in hoja.ordenes], semilla


def prueba_un_nombre_sin_nada_debajo_avisa():
    """Si no se ve el documento no se sabe si el nombre está completo: podría seguir en otro renglón."""
    hoja = effi(4, 2)
    debajo = ("CC ", "Tel: ", "Medellín")
    una, otra = leer_listado(vista(hoja, [c for c in cajas(hoja) if not (c.texto.startswith(debajo) and c.y0 < hoja.lineas[1])])).ordenes
    assert una.orden.cliente == hoja.ordenes[0]["cliente"]
    assert ["cliente_solo" in {d.codigo for d in o.dudas} for o in (una, otra)] == [True, False]


def prueba_sin_linea_de_cierre_y_sin_el_neto_la_ultima_fila_esta_cortada():
    """El recorte cae justo debajo de un renglón: nada toca el borde, y solo la falta del neto dice que la fila sigue."""
    for semilla in range(20):
        hoja = effi(semilla, 2)
        neto = max((c for c in cajas(hoja) if c.texto.startswith("Total neto")), key=lambda c: c.y0)
        quedan = [c for c in cajas(hoja) if c.y1 < neto.y0 + 2]
        cortada = Vista(tuple(quedan), hoja.imagen.size[0], round(neto.y0 + 8), tuple(y for y in hoja.lineas if y < neto.y0), ())
        una, otra = leer_listado(cortada).ordenes
        assert ["fila_cortada" in {d.codigo for d in o.dudas} for o in (una, otra)] == [False, True], semilla


def _sin_descuento_ni_impuestos(n: int = 1):
    """Una captura cuya primera orden no tiene descuento ni impuestos: EFFI muestra solo el subtotal y el neto."""
    return next(h for h in (effi(s, n) for s in range(200)) if not h.ordenes[0]["descuento"] and not h.ordenes[0]["impuestos"])


def _de_la_primera(hoja, rotulos: tuple[str, ...]) -> list[Caja]:
    return [c for c in cajas(hoja) if c.texto.startswith(rotulos) and c.y0 < hoja.lineas[1]]


def prueba_un_signo_pesos_leido_como_cinco_avisa_aunque_cuadre():
    """«$ 2.208.131» leído «52.208.131» en el subtotal y en el neto: la cuenta cuadra; solo la falta del signo lo delata."""
    hoja = _sin_descuento_ni_impuestos(2)
    malas = {c: Caja(c.texto.replace("$ ", "5"), c.x0, c.y0, c.x1, c.y1) for c in _de_la_primera(hoja, ("Subtotal", "Total neto"))}
    leida = leer_listado(vista(hoja, [malas.get(c, c) for c in cajas(hoja)])).ordenes[0]
    assert leida.orden.neto == leida.orden.subtotal > hoja.ordenes[0]["neto"]
    assert {("sin_signo", ("subtotal",)), ("sin_signo", ("neto",))} <= {(d.codigo, d.campos) for d in leida.dudas}
    assert not any(d.codigo == "sin_signo" for o in leer_listado(vista(hoja)).ordenes for d in o.dudas)


def prueba_si_ningun_valor_trae_signo_no_se_avisa():
    hoja = _sin_descuento_ni_impuestos(2)
    sin = [Caja(c.texto.replace("$ ", ""), c.x0, c.y0, c.x1, c.y1) for c in cajas(hoja)]
    assert not any(d.codigo == "sin_signo" for o in leer_listado(vista(hoja, sin)).ordenes for d in o.dudas)


def prueba_sin_descuento_ni_impuestos_el_neto_se_lee_dos_veces():
    """Ahí la única cuenta es subtotal = neto, y un error igual en los dos pasaría: la segunda lectura lo delata."""

    def otra(trozos):
        return [c.texto[:-1] + "7" if c.texto.startswith("Total neto") and not c.texto.endswith("7") else c.texto for c in trozos]

    hoja = _sin_descuento_ni_impuestos()
    assert ("dos_lecturas", ("neto",)) in {(d.codigo, d.campos) for d in leer_listado(vista(hoja), otra).ordenes[0].dudas}
    assert not leer_listado(vista(hoja), lambda trozos: [c.texto for c in trozos]).ordenes[0].dudas
    assert "neto" not in leer_listado(vista(_con_descuento())).ordenes[0].trozos  # con descuento, la cuenta basta


def prueba_un_cero_decimal_visible_cuenta_como_decimal():
    """«7.048.641,0» pegado al borde no es el comienzo de 7.048.641,60: se ve un decimal, y es 0, no 6."""
    hoja = next(h for h in (effi(s, 1) for s in range(200)) if int(h.ordenes[0]["neto"] * 10) % 10)  # el primer decimal no es 0
    (ancho, alto), neto = hoja.imagen.size, hoja.ordenes[0]["neto"]
    entero, decimal = f"{int(neto):,}".replace(",", "."), str(neto)[-2]
    for visible, queda in ((f"{entero},{decimal}", neto), (f"{entero},0", None)):
        neto_caja = next(c for c in cajas(hoja) if c.texto.startswith("Total neto"))
        pegada = Caja(f"Total neto: $ {visible}", neto_caja.x0, neto_caja.y0, ancho - 1, neto_caja.y1)
        pegadas = [pegada if c == neto_caja else c for c in cajas(hoja)]
        leida = leer_listado(Vista(tuple(pegadas), ancho, alto, tuple(hoja.lineas), ())).ordenes[0]
        assert leida.orden.neto == queda, visible
        assert ("cortado" in {d.codigo for d in leida.dudas}) is (queda is None)


def prueba_un_pedazo_sin_numero_no_toma_la_ciudad_por_cliente():
    """Cortada arriba, en la celda del cliente queda la ciudad: el nombre queda vacío, con la alerta de la fila cortada."""
    hoja = next(h for h in (effi(s, 2) for s in range(200)) if h.ordenes[0]["descuento"] and h.ordenes[0]["neto"])
    ancho, alto = hoja.imagen.size
    corte = next(c.y1 for c in cajas(hoja) if c.texto.startswith("Tel:")) + 1
    quedan = [Caja(c.texto, c.x0, c.y0 - corte, c.x1, c.y1 - corte) for c in cajas(hoja) if c.y0 >= corte]
    lectura = leer_listado(Vista(tuple(quedan), ancho, alto - corte, tuple(y - corte for y in hoja.lineas if y > corte), ()))
    primera = lectura.ordenes[0]
    assert (primera.orden.numero, primera.orden.cliente, primera.orden.neto) == (None, None, hoja.ordenes[0]["neto"])
    assert "cliente" not in primera.trozos and "fila_cortada" in {d.codigo for d in primera.dudas}
