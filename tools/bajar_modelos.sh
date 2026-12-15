#!/usr/bin/env bash
# Baja los modelos con que se leen las capturas de Órdenes (30 MB) a ./modelos, y comprueba su huella.
# Se corre una vez por equipo, antes de construir la imagen:  bash tools/bajar_modelos.sh
# No van en git por su peso. Si una huella no coincide, borra el archivo y se detiene.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
BASE=https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0
declare -A DE=(
  [PP-OCRv6_det_small.mnn]=mnn/PP-OCRv6/det/PP-OCRv6_det_small.mnn
  [PP-OCRv6_rec_small.mnn]=mnn/PP-OCRv6/rec/PP-OCRv6_rec_small.mnn
  [ppocrv6_dict.txt]=paddle/PP-OCRv6/rec/PP-OCRv6_rec_small/ppocrv6_dict.txt
)
mkdir -p modelos
while read -r huella nombre; do
  if [ -f "modelos/$nombre" ] && echo "$huella  modelos/$nombre" | sha256sum --check --status; then echo "ya está: $nombre"; continue; fi
  curl --fail --location --proto '=https' --proto-redir '=https' --retry 3 --progress-bar -o "modelos/$nombre.parcial" "$BASE/${DE[$nombre]}"
  if ! echo "$huella  modelos/$nombre.parcial" | sha256sum --check --status; then
    rm -f "modelos/$nombre.parcial"; echo "HUELLA DISTINTA: $nombre (borrado). No sigas."; exit 1
  fi
  mv "modelos/$nombre.parcial" "modelos/$nombre"; echo "ok: $nombre"
done < core/ordenes/modelos.sha256
