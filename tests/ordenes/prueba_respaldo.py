"""El respaldo de la carpeta de datos sirve: se restaura en otra parte y todo sigue igual, con los mismos accesos."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date

from conftest import leida

MES = (date(2026, 12, 1), date(2026, 12, 31))


def volcar(archivo) -> list[str]:
    with sqlite3.connect(archivo) as cx:
        assert cx.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return list(cx.iterdump())


def prueba_respaldo_y_vuelta(equipo, servicio, tmp_path):
    from core.ordenes.acceso import Acceso
    from core.ordenes.almacen import Almacen
    from core.ordenes.base import Base

    equipo["ana"].registrar(leida("ORA-278001"), leida("ORA-278002", cliente=None))
    equipo["beto"].registrar(leida("ORA-278003"))
    original = servicio.almacen._base.archivo
    shutil.copytree(original.parent, tmp_path / "respaldo")  # lo que hace `cp -a datos` con la app quieta
    vuelta = tmp_path / "restaurado" / "ordenes.sqlite3"
    shutil.copytree(tmp_path / "respaldo", vuelta.parent)
    assert volcar(vuelta) == volcar(original)

    base = Base(vuelta)
    galleta = equipo["ana"].http.cookies["ordenes_dev"]
    ana = Acceso(base).quien(galleta)  # quien estaba activada lo sigue estando
    assert ana.nombre == "Ana"
    antes = servicio.almacen.entre(equipo["jefa"].persona, *MES)
    assert Almacen(base).entre(equipo["jefa"].persona, *MES) == antes and len(antes) == 3
