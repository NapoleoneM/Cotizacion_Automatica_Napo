"""Del listado de órdenes de venta de EFFI a órdenes, a partir de las cajas de texto.

Cada fila del listado agrupa varios renglones por celda («Cliente» = nombre, documento, teléfono, dirección;
«Totales» = bruto, descuento, subtotal, impuestos, neto, pendiente). Por eso no se lee por renglones:
  1. las filas las separan las líneas de la tabla, y cada `ORA-######` dice de qué orden es la fila;
  2. las columnas salen de los espacios en blanco verticales, y su nombre, del título que tienen encima. Sin
     encabezado, del contenido y del orden que tienen en EFFI (visto en 5 de 5 capturas reales, 2026-12-15):
     fechas · otra · orden · cliente · otra · totales, con la orden arriba de su fila;
  3. el número, la fecha y el cliente se leen dos veces: los totales se comprueban con la aritmética, esos no;
  4. si no hay cómo saber dónde empieza cada fila, quedan todas con alerta: dos filas mezcladas se ven iguales a
     una buena.
Lo que falta, se corta en el borde, se repite con otro valor o se leyó con poca seguridad, se dice. Nunca se adivina.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_DOWN, Decimal
from statistics import median

from ..dominio.dinero import cifras_decimales, leer_dinero
from ..dominio.dudas import duda
from ..dominio.fechas import leer_fecha, leer_hora
from ..dominio.modelos import CAMPOS, CAMPOS_DINERO, Alerta, Moneda, Orden
from ..dominio.numero import donde_termina, leer_numero, parece_numero
from .cajas import Caja, Vista, en_orden, unir_intervalos

CONFIANZA_MINIMA = 0.90
# Las órdenes de una misma captura son vecinas. Una que se aleje tanto de las demás trae un dígito mal leído.
SALTO_MAXIMO = 5000
_DOS_VECES = ("numero", "fecha", "hora", "cliente")


@dataclass(frozen=True, slots=True)
class OrdenLeida:
    orden: Orden
    impuestos: Decimal | None
    lugares: dict[str, Caja]
    dudas: tuple[Alerta, ...]
    trozos: dict[str, list[Caja]] = field(default_factory=dict)  # de dónde salió lo que se lee dos veces
    franja: tuple[float, float] = (0.0, 0.0)  # el alto que ocupa la fila en la captura


@dataclass(frozen=True, slots=True)
class Lectura:
    ordenes: tuple[OrdenLeida, ...] = ()
    avisos: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Banda:
    """El alto que ocupa una fila."""

    y0: float
    y1: float
    cortada: bool = False
    segura: bool = True

    def tiene(self, caja: Caja) -> bool:
        return self.y0 <= caja.centro_y < self.y1


@dataclass(slots=True)
class _Columna:
    x0: float
    x1: float
    titulo: str = ""


_DE_PLATA = {*CAMPOS_DINERO, "impuestos"}


@dataclass(slots=True)
class _Hallazgos:
    ancho: float
    alto: float
    valores: dict[str, object] = field(default_factory=dict)
    lugares: dict[str, Caja] = field(default_factory=dict)
    dudas: list[Alerta] = field(default_factory=list)
    trozos: dict[str, list[Caja]] = field(default_factory=dict)

    def anotar(self, campo: str, valor: object, caja: Caja, partes: Sequence[Caja] = ()) -> None:
        self.lugares.setdefault(campo, caja)
        if caja.x0 <= 1 or caja.x1 >= self.ancho - 1 or caja.y0 <= 0.5 or caja.y1 >= self.alto - 0.5:
            self.dudar("cortado", campo)
            return
        if valor is None:
            return
        if campo in self.valores and self.valores[campo] != valor:
            self.dudar("repetido", campo)
            return
        self.valores[campo] = valor
        if campo in _DOS_VECES:
            self.trozos[campo] = list(partes or [caja])
        if caja.confianza < CONFIANZA_MINIMA:
            self.dudar("dudoso", campo)
        if campo not in _DE_PLATA and _junto_al_borde(caja, self.ancho):  # los valores los revisa la cuenta
            self.dudar("borde", campo)

    def dudar(self, codigo: str, campo: str) -> None:
        nueva = duda(codigo, (campo,))
        if nueva not in self.dudas:
            self.dudas.append(nueva)


def _plano(texto: str) -> str:
    """Minúsculas, sin tildes ni signos: para comparar rótulos."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", sin_tildes.lower()).split())


# El orden importa: «subtotal» y «total neto» antes que «total».
_ROTULOS_TOTALES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("subtotal", re.compile(r"sub\s?total")),
    ("neto", re.compile(r"(?:total\s?)?neto")),
    ("bruto", re.compile(r"(?:total\s?)?bruto")),
    ("descuento", re.compile(r"(?:total\s?)?(?:descuentos?|desc|dcto)")),
    ("impuestos", re.compile(r"(?:total\s?)?(?:impuestos?|imp|iva)")),
    ("otro", re.compile(r"(?:retencion(?:es)?|propina|pendiente)")),
)
# Los tipos de identificación de EFFI (NIT, CC, PSPT, CE, TE, DIE, PEP, TI, RC) y otros usuales.
_DOCUMENTO = re.compile(
    r"^(?:cc|nit|ce|te|ti|rc|d[il1]e|pep|ppt|pspt|pp|pasaporte|rut|id|doc|documento)\b[ .:]*[a-z]{0,3}\d|^\D{0,6}\d{5,}", re.I
)
# El rótulo sin número (un cliente sin documento, o una captura con el número tapado) también cierra el nombre.
# «TI» o «ID» solos podrían ser parte de una razón social: esos necesitan los dos puntos.
_ROTULO_SOLO = re.compile(
    r"^(?:(?:c\.?\s?c|nit|d[il1]e|pspt|ppt)\W*|(?:c\.?\s?e|te|ti|rc|pep|pp|pasaporte|rut|id|doc|documento)\s*:\W*)$", re.I
)
_NO_ES_NOMBRE = re.compile(r"^(?:tel|cel|dir|email|correo|ciudad|calle|carrera|cra|cll|cl|kr|av|avenida|diagonal|transversal)\b", re.I)
_TITULOS = {
    "cliente": re.compile(r"^(?:nombre )?clientes?$"),
    "totales": re.compile(r"^(?:totales|total|valores)$"),
    "fecha": re.compile(r"^fechas?(?: de creacion| creacion)?$"),
}
# Columnas con datos que nadie pidió: no se leen. Es más rápido, y lo que no se lee no se puede filtrar.
# La de ubicaciones sí se lee: trae la tienda, y la tienda dice la moneda. De ahí no sale nada más.
_SOBRAN = re.compile(r"^(?:bodegas?|estados?|vendedor(?:es)?|responsables?|acciones)$")

