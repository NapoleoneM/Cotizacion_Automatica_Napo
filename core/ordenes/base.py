"""La base de datos de Órdenes: un archivo propio, aparte del de Turnos, que solo abre el usuario de la app."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS personas (
    id INTEGER PRIMARY KEY,
    clave TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL,
    rol TEXT NOT NULL CHECK (rol IN ('asesor', 'jefa')),
    creada_el TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llaves (
    id INTEGER PRIMARY KEY,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    huella TEXT NOT NULL UNIQUE,
    creada_el TEXT NOT NULL,
    vence_el TEXT NOT NULL,
    usada_el TEXT,
    anulada_el TEXT
);
CREATE TABLE IF NOT EXISTS equipos (
    id INTEGER PRIMARY KEY,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    huella TEXT NOT NULL UNIQUE,
    creado_el TEXT NOT NULL,
    visto_el TEXT NOT NULL,
    anulado_el TEXT
);
CREATE TABLE IF NOT EXISTS ordenes (
    id INTEGER PRIMARY KEY,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    dia TEXT NOT NULL,
    fecha TEXT, hora TEXT, numero TEXT, cliente TEXT,
    bruto INTEGER, descuento INTEGER, subtotal INTEGER, neto INTEGER,
    moneda TEXT CHECK (moneda IN ('COP', 'USD')),
    estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'revisado')),
    revisado_por TEXT, revisado_el TEXT,
    alertas TEXT NOT NULL DEFAULT '[]',
    version INTEGER NOT NULL DEFAULT 1,
    creada_el TEXT NOT NULL,
    cambiada_el TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ordenes_numero ON ordenes(numero) WHERE numero IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_ordenes_dia ON ordenes(dia, persona_id);
CREATE TABLE IF NOT EXISTS envios (
    id TEXT NOT NULL,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    creado_el TEXT NOT NULL,
    resultado TEXT NOT NULL,
    PRIMARY KEY (id, persona_id)
);
CREATE TABLE IF NOT EXISTS bitacora (
    id INTEGER PRIMARY KEY,
    cuando TEXT NOT NULL,
    quien TEXT NOT NULL,
    accion TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT ''
);
"""


class Base:
    def __init__(self, archivo: Path) -> None:
        self.archivo = archivo
        archivo.parent.mkdir(parents=True, exist_ok=True)
        # El archivo nace cerrado a los demás usuarios. El -wal y el -shm heredan sus permisos.
        os.close(os.open(archivo, os.O_CREAT | os.O_RDWR, 0o600))
        archivo.chmod(0o600)
        with self.conexion() as cx:
            cx.executescript("PRAGMA journal_mode=WAL;" + ESQUEMA)

    @contextmanager
    def conexion(self) -> Iterator[sqlite3.Connection]:
        cx = sqlite3.connect(self.archivo, timeout=10, isolation_level=None)
        try:
            cx.row_factory = sqlite3.Row
            # Lo borrado se sobrescribe con ceros: borrar una orden es borrarla de verdad.
            cx.executescript("PRAGMA secure_delete=ON; PRAGMA foreign_keys=ON;")
            yield cx
        finally:
            cx.close()

    @contextmanager
    def escritura(self) -> Iterator[sqlite3.Connection]:
        """Una transacción que toma el turno de escribir desde el principio: lo que se comprueba adentro no cambia."""
        with self.conexion() as cx:
            cx.execute("BEGIN IMMEDIATE")
            try:
                yield cx
            except BaseException:
                cx.execute("ROLLBACK")
                raise
            cx.execute("COMMIT")

    def vaciar_registro(self) -> None:
        """Pasa el -wal a la base y lo deja en cero, para que lo borrado no siga escrito ahí."""
        with self.conexion() as cx:
            cx.execute("PRAGMA wal_checkpoint(TRUNCATE)")
