"""Quita a las librerías de MNN la marca de «pila ejecutable».

MNN 3.6.2 la trae puesta porque parte de su ensamblador no declara que no la necesita. glibc 2.41 en adelante se niega
a cargar así una librería, y habilitarla (GLIBC_TUNABLES) bajaría una protección de todo el proceso. Aquí se cambia
un solo bit del encabezado del archivo: el permiso de ejecución de la pila. El código no se toca.
  python quitar_pila_ejecutable.py <carpeta site-packages>
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

PT_GNU_STACK, PF_X = 0x6474E551, 1


def quitar(archivo: Path) -> bool:
    with archivo.open("r+b") as f:
        cabecera = f.read(64)
        if cabecera[:6] != b"\x7fELF\x02\x01":  # solo ELF de 64 bits, little endian
            return False
        (inicio,) = struct.unpack_from("<Q", cabecera, 32)
        tamano, cuantos = struct.unpack_from("<HH", cabecera, 54)
        for i in range(cuantos):
            f.seek(inicio + i * tamano)
            tipo, permisos = struct.unpack("<II", f.read(8))
            if tipo == PT_GNU_STACK and permisos & PF_X:
                f.seek(inicio + i * tamano + 4)
                f.write(struct.pack("<I", permisos & ~PF_X))
                return True
    return False


def main() -> None:
    for archivo in sorted(Path(sys.argv[1]).glob("_mnncengine*.so")):
        print(f"{archivo.name}: {'marca quitada' if quitar(archivo) else 'ya estaba bien'}")


if __name__ == "__main__":
    main()
