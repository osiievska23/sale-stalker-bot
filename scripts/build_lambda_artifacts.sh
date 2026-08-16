#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT_DIR}/build"
BACKEND_STAGING="${BUILD_DIR}/backend/package"
LAYER_STAGING="${BUILD_DIR}/layer/python"
PYTHON_BIN="${PYTHON_BIN:-python3.12}"

rm -rf "${BUILD_DIR}/backend" "${BUILD_DIR}/layer"
rm -f "${BUILD_DIR}/backend.zip" "${BUILD_DIR}/common-layer.zip"
mkdir -p "${BACKEND_STAGING}" "${LAYER_STAGING}"

cp -R "${ROOT_DIR}/vo-ss-backend/src/." "${BACKEND_STAGING}/"
find "${BACKEND_STAGING}" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "${BACKEND_STAGING}" -type f -name "*.pyc" -delete

"${PYTHON_BIN}" -m pip install \
  --requirement "${ROOT_DIR}/layers/common/requirements.txt" \
  --target "${LAYER_STAGING}" \
  --platform manylinux2014_x86_64 \
  --implementation cp \
  --python-version 3.12 \
  --abi cp312 \
  --only-binary=:all: \
  --no-compile \
  --upgrade

(cd "${BACKEND_STAGING}" && zip -qr "${BUILD_DIR}/backend.zip" .)
(cd "${BUILD_DIR}/layer" && zip -qr "${BUILD_DIR}/common-layer.zip" python)

echo "Built ${BUILD_DIR}/backend.zip"
echo "Built ${BUILD_DIR}/common-layer.zip"
