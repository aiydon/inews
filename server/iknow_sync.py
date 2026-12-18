from __future__ import annotations

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import config, dates, db, digest, iknow

TEXT_PARSE = True
MEDIA_PARSE = False


def _prefix() -> str:
    return config.IKNOW_PREFIX.rstrip("/") or "/inews"


def _safe_component(value: str, fallback: str = "unknown") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return cleaned[:80] or fallback


def _iso_day(value: str | None, fallback: str = "") -> str:
    text = dates.canonical_iso(value) or str(value or "").strip()
    if not text:
        text = fallback
    if not text:
        return "unknown"
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(dates.TZ).date().isoformat()
    except ValueError:
        return "unknown"


def article_path(item: dict[str, Any]) -> str:
    inferred = dates.infer_item_date(item)
    day = _iso_day(
        inferred.get("effective_published_at") or item.get("fetched_at") or item.get("first_seen"),
        fallback="unknown",
    )
    source = _safe_component(str(item.get("source_key") or "unknown"))
    return f"{_prefix()}/articles/{day}/{source}/{int(item['id'])}.md"


def story_path(story: dict[str, Any]) -> str:
    day = _iso_day(
        str(story.get("first_published_at") or ""),
        fallback=_iso_day(str(story.get("first_seen") or "")),
    )
    return f"{_prefix()}/stories/{day}/{int(story['id'])}.md"


def media_path(rel: str) -> str:
    rel = rel.lstrip("/")
    return f"{_prefix()}/media/{rel}"


def digest_path(day: str) -> str:
    return f"{_prefix()}/digests/{day}.md"


def _client_local() -> Any:
    local = threading.local()
    if not hasattr(local, "client"):
        local.client = iknow.client()
    return local