Releer = Callable[[Sequence[Caja]], Sequence[str]]


def lugares_por_leer(lugares: Sequence[Caja], leidas: Sequence[Caja]) -> list[Caja]:
    """Lee de arriba abajo hasta dar con los títulos de la tabla; después, todo menos las columnas que sobran."""
    hechos = {(c.x0, c.y0) for c in leidas}
    quedan = [c for c in en_orden(lugares) if (c.x0, c.y0) not in hechos]
    if not quedan:
        return []
    titulos = [c for c in leidas if any(p.match(_plano(c.texto)) for p in (*_TITULOS.values(), _SOBRAN))]
    renglon = next((r for c in titulos if len(r := [o for o in titulos if _mismo_renglon(o, c)]) >= 2), None)
    if renglon is None:
        return [c for c in quedan if _mismo_renglon(c, quedan[0])]
    piso = max(c.y1 for c in renglon)
    debajo = [c for c in lugares if c.y0 >= piso]
    if not debajo:
        return quedan
    encabezado = [c for c in leidas if _mismo_renglon(c, renglon[0])]
    sobran = []
    for a, b in unir_intervalos(((c.x0, c.x1) for c in debajo), median(c.alto for c in debajo) * 0.6):
        encima = [c for c in encabezado if min(b, c.x1) > max(a, c.x0)]
        if encima and all(_SOBRAN.match(_plano(c.texto)) for c in encima):
            sobran.append((a, b))
    utiles = [c for c in quedan if c.y0 < piso or not any(a <= c.centro_x <= b for a, b in sobran)]
    return utiles if not any(c.y0 >= piso for c in leidas) else []


def _mismo_renglon(una: Caja, otra: Caja) -> bool:
    return abs(una.centro_y - otra.centro_y) <= max(una.alto, otra.alto) * 0.5


def _separar_pegadas(cajas: list[Caja]) -> list[Caja]:
    """Dos columnas muy juntas a veces salen como un solo texto: «ORA-275405 Wilmer Andrés» o «Creación: 2026- Principal».

    Se parten donde empieza la otra columna, que se sabe por los demás renglones de esa columna."""
    primera = min((c.y0 - c.alto for c in cajas if parece_numero(c.texto)), default=0.0)
    quedan, salida = list(reversed(cajas)), []
    while quedan:
        caja = quedan.pop()
        corte = _donde_se_pegan(caja, cajas) if caja.y0 >= primera else None
        if corte is None:
            salida.append(caja)
            continue
        letra, x = corte
        salida.append(replace(caja, texto=caja.texto[:letra].strip(), x1=x - caja.alto * 0.2))
        quedan.append(replace(caja, texto=caja.texto[letra:].strip(), x0=x))  # puede traer pegada otra más
    return salida


def _donde_se_pegan(caja: Caja, cajas: list[Caja]) -> tuple[int, float] | None:
    """(en qué letra, en qué x) empieza la otra columna."""
    ancho = caja.x1 - caja.x0
    dentro = sorted(c.x0 for c in cajas if c is not caja and caja.x0 + caja.alto * 1.5 < c.x0 < caja.x1 - caja.alto)
    fin = donde_termina(caja.texto)
    if fin:
        estimada = caja.x0 + ancho * fin / len(caja.texto)
        # Entre las dos columnas hay un hueco que la cuenta por letras no ve: manda la primera columna que empieza ahí.
        return fin, min((x for x in dentro if x > estimada - caja.alto * 2), default=estimada)
    for x in dentro:
        columna = [o for o in dentro if 0 <= o - x <= caja.alto * 0.3]
        if len(columna) < 2:
            continue
        ideal = (x - caja.x0) / ancho * len(caja.texto)
        # Un espacio, o un guion pegado a una letra, cerca de donde cae la columna.
        posibles = [
            m.end() for m in re.finditer(r"\s+|-(?=[^\W\d_])", caja.texto) if abs(m.end() - ideal) <= max(2.5, len(caja.texto) * 0.12)
        ]
        if posibles:
            return min(posibles, key=lambda i: abs(i - ideal)), x
    return None


def leer_listado(vista: Vista, releer: Releer | None = None) -> Lectura:
    cajas = _separar_pegadas([c for c in vista.cajas if c.texto.strip()])
    anclas = _anclas(cajas)
    if not anclas:
        return Lectura(avisos=("No encontré ninguna orden ORA- en la captura.",))
    titulos = _titulos(cajas, anclas)
    piso = max((c.y1 for c in titulos.values()), default=None)
    cuerpo = [c for c in cajas if piso is None or c.centro_y > piso]
    anclas = [c for c in anclas if c in cuerpo]
    bandas = _bandas(vista, cuerpo, anclas, piso)
    columnas = _columnas(cuerpo, bandas, titulos, anclas)
    signo = any("$" in c.texto for c in cuerpo)
    ordenes = [
        _leer_fila(vista, [c for c in cuerpo if banda.tiene(c)], banda, [a for a in anclas if banda.tiene(a)], columnas, signo)
        for banda in bandas
    ]
    ordenes, sueltas = _sin_pedazos(bandas, ordenes)
    if releer:
        ordenes = _segunda_lectura(ordenes, releer)
    avisos = []
    if not any(k.titulo == "cliente" for k in columnas):
        avisos.append("No reconocí la columna del cliente: incluye el encabezado de la tabla en la captura.")
    if any(not b.segura for b in bandas):
        avisos.append("No vi dónde empieza y termina cada fila: compáralas completas con la captura.")
    if sueltas:
        avisos.append(_PEDAZOS[sueltas == 1])
    return Lectura(tuple(_lejanas(ordenes)), tuple(avisos))


