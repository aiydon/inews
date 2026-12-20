from __future__ import annotations

import asyncio
import fcntl
import signal
from datetime import UTC, datetime, timedelta

from . import config, db, pipeline


def _should_run(conn) -> bool:
    last = db.meta_get(conn, "last_run_at")
    if not last:
        return True
    try:
        return datetime.fromisoformat(last) < datetime.now(UTC) - timedelta(minutes=config.CYCLE_INTERVAL_MIN)
    except Exception:
        return True


async def main() -> None:
    db.init_db()
    lock_path = config.RUN_DIR / "worker.lock"
    lock_file = lock_path.open("w")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[worker] another worker is already running; exiting", flush=True)
        lock_file.close()
        return
    stop = asyncio.Event()

    def _stop(*_a) -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _stop)

    print(f"[worker] started, interval={config.CYCLE_INTERVAL_MIN}min stop=¥{config.BUDGET_STOP_CNY}", flush=True)
    while not stop.is_set():
        conn = db.connect()
        try:
            run = _should_run(conn)
        finally:
            conn.close()
        if run:
            try:
                print(f"[worker] cycle start {db.now()}", flush=True)
                r = await pipeline.run_cycle()
                print(f"[worker] cycle done status={r['status']} verified={r['verified']} repos={r['repos']}"
                      f" error={r['error'][:200]}", flush=True)
            except Exception as e:
                print(f"[worker] cycle crashed: {e}", flush=True)
                await asyncio.sleep(60)
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except TimeoutError:
            pass
    print("[worker] stopped", flush=True)
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()
    except OSError:
        pass


if __name__ == "__main__":
    asyncio.run(main())