def _upload(
    path: str,
    data: bytes,
    *,
    kind: str,
    object_id: str,
    parse: bool,
    content_type: str = "application/octet-stream",
) -> dict[str, Any]:
    client = _client_local().client
    digest_value = iknow.content_sha256(data)
    receipt = client.upload_bytes(
        path,
        data,
        parse=parse,
        submission=iknow.submission_id(kind, object_id, digest_value),
        overwrite=True,
        content_type=content_type,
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


def render_article_doc(item: dict[str, Any], conn=None) -> str:
    inferred = dates.infer_item_date(item)
    title = str(item.get("title") or "").strip() or f"item {item.get('id')}"
    excerpt = str(item.get("excerpt") or "").strip()
    content = str(item.get("content") or "").strip()
    if len(content) > 30000:
        content = content[:30000]
    lines = [
        f"# {title}",
        "",
        f"- 事件ID: {item.get('id') or ''}",
        f"- 渠道: {item.get('source_key') or ''}",
        f"- 原始来源: {item.get('source_name') or item.get('author') or item.get('source_key') or ''}",
        f"- 原文地址: {item.get('url') or ''}",
        f"- 原始链接: {item.get('original_url') or ''}",
        f"- 聚合页: {item.get('aggregate_url') or ''}",
        f"- 发布时间: {inferred.get('published_at') or ''} ({inferred.get('date_status')}/{inferred.get('date_source')})",
        f"- 抓取时间: {item.get('fetched_at') or ''}",
        f"- 所属事件: {item.get('story_id') or ''}",
        "",
    ]
    if excerpt:
        lines += ["## 摘要", "", excerpt, ""]
    if content and content != excerpt:
        lines += ["## 正文", "", content, ""]
    elif content:
        lines += ["## 正文", "", content, ""]
    if conn is not None and item.get("id"):
        rows = conn.execute(
            """SELECT m.id,m.kind,m.iknow_path,m.local_path,m.url FROM media m
               JOIN item_media im ON im.media_id=m.id WHERE im.item_id=? ORDER BY m.id""",
            (item["id"],),
        ).fetchall()
        if rows:
            lines.append("## 媒体")
            lines.append("")
            for row in rows:
                path = row["iknow_path"] or ("/inews/media/" + str(row["local_path"]) if row["local_path"] else "")
                if path:
                    lines.append(f"- {row['kind']} {path}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_story_doc(story: dict[str, Any], conn=None) -> str:
    title = str(story.get("title_zh") or story.get("title") or "").strip()
    summary = str(story.get("summary_zh") or story.get("summary") or "").strip()
    lines = [
        f"# {title}",
        "",
        f"- 事件ID: {story.get('id') or ''}",
        f"- 状态: {story.get('status') or ''}",
        f"- 置信度: {story.get('confidence') or ''}",
        f"- 分类: {story.get('category') or ''}",
        f"- 发布时间: {story.get('first_published_at') or ''}",
        f"- 首次发现: {story.get('first_seen') or ''}",
        f"- 主链接: {story.get('primary_url') or ''}",
        "",
    ]
    if summary:
        lines += ["## 摘要", "", summary, ""]
    if conn is not None and story.get("id"):
        claims = conn.execute(
            "SELECT text,importance,status FROM claims WHERE story_id=? ORDER BY importance DESC,id",
            (story["id"],),
        ).fetchall()
        if claims:
            lines.append("## 可核查声明")
            lines.append("")
            for c in claims:
                lines.append(f"- [{c['status']}] {c['text']}")
            lines.append("")
        items = conn.execute(
            """SELECT i.id,i.source_key,i.title,i.url,i.original_url,i.publisher,
                      i.published_at,i.fetched_at,s.name source_name
               FROM items i LEFT JOIN sources s ON s.key=i.source_key
               WHERE i.story_id=? ORDER BY i.id""",
            (story["id"],),
        ).fetchall()
        if items:
            lines.append("## 来源条目")
            lines.append("")
            for it in items:
                lines.append(
                    f"- [{it['source_key']}] {it['title']} | {it['url']} | 原文 {it['original_url'] or ''}"
                )
            lines.append("")
        for row in conn.execute(
            """SELECT m.id,m.kind,m.iknow_path,m.local_path,m.url
               FROM media m JOIN item_media im ON im.media_id=m.id
               JOIN items i ON i.id=im.item_id WHERE i.story_id=? GROUP BY m.id ORDER BY m.id""",
            (story["id"],),
        ).fetchall():
            path = row["iknow_path"] or ("/inews/media/" + str(row["local_path"]) if row["local_path"] else "")
            if path:
                lines.append(f"- 媒体 {row['kind']} {path}")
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
            title = story.get("title") or ""
            summary = story.get("summary") or ""
            lines.append(f"### {story.get('id')} {title}")
            lines.append(f"- 状态: {story.get('status')} | 置信度: {story.get('confidence')}")
            if story.get("url"):
                lines.append(f"- 详情: {story.get('url')}")
            lines.append("")
            if summary:
                lines.append(summary)
                lines.append("")
    return "\n".join(lines).strip() + "\n"


def _item_rows(conn, days: int | None, limit: int | None, item_ids: list[int] | None = None) -> list[dict[str, Any]]:
    where = ["length(coalesce(i.title,''))>0", "(length(coalesce(i.content,''))+length(coalesce(i.excerpt,''))>0)"]
    args: list[Any] = []
    if item_ids:
        where.append(f"i.id IN ({','.join('?' for _ in item_ids)})")
        args += [int(x) for x in item_ids]
    if days:
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        where.append("COALESCE(NULLIF(i.published_at,''), i.fetched_at)>=?")
        args.append(cutoff)
    sql = f"""SELECT i.*, s.name source_name FROM items i
              LEFT JOIN sources s ON s.key=i.source_key
              WHERE {' AND '.join(where)} ORDER BY i.id DESC"""
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def sync_articles(
    client: iknow.IknowClient | None = None,
    conn=None,
    *,
    days: int | None = None,
    limit: int | None = None,
    force: bool = False,
    wait: bool = False,
    workers: int = 6,
    progress: bool = False,
    parse: bool = True,
) -> dict[str, int]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "stored": 0, "skipped": 0, "failed": 0, "done": 0}
    try:
        rows = _item_rows(conn, days, limit)
        counts["checked"] = len(rows)
        work: list[dict[str, Any]] = []
        for row in rows:
            doc = render_article_doc(row, conn)
            content_hash = iknow.content_sha256(doc.encode("utf-8"))
            path = article_path(row)
            existing = _sync_row(conn, "article", str(row["id"]))
            skip_states = (
                {"uploaded", "done", "processing", "stored_raw"}
                if not parse else {"uploaded", "done", "processing"}
            )
            if not force and existing and existing.get("content_hash") == content_hash and existing.get("status") in skip_states:
                counts["skipped"] += 1
                continue
            work.append({"row": row, "doc": doc.encode("utf-8"), "hash": content_hash, "path": path})
        if not work:
            return counts
        # Each worker uses a thread-local IknowClient.
        def one(item: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
            try:
                res = _upload(
                    item["path"], item["doc"], kind="article",
                    object_id=str(item["row"]["id"]), parse=parse,
                    content_type="text/markdown; charset=utf-8",
                )
                receipt = res["receipt"]
                job_id = int(receipt.get("job_id") or 0)
                job = None
                if wait and job_id and str(receipt.get("processing")) not in {"done", "skipped", "reused"}:
                    job = _client_local().client.wait_job(job_id, timeout=90)
                return item, {"receipt": receipt, "job": job, "hash": res["hash"], "size": res["size"]}, ""
            except Exception as exc:
                return item, None, f"{type(exc).__name__}: {str(exc)[:180]}"
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(one, item) for item in work]
            for future in as_completed(futures):
                item, result, error = future.result()
                if error or not result:
                    counts["failed"] += 1
                    _record_sync(conn, "article", str(item["row"]["id"]), item["path"], item["hash"], len(item["doc"]), status="failed", error=error)
                else:
                    receipt = result["receipt"]
                    job = result.get("job")
                    if not parse:
                        _record_sync(conn, "article", str(item["row"]["id"]), item["path"], item["hash"], len(item["doc"]), status="stored_raw")
                        counts["stored"] += 1
                        counts["uploaded"] += 1
                        counts["done"] += 1
                    elif job:
                        state = "done" if job.get("stage") == "done" else "failed"
                        _record_sync(conn, "article", str(item["row"]["id"]), item["path"], item["hash"], len(item["doc"]), status=state, error=str(job.get("error") or ""))
                        if state == "done":
                            counts["done"] += 1
                        else:
                            counts["failed"] += 1
                    else:
                        _record_sync(conn, "article", str(item["row"]["id"]), item["path"], item["hash"], len(item["doc"]), receipt=receipt)
                        counts["uploaded"] += 1
                        if str(receipt.get("processing")) in {"done", "reused", "skipped"}:
                            counts["done"] += 1
                if progress and (counts["uploaded"] + counts["failed"] + counts["skipped"]) % 50 == 0:
                    print(f"[iknow] articles {counts}")
                conn.commit()
        conn.commit()
        return counts
    finally:
        if own:
            conn.close()


def sync_media(
    conn=None,
    *,
    limit: int | None = None,
    force: bool = False,
    prune_local: bool = False,
    workers: int = 8,
    progress: bool = False,
) -> dict[str, int]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "skipped": 0, "failed": 0, "pruned": 0}
    try:
        where = ["status='cached'", "COALESCE(local_path,'')!=''"]
        if not force:
            where.append("COALESCE(iknow_path,'')=''")
        sql = f"SELECT * FROM media WHERE {' AND '.join(where)} ORDER BY id"
        args: list[Any] = []
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        counts["checked"] = len(rows)
        work = []
        for row in rows:
            local_path = config.MEDIA / str(row["local_path"])
            if not local_path.exists():
                if row.get("iknow_path"):
                    counts["skipped"] += 1
                else:
                    counts["failed"] += 1
                    _record_sync(conn, "media", str(row["id"]), media_path(str(row["local_path"])), "", 0, status="failed", error="missing local file")
                continue
            data = local_path.read_bytes()
            work.append((row, local_path, data))
        def one(item: tuple[dict[str, Any], Path, bytes]) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
            row, local_path, data = item
            rel = str(row["local_path"])
            path = media_path(rel)
            try:
                res = _upload(path, data, kind="media", object_id=str(row["id"]), parse=MEDIA_PARSE,
                              content_type=str(row.get("mime") or "application/octet-stream"))
                return row, res, ""
            except Exception as exc:
                return row, None, f"{type(exc).__name__}: {str(exc)[:180]}"
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(one, item) for item in work]
            for future in as_completed(futures):
                row, result, error = future.result()
                if error or not result:
                    counts["failed"] += 1
                    _record_sync(conn, "media", str(row["id"]), media_path(str(row["local_path"])), "", 0, status="failed", error=error)
                else:
                    receipt = result["receipt"]
                    remote_path = str(receipt.get("moved_to") or result["path"])
                    conn.execute(
                        "UPDATE media SET iknow_path=?, storage_backend='iknow', updated_at=? WHERE id=?",
                        (remote_path, db.now(), row["id"]),
                    )
                    _record_sync(conn, "media", str(row["id"]), remote_path, result["hash"], result["size"], receipt=receipt, status="done")
                    counts["uploaded"] += 1
                    if prune_local:
                        local_path = config.MEDIA / str(row["local_path"])
                        try:
                            local_path.unlink(missing_ok=True)
                            counts["pruned"] += 1
                        except OSError:
                            pass
                if progress and (counts["uploaded"] + counts["failed"] + counts["skipped"]) % 100 == 0:
                    print(f"[iknow] media {counts}")
                conn.commit()
        conn.commit()
        return counts
    finally:
        if own:
            conn.close()