_PEDAZOS = {
    True: "Una fila está tan cortada que no se puede leer. No se pasa a la hoja. Si esa orden falta, tómale una captura entera.",
    False: "Unas filas están tan cortadas que no se pueden leer. No se pasan a la hoja. Si alguna falta, tómale una captura entera.",
}


def _sin_pedazos(bandas: list[_Banda], ordenes: list[OrdenLeida]) -> tuple[list[OrdenLeida], int]:
    """Una fila cortada y sin número es el pedazo de una orden que sigue fuera de la captura, casi siempre la que quedó
    arriba al bajar la página. Sin la hora ni un valor, no hay con qué reconocerla ni qué sumar: no se ofrece, y se avisa."""
    quedan: list[OrdenLeida] = []
    for banda, leida in zip(bandas, ordenes, strict=True):
        if banda.cortada and leida.orden.numero is None:
            leida = _sin_nombre_dudoso(leida)
            if leida.orden.hora is None and not any(getattr(leida.orden, c) for c in CAMPOS_DINERO):
                continue
        quedan.append(leida)
    return quedan, len(ordenes) - len(quedan)


def _sin_nombre_dudoso(leida: OrdenLeida) -> OrdenLeida:
    """En EFFI el nombre va en el renglón del número. Sin el número, y sin documento debajo, lo que se lee en esa celda
    suele ser la ciudad o la dirección: queda vacío (la fila ya avisa que está cortada)."""
    if not any(d.codigo == "cliente_solo" for d in leida.dudas):
        return leida
    trozos = {k: v for k, v in leida.trozos.items() if k != "cliente"}
    dudas = tuple(d for d in leida.dudas if d.campos != ("cliente",))
    return replace(leida, orden=replace(leida.orden, cliente=None), dudas=dudas, trozos=trozos)


def _anclas(cajas: list[Caja]) -> list[Caja]:
    """Una caja por orden. Si un número sale en varias columnas, manda la columna que más órdenes tiene."""
    posibles = [c for c in en_orden(cajas) if parece_numero(c.texto)]
    if not posibles:
        return []
    grupos: list[list[Caja]] = []
    for caja in sorted(posibles, key=lambda c: c.x0):
        if grupos and abs(caja.x0 - grupos[-1][0].x0) <= caja.alto * 2:
            grupos[-1].append(caja)
        else:
            grupos.append([caja])
    return en_orden(max(grupos, key=len))


def _titulos(cajas: list[Caja], anclas: list[Caja]) -> dict[str, Caja]:
    """Los títulos de columna: el renglón por encima de la primera orden que más nombres conocidos tenga."""
    hallados: dict[str, Caja] = {}
    for caja in en_orden(c for c in cajas if c.y1 <= anclas[0].y1):
        for nombre, patron in _TITULOS.items():
            if patron.match(_plano(caja.texto)):
                hallados[nombre] = caja  # el último de arriba abajo: el más cercano a la tabla
    if not hallados:
        return {}
    base = max(hallados.values(), key=lambda c: c.centro_y)
    return {n: c for n, c in hallados.items() if abs(c.centro_y - base.centro_y) <= base.alto * 1.5}


def _arriba_de_su_fila(cuerpo: list[Caja], anclas: list[Caja]) -> bool:
    """¿El número de orden va en el primer renglón de su fila, como en EFFI? Entonces él dice dónde empieza.

    Se sabe porque a su lado empiezan otras celdas: la fecha de creación o el primero de los totales.
    """
    return all(any(_mismo_renglon(c, ancla) and _abre_celda(c.texto) for c in cuerpo if c is not ancla) for ancla in anclas)


def _abre_celda(texto: str) -> bool:
    return bool(_CREACION.search(_plano(texto)) or leer_fecha(texto) or _partir_rotulo(texto)[0] in ("bruto", "subtotal"))


def _bandas(vista: Vista, cuerpo: list[Caja], anclas: list[Caja], piso: float | None) -> list[_Banda]:
    arriba = bool(anclas) and _arriba_de_su_fila(cuerpo, anclas)
    lineas = sorted(y for y in vista.lineas if piso is None or y > piso)
    if not lineas and arriba:
        inicios = [c.y0 - c.alto * 0.4 for c in anclas]
        limites = list(zip(inicios, [*inicios[1:], vista.alto + 1], strict=True))
        bandas = [_Banda(a, b, cortada=i == len(limites) - 1 and _se_corta(vista, cuerpo, a)) for i, (a, b) in enumerate(limites)]
        # Lo que quede por encima del primer número es una fila a la que el recorte le quitó el suyo.
        encima = [c for c in cuerpo if c.centro_y < inicios[0]]
        return [_Banda(piso or 0.0, inicios[0], cortada=True), *bandas] if _parece_fila(encima) else bandas
    if not lineas:
        return _bandas_por_blancos(cuerpo, anclas, piso)
    primera = 0.0 if piso is None else piso
    limites = [primera, *lineas, vista.alto + 1]
    bandas = []
    for i, (a, b) in enumerate(itertools.pairwise(limites)):
        dentro = [c for c in cuerpo if a <= c.centro_y < b]
        suyas = [c for c in anclas if a <= c.centro_y < b]
        # Arriba sin encabezado y abajo sin línea de cierre: la fila puede seguir fuera de la captura.
        empieza = i > 0 or piso is not None or (bool(suyas) and arriba)
        termina = i < len(limites) - 2 or (arriba and not _se_corta(vista, cuerpo, a))
        banda = _Banda(a, b, cortada=not (empieza and termina))
        if i == 0 and piso is None and suyas and arriba:
            banda = replace(banda, y0=suyas[0].y0 - suyas[0].alto * 0.4)
        if len(suyas) > 1:  # faltó una línea: se corta por los blancos, y se dice
            bandas += [replace(x, y0=max(x.y0, a), y1=min(x.y1, b)) for x in _bandas_por_blancos(dentro, suyas, a)]
        elif suyas or _parece_fila(dentro):
            bandas.append(banda)
    return bandas


