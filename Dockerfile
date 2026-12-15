FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Dependencias primero (mejor cacheo de capas). Con huella: si un paquete no es
# exactamente el revisado, la imagen no se construye.
COPY requirements-servidor.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-servidor.txt

# El motor de lectura trae marcada su pila como ejecutable y la glibc de Debian
# 13 no carga así una librería. Se quita la marca y se prueba que carga.
COPY tools/quitar_pila_ejecutable.py /tmp/
RUN python /tmp/quitar_pila_ejecutable.py "$(python -c 'import site; print(site.getsitepackages()[0])')" \
 && python -c "import cv2, MNN, rapidocr" && rm /tmp/quitar_pila_ejecutable.py

# Código de la app (las credenciales NO se copian: se montan como volumen)
COPY app.py .
COPY core/ ./core/
COPY static/ ./static/

# Modelos de lectura de Órdenes: se bajan antes con  bash tools/bajar_modelos.sh
COPY modelos/ ./modelos/
RUN cd modelos && sha256sum --check --strict ../core/ordenes/modelos.sha256

# Usuario sin privilegios: si algún día una dependencia resulta vulnerable,
# el proceso no corre como root dentro del contenedor.
# El credenciales.json montado debe ser legible por uid 1000:
#   chown 1000:1000 credentials/credenciales.json   (en el servidor)
RUN useradd --uid 1000 --no-create-home appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