def sync_stories(
    conn=None,
    *,
    days: int | None = None,
    limit: int | None = None,
    force: bool = False,
    workers: int = 6,
    parse: bool = True,
) -> dict[str, int]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "stored": 0, "skipped": 0, "failed": 0}
    try:
        where = ["1=1"]
        args: list[Any] = []
        if days:
            cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
            where.append("COALESCE(NULLIF(updated_at,''),first_seen)>=?")
            args.append(cutoff)
        sql = f"SELECT * FROM stories WHERE {' AND '.join(where)} ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        counts["checked"] = len(rows)
        work = []
        for row in rows:
            doc = render_story_doc(row, conn).encode("utf-8")
            h = iknow.content_sha256(doc)
            path = story_path(row)
            existing = _sync_row(conn, "story", str(row["id"]))
            skip_states = (
                {"uploaded", "done", "processing", "stored_raw"}
                if not parse else {"uploaded", "done", "processing"}
            )
            if not force and existing and existing.get("content_hash") == h and existing.get("status") in skip_states:
                counts["skipped"] += 1
                continue
            work.append((row, path, doc, h))
        def one(item):
            row, path, doc, h = item
            try:
                res = _upload(path, doc, kind="story", object_id=str(row["id"]), parse=parse,
                              content_type="text/markdown; charset=utf-8")
                return row, path, doc, h, res, ""
            except Exception as exc:
                return row, path, doc, h, None, f"{type(exc).__name__}: {str(exc)[:180]}"
        if work:
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                for future in as_completed([pool.submit(one, item) for item in work]):
                    row, path, doc, h, res, error = future.result()
                    if error or not res:
                        counts["failed"] += 1
                        _record_sync(conn, "story", str(row["id"]), path, h, len(doc), status="failed", error=error)
                    else:
                        receipt = res["receipt"]
                        if not parse:
                            _record_sync(conn, "story", str(row["id"]), path, h, len(doc), status="stored_raw")
                            counts["stored"] += 1
                        else:
                            _record_sync(conn, "story", str(row["id"]), path, h, len(doc), receipt=receipt)
                        counts["uploaded"] += 1
                    conn.commit()
        return counts
    finally:
        if own:
            conn.close()