def _se_corta(vista: Vista, cuerpo: list[Caja], desde: float) -> bool:
    """La última fila está completa si se ve el neto, que va en uno de sus últimos renglones, y nada toca el borde."""
    suyas = [c for c in cuerpo if c.centro_y >= desde]
    toca = any(c.y1 >= vista.alto - 1 for c in suyas)
    return toca or not any(_partir_rotulo(c.texto)[0] == "neto" for c in suyas)


def _parece_fila(cajas: list[Caja]) -> bool:
    """Una fila cuyo número no se leyó también es una fila: entra sin número y con alerta, no se pierde."""
    return any(leer_fecha(c.texto) or _partir_rotulo(c.texto)[0] or "$" in c.texto for c in cajas)


def _bandas_por_blancos(cuerpo: list[Caja], anclas: list[Caja], piso: float | None) -> list[_Banda]:
    """Sin líneas: se corta en el espacio en blanco más grande entre dos anclas. Puede fallar, y por eso avisa."""
    llenos = unir_intervalos((c.y0, c.y1) for c in cuerpo)
    blancos = [(b, c) for (_, b), (c, _) in itertools.pairwise(llenos)]
    cortes = []
    for arriba, abajo in itertools.pairwise(anclas):
        entre = [(c - b, (b + c) / 2) for b, c in blancos if b >= arriba.y0 and c <= abajo.y1]
        cortes.append(max(entre)[1] if entre else (arriba.y1 + abajo.y0) / 2)
    primero = piso if piso is not None else _borde(cuerpo, anclas[0], blancos, cortes, arriba=True)
    ultimo = _borde(cuerpo, anclas[-1], blancos, cortes, arriba=False)
    limites = [primero, *cortes, ultimo]
    return [_Banda(a, b, segura=False) for a, b in itertools.pairwise(limites)]


def _borde(cuerpo: list[Caja], ancla: Caja, blancos: list[tuple[float, float]], cortes: list[float], *, arriba: bool) -> float:
    """Dónde empieza la primera fila, o termina la última: en un blanco tan grande como los que separan filas."""
    extremo = min(c.y0 for c in cuerpo) if arriba else max(c.y1 for c in cuerpo) + 1
    if cortes:
        grandes = [c - b for b, c in blancos if any(b <= x <= c for x in cortes)]
        minimo = min(grandes, default=ancla.alto) * 0.8
    else:
        minimo = ancla.alto * 0.9
    if arriba:
        lados = [(b + c) / 2 for b, c in blancos if c - b >= minimo and c <= ancla.y1]
        return max(lados, default=extremo)
    lados = [(b + c) / 2 for b, c in blancos if c - b >= minimo and b >= ancla.y0]
    return min(lados, default=extremo)


def _columnas(cuerpo: list[Caja], bandas: list[_Banda], titulos: dict[str, Caja], anclas: list[Caja]) -> list[_Columna]:
    dentro = [c for c in cuerpo if any(b.tiene(c) for b in bandas)]
    if not dentro:
        return []
    holgura = median(c.alto for c in dentro) * 0.6
    # La columna de la orden se aparta primero: es angosta y la del cliente le queda pegada.
    numeros = [c for c in dentro if c in anclas]
    izquierda = min((c.x0 for c in numeros), default=0.0)
    derecha = max((c.x1 for c in numeros), default=0.0)
    partes = [
        [c for c in dentro if c.centro_x < izquierda],
        [c for c in dentro if izquierda <= c.centro_x <= derecha and c.x0 < derecha - holgura],
        [c for c in dentro if c.centro_x > derecha or c.x0 >= derecha - holgura],
    ]
    columnas = [_Columna(a, b) for parte in partes for a, b in unir_intervalos(((c.x0, c.x1) for c in parte), holgura)]
    for nombre, titulo in titulos.items():
        mejor = max(columnas, key=lambda k: min(k.x1, titulo.x1) - max(k.x0, titulo.x0))
        if min(mejor.x1, titulo.x1) > max(mejor.x0, titulo.x0):
            mejor.titulo = nombre
    if not titulos:
        _nombrar_por_contenido(columnas, dentro, derecha)
    return columnas


def _nombrar_por_contenido(columnas: list[_Columna], cajas: list[Caja], derecha: float) -> None:
    def cuantas(k: _Columna, cumple: Callable[[str], object]) -> int:
        return sum(bool(cumple(c.texto)) for c in cajas if k.x0 <= c.centro_x <= k.x1)

    def es_total(texto: str) -> bool:
        return _partir_rotulo(texto)[0] not in (None, "otro")

    totales = max(columnas, key=lambda k: cuantas(k, es_total))
    if cuantas(totales, es_total):
        totales.titulo = "totales"
    libres = [k for k in columnas if not k.titulo]
    fechas = [k for k in libres if cuantas(k, lambda t: _CREACION.search(_plano(t)))] or [
        k for k in libres if cuantas(k, leer_fecha) and cuantas(k, leer_hora)
    ]
    if len(fechas) == 1:
        fechas[0].titulo = "fecha"
    siguientes = sorted((k for k in columnas if not k.titulo and (k.x0 + k.x1) / 2 > derecha), key=lambda k: k.x0)
    if siguientes:
        siguientes[0].titulo = "cliente"


def _algo_suelto_junto_al_numero(cajas: list[Caja], anclas: list[Caja], cliente: list[Caja]) -> bool:
    """Un texto pegado al número que no quedó en la celda del cliente: pudo ser el comienzo del nombre."""
    otras = [c for c in cajas if c not in anclas and c not in cliente and any(letra.isalpha() for letra in c.texto)]
    return any(_mismo_renglon(a, c) and a.centro_x < c.centro_x and c.x0 < a.x1 + a.alto for a in anclas for c in otras)


