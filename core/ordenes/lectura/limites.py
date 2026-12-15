"""Lo que se acepta como captura. Aparte de `imagen` para que la calculadora lo use sin cargar el motor de lectura."""

FORMATOS = ("PNG", "JPEG", "WEBP")
TIPOS = ("image/png", "image/jpeg", "image/webp")
MAX_BYTES = 1_000_000  # por debajo del tope de Traefik (1 MiB): así nunca pasa por su disco
MAX_PUNTOS = 16_000_000
LADO_MINIMO, LADO_MAXIMO = 80, 8_000
