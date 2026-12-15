"""La calculadora completa con datos inventados: sin Google, sin red y con una base de datos propia y desechable.

  python tests/servidor_prueba.py <puerto> <carpeta de datos>

Solo escucha en 127.0.0.1. Los PIN son de prueba y no existen en ningún servidor.
"""

import os
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
PIN, PIN_JEFA = "4821", "9173"
AHORA = datetime(2026, 12, 15, 13, 4)  # martes

TARIFAS = [
    {"calidad": c, "peso_min": 0.0, "peso_max": 500.0, "valor_gr": v, "costo_gr": v * 0.65, "usd_gr": 202, "joyerias_gr": 405000, "mayor_gr": 425000}  # noqa: E501
    for c, v in (("Nacional Corriente", 532000), ("Recargo +1", 630000))
]  # fmt: skip
PRECIOS = {
    "Nacional": {"Corriente": 410000, "Especial": 430000, "Fabricación": 450000},
    "Italiano": {f"Recargo +{n}": 460000 + n * 20000 for n in range(1, 6)},
    "Bolas": {"Lisa contado": 470000, "Diamantada contado": 490000},
}
EQUIPO = [
    ("Marta", "Red social", 1),
    ("Pablo", "Página web", 1),
    ("Nora", "Red social", 2),
    ("Ciro", "Venta presencial", 2),
    ("Lía", "Soporte", 2),
]


def _tabla():
    def celda(r, c, texto, cs=1, bg="#FFFFFF", fg="#000000"):
        return {"r": r, "c": c, "rs": 1, "cs": cs, "texto": texto, "bg": bg, "fg": fg, "bold": cs > 1, "tam": 10, "align": "CENTER"}

    celdas = [celda(1, 1, "CLIENTE", 8, "#000000", "#FFFFFF"), celda(1, 19, "DÓLAR", 8, "#000000", "#FFFFFF"), celda(1, 29, "NEOROS", 5)]
    celdas += [celda(r, c, f"${r * 10 + c}.000") for r in range(2, 24) for c in (*range(1, 9), *range(19, 27))]
    for col, texto in ((6, "JOYERÍAS"), (15, "MAYORISTAS")):
        celdas += [celda(27, col, texto, 3), celda(28, col, "Tipo"), celda(29, col, "Corriente"), celda(29, col + 1, "$410.000")]
    return {"col_px": [80] * 34, "row_px": [22] * 46, "celdas": celdas}


class _Fijo(datetime):
    @classmethod
    def now(cls, tz=None):
        return AHORA if tz is None else datetime.now(tz)


def congelar_hora():
    """Siempre es el mismo martes. Va antes de importar la app: sus módulos toman `ahora` al cargar."""
    sys.path.insert(0, str(RAIZ))
    from core.ordenes import tiempo

    tiempo.ahora = lambda: AHORA.replace(tzinfo=tiempo.COLOMBIA)


def crear(carpeta, **entorno):
    """Importa la app ya aislada. Devuelve el módulo."""
    os.environ.update(
        {
            "ESTADO_DIR": str(carpeta),
            "APP_PIN": PIN,
            "APP_PIN_JEFA": PIN_JEFA,
            "PIN_COOKIE_SECURE": "0",
            "TORRE_TOKEN": "",
            "GOOGLE_CREDS": "",
            **entorno,
        }
    )
    congelar_hora()
    import app as calculadora
    from core import almacen

    calculadora.obtener_precios_sheets = lambda _: {"exito": True, "datos": PRECIOS, "tarifas_faltantes": []}
    calculadora.obtener_tarifas_gramo = lambda _: {"exito": True, "tarifas": TARIFAS, "calidades": [t["calidad"] for t in TARIFAS]}
    calculadora.obtener_tabla_precios = lambda _: {"exito": True, "tabla": _tabla()}
    calculadora.obtener_horario = lambda _: {"error": "sin hoja en las pruebas"}
    calculadora.datetime = almacen.datetime = _Fijo
    for nombre, rol, turno in EQUIPO:
        almacen.guardar_persona(nombre, rol, turno)
    almacen.marcar_visto("Marta")
    almacen.marcar_visto("Pablo")
    almacen.marcar_estado("Nora", "almuerzo")
    almacen.marcar_estado("Ciro", "presencial")
    almacen.reportar_novedad("Lía", "Cita médica", "vuelve a las 3", "Marta")
    almacen.registrar_ajuste("Pablo", "tarde", None, "11:00", "trámite", "Marta")
    return calculadora


if __name__ == "__main__":
    import uvicorn

    puerto, carpeta = int(sys.argv[1]), Path(sys.argv[2])
    carpeta.mkdir(parents=True, exist_ok=True)
    uvicorn.run(crear(carpeta).app, host="127.0.0.1", port=puerto, log_level="warning")
