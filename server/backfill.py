from __future__ import annotations

import argparse
import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from . import config, db, ingest, media, queries


def select_items(days: int, limit: int, digest_only: bool = False) -> list[dict[str, Any]]:
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        sql = """SELECT i.id, i.url, i.canonical_url, i.content, i.story_id, i.source_key,
                        src.name source_name
                 FROM items i
                 JOIN stories s ON s.id=i.story_id
                 JOIN sources src ON src.key=i.source_key
                 WHERE i.media_checked_at IS NULL
                   AND COALESCE(i.media_attempts,0)<3
                   AND i.source_key!='github' AND i.source_key NOT LIKE 'arxiv%'"""
        args: list[Any] = []
        if digest_only:
            sql += f" AND (s.status IN {queries.TRUSTED_SQL} OR s.category='开源项目')"
        if days > 0:
            sql += " AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?"
            args.append(cutoff)
        sql += """ ORDER BY CASE s.status WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1 ELSE 2 END,
                             s.heat DESC, i.published_at DESC"""
        if limit > 0:
            sql += " LIMIT ?"
            args.append(limit)
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


async def run_backfill(
    days: int = 7,
    limit: int = 0,
    concurrency: int = 10,
    download_limit: int = 500,
    digest_only: bool = False,
) -> dict[str, Any]:
    db.init_db()
    items = select_items(days, limit, digest_only)
    enriched = 0
    started = time.monotonic()
    if items:
        sem = asyncio.Semaphore(max(1, concurrency))
        client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(20, connect=6),
            headers={"User-Agent": config.USER_AGENT},
            limits=httpx.Limits(max_connections=max(4, concurrency * 2),
                                max_keepalive_connections=max(2, concurrency)),
        )

        async def one(item: dict[str, Any]) -> None:
            nonlocal enriched
            async with sem:
                await ingest.enrich_content(item, force=True, client=client)
                enriched += 1
                if enriched % 100 == 0:
                    print(f"[media] enriched {enriched}/{len(items)} in {time.monotonic() - started:.1f}s",
                          flush=True)

        await asyncio.gather(*(one(it) for it in items))
        await client.aclose()

    cached_total = 0
    counts = {"cached": 0, "remote": 0, "failed": 0, "rejected": 0, "embed": 0}
    while True:
        remaining = download_limit - cached_total if download_limit > 0 else 100
        if remaining <= 0:
            break
        batch = min(100, remaining)
        r = await media.cache_pending(batch, digest_only=digest_only, days=days)
        if r.get("checked", 0) == 0:
            break
        for k in counts:
            counts[k] += int(r.get(k, 0))
        cached_total += int(r.get("checked", 0))
        print(f"[media] downloaded {cached_total}/{download_limit or 'all'} {counts}", flush=True)
        if download_limit <= 0 and r.get("checked", 0) < batch:
            break
    return {
        "items": len(items),
        "enriched": enriched,
        "download": counts,
        "manifest_pending": _pending_media(),
        "seconds": round(time.monotonic() - started, 1),
    }


def _pending_media() -> int:
    conn = db.connect()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM media WHERE status='pending'").fetchone()[0])
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill article media for existing news items")
    parser.add_argument("--days", type=int, default=7, help="0 means all history")
    parser.add_argument("--limit", type=int, default=0, help="0 means all matching items")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--download-limit", type=int, default=500, help="0 means all pending media")
    parser.add_argument("--digest-only", action="store_true", help="only verified/mostly/open-source digest candidates")
    args = parser.parse_args()
    result = asyncio.run(run_backfill(args.days, args.limit, args.concurrency, args.download_limit, args.digest_only))
    print(result)


if __name__ == "__main__":
    main()
