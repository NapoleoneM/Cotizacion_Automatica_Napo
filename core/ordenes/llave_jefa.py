"""La llave de jefa. La app no la puede dar porque al principio no hay nadie con permiso; se pide en la consola del servidor:

  docker compose exec calculadora python -m core.ordenes.llave_jefa "Nombre de la jefa"
  docker compose exec calculadora python -m core.ordenes.llave_jefa "Nombre de la jefa" --anular

Con --anular, además, dejan de entrar todos los equipos que esa persona tenía activos: para cuando se pierde uno.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .acceso import VIDA_LLAVE, Acceso, NombreInvalido
from .base import Base

CONSOLA = "consola del servidor"


def main() -> None:
    pide = argparse.ArgumentParser(prog="llave_jefa", description="Da una llave de jefa de un solo uso.")
    pide.add_argument("nombre")
    pide.add_argument("--anular", action="store_true", help="corta primero los equipos que ya tenía activos")
    dice = pide.parse_args()
    carpeta = Path(os.environ.get("ESTADO_DIR", Path(__file__).resolve().parents[2] / "datos"))
    acceso = Acceso(Base(carpeta / "ordenes.sqlite3"))
    try:
        persona, llave = acceso.crear_llave(dice.nombre, "jefa", CONSOLA, desde_consola=True)
        if dice.anular:
            acceso.anular(persona.id, CONSOLA)
            persona, llave = acceso.crear_llave(dice.nombre, "jefa", CONSOLA, desde_consola=True)
            print("Los equipos que tenía activos ya no entran.")
    except NombreInvalido:
        raise SystemExit("Ese nombre no sirve: escribe entre 1 y 40 letras.") from None
    print(f"Llave de jefa para {persona.nombre} (sirve una vez y vence en {VIDA_LLAVE.days} días):\n\n  {llave}\n")


if __name__ == "__main__":
    main()