def _leer_fila(vista: Vista, cajas: list[Caja], banda: _Banda, anclas: list[Caja], columnas: list[_Columna], signo: bool) -> OrdenLeida:
    hallazgos = _Hallazgos(vista.ancho, vista.alto)
    for ancla in anclas:
        hallazgos.anotar("numero", leer_numero(ancla.texto), ancla)

    def de(titulo: str) -> list[Caja]:
        zona = next((k for k in columnas if k.titulo == titulo), None)
        return en_orden(c for c in cajas if zona and zona.x0 <= c.centro_x <= zona.x1)

    _cliente(de("cliente"), hallazgos, anclas)
    if _algo_suelto_junto_al_numero(cajas, anclas, de("cliente")):
        hallazgos.dudar("cliente_partido", "cliente")
    _fecha_y_hora(de("fecha") or en_orden(cajas), hallazgos)
    ancla = anclas[0] if len(anclas) == 1 else None
    _totales(de("totales"), en_orden(cajas), hallazgos, ancla, entera=banda.segura and not banda.cortada, signo=signo)
    dudas = [*hallazgos.dudas, *_dudas_de_la_fila(vista, banda, columnas)]
    valores = dict(hallazgos.valores)
    impuestos = valores.pop("impuestos", None)
    franja = (min((c.y0 for c in cajas), default=banda.y0), max((c.y1 for c in cajas), default=banda.y1))
    tienda = [c for c in cajas if anclas and c.centro_x < anclas[0].x0]
    return OrdenLeida(
        Orden(**valores, moneda=_moneda_de_la_tienda(tienda)), impuestos, hallazgos.lugares, tuple(dudas), hallazgos.trozos, franja
    )


_CAMPOS_DE_COLUMNA = {"cliente": ("cliente",), "fecha": ("fecha", "hora"), "totales": CAMPOS_DINERO}


def _dudas_de_la_fila(vista: Vista, banda: _Banda, columnas: list[_Columna]) -> list[Alerta]:
    dudas = []
    if not banda.segura:
        dudas.append(duda("fila_insegura", CAMPOS))
    if banda.cortada:
        dudas.append(duda("fila_cortada", CAMPOS))
    afectados: list[str] = []
    primera = min((k.x0 for k in columnas), default=0.0)
    for hueco in vista.sin_leer:
        # A la izquierda de todo el texto va la casilla de selección de EFFI. Si lo perdido ahí fuera la fecha,
        # la fecha ya falta y ya avisa.
        if banda.tiene(hueco) and hueco.x1 > primera:
            zona = next((k for k in columnas if k.x0 <= hueco.centro_x <= k.x1 and k.titulo), None)
            afectados += _CAMPOS_DE_COLUMNA[zona.titulo] if zona else CAMPOS
    if afectados:
        campos = tuple(c for c in CAMPOS if c in afectados)
        dudas.append(duda("sin_leer", campos))
    return dudas


def _segunda_lectura(ordenes: list[OrdenLeida], releer: Releer) -> list[OrdenLeida]:
    """Vuelve a leer lo que la aritmética no puede comprobar. Si las dos lecturas no dicen lo mismo, hay duda."""
    pedidos = [(i, campo, trozos) for i, o in enumerate(ordenes) for campo, trozos in o.trozos.items()]
    textos = iter(releer([c for _, _, trozos in pedidos for c in trozos]))
    salida = list(ordenes)
    for i, campo, trozos in pedidos:
        otra = _VALOR[campo](_pegar([next(textos) for _ in trozos]))
        if otra != _VALOR[campo](_pegar([c.texto for c in trozos])):
            salida[i] = replace(salida[i], dudas=(*salida[i].dudas, duda("dos_lecturas", (campo,))))
    return salida


def _pegar(textos: Sequence[str]) -> str:
    """Une los renglones de un mismo dato. EFFI parte la fecha en el guion («2026-» y debajo «12-15»)."""
    junto = ""
    for texto in textos:
        junto += texto.strip() if re.search(r"\d\s?[-/]$", junto) else " " + texto.strip()
        junto = junto.strip()
    return junto


_VALOR: dict[str, Callable[[str], object]] = {
    "numero": leer_numero,
    "fecha": leer_fecha,
    "hora": leer_hora,
    "cliente": lambda texto: "".join(_ortografia(texto).split()),
    "neto": lambda texto: leer_dinero(_partir_rotulo(texto)[1] or texto),
}


_CONSONANTE = "bcdfghjkmnñpqrstvwxyz"
_MAY, _MIN = "A-ZÁÉÍÓÚÜÑ", "a-záéíóúüñ"
# El motor conoce 50 idiomas. La «ū» no existe en español y solo puede ser «ü»; lo demás no se adivina, se avisa.
_SIGNOS = str.maketrans("ūŪ", "üÜ")
# Un «&» une dos palabras y un «@» va por dentro de un correo: al comienzo de una palabra son una letra mal leída.
_RAROS = re.compile(r"[^\w\s.,;:&'’´`\-/()#°ºª+*@\"]|_|(?:^|\s)[&@](?=\w)")
_COMUNES = re.compile(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑçÇàèìòùâêîôûäëïöãõÀÈÌÒÙÂÊÎÔÛÄËÏÖÃÕ0-9\s]")


# «McIntyre», «TecnoIdeas», «McIlroy» o «ViIla»: en medio de la palabra no alcanza para saberlo, y se dice.
_LETRA_DUDOSA = re.compile(rf"Il|lI|[{_MIN}]I[{_MIN}]|\bMcl")
_HAY_MINUSCULA = re.compile(rf"[{_MIN}]")