def archive_article_path(day: str) -> str:
    return f"{_prefix()}/archive/articles/{day}.md"


def archive_story_path(day: str) -> str:
    return f"{_prefix()}/archive/stories/{day}.md"


def sync_archives(conn=None, *, parse: bool = True, force: bool = False) -> dict[str, int]:
    """Store complete daily item/story archives so every historical record lives in iknow."""
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "skipped": 0, "failed": 0}
    try:
        media_map: dict[int, list[str]] = {}
        for row in conn.execute(
            """SELECT im.item_id, m.kind, m.iknow_path, m.local_path
               FROM item_media im JOIN media m ON m.id=im.media_id
               WHERE m.status='cached' ORDER BY im.item_id, im.position, m.id"""
        ).fetchall():
            path = row["iknow_path"] or (
                f"{_prefix()}/media/{row['local_path']}" if row["local_path"] else ""
            )
            if path:
                media_map.setdefault(int(row["item_id"]), []).append(f"{row['kind']} {path}")
        claims_map: dict[int, list[str]] = {}
        for row in conn.execute(
            "SELECT story_id, text, status FROM claims ORDER BY story_id, importance DESC, id"
        ).fetchall():
            claims_map.setdefault(int(row["story_id"]), []).append(
                f"- [{row['status']}] {row['text']}"
            )
        item_days: dict[str, list[dict[str, Any]]] = {}
        for row in conn.execute(
            """SELECT i.id,i.title,i.excerpt,i.content,i.source_key,i.url,i.original_url,
                      i.author,i.published_at,i.fetched_at,i.date_status,i.date_source,
                      i.story_id,s.name source_name
               FROM items i LEFT JOIN sources s ON s.key=i.source_key
               WHERE length(coalesce(i.title,''))>0 ORDER BY i.id"""
        ).fetchall():
            item = dict(row)
            day = _iso_day(
                dates.canonical_iso(item.get("published_at"))
                or dates.canonical_iso(item.get("fetched_at"))
            )
            item_days.setdefault(day, []).append(item)
        story_days: dict[str, list[dict[str, Any]]] = {}
        for row in conn.execute(
            """SELECT id,title,title_zh,summary,summary_zh,category,status,confidence,
                      first_published_at,first_seen,primary_url
               FROM stories ORDER BY id"""
        ).fetchall():
            story = dict(row)
            day = _iso_day(
                dates.canonical_iso(story.get("first_published_at"))
                or dates.canonical_iso(story.get("first_seen"))
            )
            story_days.setdefault(day, []).append(story)

        def upload_day(kind: str, path: str, doc: str) -> None:
            data = doc.encode("utf-8")
            h = iknow.content_sha256(data)
            existing = _sync_row(conn, kind, path)
            counts["checked"] += 1
            if not force and existing and existing.get("content_hash") == h and existing.get("status") in {"done", "uploaded", "processing"}:
                counts["skipped"] += 1
                return
            try:
                res = _upload(
                    path, data, kind=kind, object_id=path, parse=parse,
                    content_type="text/markdown; charset=utf-8",
                )
                _record_sync(conn, kind, path, path, h, len(data), receipt=res["receipt"])
                counts["uploaded"] += 1
            except Exception as exc:
                counts["failed"] += 1
                _record_sync(conn, kind, path, path, h, len(data), status="failed",
                             error=f"{type(exc).__name__}: {str(exc)[:180]}")
            conn.commit()

        for day, items in item_days.items():
            parts = [f"# inews 新闻原始归档 {day}", ""]
            for item in items:
                title = str(item.get("title") or "").strip()
                parts += [
                    f"## {item['id']} {title}",
                    f"- 来源: {item.get('source_name') or item.get('source_key') or ''} "
                    f"({item.get('source_key') or ''})",
                    f"- 原文地址: {item.get('url') or ''}",
                    f"- 原始链接: {item.get('original_url') or ''}",
                    f"- 发布时间: {item.get('published_at') or ''} "
                    f"({item.get('date_status') or ''}/{item.get('date_source') or ''})",
                    f"- 抓取时间: {item.get('fetched_at') or ''} | 事件: {item.get('story_id') or ''}",
                ]
                summary = str(item.get("excerpt") or "").strip()
                content = str(item.get("content") or "").strip()[:6000]
                if summary:
                    parts += [str(summary), ""]
                if content and content != summary:
                    parts += [content, ""]
                media_lines = media_map.get(int(item["id"]), [])
                if media_lines:
                    parts.append("媒体: " + " ; ".join(media_lines[:8]))
                parts += ["", "---", ""]
            upload_day("archive_articles", archive_article_path(day), "\n".join(parts))
        for day, stories in story_days.items():
            parts = [f"# inews 事件归档 {day}", ""]
            for story in stories:
                title = str(story.get("title_zh") or story.get("title") or "").strip()
                summary = str(story.get("summary_zh") or story.get("summary") or "").strip()
                parts += [
                    f"## {story['id']} {title}",
                    f"- 状态: {story.get('status') or ''} | 置信度: {story.get('confidence') or ''} | "
                    f"分类: {story.get('category') or ''}",
                    f"- 发布时间: {story.get('first_published_at') or ''} | 首次发现: {story.get('first_seen') or ''}",
                    f"- 主链接: {story.get('primary_url') or ''}",
                ]
                if summary:
                    parts += ["", summary]
                lines = claims_map.get(int(story["id"]), [])
                if lines:
                    parts += ["", "声明:", *lines]
                parts += ["", "---", ""]
            upload_day("archive_stories", archive_story_path(day), "\n".join(parts))
        if parse:
            poll_jobs(conn=conn, wait=True, timeout=600.0)
        return counts
    finally:
        if own:
            conn.close()


