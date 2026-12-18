from __future__ import annotations

import argparse
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from typing import Any

from . import config, dates, db, digest, iknow

TEXT_PARSE = True
KNOWLEDGE_STORY_STATUSES = ("verified", "mostly")


def _prefix() -> str:
    return config.IKNOW_PREFIX.rstrip("/") or "/inews"


def _iso_day(value: str | None, fallback: str = "") -> str:
    text = dates.canonical_iso(value) or str(value or "").strip() or fallback
    if not text:
        return "unknown"
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(dates.TZ).date().isoformat()
    except ValueError:
        return "unknown"


def story_day_path(day: str) -> str:
    return f"{_prefix()}/knowledge/stories/{day}.md"


def digest_path(day: str) -> str:
    return f"{_prefix()}/knowledge/digests/{day}.md"


def _client_local() -> Any:
    local = threading.local()
    if not hasattr(local, "client"):
        local.client = iknow.client()
    return local


def _upload(path: str, data: bytes, *, kind: str, object_id: str) -> dict[str, Any]:
    client = _client_local().client
    digest_value = iknow.content_sha256(data)
    receipt = client.upload_bytes(
        path,
        data,
        parse=TEXT_PARSE,
        submission=iknow.submission_id(kind, object_id, digest_value),
        overwrite=True,
        content_type="text/markdown; charset=utf-8",
    )
    return {"receipt": receipt, "hash": digest_value, "size": len(data), "path": path}


def _record_sync(
    conn,
    kind: str,
    object_id: str,
    path: str,
    content_hash: str,
    size: int,
    receipt: dict[str, Any] | None = None,
    *,
    status: str = "",
    error: str = "",
) -> None:
    now = db.now()
    job_id = int((receipt or {}).get("job_id") or 0)
    if status:
        state = status
    elif receipt:
        processing = str(receipt.get("processing") or "")
        if processing in {"done", "skipped", "reused"}:
            state = "done"
        elif processing == "failed":
            state = "failed"
        else:
            state = "uploaded"
    else:
        state = "pending"
    conn.execute(
        """INSERT INTO iknow_sync(kind,object_id,path,content_hash,size,status,job_id,error,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(kind,object_id) DO UPDATE SET
             path=excluded.path, content_hash=excluded.content_hash, size=excluded.size,
             status=excluded.status, job_id=excluded.job_id, error=excluded.error,
             updated_at=excluded.updated_at""",
        (kind, object_id, path, content_hash, int(size), state, job_id, error, now),
    )


def _sync_row(conn, kind: str, object_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM iknow_sync WHERE kind=? AND object_id=?", (kind, object_id)
    ).fetchone()
    return dict(row) if row else None


def _story_section(story: dict[str, Any], conn) -> str:
    title = str(story.get("title_zh") or story.get("title") or "").strip()
    summary = str(story.get("summary_zh") or story.get("summary") or "").strip()
    lines = [
        f"## {story.get('id')} {title}",
        "",
        f"- 状态: {story.get('status')} | 置信度: {story.get('confidence')} | 分类: {story.get('category')}",
        f"- 发布时间: {story.get('first_published_at') or story.get('first_seen') or ''}",
        f"- 详情: /story/{story.get('id')}",
        "",
    ]
    if summary:
        lines += [summary, ""]
    claims = conn.execute(
        "SELECT text,status FROM claims WHERE story_id=? AND status='supported' ORDER BY importance DESC,id LIMIT 5",
        (story["id"],),
    ).fetchall()
    if claims:
        lines.append("支持性声明:")
        for c in claims:
            lines.append(f"- {c['text']}")
        lines.append("")
    items = conn.execute(
        """SELECT i.title, i.url, i.original_url, COALESCE(s.name, i.source_key) source_name
           FROM items i LEFT JOIN sources s ON s.key=i.source_key
           WHERE i.story_id=? ORDER BY i.id LIMIT 4""",
        (story["id"],),
    ).fetchall()
    if items:
        lines.append("来源:")
        for it in items:
            lines.append(f"- {it['source_name']}: {it['url']} (原文 {it['original_url'] or ''})")
        lines.append("")
    return "\n".join(lines).strip()


