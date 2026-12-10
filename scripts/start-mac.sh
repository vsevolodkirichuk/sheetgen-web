#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [[ -f "${ROOT_DIR}/backend/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/backend/.env"
  set +a
fi

DEFAULT_PYTHON="/Users/a1/PycharmProjects/airi_work/venvs/sheetgen-u1/bin/python"
if [[ -x "${DEFAULT_PYTHON}" ]]; then
  export PYTHON_BIN="${PYTHON_BIN:-$DEFAULT_PYTHON}"
else
  export PYTHON_BIN="${PYTHON_BIN:-python3.11}"
fi

export PORT="${PORT:-3001}"
export HOST="${HOST:-0.0.0.0}"
export GENERATOR_MODE="${GENERATOR_MODE:-python}"
export SERVE_STATIC="${SERVE_STATIC:-true}"
export SEED_DEMO="${SEED_DEMO:-true}"

if [[ ! -f "${ROOT_DIR}/backend/dist/index.js" ]]; then
  echo "→ Сборка backend..."
  (cd "${ROOT_DIR}/backend" && npm run build)
fi

if [[ ! -f "${ROOT_DIR}/frontend/dist/index.html" ]]; then
  echo "→ Сборка frontend (BASE_PATH=/app/)..."
  (cd "${ROOT_DIR}/frontend" && BASE_PATH=/app/ npm run build)
fi

echo "→ Запуск Sheetgen Web на http://127.0.0.1:${PORT}/app/ (генератор: ${GENERATOR_MODE})"
echo "→ Демо-аккаунт: demo@sheetgen.local / demo1234"
exec node "${ROOT_DIR}/backend/dist/index.js"
