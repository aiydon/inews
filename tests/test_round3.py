from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from server import (
    agent_prompt,
    candidates,
    config,
    dates,
    db,
    digest,
    ingest,
    source_audit,
    source_registry,
    verify,
)
from server.app import app


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "round3.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


def _add_source(conn, key: str, name: str | None = None, is_primary: int = 0):
    conn.execute(
        """INSERT OR IGNORE INTO sources
           (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (key, name or key, "rss", f"https://{key}.example/rss", "", "en", is_primary,
         "US", 0.7, 1, "AI", 20, "direct"),
    )


def _add_story(
    conn,
    title: str,
    *,
    source_key: str = "ithome",
    source_name: str | None = None,
    published_at: str = "2026-12-18T04:00:00+00:00",
    fetched_at: str | None = None,
    published_raw: str | None = None,
    source_updated_at: str = "",
    date_status: str = "reliable",
    status: str = "verified",
    category: str = "模型发布",
    keywords: list[str] | None = None,
    is_primary: int = 0,
):
    _add_source(conn, source_key, source_name or source_key, is_primary)
    fetched = fetched_at or published_at or "2026-12-18T05:00:00+00:00"
    now = db.now()
    cur = conn.execute(
        """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
           primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, category, status, 70, 10, 1, 1, "https://example.com/a",
         json.dumps(keywords or ["AI"], ensure_ascii=False),
         hashlib.sha1(title.encode()).hexdigest()[:16], fetched, published_at or "", now,
         now if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    conn.execute(
        """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,published_at,
           fetched_at,lang,is_primary,story_id,published_at_raw,date_status,date_source,
           source_updated_at,original_url)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source_key, f"https://{source_key}.example/{sid}",
         f"https://{source_key}.example/{sid}", title, title * 2, title * 20, source_name or source_key,
         published_at, fetched, "en", is_primary, sid, published_raw or (published_at or ""),
         date_status if published_at or date_status != "reliable" else "missing",
         "test", source_updated_at, f"https://{source_key}.example/{sid}"),
    )
    return sid


def test_agent_prompt_has_literal_id_placeholders_and_contract_links():
    text = agent_prompt.build_agent_prompt("http://example.test")
    assert "built-in function" not in text
    assert "/api/stories/{id}" in text
    assert "/api/agent/meta" in text
    assert "/api/stories/batch" in text
    assert "snapshot_version_mismatch" in text
    assert "热榜" in text and "hot:" in text


def test_http_contract_errors_snapshot_and_batch(fresh_db):
    conn = db.connect()
    try:
        sid = _add_story(conn, "OpenAI releases an AI model", source_key="openai_news", is_primary=1)
        conn.commit()
    finally:
        conn.close()
    with TestClient(app) as client:
        prompt = client.get("/api/agent/prompt")
        assert prompt.status_code == 200 and "built-in function" not in prompt.text
        meta = client.get("/api/agent/meta").json()
        assert meta["docs_url"].endswith("/docs") and meta["examples"]
        assert client.get("/openapi.json").status_code == 200

        bad_window = client.get("/api/feed?window=never")
        assert bad_window.status_code == 422
        assert bad_window.json()["error"]["code"] == "invalid_window"
        bad_sort = client.get("/api/digest/candidates?date=2026-12-18&sort=nope")
        assert bad_sort.status_code == 422 and bad_sort.json()["error"]["field"] is None
        hot_conflict = client.get("/api/feed?category=热榜&status=verified")
        assert hot_conflict.status_code == 422
        assert hot_conflict.json()["error"]["code"] == "invalid_filter_combination"

        first = client.get("/api/digest/candidates?date=2026-12-18&topic=AI&relevance=all&limit=1")
        assert first.status_code == 200
        version = first.json()["snapshot_version"]
        assert version.startswith("v")
        same = client.get(
            f"/api/digest/candidates?date=2026-12-18&topic=AI&relevance=all&limit=1&snapshot_version={version}"
        )
        assert same.status_code == 200
        conn = db.connect()
        try:
            _add_story(conn, "Second AI model release", source_key="openai_news", is_primary=1)
            conn.commit()
        finally:
            conn.close()
        stale = client.get(
            f"/api/digest/candidates?date=2026-12-18&topic=AI&relevance=all&limit=1&snapshot_version={version}"
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "snapshot_version_mismatch"
        assert stale.headers.get("x-current-snapshot")

        batch = client.get(f"/api/stories/batch?ids={sid},999999&view=list")
        assert batch.status_code == 200
        body = batch.json()
        assert body["missing"] == [999999]
        listed = body["stories"][0]
        assert listed["id"] == sid and listed["detail_url"] == f"/api/stories/{sid}"
        assert "claims" not in listed and "media" not in listed
        detail = client.get(f"/api/stories/{sid}").json()
        assert detail["detail_url"] == f"/api/stories/{sid}"
        assert detail["url"] == f"/story/{sid}"
        assert "claims" in detail and "media" in detail
        cost = client.get("/api/cost").json()
        assert {"today_cost", "cycle_avg_cost", "cost_per_verified", "budget_limits"} <= set(cost)


def test_date_rules_python_and_sql_match_and_future_is_excluded(fresh_db):
    conn = db.connect()
    try:
        _add_source(conn, "ithome")
        row1 = {
            "published_at": "2026-12-16T00:01:00+00:00",
            "fetched_at": "2026-12-16T08:01:00+08:00",
            "source_updated_at": "",
            "date_status": "",
            "date_source": "",
        }
        row2 = {
            "published_at": "2026-12-16T00:01:00+00:00",
            "fetched_at": "2026-12-16T00:19:00+00:00",
            "source_updated_at": "2026-12-16T00:10:00+00:00",
            "date_status": "",
            "date_source": "",
        }
        i1 = dates.infer_item_date(row1)
        i2 = dates.infer_item_date(row2)
        assert i1["date_status"] == "fallback" and not i1["date_reliable"]
        assert i2["date_status"] == "reliable" and i2["date_reliable"]
        assert i2["source_updated_at"] == "2026-12-16T00:10:00+00:00"
        sid1 = _add_story(conn, "same instant fallback", published_at=row1["published_at"],
                          fetched_at=row1["fetched_at"], date_status="")
        sid2 = _add_story(conn, "distinct publish with update", published_at=row2["published_at"],
                          fetched_at=row2["fetched_at"], date_status="",
                          source_updated_at=row2["source_updated_at"])
        conn.execute("UPDATE items SET date_status='', date_source='' WHERE story_id IN (?,?)", (sid1, sid2))
        rel = dates.reliable_date_sql("i")
        got = {
            int(r["story_id"]): r["d"]
            for r in conn.execute(
                f"SELECT i.story_id, {rel} d FROM items i WHERE i.story_id IN (?,?)", (sid1, sid2)
            )
        }
        assert got[sid1] is None
        assert got[sid2] == "2026-12-16T00:01:00+00:00"
        # Future timestamp is excluded only from the current Beijing day window.
        now = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
        _add_story(conn, "future AI event", published_at="2026-12-20T12:00:00+00:00")
        _add_story(conn, "recent AI event", published_at="2026-12-20T08:30:00+00:00")
        conn.commit()
    finally:
        conn.close()
    result = candidates.build_candidates(
        date="2026-12-20", topic="AI", relevance="all", now=now, limit=20
    )
    titles = {x["title"] for x in result["items"]}
    assert "future AI event" not in titles
    assert "recent AI event" in titles
    assert ingest.parse_date("December 2026") == ""
    assert dates.date_precision("2026-12") == "month"
    assert dates.date_precision("2026") == "year"


def test_source_registry_schedule_audit_and_all_sources_covered(fresh_db):
    specs = source_registry.registry_specs(db.SEED_SOURCES, db.SOURCE_COUNTRY)
    assert len(specs) == len({x["key"] for x in specs})
    by_key = {x["key"]: x for x in specs}
    for key in ("stats_cn", "nasa", "bair", "ai_snake_oil", "openai_codex", "elevenlabs"):
        assert key in by_key and by_key[key]["publisher_key"]
    now = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
    base = source_registry.schedule_next_run(status="ok", interval_min=30, failures=0, now=now)
    backoff = source_registry.schedule_next_run(status="error", interval_min=30, failures=3, now=now)
    retry = source_registry.schedule_next_run(status="error", interval_min=30, failures=1,
                                              retry_after=120, now=now)
    assert backoff > base and retry > base
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE sources SET next_run_at=?, status='paused' WHERE key='nasa'",
            (now.isoformat(timespec="seconds"),),
        )
        conn.execute(
            "UPDATE sources SET next_run_at=? WHERE key='bair'",
            ((now.replace(year=2026, month=12, day=21)).isoformat(timespec="seconds"),),
        )
        conn.commit()
        due = {r["key"] for r in ingest.due_source_rows(conn, now=now.isoformat(timespec="seconds"))}
        assert "nasa" not in due and "bair" not in due
        conn.execute("UPDATE sources SET next_run_at='' WHERE key='bair'")
        conn.commit()
        due2 = {r["key"] for r in ingest.due_source_rows(conn, now=now.isoformat(timespec="seconds"))}
        assert "bair" in due2
    finally:
        conn.close()
    report = source_audit.audit_sources(days=14)
    assert report["read_only"] is True
    rows = {r["source_key"]: r for r in report["sources"]}
    assert len(rows) >= len(specs)
    assert all("quality_score" in r and "health_score" in r for r in rows.values())
    assert rows["openai"]["suggested_action"] == "official_keep"
    assert "proposed_weight" in rows["openai"]


def test_self_claim_from_preprint_or_repository_not_auto_verified(fresh_db):
    conn = db.connect()
    try:
        sid = _add_story(conn, "Paper claims 10x faster reasoning", source_key="arxiv",
                         is_primary=1, published_at="2026-12-18T04:00:00+00:00")
        iid = int(conn.execute("SELECT id FROM items WHERE story_id=?", (sid,)).fetchone()[0])
        c = conn.execute(
            """INSERT INTO claims(story_id,text,importance,status,confidence,checked_at)
               VALUES(?,?,?,?,?,?)""",
            (sid, "该论文证明推理速度提升10倍", 3, "supported", 90, db.now()),
        )
        conn.execute(
            """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,supports,created_at)
               VALUES(?,?,?,?,?,1,1,?)""",
            (int(c.lastrowid), iid, "https://arxiv.org/abs/1", "arXiv", "推理速度提升10倍", db.now()),
        )
        conn.commit()
        verdict = verify.evaluate_story(conn, sid)
        assert verdict["status"] != "verified"
        claim = verify._assess_claim_evidence(conn, int(c.lastrowid))
        assert claim["status"] == "partly"
    finally:
        conn.close()


def test_historical_digest_uses_hot_snapshot_and_distinct_hot_ids(fresh_db):
    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO hot_items(platform,platform_name,title,url,rank,first_seen,last_seen,times_seen)
               VALUES('baidu','百度热搜','今天的热榜','https://example.com/today',1,?,?,1)""",
            (db.now(), db.now()),
        )
        conn.execute(
            """INSERT INTO hot_snapshots(platform,platform_name,title,url,rank,snapshot_date,captured_at)
               VALUES('baidu','百度热搜','历史当天的热榜','https://example.com/old',1,'2026-12-17','2026-12-17T01:00:00+00:00')"""
        )
        conn.commit()
    finally:
        conn.close()
    old = digest.build_digest("daily", "2026-12-17")
    titles = [s["title"] for sec in old["sections"] for s in sec["stories"]]
    assert "历史当天的热榜" in titles
    assert "今天的热榜" not in titles
    hot = [s for sec in old["sections"] for s in sec["stories"] if s.get("status") == "hot"][0]
    assert isinstance(hot["id"], str) and hot["id"].startswith("hot:baidu:") and hot["story_id"] is None


class _Response:
    def __init__(self, status: int, headers: dict[str, str] | None = None, content: bytes = b"<rss/>"):
        self.status_code = status
        self.headers = headers or {}
        self.content = content
        self.text = content.decode()

    def raise_for_status(self):
        return None


class _Client:
    def __init__(self, response: _Response):
        self.response = response
        self.calls: list[dict] = []

    async def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return self.response


def test_rss_conditional_request_and_retry_after():
    import asyncio

    source = {"key": "openai", "url": "https://openai.com/news/rss.xml",
              "etag": '"abc"', "last_modified": "Sat, 19 Dec 2026 00:00:00 GMT"}
    client = _Client(_Response(304))
    assert asyncio.run(ingest.fetch_rss(client, source)) == []
    headers = client.calls[0]["headers"]
    assert headers["If-None-Match"] == '"abc"'
    assert headers["If-Modified-Since"].startswith("Sat")
    client2 = _Client(_Response(429, {"Retry-After": "120"}))
    with pytest.raises(ingest.SourceFetchError) as err:
        asyncio.run(ingest.fetch_rss(client2, {"key": "openai", "url": "https://openai.com/news/rss.xml"}))
    assert err.value.kind == "rate_limited" and err.value.retry_after == 120