def render_story_day_doc(day: str, stories: list[dict[str, Any]], conn) -> str:
    lines = [
        f"# inews 已核实事件知识卡 {day}",
        "",
        f"- 日期: {day} (Asia/Shanghai)",
        f"- 事件数: {len(stories)}",
        "- 说明: 仅收录 verified / mostly 事件；原始新闻和媒体从本地 inews 读取。",
        "",
    ]
    for story in stories:
        lines.append(_story_section(story, conn))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_digest_doc(data: dict[str, Any]) -> str:
    lines = [
        f"# inews AI 日报 {data.get('date')}",
        "",
        f"- 日期: {data.get('date')} ({data.get('label')})",
        f"- 窗口: {data.get('start')} ~ {data.get('end')}",
        f"- 生成时间: {data.get('generated_at')}",
        "",
    ]
    for section in data.get("sections") or []:
        lines.append(f"## {section.get('topic') or section.get('domain') or '其他'}")
        lines.append("")
        for story in section.get("stories") or []:
            lines.append(f"### {story.get('id')} {story.get('title') or ''}")
            lines.append(f"- 状态: {story.get('status')} | 置信度: {story.get('confidence')}")
            if story.get("url"):
                lines.append(f"- 详情: {story.get('url')}")
            lines.append("")
            summary = story.get("summary") or ""
            if summary:
                lines.append(summary)
                lines.append("")
    return "\n".join(lines).strip() + "\n"


def _story_rows(conn, days: int | None) -> list[dict[str, Any]]:
    marks = ",".join("?" for _ in KNOWLEDGE_STORY_STATUSES)
    where = [f"s.status IN ({marks})"]
    params: list[Any] = list(KNOWLEDGE_STORY_STATUSES)
    if days:
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        where.append("COALESCE(NULLIF(s.first_published_at,''),s.first_seen)>=?")
        params.append(cutoff)
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT s.* FROM stories s WHERE {' AND '.join(where)} ORDER BY s.id",
            tuple(params),
        ).fetchall()
    ]


def sync_stories(
    conn=None,
    *,
    days: int | None = None,
    limit: int | None = None,
    force: bool = False,
    workers: int = 8,
) -> dict[str, int]:
    """Sync daily story knowledge documents (one compact document per day)."""
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "skipped": 0, "failed": 0, "stories": 0}
    try:
        rows = _story_rows(conn, days)
        counts["stories"] = len(rows)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for story in rows:
            day = _iso_day(str(story.get("first_published_at") or ""), fallback=_iso_day(str(story.get("first_seen") or "")))
            if day != "unknown":
                grouped.setdefault(day, []).append(story)
        day_list = sorted(grouped, reverse=True)
        if limit:
            day_list = day_list[:limit]
        work: list[dict[str, Any]] = []
        for day in day_list:
            counts["checked"] += 1
            doc = render_story_day_doc(day, grouped[day], conn).encode("utf-8")
            h = iknow.content_sha256(doc)
            path = story_day_path(day)
            existing = _sync_row(conn, "knowledge_story_day", day)
            if (not force and existing and existing.get("path") == path
                    and existing.get("content_hash") == h
                    and existing.get("status") in {"uploaded", "done", "processing"}):
                counts["skipped"] += 1
                continue
            work.append({"day": day, "doc": doc, "hash": h, "path": path})
        if work:
            lock = threading.Lock()
            def one(item: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | Exception]:
                try:
                    return item, _upload(item["path"], item["doc"], kind="knowledge_story_day", object_id=item["day"])
                except Exception as exc:
                    return item, exc
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futures = [pool.submit(one, item) for item in work]
                for fut in as_completed(futures):
                    item, result = fut.result()
                    if isinstance(result, Exception):
                        counts["failed"] += 1
                        _record_sync(conn, "knowledge_story_day", item["day"], item["path"], item["hash"],
                                     len(item["doc"]), status="failed",
                                     error=f"{type(result).__name__}: {str(result)[:160]}")
                    else:
                        counts["uploaded"] += 1
                        _record_sync(conn, "knowledge_story_day", item["day"], result["path"],
                                     result["hash"], result["size"], receipt=result["receipt"])
                    with lock:
                        conn.commit()
        return counts
    finally:
        if own:
            conn.close()


