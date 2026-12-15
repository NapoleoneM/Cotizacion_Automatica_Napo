"""Quién es quién. Cada persona tiene su llave; al usarla, el navegador queda ligado a ella.

La llave son 256 bits al azar, sirve una vez y vence si no se usa. De la llave y del equipo solo se guarda la huella
SHA-256: con 256 bits al azar no hay nada que adivinar, y por eso no hace falta una función lenta como con una clave.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from .base import Base
from .dominio.estados import nombre_operador
from .tiempo import ahora

# 180 días las dos (operador, 2026-12-15): repartir llaves a cada rato es una molestia. Anular sigue siendo inmediato.
VIDA_LLAVE = timedelta(days=180)  # para usarla la primera vez
VIDA_SIN_USO = timedelta(days=180)  # un equipo que nadie usa en ese tiempo vuelve a pedir llave; cada entrada lo renueva
_FORMA = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True, slots=True)
class Persona:
    id: int
    nombre: str
    rol: str

    @property
    def es_jefa(self) -> bool:
        return self.rol == "jefa"


class NombreInvalido(ValueError):
    pass


class EsJefa(Exception):
    """Su llave solo sale de la consola del servidor."""


def huella(secreto: str) -> str:
    return hashlib.sha256(secreto.encode("ascii")).hexdigest()


def clave(nombre: str) -> str:
    """«Ángela  María» y «angela maria» son la misma persona."""
    plano = "".join(c for c in unicodedata.normalize("NFKD", nombre) if not unicodedata.combining(c))
    return " ".join(plano.casefold().split())


class Acceso:
    def __init__(self, base: Base, reloj=ahora) -> None:
        self._base, self._reloj = base, reloj

    def crear_llave(self, nombre: str, rol: str, quien: str, *, desde_consola: bool = False) -> tuple[Persona, str]:
        """Da una llave nueva. Las anteriores sin usar dejan de servir; los equipos ya ligados siguen."""
        limpio = nombre_operador(nombre)
        if not limpio or len(limpio) > 40:
            raise NombreInvalido
        llave, t = secrets.token_urlsafe(32), self._reloj()
        with self._base.escritura() as cx:
            fila = cx.execute("SELECT * FROM personas WHERE clave = ?", (clave(limpio),)).fetchone()
            if fila is None:
                cx.execute(
                    "INSERT INTO personas (clave, nombre, rol, creada_el) VALUES (?, ?, ?, ?)",
                    (clave(limpio), limpio, rol, t.isoformat()),
                )
            elif fila["rol"] == "jefa" and not desde_consola:
                raise EsJefa
            elif fila["rol"] != rol:
                # Cambiar de rol corta lo que tenía: nadie conserva permisos de antes.
                cx.execute("UPDATE personas SET rol = ? WHERE id = ?", (rol, fila["id"]))
                self._cortar(cx, fila["id"], t)
            persona = self._persona(cx.execute("SELECT * FROM personas WHERE clave = ?", (clave(limpio),)).fetchone())
            cx.execute(
                "UPDATE llaves SET anulada_el = ? WHERE persona_id = ? AND usada_el IS NULL AND anulada_el IS NULL",
                (t.isoformat(), persona.id),
            )
            cx.execute(
                "INSERT INTO llaves (persona_id, huella, creada_el, vence_el) VALUES (?, ?, ?, ?)",
                (persona.id, huella(llave), t.isoformat(), (t + VIDA_LLAVE).isoformat()),
            )
            anotar(cx, t, quien, "llave_creada", f"persona {persona.id} {rol}")
        return persona, llave

    def activar(self, llave: str, anterior: str | None = None) -> tuple[Persona, str] | None:
        """Cambia la llave por un equipo ligado. Dos a la vez con la misma llave: solo entra uno.

        `anterior` es lo que ese navegador ya tenía: deja de servir, para que no queden dos accesos vivos en un equipo."""
        if not _FORMA.fullmatch(llave):
            return None
        t = self._reloj()
        with self._base.escritura() as cx:
            usada = cx.execute(
                "UPDATE llaves SET usada_el = ? WHERE huella = ? AND usada_el IS NULL AND anulada_el IS NULL AND vence_el > ?"
                " RETURNING persona_id",
                (t.isoformat(), huella(llave), t.isoformat()),
            ).fetchone()
            if usada is None:
                return None
            persona = self._persona(cx.execute("SELECT * FROM personas WHERE id = ?", (usada["persona_id"],)).fetchone())
            equipo = secrets.token_urlsafe(32)
            self._cortar_equipo(cx, anterior, t)
            cx.execute(
                "INSERT INTO equipos (persona_id, huella, creado_el, visto_el) VALUES (?, ?, ?, ?)",
                (persona.id, huella(equipo), t.isoformat(), t.isoformat()),
            )
            anotar(cx, t, persona.nombre, "equipo_activado", f"persona {persona.id}")
        return persona, equipo

    def quien(self, equipo: str | None) -> Persona | None:
        if not equipo or not _FORMA.fullmatch(equipo):
            return None
        t = self._reloj()
        with self._base.conexion() as cx:
            fila = cx.execute(
                "SELECT e.id AS equipo_id, e.visto_el, p.* FROM equipos e JOIN personas p ON p.id = e.persona_id"
                " WHERE e.huella = ? AND e.anulado_el IS NULL AND e.visto_el > ?",
                (huella(equipo), (t - VIDA_SIN_USO).isoformat()),
            ).fetchone()
            if fila is None:
                return None
            if t - datetime.fromisoformat(fila["visto_el"]) > timedelta(hours=1):
                cx.execute("UPDATE equipos SET visto_el = ? WHERE id = ?", (t.isoformat(), fila["equipo_id"]))
            return self._persona(fila)

    def desactivar(self, equipo: str | None, quien: str) -> None:
        """Desliga solo este navegador. Para volver a entrar hace falta otra llave."""
        t = self._reloj()
        with self._base.escritura() as cx:
            self._cortar_equipo(cx, equipo, t)
            anotar(cx, t, quien, "equipo_desactivado")

    def anular(self, persona_id: int, quien: str) -> bool:
        """Corta en el acto todos los equipos y llaves de una persona. Sus órdenes no se tocan."""
        t = self._reloj()
        with self._base.escritura() as cx:
            if cx.execute("SELECT 1 FROM personas WHERE id = ?", (persona_id,)).fetchone() is None:
                return False
            self._cortar(cx, persona_id, t)
            anotar(cx, t, quien, "acceso_anulado", f"persona {persona_id}")
        return True

    def anular_por_nombre(self, nombre: str, quien: str) -> bool:
        """Para cuando alguien sale del equipo. A una jefa no la toca: quedaría sin cómo volver a entrar."""
        with self._base.conexion() as cx:
            fila = cx.execute("SELECT id FROM personas WHERE clave = ? AND rol = 'asesor'", (clave(nombre),)).fetchone()
        return fila is not None and self.anular(fila["id"], quien)

    def listar(self) -> list[dict]:
        t = self._reloj()
        with self._base.conexion() as cx:
            filas = cx.execute(
                "SELECT p.*,"
                " (SELECT count(*) FROM equipos e WHERE e.persona_id = p.id AND e.anulado_el IS NULL AND e.visto_el > ?) AS equipos,"
                " (SELECT max(visto_el) FROM equipos e WHERE e.persona_id = p.id AND e.anulado_el IS NULL) AS visto_el,"
                " (SELECT max(vence_el) FROM llaves l WHERE l.persona_id = p.id AND l.usada_el IS NULL AND l.anulada_el IS NULL"
                "   AND l.vence_el > ?) AS llave_vence"
                " FROM personas p ORDER BY p.rol DESC, p.clave",
                ((t - VIDA_SIN_USO).isoformat(), t.isoformat()),
            ).fetchall()
        return [{k: f[k] for k in ("id", "nombre", "rol", "equipos", "visto_el", "llave_vence")} for f in filas]

    @staticmethod
    def _cortar(cx: sqlite3.Connection, persona_id: int, t: datetime) -> None:
        cx.execute("UPDATE equipos SET anulado_el = ? WHERE persona_id = ? AND anulado_el IS NULL", (t.isoformat(), persona_id))
        cx.execute(
            "UPDATE llaves SET anulada_el = ? WHERE persona_id = ? AND usada_el IS NULL AND anulada_el IS NULL",
            (t.isoformat(), persona_id),
        )

    @staticmethod
    def _cortar_equipo(cx: sqlite3.Connection, equipo: str | None, t: datetime) -> None:
        if equipo and _FORMA.fullmatch(equipo):
            cx.execute("UPDATE equipos SET anulado_el = ? WHERE huella = ? AND anulado_el IS NULL", (t.isoformat(), huella(equipo)))

    @staticmethod
    def _persona(fila: sqlite3.Row) -> Persona:
        return Persona(fila["id"], fila["nombre"], fila["rol"])


def anotar(cx: sqlite3.Connection, cuando: datetime, quien: str, accion: str, detalle: str = "") -> None:
    """La bitácora dice quién hizo qué y a cuál registro. Nunca lleva clientes, números de orden ni valores."""
    cx.execute("INSERT INTO bitacora (cuando, quien, accion, detalle) VALUES (?, ?, ?, ?)", (cuando.isoformat(), quien, accion, detalle))