def _ortografia(nombre: str) -> str:
    """En muchas letras la I y la l se dibujan igual, y solo la palabra dice cuál es.

    Ninguna palabra empieza por «l» más otra consonante, salvo «ll»: es una I («lván»). Entre mayúsculas, la «l» es I
    («MARlN»); después de minúscula, la «I» es l («ViIla», «MigueI»); y «EI» o «AI» en un nombre que no va todo en
    mayúsculas son «El» y «Al».
    """
    nombre = unicodedata.normalize("NFC", nombre).translate(_SIGNOS)
    nombre = re.sub(rf"\bl(?=[{_CONSONANTE}])", "I", nombre)
    nombre = re.sub(rf"(?<=[{_MAY}])l(?=[{_MAY}])|(?<=[{_MAY}]{{2}})l\b", "I", nombre)
    nombre = re.sub(rf"(?<=[{_MIN}])I(?=[{_MIN}]|\b)", "l", nombre)
    nombre = re.sub(r"\bMcl", "McI", nombre)  # después de «Mc» va una mayúscula: «McIntyre»
    if _HAY_MINUSCULA.search(nombre):
        nombre = re.sub(r"\b([EA])I\b", r"\1l", nombre)
    return nombre


def _letras_raras(nombre: str) -> bool:
    """Letras que no se usan aquí («ū», «ł»): casi siempre son otra letra mal leída."""
    return any(c.isalpha() and not _COMUNES.match(c) for c in nombre) or bool(_RAROS.search(nombre))


_TIENDA = re.compile(r"\bjoyas (?:(usa|us|eeuu)|colombia)$")


def _moneda_de_la_tienda(cajas: list[Caja]) -> Moneda | None:
    """La columna junto al número termina con la tienda: «Joyas USA» o «Joyas Colombia» (visto en 4 de 5 capturas reales).

    Solo vale con «Joyas» delante: una ciudad también termina en «Colombia». Si no se lee, decide el valor."""
    dolares = {bool(m.group(1)) for c in cajas if (m := _TIENDA.search(_plano(c.texto)))}
    return (Moneda.USD if dolares.pop() else Moneda.COP) if len(dolares) == 1 else None


def _cliente(cajas: list[Caja], hallazgos: _Hallazgos, anclas: list[Caja]) -> None:
    """El nombre son los renglones de la celda que van antes del documento, el teléfono o la dirección."""
    nombre: list[Caja] = []
    termina = False
    for caja in cajas:
        texto = re.sub(r"^\s*(?:cliente|nombre)\s*:\s*", "", caja.texto, flags=re.I)
        otro_dato = _NO_ES_NOMBRE.match(_plano(texto))  # un teléfono también son muchas cifras, y no es el documento
        documento = not otro_dato and (_DOCUMENTO.match(texto.strip()) or _ROTULO_SOLO.match(texto.strip()))
        if documento or otro_dato or texto.rstrip().endswith(":"):
            termina = bool(documento)
            break
        if any(c.isalpha() for c in texto):
            nombre.append(Caja(texto.strip(), caja.x0, caja.y0, caja.x1, caja.y1, caja.confianza))
    if not nombre:
        return
    junta = Caja(
        " ".join(c.texto for c in nombre),
        min(c.x0 for c in nombre),
        nombre[0].y0,
        max(c.x1 for c in nombre),
        nombre[-1].y1,
        min(c.confianza for c in nombre),
    )
    limpio = _ortografia(" ".join(junta.texto.split()))
    hallazgos.anotar("cliente", limpio, junta, nombre)
    # El motor a veces monta la caja del nombre sobre la del número, y el nombre sale con su último dígito delante.
    encima = any(_mismo_renglon(a, junta if len(nombre) == 1 else nombre[0]) and nombre[0].x0 < a.x1 - 1 for a in anclas)
    if encima or any(c.isdigit() for c in limpio):
        hallazgos.dudar("cliente_mezclado", "cliente")
    if _letras_raras(limpio):
        hallazgos.dudar("cliente_raro", "cliente")
    if _LETRA_DUDOSA.search(junta.texto) or (_HAY_MINUSCULA.search(limpio) and re.search(r"\bAI\b", junta.texto)):
        hallazgos.dudar("cliente_letras", "cliente")
    if not termina:
        hallazgos.dudar("cliente_solo", "cliente")
    if len(nombre) > 2:
        hallazgos.dudar("cliente_largo", "cliente")


def _fecha_y_hora(cajas: list[Caja], hallazgos: _Hallazgos) -> None:
    """Manda la fecha de creación. Si no está rotulada, la que trae hora; si no hay, la única que haya."""
    enteras = _unir_partidas(cajas)
    sueltas_ = [c for c, _ in enteras]
    fechas = [(leer_fecha(c.texto), leer_hora(c.texto), _rotulo_anterior(c, sueltas_), c, partes) for c, partes in enteras]
    con_fecha = [f for f in fechas if f[0] and not _OTRA_FECHA.search(f[2])]
    creadas = [f for f in con_fecha if _CREACION.search(f[2])]
    con_hora = [f for f in con_fecha if f[1]]
    elegidas = creadas or con_hora or con_fecha
    if not elegidas:
        return
    fecha, hora, _, caja, partes = elegidas[0]
    hallazgos.anotar("fecha", fecha, caja, partes)
    if len({f[0] for f in elegidas}) > 1:
        hallazgos.dudar("varias_fechas", "fecha")
    if hora is None:
        # La hora puede ir en su propio renglón, debajo de la fecha.
        sueltas = [(h, c, p) for f, h, _, c, p in fechas if h and not f and c.y0 >= caja.y0]
        if sueltas:
            hora, caja, partes = min(sueltas, key=lambda s: s[1].centro_y - caja.centro_y)
    if hora is not None:
        hallazgos.anotar("hora", hora, caja, partes)