def sync_digests(
    conn=None,
    *,
    dates_list: list[str] | None = None,
    days: int = 30,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "skipped": 0, "failed": 0}
    try:
        if dates_list is None:
            cutoff = (datetime.now(UTC) - timedelta(days=max(1, days))).isoformat(timespec="seconds")
            raw = conn.execute(
                """SELECT DISTINCT COALESCE(NULLIF(first_published_at,''),first_seen) d
                   FROM stories WHERE COALESCE(NULLIF(first_published_at,''),first_seen)>=?
                   ORDER BY d DESC""",
                (cutoff,),
            ).fetchall()
            dates_list = sorted(
                {_iso_day(str(r["d"] or "")) for r in raw if r["d"] and _iso_day(str(r["d"] or "")) != "unknown"},
                reverse=True,
            )
            if limit:
                dates_list = dates_list[:limit]
        for day in dates_list:
            counts["checked"] += 1
            path = digest_path(day)
            try:
                data = digest.build_digest("daily", day)
                doc = render_digest_doc(data).encode("utf-8")
                h = iknow.content_sha256(doc)
                existing = _sync_row(conn, "digest", day)
                if (not force and existing and existing.get("path") == path
                        and existing.get("content_hash") == h
                        and existing.get("status") in {"uploaded", "done", "processing"}):
                    counts["skipped"] += 1
                    continue
                res = _upload(path, doc, kind="digest", object_id=day)
                _record_sync(conn, "digest", day, path, h, len(doc), receipt=res["receipt"])
                counts["uploaded"] += 1
                conn.commit()
            except Exception as exc:
                counts["failed"] += 1
                _record_sync(conn, "digest", day, path, "", 0, status="failed",
                             error=f"{type(exc).__name__}: {str(exc)[:160]}")
                conn.commit()
        return counts
    finally:
        if own:
            conn.close()


def poll_jobs(conn=None, *, wait: bool = False, timeout: float = 300.0) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM iknow_sync WHERE job_id>0 AND status IN ('uploaded','processing','pending') ORDER BY updated_at DESC"
        ).fetchall()]
        if not rows:
            return {"pending": 0, "updated": 0, "statuses": {}}
        with iknow.client() as client:
            deadline = datetime.now(UTC).timestamp() + timeout
            while True:
                jobs: dict[int, dict[str, Any]] = {}
                ids = [int(r["job_id"]) for r in rows if r.get("job_id")]
                for i in range(0, len(ids), 500):
                    chunk = ids[i:i + 500]
                    for job in client.jobs(chunk, limit=len(chunk)):
                        jobs[int(job["id"])] = job
                active = 0
                for row in rows:
                    job = jobs.get(int(row["job_id"]))
                    if not job:
                        continue
                    stage = str(job.get("stage") or "")
                    if stage in {"done", "failed"}:
                        conn.execute(
                            "UPDATE iknow_sync SET status=?, error=?, updated_at=? WHERE kind=? AND object_id=?",
                            ("done" if stage == "done" else "failed", str(job.get("error") or ""), db.now(), row["kind"], row["object_id"]),
                        )
                    else:
                        conn.execute(
                            "UPDATE iknow_sync SET status='processing', updated_at=? WHERE kind=? AND object_id=?",
                            (db.now(), row["kind"], row["object_id"]),
                        )
                        active += 1
                conn.commit()
                if not wait or active == 0 or datetime.now(UTC).timestamp() >= deadline:
                    break
                time.sleep(1.0)
        statuses = {str(r["status"]): int(r["n"]) for r in conn.execute(
            "SELECT status, COUNT(*) n FROM iknow_sync GROUP BY status"
        ).fetchall()}
        return {"pending": len(rows), "updated": len(ids), "statuses": statuses}
    finally:
        if own:
            conn.close()


