#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8791}"
if [[ -f .env ]]; then
  env_port="$(grep -E '^PORT=' .env | tail -1 | cut -d= -f2 | tr -d '[:space:]' || true)"
  [[ -n "${env_port:-}" ]] && PORT="$env_port"
fi

for name in api worker; do
  pidfile="data/run/$name.pid"
  if [[ -f "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    echo "$name: running (pid $(cat "$pidfile"))"
  else
    echo "$name: not running"
  fi
done

echo "---"
if curl -s --max-time 3 "http://127.0.0.1:${PORT}/api/health" | python3 -m json.tool 2>/dev/null; then
  echo "---"
  curl -s --max-time 3 "http://127.0.0.1:${PORT}/api/bootstrap" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print("stories:",d["stats"]["stories"],"verified:",d["stats"]["verified"],"spent: ¥%.4f"%d["budget"]["spent"],"worker_live:",d["worker_live"])' 2>/dev/null || true
else
  echo "API http://127.0.0.1:${PORT} unreachable"
fi
