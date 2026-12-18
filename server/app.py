from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import (
    agent_prompt,
    candidates,
    config,
    dates,
    db,
    digest,
    evidence_audit,
    geo,
    iknow,
    iknow_eval,
    provenance,
    source_audit,
    verify,
    wordcloud,
)
from . import media as media_mod

app = FastAPI(title="inews", docs_url=None, redoc_url=None)


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


def _j(v: str | None, default: Any) -> Any:
    return db.json_load(v, default)


def _story(r) -> dict[str, Any]:
    d = dict(r)
    d["keywords"] = _j(d.pop("keywords_json", "[]"), [])
    d["source_names"] = [x for x in (d.get("source_names") or "").split("|") if x]
    d["claim_count"] = d.get("claim_count") or 0
    d["supported_count"] = d.get("supported_count") or 0
    d["repo_count"] = d.get("repo_count") or 0
    d.update(media_mod.EMPTY_MEDIA_SUMMARY)
    return d


HIDE_PURE_ARXIV = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key LIKE 'arxiv%'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key NOT LIKE 'arxiv%'
)) """

HIDE_PURE_GITHUB = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key='github'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key!='github'
)) """

FIRST_TIME = "COALESCE(NULLIF(s.first_published_at,''), s.first_seen)"

IMPORTANCE_SQL = db.IMPORTANCE_SQL

LIST_SQL = f"""
SELECT s.*,
  ({IMPORTANCE_SQL}) AS importance,
  (SELECT COUNT(*) FROM claims c WHERE c.story_id=s.id) claim_count,
  (SELECT COUNT(*) FROM claims c WHERE c.story_id=s.id AND c.status='supported') supported_count,
  (SELECT COUNT(*) FROM repo_checks rc WHERE rc.story_id=s.id) repo_count,
  (SELECT group_concat(name,'|') FROM (
      SELECT src.name, MAX(src.is_primary) ip, MAX(src.weight) w,
             MAX(i.published_at) latest
      FROM items i JOIN sources src ON src.key=i.source_key
      WHERE i.story_id=s.id
      GROUP BY src.name
      ORDER BY ip DESC, w DESC, latest DESC, src.name)) source_names
FROM stories s
"""