def sync_knowledge(
    conn=None,
    *,
    days: int | None = None,
    story_limit: int | None = None,
    digest_days: int = 30,
    digest_limit: int | None = None,
    force: bool = False,
    workers: int = 8,
) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        stories = sync_stories(conn=conn, days=days, limit=story_limit, force=force, workers=workers)
        digests = sync_digests(conn=conn, days=digest_days, limit=digest_limit, force=force)
        return {"stories": stories, "digests": digests}
    finally:
        if own:
            conn.close()


def sync_recent(*, days: int = 2, wait: bool = False) -> dict[str, Any]:
    if not iknow.enabled():
        return {"enabled": False}
    conn = db.connect()
    try:
        result = sync_knowledge(
            conn=conn,
            days=max(2, days + 1),
            digest_days=max(2, days + 1),
            digest_limit=2,
            workers=4,
        )
        if wait or result["stories"]["uploaded"] or result["digests"]["uploaded"]:
            result["jobs"] = poll_jobs(conn=conn, wait=wait, timeout=60.0)
        result["enabled"] = True
        return result
    finally:
        conn.close()


def status_summary(conn=None) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        sync = {
            f"{r['kind']}:{r['status']}": int(r["n"])
            for r in conn.execute(
                "SELECT kind,status,COUNT(*) n FROM iknow_sync GROUP BY kind,status ORDER BY kind,status"
            ).fetchall()
        }
        media = conn.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(bytes),0) b FROM media WHERE status='cached'"
        ).fetchone()
        return {
            "enabled": iknow.enabled(),
            "prefix": _prefix(),
            "knowledge_prefix": f"{_prefix()}/knowledge",
            "sync": sync,
            "local_media_cached": int(media["n"]),
            "local_media_files": int(conn.execute(
                "SELECT COUNT(*) FROM media WHERE status='cached' AND COALESCE(local_path,'')!=''"
            ).fetchone()[0]),
            "local_media_mb": round(float(media["b"] or 0) / 1048576.0, 1),
            "knowledge_stories": int(conn.execute(
                "SELECT COUNT(*) FROM stories WHERE status IN ('verified','mostly')"
            ).fetchone()[0]),
            "knowledge_days": len({
                _iso_day(str(r["d"] or ""))
                for r in conn.execute(
                    "SELECT COALESCE(NULLIF(first_published_at,''),first_seen) d FROM stories WHERE status IN ('verified','mostly')"
                )
                if _iso_day(str(r["d"] or "")) != "unknown"
            }),
        }
    finally:
        if own:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync curated inews knowledge to iknow /inews/knowledge")
    parser.add_argument("--stories", action="store_true")
    parser.add_argument("--digests", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--days", type=int, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--digest-days", type=int, default=30)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--poll", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    db.init_db()
    conn = db.connect()
    try:
        if args.status:
            result: Any = status_summary(conn)
            print(json.dumps(result, ensure_ascii=False, indent=2 if args.json else None))
            return 0
        if not iknow.enabled():
            print("iknow not configured: set IKNOW_BASE_URL and IKNOW_API_KEY")
            return 2
        if not (args.stories or args.digests or args.poll):
            args.all = True
        result: dict[str, Any] = {}
        if args.stories or args.all:
            result["stories"] = sync_stories(
                conn=conn, days=args.days, limit=args.limit, force=args.force, workers=args.workers,
            )
        if args.digests or args.all:
            result["digests"] = sync_digests(
                conn=conn, days=args.digest_days, limit=args.limit, force=args.force,
            )
        if args.poll or args.wait:
            result["jobs"] = poll_jobs(conn=conn, wait=args.wait, timeout=600.0)
        print(json.dumps(result, ensure_ascii=False, indent=2 if args.json else None))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
