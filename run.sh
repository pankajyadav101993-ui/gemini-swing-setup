#!/usr/bin/env bash
set -euo pipefail

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR/backend"

PORT="${PORT:-8080}"
echo "=========================================================="
echo "  GEMINI SWING SETUP — NSE SCREENER & ANTI-TRAP ENGINE    "
echo "  Light Institutional Portal on http://127.0.0.1:${PORT}   "
echo "=========================================================="

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