def sync_digests(
    conn=None,
    *,
    dates_list: list[str] | None = None,
    days: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "uploaded": 0, "skipped": 0, "failed": 0}
    try:
        if dates_list is None:
            cutoff = (datetime.now(UTC) - timedelta(days=max(1, days or 7))).isoformat(timespec="seconds")
            raw = conn.execute(
                """SELECT DISTINCT COALESCE(NULLIF(first_published_at,''),first_seen) d
                   FROM stories WHERE COALESCE(NULLIF(first_published_at,''),first_seen)>=?
                   ORDER BY d DESC""",
                (cutoff,),
            ).fetchall()
            dates_list = sorted(
                {_iso_day(str(r["d"] or "")) for r in raw if r["d"]},
                reverse=True,
            )
            dates_list = [d for d in dates_list if d != "unknown"]
            if limit:
                dates_list = dates_list[:limit]
        for day in dates_list:
            counts["checked"] += 1
            try:
                data = digest.build_digest("daily", day)
                doc = render_digest_doc(data).encode("utf-8")
                h = iknow.content_sha256(doc)
                path = digest_path(day)
                existing = _sync_row(conn, "digest", day)
                if not force and existing and existing.get("content_hash") == h and existing.get("status") in {"uploaded", "done", "processing"}:
                    counts["skipped"] += 1
                    continue
                res = _upload(path, doc, kind="digest", object_id=day, parse=TEXT_PARSE,
                              content_type="text/markdown; charset=utf-8")
                _record_sync(conn, "digest", day, path, h, len(doc), receipt=res["receipt"])
                counts["uploaded"] += 1
                conn.commit()
            except Exception as exc:
                counts["failed"] += 1
                _record_sync(conn, "digest", day, digest_path(day), "", 0, status="failed", error=f"{type(exc).__name__}: {str(exc)[:180]}")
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