@app.get("/api/bootstrap")
def bootstrap() -> dict[str, Any]:
    conn = db.connect()
    try:
        stories = conn.execute(
            LIST_SQL + f""" WHERE {FIRST_TIME}>=? AND """ + HIDE_PURE_GITHUB + """ AND """ + HIDE_PURE_ARXIV + f"""
              ORDER BY CASE s.status WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1
                       WHEN 'disputed' THEN 2 ELSE 3 END, {FIRST_TIME} DESC, s.heat DESC LIMIT 40""",
            ((datetime.now(UTC) - timedelta(days=4)).isoformat(timespec="seconds"),),
        ).fetchall()
        categories = [r["category"] for r in conn.execute(
            "SELECT category, COUNT(*) n FROM stories GROUP BY category ORDER BY n DESC")]
        if "热榜" not in categories:
            categories.append("热榜")
        story_rows = media_mod.attach_media_summaries(conn, [_story(r) for r in stories])
        return {
            "stories": story_rows,
            "stats": _stats(conn),
            "keywords": [dict(r) for r in conn.execute("SELECT * FROM keywords ORDER BY id")],
            "sources": [dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY weight DESC, name")],
            "budget": _budget(conn),
            "last_run": _last_run(conn),
            "categories": categories,
            "activity": _activity(conn),
            "topics": _topics(conn),
            "worker_live": _worker_live(),
            "cycle_minutes": config.CYCLE_INTERVAL_MIN,
        }
    finally:
        conn.close()


def _activity(conn) -> list[dict[str, Any]]:
    today = datetime.now(UTC).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    rows = conn.execute(
        """SELECT substr(COALESCE(NULLIF(first_published_at,''), first_seen),1,10) day,
                  COUNT(*) total,
                  SUM(CASE WHEN status IN ('verified','mostly') THEN 1 ELSE 0 END) verified
           FROM stories
           WHERE COALESCE(NULLIF(first_published_at,''), first_seen)>=?
           GROUP BY day""",
        (cutoff,),
    ).fetchall()
    by_day = {r["day"]: r for r in rows}
    return [
        {"day": d, "total": int(by_day[d]["total"]) if d in by_day else 0,
         "verified": int(by_day[d]["verified"] or 0) if d in by_day else 0}
        for d in days
    ]


def _topics(conn) -> list[dict[str, Any]]:
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    rows = conn.execute(
        """SELECT category name, COUNT(*) count,
                  SUM(CASE WHEN status IN ('verified','mostly') THEN 1 ELSE 0 END) verified
           FROM stories
           WHERE COALESCE(NULLIF(first_published_at,''), first_seen)>=?
             AND COALESCE(category,'')!=''
           GROUP BY category ORDER BY count DESC LIMIT 8""",
        (cutoff,),
    ).fetchall()
    return [{"name": r["name"], "count": int(r["count"]), "verified": int(r["verified"] or 0)} for r in rows]


def _stats(conn) -> dict[str, Any]:
    today = (datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="seconds")
    week = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
    return {
        "stories": one("SELECT COUNT(*) FROM stories s WHERE " + HIDE_PURE_GITHUB + " AND " + HIDE_PURE_ARXIV),
        "verified": one("SELECT COUNT(*) FROM stories WHERE status='verified'"),
        "mostly": one("SELECT COUNT(*) FROM stories WHERE status='mostly'"),
        "disputed": one("SELECT COUNT(*) FROM stories WHERE status='disputed'"),
        "unverified": one("SELECT COUNT(*) FROM stories WHERE status='unverified'"),
        "claims": one("SELECT COUNT(*) FROM claims"),
        "claims_supported": one("SELECT COUNT(*) FROM claims WHERE status='supported'"),
        "claims_contradicted": one("SELECT COUNT(*) FROM claims WHERE status='contradicted'"),
        "new_24h": one(f"SELECT COUNT(*) FROM stories s WHERE {FIRST_TIME}>=?", today),
        "verified_24h": one("SELECT COUNT(*) FROM stories WHERE status='verified' AND verified_at>=?", today),
        "verified_week": one("SELECT COUNT(*) FROM stories WHERE verified_at>=?", week),
        "repos_checked": one("SELECT COUNT(*) FROM repo_checks"),
        "items": one("SELECT COUNT(*) FROM items"),
        "sources_ok": one("SELECT COUNT(*) FROM sources WHERE last_status='ok'"),
        "sources_error": one("SELECT COUNT(*) FROM sources WHERE last_status='error'"),
        "washed": one("SELECT COUNT(*) FROM stories WHERE wash_risk='high'"),
    }


def _budget(conn) -> dict[str, Any]:
    spent = db.total_cost(conn)
    today = datetime.now(UTC).date().isoformat()
    today_cost = conn.execute(
        "SELECT COALESCE(SUM(cost_cny),0) c FROM llm_calls WHERE substr(ts,1,10)=?", (today,)
    ).fetchone()["c"]
    n = conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
    tokens = conn.execute(
        "SELECT COALESCE(SUM(input_tokens),0) i, COALESCE(SUM(output_tokens),0) o,"
        "COALESCE(SUM(cache_read),0) c FROM llm_calls"
    ).fetchone()
    return {
        "spent": round(spent, 4),
        "today": round(today_cost, 4), "calls": n,
        "input_tokens": tokens["i"], "output_tokens": tokens["o"], "cache_read": tokens["c"],
        "prices": {"input": config.PRICE_INPUT, "output": config.PRICE_OUTPUT,
                   "cache_read": config.PRICE_CACHE_READ},
        "model": config.LLM_MODEL,
    }


def _last_run(conn) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    d = dict(r)
    detail = _j(d.pop("detail_json", "{}"), {})
    d["sources"] = detail.get("ingest", {}).get("sources", {})
    d["errors"] = detail.get("ingest", {}).get("errors", [])
    d["verify_candidates"] = detail.get("verify_candidates", 0)
    base = r["finished_at"] or r["started_at"]
    d["next_run_at"] = None
    if base and r["status"] != "running":
        try:
            nxt = datetime.fromisoformat(base.replace("Z", "+00:00")) + timedelta(
                minutes=config.CYCLE_INTERVAL_MIN
            )
            d["next_run_at"] = nxt.isoformat(timespec="seconds")
        except ValueError:
            pass
    return d


def _worker_live() -> bool:
    p = config.RUN_DIR / "worker.pid"
    try:
        pid = int(p.read_text().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


@app.get("/api/stories")
def stories(
    status: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
    country: str | None = None,
    q: str | None = None,
    min_confidence: int = Query(0, ge=0, le=100),
    min_importance: int = Query(0, ge=0, le=100),
    window: str = "week",
    sort: str = "recent",
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    where, args = ["1=1"], []
    if status:
        sts = [s for s in status.split(",") if s]
        where.append(f"s.status IN ({','.join('?' for _ in sts)})")
        args += sts
    if category:
        where.append("s.category=?")
        args.append(category)
    if keyword:
        where.append("s.keywords_json LIKE ?")
        args.append(f'%"{keyword}"%')
    if country:
        where.append("""EXISTS (
            SELECT 1 FROM items ci JOIN sources cs ON cs.key=ci.source_key
            WHERE ci.story_id=s.id AND cs.country=?
        )""")
        args.append(country)
    if q:
        where.append(
            "(s.title LIKE ? OR s.summary LIKE ? OR COALESCE(s.title_zh,'') LIKE ?"
            " OR COALESCE(s.summary_zh,'') LIKE ?)"
        )
        args += [f"%{q}%"] * 4
    if min_confidence > 0:
        where.append("s.confidence >= ?")
        args.append(min_confidence)
    if min_importance > 0:
        where.append(f"({IMPORTANCE_SQL}) >= ?")
        args.append(min_importance)
    if not category and not keyword and not q:
        where.append(HIDE_PURE_ARXIV)
    if window == "today":
        where.append(f"{FIRST_TIME}>=?")
        args.append((datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="seconds"))
    elif window == "3d":
        where.append(f"{FIRST_TIME}>=?")
        args.append((datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds"))
    elif window == "week":
        where.append(f"{FIRST_TIME}>=?")
        args.append((datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds"))
    orders = {
        "verified": f"CASE s.status WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1 WHEN 'disputed' THEN 2 ELSE 3 END, {FIRST_TIME} DESC, s.heat DESC",
        "recent": f"{FIRST_TIME} DESC, s.id DESC",
        "importance": f"importance DESC, {FIRST_TIME} DESC, s.heat DESC",
        "heat": f"s.heat DESC, {FIRST_TIME} DESC",
        "disputed": f"CASE s.status WHEN 'disputed' THEN 0 ELSE 1 END, {FIRST_TIME} DESC, s.heat DESC",
    }
    order = orders.get(sort, orders["recent"])
    conn = db.connect()
    try:
        rows = conn.execute(
            LIST_SQL + f" WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
            (*args, limit, offset),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM stories s WHERE " + " AND ".join(where), args).fetchone()[0]
        story_rows = media_mod.attach_media_summaries(conn, [_story(r) for r in rows])
        return {"stories": story_rows, "total": total}
    finally:
        conn.close()


@app.get("/api/feed")
def feed(
    status: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
    country: str | None = None,
    q: str | None = None,
    min_confidence: int = Query(0, ge=0, le=100),
    min_importance: int = Query(0, ge=0, le=100),
    window: str = "week",
    sort: str = "recent",
    limit: int = Query(40, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    hot_only = category == "热榜"
    hot_allowed = (
        not status
        and min_confidence == 0
        and min_importance == 0
        and not country
        and category in (None, "", "热榜")
    )
    include_hot = hot_allowed and (hot_only or sort == "recent")
    hot_items: list[dict[str, Any]] = []
    if include_hot:
        conn = db.connect()
        try:
            where_hot = ["1=1"]
            args_hot: list[Any] = []
            if window == "today":
                where_hot.append("h.last_seen>=?")
                args_hot.append((datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="seconds"))
            elif window == "3d":
                where_hot.append("h.last_seen>=?")
                args_hot.append((datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds"))
            elif window == "week":
                where_hot.append("h.last_seen>=?")
                args_hot.append((datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds"))
            rows = conn.execute(
                f"""SELECT h.* FROM hot_items h
                    JOIN (SELECT platform, MAX(last_seen) ls FROM hot_items GROUP BY platform) m
                      ON h.platform=m.platform AND h.last_seen=m.ls
                    WHERE {' AND '.join(where_hot)}
                    ORDER BY CASE h.platform
                        WHEN 'baidu' THEN 1 WHEN 'toutiao' THEN 2 WHEN 'bilibili' THEN 3
                        WHEN 'douyin' THEN 4 WHEN '163' THEN 5 WHEN 'juejin' THEN 6
                        WHEN 'zhihu' THEN 7 ELSE 9 END, h.rank, h.id""",
                args_hot,
            ).fetchall()
        finally:
            conn.close()
        needle = (q or keyword or "").strip().casefold()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            item = dict(row)
            text = f"{item['title']} {item['platform_name']} {item['source']}".casefold()
            if needle and needle not in text:
                continue
            grouped.setdefault(item["platform"], []).append(item)
        for arr in grouped.values():
            hot_items.extend(arr if hot_only else arr[:1])
    hot_entries: list[dict[str, Any]] = []
    for item in hot_items:
        hot_entries.append({
            "kind": "hot",
            "id": item.get("id"),
            "title": item.get("title") or "",
            "summary": item.get("source") or "",
            "category": "热榜",
            "status": "hot",
            "confidence": None,
            "importance": None,
            "published_at": item.get("last_seen"),
            "url": item.get("url") or "",
            "external": True,
            "source_names": [item.get("platform_name") or "热榜"],
            "media_count": 0,
            "video_count": 0,
            "cover_url": "",
            "cover_kind": "",
            "hot": item,
        })
    if hot_only:
        total = len(hot_entries)
        return {
            "items": hot_entries[offset: offset + limit],
            "total": total,
            "story_total": 0,
            "hot_total": len(hot_entries),
        }
    hot_count = len(hot_entries) if include_hot else 0
    if include_hot:
        if offset >= hot_count:
            story_offset = offset - hot_count
            story_limit = limit
        else:
            story_offset = 0
            story_limit = max(1, limit - (hot_count - offset))
    else:
        story_offset = offset
        story_limit = limit
    story_payload: dict[str, Any] = {"stories": [], "total": 0}
    if story_limit > 0:
        story_payload = stories(
            status=status,
            category=category or None,
            keyword=keyword,
            country=country,
            q=q,
            min_confidence=min_confidence,
            min_importance=min_importance,
            window=window,
            sort=sort,
            limit=story_limit,
            offset=story_offset,
        )
    story_entries: list[dict[str, Any]] = []
    for s in story_payload["stories"]:
        story_entries.append({
            "kind": "story",
            "id": s.get("id"),
            "title": s.get("title_zh") or s.get("title") or "",
            "summary": s.get("summary_zh") or s.get("summary") or "",
            "category": s.get("category") or "",
            "status": s.get("status") or "",
            "confidence": s.get("confidence"),
            "importance": s.get("importance"),
            "published_at": s.get("first_published_at") or s.get("first_seen"),
            "url": f"/story/{s.get('id')}",
            "external": False,
            "source_names": s.get("source_names") or [],
            "media_count": s.get("media_count", 0),
            "video_count": s.get("video_count", 0),
            "cover_url": s.get("cover_url", ""),
            "cover_kind": s.get("cover_kind", ""),
            "story": s,
        })
    if include_hot:
        if offset >= hot_count:
            page_items = story_entries
        else:
            page_items = (hot_entries + story_entries)[offset: offset + limit]
    else:
        page_items = story_entries
    total = int(story_payload["total"]) + hot_count
    return {
        "items": page_items,
        "total": total,
        "story_total": story_payload["total"],
        "hot_total": hot_count,
    }


@app.get("/api/digest")
def digest_view(
    request: Request,
    period: str = "daily",
    date: str | None = None,
) -> dict[str, Any]:
    try:
        return digest.build_digest(period, date)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/digest/candidates")
def digest_candidates_view(
    date: str | None = None,
    topic: str | None = None,
    status: str | None = "verified,mostly",
    sort: str | None = "importance",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    mode: str = "published",
    relevance: str | None = None,
    view: str | None = "full",
    light: int = 0,
) -> dict[str, Any]:
    try:
        return candidates.build_candidates(
            date=date, topic=topic, status=status, sort=sort,
            limit=limit, offset=offset, mode=mode, relevance=relevance,
            view="list" if light else view,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/digest/date-review")
def digest_date_review_view(
    date: str | None = None,
    topic: str | None = None,
    status: str | None = "verified,mostly",
    sort: str | None = "importance",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    view: str | None = "full",
) -> dict[str, Any]:
    try:
        return candidates.build_candidates(
            date=date, topic=topic, status=status, sort=sort,
            limit=limit, offset=offset, mode="date_review", view=view,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/agent/prompt")
def agent_prompt_view(request: Request) -> PlainTextResponse:
    origin = str(request.base_url).rstrip("/")
    return PlainTextResponse(
        agent_prompt.build_agent_prompt(origin), media_type="text/plain; charset=utf-8"
    )


@app.get("/api/stories/{sid}")
def story_detail(sid: int) -> dict[str, Any]:
    conn = db.connect()
    try:
        r = conn.execute(LIST_SQL + " WHERE s.id=?", (sid,)).fetchone()
        if not r:
            raise HTTPException(404, "story not found")
        story = _story(r)
        media_mod.attach_media_summaries(conn, [story])
        story["media"] = media_mod.story_media(conn, sid, max_items=24)
        items = [dict(x) for x in conn.execute(
            """SELECT i.*, s.name source_name, s.weight, s.is_primary src_primary, s.home source_home
               FROM items i JOIN sources s ON s.key=i.source_key WHERE i.story_id=?
               ORDER BY s.is_primary DESC, s.weight DESC, i.published_at DESC, i.id""", (sid,))]
        item_by_id = {int(it["id"]): it for it in items if it.get("id")}
        for it in items:
            if len(it.get("content") or "") > 900:
                it["content"] = it["content"][:900]
            inferred = dates.infer_item_date(it)
            prov = provenance.resolve_item_provenance(it)
            it["date_reliable"] = inferred["date_reliable"]
            it["effective_published_at"] = inferred["effective_published_at"]
            if not it.get("date_status"):
                it["date_status"] = inferred["date_status"]
            if not it.get("date_source"):
                it["date_source"] = inferred["date_source"]
            it.update({
                "original_url": prov["original_url"],
                "aggregate_url": prov["aggregate_url"],
                "origin_key": prov["origin_key"],
                "publisher": prov["publisher"],
                "publisher_key": prov["publisher_key"],
                "channel_key": prov["channel_key"],
                "provenance_known": prov["known"],
            })
        claims = []
        for c in conn.execute(
            "SELECT * FROM claims WHERE story_id=? ORDER BY importance DESC, id", (sid,)
        ):
            cd = dict(c)
            ev_rows = []
            for e in conn.execute(
                "SELECT * FROM evidence WHERE claim_id=? ORDER BY quote_ok DESC, supports DESC",
                (c["id"],),
            ):
                ed = dict(e)
                item = item_by_id.get(int(ed.get("item_id") or 0), {})
                ed["story_id"] = sid
                ed["original_url"] = ed.get("original_url") or item.get("original_url") or ""
                ed["publisher_key"] = ed.get("publisher_key") or item.get("publisher_key") or ""
                ed["origin_key"] = ed.get("origin_key") or item.get("origin_key") or ""
                ed["channel_key"] = ed.get("channel_key") or item.get("source_key") or ""
                ev_rows.append(ed)
            cd["evidence"] = ev_rows
            claims.append(cd)
        story_date = dates.aggregate_story_date(items, str(story.get("first_seen") or ""))
        story["date_status"] = story_date["date_status"]
        story["date_source"] = story_date["date_source"]
        story["date_reliable"] = story_date["date_reliable"]
        story["first_seen_date"] = dates.now_shanghai(
            datetime.fromisoformat(story_date["first_seen"].replace("Z", "+00:00"))
        ).date().isoformat() if story_date["first_seen"] else ""
        story["date_basis"] = story_date
        verdict = verify.evaluate_story(conn, sid)
        story["independent_source_count"] = int(verdict.get("independent_sources") or 0)
        story["verification_reason"] = str(verdict.get("reason") or "")
        story["verification_kind"] = str(verdict.get("verification_kind") or "")
        story["evaluated_status"] = str(verdict.get("status") or "")
        story["verification_review_required"] = bool(
            verdict.get("status") not in {None, ""}
            and story.get("status") not in {"unverified"}
            and verdict.get("status") != story.get("status")
        )
        story["verification_suggestion"] = (
            verdict.get("status") if story["verification_review_required"] else None
        )
        merged_ids = [int(x["merged_story_id"]) for x in conn.execute(
            "SELECT merged_story_id FROM story_merges WHERE target_story_id=? ORDER BY merged_story_id",
            (sid,),
        )]
        story["merged_story_ids"] = merged_ids
        story["member_ids"] = sorted({int(sid), *merged_ids})
        story["snapshot_version"] = db.snapshot_version(conn)
        repos = []
        for x in conn.execute("SELECT * FROM repo_checks WHERE story_id=? ORDER BY id", (sid,)):
            rd = dict(x)
            rd["result"] = _j(rd.pop("result_json", "{}"), {})
            repos.append(rd)
        related = [_story(x) for x in conn.execute(
            LIST_SQL + """ WHERE s.id!=? AND s.status!='unverified' AND (
              s.category=(SELECT category FROM stories WHERE id=?))
              ORDER BY ABS(julianday(s.updated_at)-julianday(?)), s.heat DESC LIMIT 4""",
            (sid, sid, story["updated_at"]),
        )]
        media_mod.attach_media_summaries(conn, related)
        story.update({
            "claims": claims,
            "items": items,
            "source_items": items,
            "repos": repos,
            "related": related,
        })
        return story
    finally:
        conn.close()


@app.get("/api/audit/evidence")
def evidence_audit_view() -> dict[str, Any]:
    """Read-only independent-source review list for historical stories."""
    return evidence_audit.review_verified()


@app.get("/api/audit/sources")
def source_audit_view(days: int = Query(14, ge=1, le=90)) -> dict[str, Any]:
    """Read-only source AI-core precision report."""
    return source_audit.audit_sources(days=days)


@app.get("/api/cost")
def cost() -> dict[str, Any]:
    conn = db.connect()
    try:
        by_purpose = [dict(r) for r in conn.execute(
            """SELECT purpose, COUNT(*) calls, SUM(input_tokens) input, SUM(output_tokens) output,
               SUM(cost_cny) cost FROM llm_calls GROUP BY purpose ORDER BY cost DESC""")]
        daily = [dict(r) for r in conn.execute(
            """SELECT substr(ts,1,10) day, SUM(cost_cny) cost, COUNT(*) calls,
               SUM(input_tokens+output_tokens) tokens FROM llm_calls
               WHERE ts>=? GROUP BY day ORDER BY day""",
            ((datetime.now(UTC) - timedelta(days=14)).isoformat(timespec="seconds"),))]
        engine = [dict(r) for r in conn.execute(
            "SELECT engine, COUNT(*) calls, SUM(cost_cny) cost FROM llm_calls GROUP BY engine")]
        calls = [dict(r) for r in conn.execute(
            "SELECT * FROM llm_calls ORDER BY id DESC LIMIT 60")]
        runs = []
        for r in conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 20"):
            d = dict(r)
            d.pop("detail_json", None)
            runs.append(d)
        return {"budget": _budget(conn), "by_purpose": by_purpose, "daily": daily,
                "engines": engine, "calls": calls, "runs": runs,
                "stories": [dict(x) for x in conn.execute(
                    """SELECT s.id,s.title,s.status,s.cost_cny,
                       (SELECT COUNT(*) FROM llm_calls l WHERE l.story_id=s.id) calls
                       FROM stories s WHERE s.cost_cny>0 ORDER BY s.cost_cny DESC LIMIT 20""")]}
    finally:
        conn.close()


@app.get("/api/wordcloud")
def wordcloud_view(
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(60, ge=10, le=120),
) -> dict[str, Any]:
    return wordcloud.build_wordcloud(hours=hours, limit=limit)


@app.get("/api/hotlists")
def hotlists() -> dict[str, Any]:
    conn = db.connect()
    try:
        payload = _j(db.meta_get(conn, "hotlists_json", "{}"), {})
        if not isinstance(payload, dict):
            payload = {}
        return {
            "fetched_at": payload.get("fetched_at"),
            "platforms": payload.get("platforms", []),
        }
    finally:
        conn.close()


@app.get("/api/hot-topics")
def hot_topics() -> dict[str, Any]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, story_id, url, raw, fetched_at FROM items WHERE source_key='aihot_hot'"
        ).fetchall()
        topics: list[dict[str, Any]] = []
        for r in rows:
            raw = _j(r["raw"], {})
            if not isinstance(raw, dict):
                continue
            links = raw.get("links") or {}
            topics.append({
                "rank": int(raw.get("rank") or 999),
                "id": raw.get("id") or "",
                "story_public_id": raw.get("storyPublicId") or "",
                "title": raw.get("title") or "",
                "source": (raw.get("source") or {}).get("name") or "",
                "source_count": int(raw.get("sourceCount") or 0),
                "signal_count": int(raw.get("signalCount") or 0),
                "participant_count": int(raw.get("participantCount") or 0),
                "source_names": [str(x) for x in (raw.get("sourceNames") or []) if x],
                "latest_at": raw.get("latestAt") or "",
                "aihot_url": links.get("aihot") or r["url"],
                "original_url": links.get("original") or "",
                "story_url": links.get("story") or "",
                "local_story_id": r["story_id"],
                "fetched_at": r["fetched_at"],
            })
        topics.sort(key=lambda x: (x["rank"], x["title"]))
        return {
            "topics": topics[:10],
            "fetched_at": max((t["fetched_at"] for t in topics), default=None),
        }
    finally:
        conn.close()


@app.get("/api/world")
def world() -> dict[str, Any]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT src.country code,
                      COUNT(DISTINCT i.story_id) stories,
                      COUNT(i.id) items,
                      COUNT(DISTINCT src.key) sources
               FROM items i JOIN sources src ON src.key=i.source_key
               WHERE src.country!='' GROUP BY src.country ORDER BY stories DESC, items DESC"""
        ).fetchall()
        countries = []
        for r in rows:
            meta = geo.COUNTRIES.get(r["code"], {})
            countries.append({**dict(r), "name": meta.get("name", r["code"]),
                              "lat": meta.get("lat"), "lon": meta.get("lon")})
        src_rows = conn.execute(
            """SELECT src.key, src.name, src.country, src.home, src.is_primary,
                      COUNT(i.id) items
               FROM sources src LEFT JOIN items i ON i.source_key=src.key
               WHERE src.country!='' GROUP BY src.key
               ORDER BY items DESC, src.name"""
        ).fetchall()
        story_rows = conn.execute(
            """SELECT s.id, s.title, s.title_zh, s.status, s.confidence, s.source_count, s.heat,
                      s.first_published_at, GROUP_CONCAT(DISTINCT src.country) codes
               FROM stories s
               JOIN items i ON i.story_id=s.id
               JOIN sources src ON src.key=i.source_key
               WHERE s.source_count>=2 AND """ + HIDE_PURE_GITHUB + " AND " + HIDE_PURE_ARXIV + f"""
               GROUP BY s.id HAVING COUNT(DISTINCT src.country)>=2
               ORDER BY {FIRST_TIME} DESC, COUNT(DISTINCT src.country) DESC, s.heat DESC LIMIT 12"""
        ).fetchall()
        stories = []
        for r in story_rows:
            d = dict(r)
            d["countries"] = [c for c in (d.pop("codes") or "").split(",") if c]
            stories.append(d)
        media_mod.attach_media_summaries(conn, stories)
        total_multi = conn.execute(
            """SELECT COUNT(*) FROM (
                 SELECT s.id FROM stories s JOIN items i ON i.story_id=s.id
                 JOIN sources src ON src.key=i.source_key
                 WHERE s.source_count>=2 GROUP BY s.id
                 HAVING COUNT(DISTINCT src.country)>=2)"""
        ).fetchone()[0]
        return {"countries": countries, "sources": [dict(r) for r in src_rows],
                "stories": stories,
                "totals": {"countries": len(countries), "sources": len(src_rows),
                           "multi_country": total_multi}}
    finally:
        conn.close()


def _source_quality(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    latest = row.get("latest_published")
    age_days: float | None = None
    if latest:
        try:
            dt = datetime.fromisoformat(str(latest).replace("Z", "+00:00"))
            age_days = max(0.0, (now - dt).total_seconds() / 86400)
        except ValueError:
            pass
    total = int(row.get("items") or 0)
    i30 = int(row.get("items_30d") or 0)
    fresh = (
        30 if age_days is not None and age_days <= 1
        else 25 if age_days is not None and age_days <= 3
        else 20 if age_days is not None and age_days <= 7
        else 10 if age_days is not None and age_days <= 14
        else 0
    )
    frequency = (
        30 if i30 >= 30 else 25 if i30 >= 15 else 20 if i30 >= 8
        else 12 if i30 >= 3 else 5 if i30 >= 1 else 0
    )
    authority = 30 if row.get("is_primary") else round(float(row.get("weight") or 0) * 25)
    reliability = 10 if row.get("last_status") == "ok" and not row.get("last_error") else 0
    score = min(100, fresh + frequency + authority + reliability)
    grade = "A" if score >= 80 else "B" if score >= 60 else "C" if score >= 40 else "D"
    if not row.get("is_primary") and total <= 1:
        grade = "D"
    label = {"A": "优质", "B": "稳定", "C": "观察", "D": "低质"}[grade]
    m_total = int(row.get("media_total") or 0)
    m_usable = int(row.get("media_usable") or 0)
    m_rejected = int(row.get("media_rejected") or 0)
    m_videos = int(row.get("media_videos") or 0)
    m_avg = float(row.get("media_avg_quality") or 0)
    if m_total == 0:
        m_score, m_grade, m_label = 0.0, "-", "纯文本"
    else:
        usable_rate = m_usable / max(m_total, 1)
        m_score = round(min(100.0, usable_rate * 55 + min(m_avg, 100) * 0.35 + min(m_videos, 5) * 2), 1)
        m_grade = "A" if m_score >= 80 else "B" if m_score >= 60 else "C" if m_score >= 40 else "D"
        m_label = {"A": "媒体优质", "B": "媒体稳定", "C": "媒体一般", "D": "媒体低质"}[m_grade]
    return {
        "quality_grade": grade,
        "quality_score": score,
        "quality_label": label,
        "age_days": round(age_days, 1) if age_days is not None else None,
        "media_total": m_total,
        "media_usable": m_usable,
        "media_rejected": m_rejected,
        "media_videos": m_videos,
        "media_avg_quality": round(m_avg, 1),
        "media_score": m_score,
        "media_grade": m_grade,
        "media_label": m_label,
    }


@app.get("/api/iknow/status")
def iknow_status() -> dict[str, Any]:
    if not iknow.enabled():
        return {"enabled": False, "prefix": config.IKNOW_PREFIX}
    conn = db.connect()
    try:
        sync_counts = {
            f"{r['kind']}:{r['status']}": int(r["n"])
            for r in conn.execute(
                "SELECT kind,status,COUNT(*) n FROM iknow_sync GROUP BY kind,status"
            ).fetchall()
        }
        media_migrated = int(conn.execute(
            "SELECT COUNT(*) FROM media WHERE status='cached' AND COALESCE(iknow_path,'')!=''"
        ).fetchone()[0])
        media_cached = int(conn.execute(
            "SELECT COUNT(*) FROM media WHERE status='cached'"
        ).fetchone()[0])
    finally:
        conn.close()
    try:
        with iknow.client() as client:
            stats = client.stats()
    except iknow.IknowError as exc:
        stats = {"error": str(exc), "status_code": exc.status_code}
    return {
        "enabled": True,
        "prefix": config.IKNOW_PREFIX,
        "sync": sync_counts,
        "media_migrated": media_migrated,
        "media_cached": media_cached,
        "stats": stats,
    }


@app.get("/api/search")
@app.get("/api/iknow/search")
def semantic_search(
    q: str = Query("", description="search query"),
    mode: str = Query("hybrid", pattern="^(keyword|hybrid)$"),
    prefix: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    modality: str = Query("all", pattern="^(all|document|image|audio|video)$"),
) -> dict[str, Any]:
    if not iknow.enabled():
        raise HTTPException(503, "iknow is not configured")
    try:
        with iknow.client() as client:
            return client.search(
                q, mode=mode, prefix=prefix or config.IKNOW_PREFIX,
                limit=limit, offset=offset, modality=modality,
            )
    except iknow.IknowError as exc:
        raise HTTPException(exc.status_code or 502, str(exc)) from None


@app.get("/api/iknow/eval")
def iknow_eval_view(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    if not iknow.enabled():
        raise HTTPException(503, "iknow is not configured")
    try:
        return iknow_eval.evaluate_semantic(limit=limit)
    except iknow.IknowError as exc:
        raise HTTPException(exc.status_code or 502, str(exc)) from None


@app.get("/api/sources")
def sources() -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        now = datetime.now(UTC)
        cutoff30 = (now - timedelta(days=30)).isoformat(timespec="seconds")
        cutoff7 = (now - timedelta(days=7)).isoformat(timespec="seconds")
        rows = conn.execute(
            """SELECT s.*,
                      (SELECT COUNT(*) FROM items i WHERE i.source_key=s.key) items,
                      (SELECT COUNT(*) FROM items i WHERE i.source_key=s.key AND i.published_at>=?) items_30d,
                      (SELECT COUNT(*) FROM items i WHERE i.source_key=s.key AND i.published_at>=?) items_7d,
                      (SELECT COUNT(DISTINCT substr(i.published_at,1,10)) FROM items i
                       WHERE i.source_key=s.key AND i.published_at>=?) active_days_30d,
                      (SELECT MAX(i.published_at) FROM items i WHERE i.source_key=s.key) latest_published
               FROM sources s ORDER BY s.is_primary DESC, s.weight DESC, s.name""",
            (cutoff30, cutoff7, cutoff30),
        ).fetchall()
        media_stats = {}
        for m in conn.execute(
            """SELECT i.source_key,
                      COUNT(DISTINCT im.media_id) media_total,
                      COUNT(DISTINCT CASE WHEN m.status='cached'
                                            AND COALESCE(m.local_path,'')!=''
                                          THEN im.media_id END) media_usable,
                      COUNT(DISTINCT CASE WHEN m.status='rejected'
                                          THEN im.media_id END) media_rejected,
                      COUNT(DISTINCT CASE WHEN m.kind IN ('video','embed')
                                           AND m.status='cached'
                                           AND COALESCE(m.local_path,'')!=''
                                          THEN im.media_id END) media_videos,
                      ROUND(AVG(CASE WHEN m.status='cached' AND m.kind='image'
                                     THEN m.quality_score END), 1) media_avg_quality
               FROM item_media im
               JOIN items i ON i.id=im.item_id
               JOIN media m ON m.id=im.media_id
               GROUP BY i.source_key"""
        ):
            media_stats[m["source_key"]] = dict(m)
        out = []
        for r in rows:
            d = dict(r)
            d.update(media_stats.get(d["key"], {}))
            d["country_name"] = geo.COUNTRIES.get(d.get("country", ""), {}).get("name", d.get("country", ""))
            d.update(_source_quality(d, now))
            out.append(d)
        return out
    finally:
        conn.close()


@app.get("/api/health")
def health() -> dict[str, Any]:
    conn = db.connect()
    try:
        return {"ok": True, "time": db.now(), "worker_live": _worker_live(),
                "budget": _budget(conn)}
    finally:
        conn.close()


ROOT_TERMS = list(db.ROOT_TERMS)


def _story_tags(raw: Any) -> list[str]:
    tags = db.json_load(raw, []) if isinstance(raw, str) else raw
    if not isinstance(tags, list):
        return []
    return [t.strip() for t in tags if isinstance(t, str) and t.strip()]


def _root_clusters(nodes: list[dict[str, Any]]) -> dict[str, set[str]]:
    children: dict[str, list[str]] = {}
    for n in nodes:
        if n["parent"]:
            children.setdefault(n["parent"], []).append(n["term"])
    clusters: dict[str, set[str]] = {}
    for root in ROOT_TERMS:
        seen = {root}
        stack = [root]
        while stack:
            for child in children.get(stack.pop(), []):
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        clusters[root] = seen
    return clusters


@app.get("/api/keyword-graph")
def keyword_graph() -> dict[str, Any]:
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        kw_rows = [dict(r) for r in conn.execute("SELECT * FROM keywords ORDER BY id")]
        story_rows = conn.execute(
            "SELECT keywords_json, updated_at FROM stories WHERE updated_at>=?", (cutoff,)
        ).fetchall()
    finally:
        conn.close()

    nodes: list[dict[str, Any]] = []
    by_term: dict[str, dict[str, Any]] = {}
    for row in kw_rows:
        term = str(row.get("term") or "").strip()
        if not term or term in by_term:
            continue
        node = {
            "term": term,
            "parent": str(row.get("parent") or ""),
            "tier": str(row.get("tier") or ("root" if term in ROOT_TERMS else "derived")),
            "note": str(row.get("note") or ""),
            "enabled": int(row["enabled"]) if row.get("enabled") is not None else 1,
            "hits": 0,
        }
        by_term[term] = node
        nodes.append(node)

    for root in ROOT_TERMS:
        if root in by_term:
            continue
        node = {"term": root, "parent": "", "tier": "root", "note": "",
                "enabled": 1, "hits": 0}
        by_term[root] = node
        nodes.append(node)

    nodes = [by_term[root] for root in ROOT_TERMS] + [
        n for n in nodes if n["term"] not in ROOT_TERMS
    ]

    def _node_domain(term: str) -> str:
        seen: set[str] = set()
        cur = term
        while cur and cur not in seen:
            if cur in ROOT_TERMS:
                return cur
            seen.add(cur)
            cur = str(by_term.get(cur, {}).get("parent") or "")
        return term

    for n in nodes:
        n["domain"] = _node_domain(n["term"])

    edges: list[dict[str, Any]] = []
    for n in nodes:
        if n["parent"]:
            edges.append({"source": n["parent"], "target": n["term"],
                          "kind": "parent", "weight": 1})

    clusters = _root_clusters(nodes)
    norm_terms: dict[str, list[str]] = {}
    for n in nodes:
        norm_terms.setdefault(n["term"].casefold(), []).append(n["term"])
    tracked = set(norm_terms)
    cluster_norm = {
        root: {t.casefold() for t in terms} for root, terms in clusters.items()
    }

    recent_cutoff = (
        datetime.now(UTC) - timedelta(hours=24)
    ).isoformat(timespec="seconds")
    term_hits: dict[str, int] = {}
    root_hits: dict[str, int] = {}
    pair_hits: dict[tuple[str, str], int] = {}
    root_candidates: dict[str, dict[str, int]] = {root: {} for root in ROOT_TERMS}
    root_candidates_recent: dict[str, dict[str, int]] = {root: {} for root in ROOT_TERMS}
    root_related: dict[str, dict[str, int]] = {root: {} for root in ROOT_TERMS}
    root_related_recent: dict[str, dict[str, int]] = {root: {} for root in ROOT_TERMS}
    node_candidates: dict[str, dict[str, int]] = {}
    node_candidates_recent: dict[str, dict[str, int]] = {}
    node_related: dict[str, dict[str, int]] = {}
    node_related_recent: dict[str, dict[str, int]] = {}
    cooccur: dict[str, dict[str, int]] = {}
    cooccur_recent: dict[str, dict[str, int]] = {}
    candidate_labels: dict[str, str] = {}
    story_count = 0

    for row in story_rows:
        tags = _story_tags(row["keywords_json"])
        is_recent = str(row["updated_at"] or "") >= recent_cutoff
        tag_norm = {t.casefold() for t in tags}
        if not tag_norm:
            continue
        if tag_norm & tracked:
            story_count += 1
        present = [root for root in ROOT_TERMS if tag_norm & cluster_norm[root]]
        for root in present:
            root_hits[root] = root_hits.get(root, 0) + 1
        for i, a in enumerate(present):
            for b in present[i + 1:]:
                pair_hits[(a, b)] = pair_hits.get((a, b), 0) + 1

        untracked: list[str] = []
        seen_candidates: set[str] = set()
        for tag in tags:
            key = tag.casefold()
            if len(tag) >= 2 and key not in tracked and key not in seen_candidates:
                seen_candidates.add(key)
                candidate_labels.setdefault(key, tag)
                untracked.append(key)

        matched_terms: list[str] = []
        for nt in tag_norm:
            for term in norm_terms.get(nt, ()):
                if term not in matched_terms:
                    matched_terms.append(term)
        derived_matched = [term for term in matched_terms if term not in ROOT_TERMS]

        for root in present:
            bucket = root_candidates[root]
            for key in untracked:
                bucket[key] = bucket.get(key, 0) + 1
            if is_recent:
                recent_bucket = root_candidates_recent[root]
                for key in untracked:
                    recent_bucket[key] = recent_bucket.get(key, 0) + 1
            related = root_related[root]
            for term in matched_terms:
                if term != root:
                    related[term] = related.get(term, 0) + 1
                    if is_recent:
                        recent_related = root_related_recent[root]
                        recent_related[term] = recent_related.get(term, 0) + 1

        for anchor in derived_matched:
            candidates = node_candidates.setdefault(anchor, {})
            for key in untracked:
                candidates[key] = candidates.get(key, 0) + 1
            if is_recent:
                recent_candidates = node_candidates_recent.setdefault(anchor, {})
                for key in untracked:
                    recent_candidates[key] = recent_candidates.get(key, 0) + 1
            related = node_related.setdefault(anchor, {})
            for other in derived_matched:
                if other != anchor:
                    related[other] = related.get(other, 0) + 1
                    if is_recent:
                        recent_related = node_related_recent.setdefault(anchor, {})
                        recent_related[other] = recent_related.get(other, 0) + 1

        co_terms = sorted(set(matched_terms) | set(present))
        for a in co_terms:
            a_bucket = cooccur.setdefault(a, {})
            a_recent = cooccur_recent.setdefault(a, {}) if is_recent else None
            for b in co_terms:
                if a == b:
                    continue
                a_bucket[b] = a_bucket.get(b, 0) + 1
                if a_recent is not None:
                    a_recent[b] = a_recent.get(b, 0) + 1

        for nt in tag_norm:
            for term in norm_terms.get(nt, ()):
                term_hits[term] = term_hits.get(term, 0) + 1

    for n in nodes:
        n["hits"] = root_hits.get(n["term"], 0) if n["term"] in ROOT_TERMS \
            else term_hits.get(n["term"], 0)

    for i, a in enumerate(ROOT_TERMS):
        for b in ROOT_TERMS[i + 1:]:
            weight = pair_hits.get((a, b), 0)
            if weight >= 2:
                edges.append({"source": a, "target": b, "kind": "cooccur",
                              "weight": weight})

    out_suggestions: list[dict[str, Any]] = []
    for root in ROOT_TERMS:
        candidate_ranked = sorted(root_candidates.get(root, {}).items(),
                                  key=lambda kv: (-kv[1], kv[0]))
        for key, count in candidate_ranked[:4]:
            out_suggestions.append({
                "term": candidate_labels.get(key, key), "anchor": root,
                "count": count, "tracked": False, "hop": 1,
                "recent": root_candidates_recent[root].get(key, 0),
            })
        related_ranked = sorted(root_related.get(root, {}).items(),
                                key=lambda kv: (-kv[1], kv[0]))
        for term, count in related_ranked[:4]:
            out_suggestions.append({
                "term": term, "anchor": root,
                "count": count, "tracked": True, "hop": 1,
                "recent": root_related_recent[root].get(term, 0),
            })
    for anchor in sorted(node_candidates.keys() | node_related.keys()):
        related_ranked = sorted(node_related.get(anchor, {}).items(),
                                key=lambda kv: (-kv[1], kv[0]))
        for term, count in related_ranked[:4]:
            out_suggestions.append({
                "term": term, "anchor": anchor,
                "count": count, "tracked": True, "hop": 1,
                "recent": node_related_recent.get(anchor, {}).get(term, 0),
            })
        candidate_ranked = sorted(node_candidates.get(anchor, {}).items(),
                                  key=lambda kv: (-kv[1], kv[0]))
        for key, count in candidate_ranked[:4]:
            out_suggestions.append({
                "term": candidate_labels.get(key, key), "anchor": anchor,
                "count": count, "tracked": False, "hop": 1,
                "recent": node_candidates_recent.get(anchor, {}).get(key, 0),
            })

    for anchor in sorted(cooccur):
        targets: dict[str, list[int]] = {}
        direct = cooccur.get(anchor, {})
        for mid, mid_count in direct.items():
            if mid == anchor:
                continue
            mid_recent = cooccur_recent.get(anchor, {}).get(mid, 0)
            for target, target_count in cooccur.get(mid, {}).items():
                if target == anchor or target == mid or target in direct:
                    continue
                support = min(mid_count, target_count)
                recent = min(mid_recent, cooccur_recent.get(mid, {}).get(target, 0))
                acc = targets.setdefault(target, [0, 0])
                acc[0] += support
                acc[1] += recent
        ranked = sorted(targets.items(),
                        key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
        for term, (count, recent) in ranked[:4]:
            out_suggestions.append({
                "term": term, "anchor": anchor,
                "count": count, "tracked": True, "hop": 2,
                "recent": recent,
            })

    return {
        "nodes": nodes,
        "edges": edges,
        "roots": list(ROOT_TERMS),
        "suggestions": out_suggestions,
        "stats": {"terms": len(nodes), "roots": len(ROOT_TERMS),
                  "stories": story_count, "links": len(edges)},
    }


# ---- static SPA ----
config.MEDIA.mkdir(parents=True, exist_ok=True)
@app.get("/media/{path:path}")
def media_file(path: str, request: Request) -> Response:
    """Serve cached media from iknow; fall back to local files during migration."""
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT mime, iknow_path, local_path FROM media WHERE local_path=? ORDER BY id LIMIT 1",
            (path,),
        ).fetchone()
    finally:
        conn.close()
    if row and row["iknow_path"] and iknow.enabled():
        try:
            with iknow.client() as client:
                status, headers, content = client.file_bytes(
                    str(row["iknow_path"]), range_header=request.headers.get("range")
                )
            out_headers = {
                "Content-Type": headers.get("content-type") or row["mime"] or "application/octet-stream",
                "Accept-Ranges": headers.get("accept-ranges") or "bytes",
            }
            for key in ("content-range", "etag", "last-modified"):
                if headers.get(key):
                    out_headers[key.title()] = headers[key]
            return Response(content=content, status_code=status, headers=out_headers)
        except iknow.IknowError:
            pass
    root = config.MEDIA.resolve()
    local = (config.MEDIA / path).resolve()
    try:
        local.relative_to(root)
    except ValueError:
        raise HTTPException(404, "media not found") from None
    if local.is_file():
        return FileResponse(local)
    raise HTTPException(404, "media not found")
if config.WEB_DIST.exists():
    assets = config.WEB_DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")


@app.get("/favicon.svg")
def favicon() -> Any:
    path = config.WEB_DIST / "favicon.svg"
    if path.exists():
        return FileResponse(path, media_type="image/svg+xml")
    raise HTTPException(404, "favicon missing")


@app.get("/{path:path}")
def spa(path: str, request: Request):
    if path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    index = config.WEB_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"error": "frontend not built. run: make build"}, status_code=503)
