"""Cómo se cuenta un error sin contar datos: su tipo y el lugar. El mensaje no, porque podría traer un nombre o un valor."""

from __future__ import annotations

from pathlib import Path


def donde(error: BaseException) -> str:
    """«archivo.py:línea» de donde salió el error."""
    paso = error.__traceback__
    while paso and paso.tb_next:
        paso = paso.tb_next
    return f"{Path(paso.tb_frame.f_code.co_filename).name}:{paso.tb_lineno}" if paso else "?"


def soltar(error: Exception) -> Exception:
    """Quita el rastro del error. El rastro guarda las variables de cada función por donde pasó, y con ellas la captura."""
    error.__traceback__ = error.__context__ = error.__cause__ = None
    return error
