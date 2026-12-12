#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/run

stop_group() {
  local name="$1" pidfile="data/run/$1.pid" pid
  [[ -f "$pidfile" ]] || { echo "$name: not running"; return 0; }
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [[ -z "${pid:-}" ]] || ! kill -0 "$pid" 2>/dev/null; then
    echo "$name: stale pid"
    rm -f "$pidfile"
    return 0
  fi
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
  for _ in $(seq 1 30); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.2
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null
    echo "$name: force killed"
  else
    echo "$name: stopped"
  fi
  rm -f "$pidfile"
}

stop_group worker
stop_group api

# Catch orphans from an interrupted previous start (only this project's commands).
pkill -f "uvicorn server.app:app --host 127.0.0.1" 2>/dev/null || true
pkill -f "python -m server.worker" 2>/dev/null || true
exit 0
