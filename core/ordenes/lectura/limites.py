"""Lo que se acepta como captura. Aparte de `imagen` para que la calculadora lo use sin cargar el motor de lectura."""

FORMATOS = ("PNG", "JPEG", "WEBP")
TIPOS = ("image/png", "image/jpeg", "image/webp")
MAX_BYTES = 1_000_000  # por debajo del tope de Traefik (1 MiB): así nunca pasa por su disco
MAX_PUNTOS = 8_300_000  # cabe una pantalla 4K entera (3840 × 2160); con más, el lector pasa de 500 MB
LADO_MINIMO, LADO_MAXIMO = 80, 8_000
ANCHO_MAXIMO = 5_000  # más ancha, la franja de búsqueda ya no puede bajar más y la memoria sube
