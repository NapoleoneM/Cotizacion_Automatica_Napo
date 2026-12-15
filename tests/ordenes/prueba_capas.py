"""El dominio no depende de nadie, y la lectura solo del dominio. Se mira el código, no la intención."""

import ast
from pathlib import Path

PAQUETE = Path(__file__).resolve().parents[2] / "core" / "ordenes"
PERMITIDO = {"dominio": set(), "lectura": {"dominio"}}
PUROS = {"dominio"}
ESTANDAR_PURO = {
    "__future__", "calendar", "collections", "dataclasses", "datetime", "decimal", "enum", "re", "typing", "unicodedata", "statistics",
}  # fmt: skip


def importados(archivo: Path):
    for nodo in ast.walk(ast.parse(archivo.read_text("utf-8"))):
        if isinstance(nodo, ast.Import):
            yield from ((0, a.name) for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom):
            yield nodo.level, nodo.module or ""


def prueba_contratos_de_import():
    for capa, puede in PERMITIDO.items():
        for archivo in (PAQUETE / capa).rglob("*.py"):
            for nivel, modulo in importados(archivo):
                raiz = modulo.split(".")[0]
                if nivel == 2:
                    assert raiz in puede, f"{archivo.name} importa {modulo}"
                elif raiz == "core":
                    raise AssertionError(f"{archivo.name}: import absoluto del propio paquete")
                elif nivel == 0 and capa in PUROS:
                    assert raiz in ESTANDAR_PURO, f"{archivo.name} (dominio puro) importa {modulo}"


def prueba_la_calculadora_no_carga_el_motor_de_lectura():
    """El motor vive en el proceso del lector. Si la app lo importara, su memoria y su red serían las de la app."""
    for archivo in ("rutas.py", "almacen.py", "acceso.py", "base.py", "libro.py", "cliente_lector.py", "tiempo.py"):
        for nivel, modulo in importados(PAQUETE / archivo):
            assert modulo.split(".")[0] not in {"rapidocr", "MNN", "cv2", "numpy"}, f"{archivo}: {modulo}"
            assert not (nivel and modulo.startswith("lectura") and modulo != "lectura.limites"), f"{archivo}: {modulo}"


def prueba_solo_el_lector_conoce_rapidocr():
    for archivo in PAQUETE.rglob("*.py"):
        if archivo.name != "ocr.py":
            assert not any(m.split(".")[0] in {"rapidocr", "MNN"} for _, m in importados(archivo)), archivo.name
