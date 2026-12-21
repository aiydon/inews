from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from server import config, db, ingest, search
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


def test_search_finds_seeded_source(fresh_db):
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM sources WHERE key='bilibili_chanpinjun'").fetchone()
        assert row is not None
        assert row["name"] == "产品君 · 哔哩哔哩"
        assert row["kind"] == "bilibili_user"
        assert row["channel_role"] == "community"
        assert row["evidence_scope"] == "discovery_only"
        result = search.search_all(conn, "产品君", limit=5)
        assert result["source_count"] == 1
        assert result["sources"][0]["key"] == "bilibili_chanpinjun"
    finally:
        conn.close()


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _Client:
    def __init__(self):
        self.calls: list[str] = []

    async def get(self, url, **kwargs):
        self.calls.append(url)
        if "frontend/finger/spi" in url:
            return _Resp({"code": 0, "data": {"b_3": "buvid3-test", "b_4": "buvid4-test"}})
        if "web-interface/nav" in url:
            return _Resp({"code": -101, "data": {"wbi_img": {
                "img_url": "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png",
                "sub_url": "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png",
            }}})
        if "space/wbi/arc/search" in url:
            assert kwargs["params"]["mid"] == "1845434732"
            assert kwargs["params"]["w_rid"]
            return _Resp({"code": 0, "data": {"list": {"vlist": [{
                "bvid": "BV1TQUszsEVF",
                "aid": "117819224097109",
                "title": "盘点一周AI大事(12月20日)｜GPT6.3疯狂出圈",
                "description": "Muse Glimmer 1.5 开源\nGPT-6.3 Astra 发布",
                "pic": "https://i0.hdslb.com/cover.jpg",
                "created": 1797779187,
            }]}}})
        raise AssertionError(url)


def test_bilibili_user_fetch_parses_video_items():
    source = {
        "key": "bilibili_chanpinjun",
        "url": "https://api.bilibili.com/x/space/wbi/arc/search?mid=1845434732&ps=30&pn=1&order=pubdate",
        "home": "https://space.bilibili.com/1845434732",
        "max_items": 10,
    }
    client = _Client()
    rows = asyncio.run(ingest.fetch_bilibili_user(client, source))
    assert len(rows) == 1
    row = rows[0]
    assert row["url"] == "https://www.bilibili.com/video/BV1TQUszsEVF"
    assert row["external_id"] == "BV1TQUszsEVF"
    assert "Muse Glimmer 1.5" in row["excerpt"]
    assert row["published_at"] == "2026-12-20T15:06:27+00:00"
    assert row["author"] == "产品君"
    assert any("frontend/finger/spi" in u for u in client.calls)
    assert any("space/wbi/arc/search" in u for u in client.calls)
