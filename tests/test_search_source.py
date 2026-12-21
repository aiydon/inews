from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from server import config, db
from server.app import app


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "search.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


def _seed_news(conn):
    rows = [
        (8329, "Meta以Apache 2.0开源30B模型Muse Glimmer 1.5", "disputed",
         "Meta 发布 30B 参数稠密多模态模型 Muse Glimmer 1.5，以 Apache 2.0 开源。", "2026-12-18T22:44:52+00:00"),
        (10062, "Meta发布开放权重模型Muse Glimmer 1.5，300亿参数支持约百万token上下文", "verified",
         "Meta 公开开放权重模型 Muse Glimmer 1.5，参数规模 300 亿。", "2026-12-20T16:44:40+00:00"),
        (20001, "普通模型 1.5 版本更新", "verified", "与查询无关的另一条 1.5 更新。", "2026-12-20T09:00:00+00:00"),
    ]
    for sid, title, status, summary, published in rows:
        conn.execute(
            """INSERT INTO stories(id,title,title_zh,summary,summary_zh,category,status,confidence,heat,
               source_count,item_count,primary_url,keywords_json,fingerprint,first_seen,
               first_published_at,updated_at,verified_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, title, title, summary, summary, "模型发布", status, 82, 20, 2, 2,
             f"https://example.com/story/{sid}", '["AI"]', f"fp-{sid}", published, published,
             published, published),
        )
    item_id = conn.execute(
        """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,published_at,
           fetched_at,lang,is_primary,story_id,date_status,date_source,original_url,item_key)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("test_source", "https://example.com/item", "https://example.com/item",
         "Meta Muse Glimmer 1.5 30B report", "Muse Glimmer 1.5 supports local inference.",
         "full body", "Example", "2026-12-20T16:35:00+00:00", "2026-12-20T16:40:00+00:00",
         "en", 0, 10062, "reliable", "published", "https://example.com/item", "test:item:1"),
    ).lastrowid
    claim_id = conn.execute(
        "INSERT INTO claims(story_id,text,importance,status,confidence,independent_support_count) VALUES(?,?,?,?,?,?)",
        (10062, "Meta 以开放权重发布 Muse Glimmer 1.5，支持约百万 token 上下文",
         5, "supported", 90, 2),
    ).lastrowid
    conn.execute(
        """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,supports,
           origin_url,publisher,publisher_key,origin_key,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (claim_id, item_id, "https://example.com/item", "Example Source",
         "Muse Glimmer 1.5 supports local inference.", 1, 1,
         "https://example.com/item", "Example", "example", "example.com",
         "2026-12-20T17:00:00+00:00"),
    )
    conn.commit()


def test_search_endpoint_multi_term_and_scopes(fresh_db):
    conn = db.connect()
    try:
        _seed_news(conn)
    finally:
        conn.close()
    with TestClient(app) as client:
        res = client.get("/api/search", params={"q": "Muse Glimmer 1.5 30B", "limit": 10})
        assert res.status_code == 200
        data = res.json()
        ids = [s["id"] for s in data["stories"]]
        assert 8329 in ids and 10062 in ids
        assert 20001 not in ids
        assert data["story_count"] >= 2
        assert data["items"] and data["items"][0]["title"].startswith("Meta Muse Glimmer")
        assert any("Muse Glimmer" in c["text"] for c in data["claims"])
        assert data["query"] == "Muse Glimmer 1.5 30B"
        assert data["took_ms"] >= 0

        empty = client.get("/api/search", params={"q": "   "}).json()
        assert empty["stories"] == [] and empty["story_count"] == 0
        assert client.get("/api/search", params={"q": "!!!", "limit": 2}).status_code == 200


def test_retired_sources_not_seeded(fresh_db):
    seed_keys = {source["key"] for source in db.SEED_SOURCES}
    assert not (seed_keys & set(db.RETIRED_SOURCE_KEYS))
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT * FROM sources WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(list(db.RETIRED_SOURCE_KEYS)),),
        ).fetchone()
        assert row is None
        assert conn.execute("SELECT COUNT(*) FROM sources WHERE key='openai'").fetchone()[0] == 1
    finally:
        conn.close()
