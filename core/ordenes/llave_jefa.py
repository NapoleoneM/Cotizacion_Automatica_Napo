"""La primera llave. La app no puede darla porque todavía no hay nadie con permiso; se pide en la consola del servidor:

docker compose exec calculadora python -m core.ordenes.llave_jefa "Nombre de la jefa"
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .acceso import VIDA_LLAVE, Acceso, NombreInvalido
from .base import Base


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('Uso: python -m core.ordenes.llave_jefa "Nombre de la jefa"')
    carpeta = Path(os.environ.get("ESTADO_DIR", Path(__file__).resolve().parents[2] / "datos"))
    try:
        persona, llave = Acceso(Base(carpeta / "ordenes.sqlite3")).crear_llave(
            sys.argv[1], "jefa", "consola del servidor", desde_consola=True
        )
    except NombreInvalido:
        raise SystemExit("Ese nombre no sirve: escribe entre 1 y 40 letras.") from None
    print(f"Llave de jefa para {persona.nombre} (sirve una vez y vence en {VIDA_LLAVE.days} días):\n\n  {llave}\n")


if __name__ == "__main__":
    main()
