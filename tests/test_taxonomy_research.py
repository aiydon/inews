from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from server import config, db, digest, source_registry, taxonomy
from server.app import app


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "taxonomy.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


def _add_story(conn, title: str, *, summary: str = "", category: str = "其他",
               status: str = "mostly", published: str = "2026-12-20T04:00:00+00:00",
               keyword: str = "ithome") -> int:
    cur = conn.execute(
        """INSERT INTO stories(title,title_zh,summary,summary_zh,category,status,confidence,heat,
           source_count,item_count,primary_url,keywords_json,fingerprint,first_seen,
           first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, summary or title, summary or title, category, status, 70, 10, 1, 1,
         "https://example.com/story", json.dumps(["AI"]), hashlib.sha1(title.encode()).hexdigest()[:16],
         published, published, published, published if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    conn.execute(
        """INSERT OR IGNORE INTO sources
           (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (keyword, keyword, "rss", f"https://{keyword}.example/rss", "", "zh", 0, "CN", 0.5, 1, "AI", 20, "direct"),
    )
    conn.execute(
        """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,published_at,
           fetched_at,lang,is_primary,story_id,date_status,date_source,original_url)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (keyword, f"https://{keyword}.example/{sid}", f"https://{keyword}.example/{sid}",
         title, title, title, keyword, published, published, "zh", 1, sid, "reliable", "test",
         f"https://{keyword}.example/{sid}"),
    )
    return sid


def test_taxonomy_fallback_and_cache(fresh_db, monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)
    cases = [
        ("2027考研今日开考 教育部严防AI大模型作弊", "", "社会"),
        ("如何评价 2027 考研计算机 408 的试题难度？真的像大家说的史上最难吗？", "", "社会"),
        ("Meta 发布开放权重模型 Muse Glimmer 1.5，300 亿参数", "模型发布", "AI"),
        ("中国建成世界最大规模强流质子超导直线加速器", "", "科技"),
        ("A股18日收盘涨跌不一 沪指涨0.10%深成指跌0.84%", "", "财经"),
        ("美国总统选举辩论聚焦关税与移民政策", "", "政治"),
        ("如何评价电影《阿凡达3》的剧情和特效？", "", "文化"),
    ]
    conn = db.connect()
    try:
        entries = [
            {"title": title, "summary": summary, "text": f"{title}\n{summary}", "category": cat,
             "keywords": []}
            for title, summary, cat in cases
        ]
        first = taxonomy.classify_entries_cached(conn, entries)
        assert [x["domain"] for x in first] == [c[2] for c in cases]
        assert conn.execute("SELECT COUNT(*) FROM topic_cache").fetchone()[0] == len(entries)
        # Second call must be served entirely from the persistent cache.
        monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: pytest.fail("cache miss"))
        second = taxonomy.classify_entries_cached(conn, entries)
        assert [x["domain"] for x in second] == [c[2] for c in cases]
    finally:
        conn.close()


def test_taxonomy_combines_embedding_signal(fresh_db, monkeypatch):
    def fake_sims(entries, client=None):
        return [{"AI": 0.82, "科技": 0.70, "财经": 0.69, "政治": 0.68, "社会": 0.67, "文化": 0.66}
                for _ in entries]
    monkeypatch.setattr(taxonomy, "_embed_similarities", fake_sims)
    conn = db.connect()
    try:
        results = taxonomy.classify_entries_cached(
            conn,
            [{"title": "模糊标题", "summary": "", "text": "模糊标题", "category": "", "keywords": []}],
        )
        assert results[0]["domain"] == "AI"
        assert results[0]["method"] == "embedding+lexical"
    finally:
        conn.close()


def test_digest_kaoyan_story_goes_to_society_and_research_keeps_all_statuses(fresh_db, monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)
    conn = db.connect()
    try:
        kaoyan = _add_story(
            conn, "如何评价 2027 考研计算机 408 的试题难度？真的像大家说的史上最难吗？",
            category="其他", status="verified", published="2026-12-20T04:00:00+00:00",
        )
        research = _add_story(
            conn, "GitHub · demo/research-project", category="开源项目", status="unverified",
            published="2026-12-20T05:00:00+00:00", keyword="github",
        )
        conn.commit()
    finally:
        conn.close()
    data = digest.build_digest("daily", "2026-12-20")
    by_domain = {s["domain"]: {x["id"] for x in s["stories"]} for s in data["sections"]}
    assert kaoyan in by_domain.get("社会", set())
    assert kaoyan not in by_domain.get("科技", set())
    assert research in by_domain.get("研究进展", set())
    research_section = next(s for s in data["sections"] if s["domain"] == "研究进展")
    research_row = next(x for x in research_section["stories"] if x["id"] == research)
    assert research_section["kind"] == "research"
    assert "project" in research_row["research_types"]
    assert research_row["tracked_at"].startswith("2026-12-20T05:00")
    assert source_registry.research_types_for_source({"kind": "rss", "channel_role": "preprint", "content_types": "article"}) == ("paper",)
    # Tracked date is fixed to first ingestion: the same item never repeats in a later brief.
    later = digest.build_digest("daily", "2026-12-21")
    later_ids = {x["id"] for s in later["sections"] for x in s["stories"]}
    assert research not in later_ids
    earlier = digest.build_digest("daily", "2026-12-19")
    earlier_ids = {x["id"] for s in earlier["sections"] for x in s["stories"]}
    assert research not in earlier_ids


def test_agent_meta_examples_use_current_data(fresh_db):
    conn = db.connect()
    try:
        sid = _add_story(conn, "动态示例事件", status="verified", published=db.now())
        conn.commit()
    finally:
        conn.close()
    with TestClient(app) as client:
        meta = client.get("/api/agent/meta").json()
    joined = "\n".join(x["request"] for x in meta["examples"])
    yesterday = (datetime.now(UTC) + timedelta(hours=8) - timedelta(days=1)).date().isoformat()
    assert f"/api/stories/{sid}" in joined
    assert f"date={yesterday}" in joined
    assert "/api/stories/40" not in joined
