#!/usr/bin/env bash
# Start TRC report generator UI (FastAPI) on the analysis host.
set -euo pipefail
ROOT="${TRACE_ROOT:-/opt/cephci-trace}"
PORT="${TRACE_UI_PORT:-8080}"
HOST="${TRACE_UI_HOST:-0.0.0.0}"
cd "$ROOT"
# Load LLM / GitHub tokens for the UI process
if [[ -f "$ROOT/config/trace.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/config/trace.env"
  set +a
fi
export PYTHONPATH="$ROOT:${PYTHONPATH:-}"
exec "$ROOT/.venv/bin/python" -m uvicorn cephci_trace.api:app --host "$HOST" --port "$PORT"
