#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="python3"
if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
fi

if [ "${1:-}" = "--dev" ]; then
  echo "[Dev] 启动 FastAPI 后端 (http://localhost:8000) 与 Vite 前端 (http://localhost:5173)..."
  "$PYTHON_BIN" -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000 &
  BACKEND_PID=$!
  trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT
  cd "$ROOT_DIR/frontend"
  npm run dev -- --host 0.0.0.0
else
  if [ ! -d "$ROOT_DIR/frontend/dist" ]; then
    echo "[Build] 未检测到 frontend/dist，正在自动构建前端..."
    (cd "$ROOT_DIR/frontend" && npm install && npm run build)
  fi
  echo "[Prod] 启动一体化选股 Web 服务：http://localhost:8000"
  exec "$PYTHON_BIN" -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
fi
