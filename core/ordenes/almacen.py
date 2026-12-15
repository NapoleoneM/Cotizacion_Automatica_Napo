"""Las órdenes guardadas. Cada consulta filtra por persona: el asesor solo alcanza las suyas, la jefa todas."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from .acceso import VIDA_SIN_USO, Persona, anotar
from .base import Base
from .dominio.modelos import CAMPOS_DINERO, Alerta, Estado, Fila, Moneda, Orden
from .tiempo import ahora, primer_dia_guardado

TOPE_POR_DIA = 1000  # por persona; muy por encima de un día real
VIDA_BITACORA = timedelta(days=180)
VIDA_ENVIO = timedelta(days=2)
_ESTADO = {Estado.PENDIENTE: "pendiente", Estado.REVISADO: "revisado"}
_DE_ESTADO = {v: k for k, v in _ESTADO.items()}


class NoExiste(Exception):
    """No existe, o es de otra persona: por fuera se ve igual."""


class Cambio(Exception):
    """Alguien la cambió después de que esta persona la vio."""

    def __init__(self, actual: Guardada) -> None:
        self.actual = actual


class Repetida(Exception):
    """Ese número ya está registrado."""


class DiaLleno(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Guardada:
    id: int
    version: int
    dia: date
    persona_id: int
    fila: Fila  # fila.operador es el nombre del asesor


class Almacen:
    def __init__(self, base: Base, reloj=ahora) -> None:
        self._base, self._reloj = base, reloj

    # ---------- escribir

    def registrar(self, persona: Persona, dia: date, filas: Sequence[Fila], envio: str) -> list[dict]:
        """Guarda las órdenes leídas. Repetir el mismo envío (doble clic, reintento) devuelve lo mismo y no duplica."""
        t = self._reloj()
        with self._base.escritura() as cx:
            previo = cx.execute("SELECT resultado FROM envios WHERE id = ? AND persona_id = ?", (envio, persona.id)).fetchone()
            if previo:
                return json.loads(previo["resultado"])
            (hay,) = cx.execute("SELECT count(*) FROM ordenes WHERE dia = ? AND persona_id = ?", (dia.isoformat(), persona.id)).fetchone()
            if hay + len(filas) > TOPE_POR_DIA:
                raise DiaLleno
            (ultima,) = cx.execute("SELECT ifnull(max(id), 0) FROM ordenes").fetchone()  # las de este envío van después
            resultado = [self._insertar(cx, persona, dia, fila, t, ultima) for fila in filas]
            cx.execute("INSERT INTO envios VALUES (?, ?, ?, ?)", (envio, persona.id, t.isoformat(), json.dumps(resultado)))
            anotar(cx, t, persona.nombre, "registradas", f"{sum(r['que'] == 'nueva' for r in resultado)} de {len(resultado)}")
        return resultado

    def _insertar(self, cx: sqlite3.Connection, persona: Persona, dia: date, fila: Fila, t: datetime, ultima: int) -> dict:
        numero = fila.orden.numero
        if numero:
            otra = cx.execute("SELECT persona_id, dia FROM ordenes WHERE numero = ?", (numero,)).fetchone()
            if otra:
                mia = persona.es_jefa or otra["persona_id"] == persona.id
                return {"que": "repetida", "dia": otra["dia"] if mia else None}
        elif _hay_una_parecida(cx, persona, dia, fila, ultima):
            return {"que": "parecida", "dia": dia.isoformat()}
        columnas = _a_columnas(fila)
        nombres = ("persona_id", "dia", *columnas, "creada_el", "cambiada_el")
        valores = (persona.id, dia.isoformat(), *columnas.values(), t.isoformat(), t.isoformat())
        cursor = cx.execute(f"INSERT INTO ordenes ({', '.join(nombres)}) VALUES ({', '.join('?' * len(nombres))})", valores)
        return {"que": "nueva", "id": cursor.lastrowid}

    def cambiar(self, persona: Persona, orden_id: int, version: int, como: Callable[[Guardada], Fila], accion: str) -> Guardada:
        """Lee, aplica la regla y guarda, todo en el mismo turno de escritura. La versión evita pisar lo de otro."""
        t = self._reloj()
        with self._base.escritura() as cx:
            actual = self._una(cx, persona, orden_id)
            if actual.version != version:
                raise Cambio(actual)
            nueva = como(actual)
            if nueva == actual.fila:
                return actual
            columnas = _a_columnas(nueva)
            try:
                cx.execute(
                    f"UPDATE ordenes SET {', '.join(f'{c} = ?' for c in columnas)}, version = version + 1, cambiada_el = ? WHERE id = ?",
                    (*columnas.values(), t.isoformat(), orden_id),
                )
            except sqlite3.IntegrityError:
                raise Repetida from None
            anotar(cx, t, persona.nombre, accion, f"orden {orden_id}")
            return self._una(cx, persona, orden_id)

    def borrar(self, persona: Persona, orden_id: int, version: int) -> None:
        t = self._reloj()
        with self._base.escritura() as cx:
            actual = self._una(cx, persona, orden_id)
            if actual.version != version:
                raise Cambio(actual)
            cx.execute("DELETE FROM ordenes WHERE id = ?", (orden_id,))
            anotar(cx, t, persona.nombre, "borrada", f"orden {orden_id}")

    def anotar(self, quien: str, accion: str, detalle: str = "") -> None:
        with self._base.escritura() as cx:
            anotar(cx, self._reloj(), quien, accion, detalle)

    def purgar(self) -> int:
        """Borra lo que pasó de tres meses. Devuelve cuántas órdenes se fueron."""
        t = self._reloj()
        with self._base.escritura() as cx:
            borradas = cx.execute("DELETE FROM ordenes WHERE dia < ?", (primer_dia_guardado(t.date()).isoformat(),)).rowcount
            cx.execute("DELETE FROM envios WHERE creado_el < ?", ((t - VIDA_ENVIO).isoformat(),))
            cx.execute("DELETE FROM bitacora WHERE cuando < ?", ((t - VIDA_BITACORA).isoformat(),))
            cx.execute("DELETE FROM llaves WHERE vence_el < ?", (t.isoformat(),))
            cx.execute("DELETE FROM equipos WHERE visto_el < ?", ((t - VIDA_SIN_USO).isoformat(),))
            if borradas:
                anotar(cx, t, "sistema", "purga", f"{borradas} órdenes")
        if borradas:
            self._base.vaciar_registro()
        return borradas

    # ---------- leer

    def una(self, persona: Persona, orden_id: int) -> Guardada:
        with self._base.conexion() as cx:
            return self._una(cx, persona, orden_id)

    def entre(self, persona: Persona, desde: date, hasta: date) -> list[Guardada]:
        with self._base.conexion() as cx:
            filas = cx.execute(
                f"{_LEER} AND o.dia BETWEEN ? AND ? ORDER BY o.dia, o.hora IS NULL, o.hora, o.id",
                (*_visibles(persona), desde.isoformat(), hasta.isoformat()),
            ).fetchall()
        return [_a_guardada(f) for f in filas]

    def dias(self, persona: Persona, desde: date, hasta: date) -> list[dict]:
        with self._base.conexion() as cx:
            filas = cx.execute(
                "SELECT dia, count(*) AS total, sum(estado = 'pendiente') AS pendientes FROM ordenes"
                " WHERE (? OR persona_id = ?) AND dia BETWEEN ? AND ? GROUP BY dia ORDER BY dia",
                (*_visibles(persona), desde.isoformat(), hasta.isoformat()),
            ).fetchall()
        return [dict(f) for f in filas]

    @staticmethod
    def _una(cx: sqlite3.Connection, persona: Persona, orden_id: int) -> Guardada:
        fila = cx.execute(f"{_LEER} AND o.id = ?", (*_visibles(persona), orden_id)).fetchone()
        if fila is None:
            raise NoExiste
        return _a_guardada(fila)


_LEER = "SELECT o.*, p.nombre AS asesor FROM ordenes o JOIN personas p ON p.id = o.persona_id WHERE (? OR o.persona_id = ?)"


def _hay_una_parecida(cx: sqlite3.Connection, persona: Persona, dia: date, fila: Fila, ultima: int) -> bool:
    """Una fila cortada llega sin número. Si la misma captura se pasa otra vez, no se suma dos veces, aunque a la primera
    ya le hayan escrito el número.

    Es la misma si coinciden todos estos datos y entre ellos está la hora, o la fecha con el cliente: solo con los
    valores podrían ser dos órdenes distintas. Las del mismo envío no se comparan entre sí: son filas distintas."""
    nuevos = _a_columnas(fila)
    datos = {c: nuevos[c] for c in ("fecha", "hora", "cliente", "subtotal", "neto")}
    if datos["neto"] is None or not (datos["hora"] or (datos["fecha"] and datos["cliente"])):
        return False
    iguales = " AND ".join(f"{c} IS ?" for c in datos)
    buscar = f"SELECT 1 FROM ordenes WHERE id <= ? AND persona_id = ? AND dia = ? AND {iguales}"
    return cx.execute(buscar, (ultima, persona.id, dia.isoformat(), *datos.values())).fetchone() is not None


def _visibles(persona: Persona) -> tuple[bool, int]:
    return persona.es_jefa, persona.id


def _a_columnas(fila: Fila) -> dict[str, object]:
    o = fila.orden
    return {
        "fecha": o.fecha.isoformat() if o.fecha else None,
        "hora": o.hora.isoformat() if o.hora else None,
        "numero": o.numero,
        "cliente": o.cliente,
        **{c: None if (v := getattr(o, c)) is None else int(v * 100) for c in CAMPOS_DINERO},
        "moneda": o.moneda,
        "estado": _ESTADO[fila.estado],
        "revisado_por": fila.revisado_por,
        "revisado_el": fila.revisado_el.isoformat() if fila.revisado_el else None,
        "alertas": json.dumps([[a.codigo, a.campos, a.mensaje] for a in fila.alertas], ensure_ascii=False),
    }


def _a_guardada(f: sqlite3.Row) -> Guardada:
    orden = Orden(
        fecha=date.fromisoformat(f["fecha"]) if f["fecha"] else None,
        hora=time.fromisoformat(f["hora"]) if f["hora"] else None,
        numero=f["numero"],
        cliente=f["cliente"],
        **{c: None if f[c] is None else Decimal(f[c]) / 100 for c in CAMPOS_DINERO},
        moneda=Moneda(f["moneda"]) if f["moneda"] else None,
    )
    fila = Fila(
        orden=orden,
        operador=f["asesor"],
        estado=_DE_ESTADO[f["estado"]],
        revisado_por=f["revisado_por"],
        revisado_el=datetime.fromisoformat(f["revisado_el"]) if f["revisado_el"] else None,
        alertas=tuple(Alerta(codigo, tuple(campos), mensaje) for codigo, campos, mensaje in json.loads(f["alertas"])),
    )
    return Guardada(f["id"], f["version"], date.fromisoformat(f["dia"]), f["persona_id"], fila)