def _unir_partidas(cajas: list[Caja]) -> list[tuple[Caja, list[Caja]]]:
    """Junta la fecha que EFFI parte en dos renglones. Solo si el de arriba termina en guion y el de abajo sigue con números."""
    quedan, salida = list(cajas), []
    while quedan:
        partes = [quedan.pop(0)]
        while re.search(r"\d\s?[-/]\s*$", partes[-1].texto):
            ultima = partes[-1]
            debajo = [
                c for c in quedan
                if 0 < c.centro_y - ultima.centro_y <= ultima.alto * 2
                and min(c.x1, ultima.x1) > max(c.x0, ultima.x0)
                and re.match(r"\s*\d", c.texto)
            ]  # fmt: skip
            if not debajo:
                break
            siguiente = min(debajo, key=lambda c: c.centro_y)
            quedan.remove(siguiente)
            partes.append(siguiente)
        junta = partes[0]
        if len(partes) > 1:
            junta = Caja(
                _pegar([c.texto for c in partes]), min(c.x0 for c in partes), partes[0].y0,
                max(c.x1 for c in partes), partes[-1].y1, min(c.confianza for c in partes),
            )  # fmt: skip
        salida.append((junta, partes))
    return salida


_CREACION = re.compile(r"\bcread|\bcreac")
_OTRA_FECHA = re.compile(r"entrega|venc|anula|modific|pago")


def _rotulo_anterior(caja: Caja, cajas: list[Caja]) -> str:
    """Lo escrito en la misma caja, a su izquierda en el renglón o en el renglón de arriba, si no es otra fecha."""
    cerca = _plano(caja.texto)
    for otra in cajas:
        mismo_renglon = abs(otra.centro_y - caja.centro_y) <= caja.alto * 0.5 and otra.x1 <= caja.x0
        encima = 0 <= caja.y0 - otra.y1 <= caja.alto * 0.8 and not any(d.isdigit() for d in otra.texto)
        if mismo_renglon or encima:
            cerca += " " + _plano(otra.texto)
    return cerca


def _totales(columna: list[Caja], fila: list[Caja], hallazgos: _Hallazgos, ancla: Caja | None, *, entera: bool, signo: bool) -> None:
    hallados = _totales_con_rotulo(columna or fila)
    if hallados:
        primer_renglon = entera and all(c.centro_y > hallados[0][2].y0 for c in fila)
        omitidos = _totales_omitidos(hallados, columna, hallazgos, ancla, entera=primer_renglon)
        hallados += omitidos
        if {"bruto", "impuestos"} <= {campo for campo, _, _ in omitidos}:
            _releer_el_neto(hallados, hallazgos)
    else:
        hallados, seguros = _totales_por_orden(columna)
        if not seguros:
            for campo in CAMPOS_DINERO:
                hallazgos.dudar("sin_rotulo", campo)
    for campo, valor, caja in hallados:
        if campo != "otro":
            hallazgos.anotar(campo, valor, caja)
    _revisar_borde(hallados, hallazgos)
    if signo:
        _sin_signo(hallados, hallazgos)


def _sin_signo(hallados: list[tuple[str, Decimal | None, Caja]], hallazgos: _Hallazgos) -> None:
    """EFFI pone «$» delante de cada valor. Si la captura lo muestra y a un valor le falta, pudo leerse como un dígito:
    «$2.000.000» leído «52.000.000». Igual en el subtotal y el neto, la cuenta no lo nota."""
    for campo, valor, caja in hallados:
        if campo in CAMPOS_DINERO and valor and campo in hallazgos.valores and "$" not in caja.texto:
            hallazgos.dudar("sin_signo", campo)


def _releer_el_neto(hallados: list[tuple[str, Decimal | None, Caja]], hallazgos: _Hallazgos) -> None:
    """Sin descuento ni impuestos, la única cuenta es subtotal = neto, y un error igual en los dos pasa: se lee dos veces."""
    caja = next((c for campo, _, c in hallados if campo == "neto"), None)
    if caja is not None:
        hallazgos.trozos["neto"] = [caja]


# Cada valor sale de otros dos: bruto − descuento = subtotal, y subtotal + impuestos = neto.
_CUENTAS: tuple[tuple[str, str, str, Callable[[Decimal, Decimal], Decimal]], ...] = (
    ("bruto", "subtotal", "descuento", Decimal.__add__),
    ("descuento", "bruto", "subtotal", Decimal.__sub__),
    ("subtotal", "bruto", "descuento", Decimal.__sub__),
    ("subtotal", "neto", "impuestos", Decimal.__sub__),
    ("impuestos", "neto", "subtotal", Decimal.__sub__),
    ("neto", "subtotal", "impuestos", Decimal.__add__),
)
_CON_CENTAVOS = re.compile(r"\d{1,3}(?:([.,])\d{3})+(?!\1)[.,]\d{2}\s*$")


def _junto_al_borde(caja: Caja, ancho: float) -> bool:
    """Sin el blanco de una cifra a la derecha no se sabe si ahí terminaba: «4.501.771» cortado se lee «4.501»."""
    return caja.x1 > ancho - caja.alto * 0.8


def _revisar_borde(hallados: list[tuple[str, Decimal | None, Caja]], hallazgos: _Hallazgos) -> None:
    """Un valor pegado al borde derecho se acepta si termina en centavos o si la cuenta con otros dos firmes lo confirma.

    Si el borde se comió los centavos, la cuenta da el valor completo y lo que se ve lo respalda: tiene que ser igual
    hasta donde alcanza a verse. Lo que no se pueda confirmar queda con alerta.
    """
    cerca = {campo: caja for campo, _, caja in hallados if campo != "otro" and _junto_al_borde(caja, hallazgos.ancho)}
    if not cerca:
        return
    valores = hallazgos.valores
    firmes = {
        campo for campo, _, caja in hallados
        if campo in valores and (campo not in cerca or valores[campo] == 0 or _CON_CENTAVOS.search(caja.texto))
    }  # fmt: skip
    for _ in _CUENTAS:  # cada vuelta puede dejar firme el dato que le faltaba a otra cuenta
        for campo, una, otra, cuenta in _CUENTAS:
            if campo in cerca and campo not in firmes and {una, otra} <= firmes:
                completo = cuenta(valores[una], valores[otra])
                if _se_ve_el_comienzo(cerca[campo], completo, hallazgos.alto):
                    valores[campo] = completo
                    hallazgos.dudas = [d for d in hallazgos.dudas if d != duda("cortado", (campo,))]
                    firmes.add(campo)
    if "impuestos" not in firmes:
        valores.pop("impuestos", None)  # solo sirven para comprobar, y uno cortado comprobaría mal
    for campo in cerca:
        if campo in valores and campo not in firmes:
            hallazgos.dudar("borde", campo)


