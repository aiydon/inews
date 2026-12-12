#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/run data/logs data/repos data/cache

PORT="${PORT:-8791}"
if [[ -f .env ]]; then
  env_port="$(grep -E '^PORT=' .env | tail -1 | cut -d= -f2 | tr -d '[:space:]' || true)"
  [[ -n "${env_port:-}" ]] && PORT="$env_port"
fi

alive() {
  local pid="$1"
  [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null
}

if [[ -f data/run/api.pid ]] && alive "$(cat data/run/api.pid)"; then
  echo "API already running (pid $(cat data/run/api.pid))"
else
  rm -f data/run/api.pid
  setsid uv run uvicorn server.app:app --host 127.0.0.1 --port "$PORT" \
    >> data/logs/api.log 2>&1 &
  echo $! > data/run/api.pid
  echo "API starting (pid $(cat data/run/api.pid), port $PORT)"
fi

if [[ -f data/run/worker.pid ]] && alive "$(cat data/run/worker.pid)"; then
  echo "worker already running (pid $(cat data/run/worker.pid))"
else
  rm -f data/run/worker.pid
  setsid uv run python -m server.worker >> data/logs/worker.log 2>&1 &
  echo $! > data/run/worker.pid
  echo "worker starting (pid $(cat data/run/worker.pid))"
fi

for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo ""
    echo "  FactLayer: http://127.0.0.1:${PORT}"
    echo "  stop:      make stop"
    echo ""
    exit 0
  fi
  sleep 0.5
done

echo "API failed to become healthy. Check data/logs/api.log" >&2
if [[ -f data/run/worker.pid ]]; then
  kill -TERM -- "-$(cat data/run/worker.pid)" 2>/dev/null || true
  rm -f data/run/worker.pid
fi
tail -n 30 data/logs/api.log >&2 || true
exit 1