def sync_recent(*, days: int = 2, wait: bool = False) -> dict[str, Any]:
    """Pipeline hook: upload recent articles/stories/digests and media locally still present."""
    if not iknow.enabled():
        return {"enabled": False}
    conn = db.connect()
    try:
        cap = max(1, int(config.IKNOW_SYNC_PER_CYCLE))
        articles = sync_articles(
            conn=conn, days=days, limit=cap, wait=wait, workers=4,
        )
        stories = sync_stories(
            conn=conn, days=days, limit=min(100, cap), workers=4,
        )
        media = sync_media(conn=conn, limit=min(100, cap), prune_local=False, workers=4)
        digests = sync_digests(conn=conn, days=max(2, days), limit=2)
        if wait or articles["uploaded"] or stories["uploaded"]:
            poll_jobs(conn=conn, wait=wait, timeout=60.0)
        return {"enabled": True, "articles": articles, "stories": stories,
                "media": media, "digests": digests}
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync inews data to iknow /inews")
    parser.add_argument("--articles", action="store_true")
    parser.add_argument("--stories", action="store_true")
    parser.add_argument("--media", action="store_true")
    parser.add_argument("--digests", action="store_true")
    parser.add_argument("--archives", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--days", type=int, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--raw-only", action="store_true")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--prune-local", action="store_true")
    parser.add_argument("--poll", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not iknow.enabled():
        print("iknow not configured: set IKNOW_BASE_URL and IKNOW_API_KEY")
        return 2
    db.init_db()
    conn = db.connect()
    try:
        if not (args.articles or args.stories or args.media or args.digests or args.archives or args.all or args.poll):
            args.all = True
        result: dict[str, Any] = {}
        if args.articles or args.all:
            result["articles"] = sync_articles(
                conn=conn, days=args.days, limit=args.limit, force=args.force,
                wait=args.wait, workers=args.workers, progress=not args.json,
                parse=not args.raw_only,
            )
        if args.stories or args.all:
            result["stories"] = sync_stories(
                conn=conn, days=args.days, limit=args.limit, force=args.force,
                workers=args.workers, parse=not args.raw_only,
            )
        if args.media or args.all:
            result["media"] = sync_media(
                conn=conn, limit=args.limit, force=args.force, prune_local=args.prune_local,
                workers=args.workers, progress=not args.json,
            )
        if args.archives or args.all:
            result["archives"] = sync_archives(
                conn=conn, parse=not args.raw_only, force=args.force,
            )
        if args.digests or args.all:
            result["digests"] = sync_digests(
                conn=conn, days=args.days or 7, limit=args.limit, force=args.force,
            )
        if args.poll or args.wait:
            result["jobs"] = poll_jobs(conn=conn, wait=args.wait, timeout=600.0)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