def _se_ve_el_comienzo(caja: Caja, completo: Decimal, alto: float) -> bool:
    if completo <= 0 or caja.x0 <= 1 or caja.y0 <= 0.5 or caja.y1 >= alto - 0.5:
        return False
    escrito = (_partir_rotulo(caja.texto)[1] or caja.texto).rstrip(" .,")
    visible = leer_dinero(escrito)
    if not visible:
        return False
    cifras = cifras_decimales(escrito) or 0  # «4.501.771,0» muestra un decimal aunque valga lo mismo que «4.501.771»
    return completo.quantize(Decimal(1).scaleb(-cifras), ROUND_DOWN) == visible


def _totales_omitidos(
    hallados: list[tuple[str, Decimal | None, Caja]], columna: list[Caja], hallazgos: _Hallazgos, ancla: Caja | None, *, entera: bool
) -> list[tuple[str, Decimal | None, Caja]]:
    """EFFI no muestra el renglón que vale cero: ni descuento (y entonces tampoco el bruto), ni impuestos.

    Solo se completa si se ve que no falta un renglón: el subtotal es el primero y va al lado del número de orden, o
    los dos vecinos están pegados. Confirmado por el operador en sus capturas (2026-12-15). Solo avisa si la fila no se ve
    entera o si hay algo escrito más arriba del subtotal: ahí sí pudo haber un descuento que no se ve.
    """
    por_campo = {campo: (valor, caja) for campo, valor, caja in hallados}
    omitidos: list[tuple[str, Decimal | None, Caja]] = []
    subtotal, lugar = por_campo.get("subtotal", (None, None))
    if subtotal is None or lugar is None:
        return omitidos
    primero = bool(columna) and lugar is columna[0] and ancla is not None and _mismo_renglon(lugar, ancla)
    if primero and "bruto" not in por_campo and "descuento" not in por_campo:
        omitidos += [("bruto", subtotal, lugar), ("descuento", Decimal(0), lugar)]
        if not entera:
            hallazgos.dudar("sin_descuento", "descuento")
    if "impuestos" not in por_campo and "neto" in por_campo and _seguidos(lugar, por_campo["neto"][1]):
        omitidos.append(("impuestos", Decimal(0), lugar))
    if "descuento" not in por_campo and "bruto" in por_campo and _seguidos(por_campo["bruto"][1], lugar):
        omitidos.append(("descuento", Decimal(0), lugar))
    return omitidos


def _seguidos(arriba: Caja, abajo: Caja) -> bool:
    """Un renglón justo debajo del otro, sin espacio para uno en medio."""
    return 0 < abajo.centro_y - arriba.centro_y <= max(arriba.alto, abajo.alto) * 1.6


def _totales_con_rotulo(cajas: list[Caja]) -> list[tuple[str, Decimal | None, Caja]]:
    hallados = []
    for caja in cajas:
        campo, resto = _partir_rotulo(caja.texto)
        if not campo:
            continue
        valor, lugar = leer_dinero(resto) if resto else None, caja
        if not resto:
            derecha = [c for c in cajas if c.x0 >= caja.x1 - caja.alto * 0.3 and abs(c.centro_y - caja.centro_y) <= caja.alto * 0.5]
            if derecha:
                lugar = min(derecha, key=lambda c: c.x0)
                valor = leer_dinero(lugar.texto)
        hallados.append((campo, valor, lugar))
    return hallados


def _partir_rotulo(texto: str) -> tuple[str | None, str]:
    """«Total bruto: $ 1.234» → ("bruto", "$ 1.234")."""
    m = re.match(r"\s*([^\d$:]*[A-Za-zÀ-ÿ])\s*[:.]?\s*(.*)$", texto)
    if not m:
        return None, ""
    rotulo = _plano(m.group(1))
    for campo, patron in _ROTULOS_TOTALES:
        if patron.fullmatch(rotulo):
            return campo, m.group(2).strip()
    return None, ""


def _totales_por_orden(cajas: list[Caja]) -> tuple[list[tuple[str, Decimal | None, Caja]], bool]:
    """Sin rótulos, los valores van en el orden de EFFI: bruto, descuento, subtotal, impuestos, neto, pendiente.

    La aritmética sola no basta: si se pierde el descuento de una orden sin descuento, «bruto, subtotal, 0, neto,
    pendiente» también cuadra. Por eso solo es seguro cuando están los seis.
    """
    valores = [(leer_dinero(c.texto), c) for c in cajas]
    if len(valores) < 5 or any(v is None for v, _ in valores[:5]):
        return [], True  # faltan: cada campo vacío ya lleva su propia alerta
    bruto, descuento, subtotal, impuestos, neto = (v for v, _ in valores[:5])
    if bruto - descuento != subtotal or subtotal + impuestos != neto:
        return [], True
    nombres = ("bruto", "descuento", "subtotal", "impuestos", "neto")
    return [(n, v, c) for n, (v, c) in zip(nombres, valores[:5], strict=True)], len(valores) == 6


def _lejanas(ordenes: list[OrdenLeida]) -> list[OrdenLeida]:
    numeros = [int(o.orden.numero[4:]) for o in ordenes if o.orden.numero]
    if len(numeros) < 3:
        return ordenes
    centro = median(numeros)
    salida = []
    for o in ordenes:
        if o.orden.numero and abs(int(o.orden.numero[4:]) - centro) > SALTO_MAXIMO:
            o = replace(o, dudas=(*o.dudas, duda("numero_lejano", ("numero",))))
        salida.append(o)
    return salida
