from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from server import candidates, config, db, digest, source_registry, taxonomy
from server.app import app

CANONICAL = ("AI", "科技", "财经", "政治", "社会", "文化")


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "taxonomy_unification.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


@pytest.fixture(autouse=True)
def _no_embeddings(monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)


def _add_story(
    conn,
    title: str,
    *,
    category: str = "其他",
    status: str = "verified",
    published: str = "2026-12-18T04:00:00+00:00",
    source_key: str = "ithome",
    kind: str = "rss",
    keywords: list[str] | None = None,
) -> int:
    conn.execute(
        """INSERT OR IGNORE INTO sources
           (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source_key, source_key, kind, f"https://{source_key}.example/rss",
         f"https://{source_key}.example", "en", 1 if kind == "github" else 0,
         "US", 0.7, 1, "AI", 20, "direct"),
    )
    cur = conn.execute(
        """INSERT INTO stories
           (title,title_zh,summary,summary_zh,category,status,confidence,heat,source_count,
            item_count,primary_url,keywords_json,fingerprint,first_seen,first_published_at,
            updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, title, title, category, status, 90, 10, 1, 1,
         f"https://example.com/{source_key}/{title}", json.dumps(keywords or ["AI"]),
         hashlib.sha1(title.encode("utf-8")).hexdigest()[:16],
         published, published, published, published if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    conn.execute(
        """INSERT INTO items
           (source_key,url,canonical_url,title,excerpt,content,author,published_at,
            fetched_at,lang,is_primary,story_id,date_status,date_source,original_url)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source_key, f"https://{source_key}.example/{sid}",
         f"https://{source_key}.example/{sid}", title, title * 2, title * 10,
         source_key, published, published, "zh", 1, sid, "reliable", "test",
         f"https://{source_key}.example/{sid}"),
    )
    return sid


def test_shared_taxonomy_constants_aliases_categories_and_section_kinds():
    assert taxonomy.DOMAIN_ORDER == CANONICAL
    assert taxonomy.DOMAINS == CANONICAL
    assert taxonomy.RESEARCH_DOMAIN == "前沿"
    assert taxonomy.HOT_DOMAIN == "热榜"
    assert taxonomy.SECTION_ORDER == (*CANONICAL, "前沿", "热榜")
    assert digest.DOMAIN_ORDER == taxonomy.SECTION_ORDER
    assert digest.RESEARCH_DOMAIN == "前沿"
    assert digest.HOT_DOMAIN == "热榜"

    aliases = {
        "数学": "科技",
        "科学": "科技",
        "经济": "财经",
        "军事": "政治",
        "区域": "社会",
        "其他": "社会",
        "研究进展": "前沿",
        "ai": "AI",
        "AI": "AI",
        "人工智能": "AI",
    }
    for raw, expected in aliases.items():
        assert taxonomy.canonical_domain(raw) == expected, raw
        assert taxonomy.canonical_domain(raw, "社会") == expected, raw

    assert taxonomy.canonical_domain("未知领域") == "未知领域"
    assert taxonomy.canonical_domain("未知领域", "社会") == "社会"
    assert taxonomy.canonical_domain("", "社会") == "社会"
    assert taxonomy.canonical_domain(None) is None

    assert taxonomy.category_domain("研究论文") == "科技"
    assert taxonomy.category_domain("经济") == "财经"
    assert taxonomy.category_domain("其他") == "社会"
    assert taxonomy.category_domain("政策监管") == "政治"
    assert taxonomy.category_domain("未知分类") == "社会"

    assert taxonomy.section_kind("前沿") == "research"
    assert taxonomy.section_kind("研究进展") == "research"
    assert taxonomy.section_kind("热榜") == "hot"
    assert taxonomy.section_kind("AI") == "topic"
    assert taxonomy.section_kind("未知领域") == "topic"


def test_fresh_db_keyword_roots_and_legacy_parent_migration(fresh_db):
    assert tuple(db.ROOT_TERMS) == CANONICAL
    conn = db.connect()
    try:
        rows = {r["term"]: dict(r) for r in conn.execute("SELECT * FROM keywords")}
        roots = {term for term, row in rows.items() if row["tier"] == "root"}
        assert roots == set(CANONICAL)
        for term in CANONICAL:
            assert rows[term]["parent"] == ""
            assert rows[term]["tier"] == "root"

        expected = {
            "数学": "科技",
            "科学": "科技",
            "经济": "财经",
            "军事": "政治",
            "区域": "社会",
        }
        for legacy, canonical in expected.items():
            assert rows[legacy]["tier"] == "derived", legacy
            assert rows[legacy]["parent"] == canonical, legacy

        # Representative former children now hang from the canonical root.
        assert rows["反问题"]["parent"] == "科技"
        assert rows["物理"]["parent"] == "科技"
        assert rows["招聘"]["parent"] == "财经"
        assert rows["国防"]["parent"] == "政治"
        assert rows["北京"]["parent"] == "社会"
    finally:
        conn.close()


def test_keyword_graph_api_exposes_only_canonical_roots(fresh_db):
    with TestClient(app) as client:
        response = client.get("/api/keyword-graph")
    assert response.status_code == 200
    data = response.json()
    assert data["roots"] == list(CANONICAL)
    assert data["stats"]["roots"] == len(CANONICAL)
    nodes = {node["term"]: node for node in data["nodes"]}
    assert set(data["roots"]) == set(CANONICAL)
    assert all(node["domain"] in CANONICAL for node in data["nodes"])
    assert nodes["数学"]["domain"] == "科技"
    assert nodes["经济"]["domain"] == "财经"
    assert nodes["军事"]["domain"] == "政治"
    assert nodes["区域"]["domain"] == "社会"
    assert nodes["反问题"]["domain"] == "科技"
    assert nodes["政策"]["domain"] == "政治"


def test_source_registry_normalizes_topics_and_subtopics():
    specs = source_registry.registry_specs(db.SEED_SOURCES, db.SOURCE_COUNTRY)
    by_key = {spec["key"]: spec for spec in specs}
    canonical = set(CANONICAL)
    for spec in specs:
        assert spec["topic"] in canonical, spec["key"]
        tokens = [x for x in str(spec.get("topics") or "").split(",") if x]
        assert tokens and tokens[0] == spec["topic"], spec["key"]
        assert all(token in canonical for token in tokens), spec["key"]

    expected = {
        "sciam": "科技",
        "cnbc_economy": "财经",
        "gnews_beijing": "社会",
        "defensenews": "政治",
        "thepaper": "社会",
    }
    for key, topic in expected.items():
        assert by_key[key]["topic"] == topic, key

    stats = by_key["stats_cn"]
    assert stats["topic"] == "财经"
    assert stats["topics"].split(",") == ["财经", "社会"]

    custom = source_registry.source_defaults({
        "key": "custom_legacy_source",
        "kind": "rss",
        "topic": "科学",
        "subtopics": ["经济", "军事", "AI", "区域", "科技"],
    })
    assert custom["topic"] == "科技"
    assert custom["topics"].split(",") == ["科技", "财经", "政治", "AI", "社会"]


def test_seeded_sources_and_api_use_canonical_topics(fresh_db):
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute("SELECT key, topic, topics FROM sources")]
    finally:
        conn.close()
    canonical = set(CANONICAL)
    assert rows
    for row in rows:
        assert row["topic"] in canonical, row["key"]
        tokens = [x for x in str(row["topics"] or "").split(",") if x]
        assert tokens and tokens[0] == row["topic"], row["key"]
        assert all(token in canonical for token in tokens), row["key"]

    with TestClient(app) as client:
        response = client.get("/api/sources")
    assert response.status_code == 200
    by_key = {row["key"]: row for row in response.json()}
    assert by_key["sciam"]["topic"] == "科技"
    assert by_key["cnbc_economy"]["topic"] == "财经"
    assert by_key["gnews_beijing"]["topic"] == "社会"
    assert by_key["defensenews"]["topic"] == "政治"
    assert by_key["thepaper"]["topic"] == "社会"
    assert all(row["topic"] in canonical for row in by_key.values())
    assert all(token in canonical for row in by_key.values() for token in row["topics"])


def test_source_registry_version_migration_rewrites_existing_topics(fresh_db):
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE sources SET topic='科学', topics='科学,经济' WHERE key='sciam'"
        )
        db.meta_set(conn, "source_registry_version", "2026-12-21-source-registry-v9")
        conn.commit()
        db.seed(conn)
        sciam = conn.execute("SELECT topic, topics FROM sources WHERE key='sciam'").fetchone()
        assert sciam["topic"] == "科技"
        assert sciam["topics"] == "科技"
        assert db.meta_get(conn, "source_registry_version", "") == source_registry.REGISTRY_VERSION
    finally:
        conn.close()


def test_digest_sections_use_canonical_order_and_kinds(fresh_db, monkeypatch):
    titles = {
        "AI 测试事件": "AI",
        "科技测试事件": "科技",
        "财经测试事件": "财经",
        "政治测试事件": "政治",
        "社会测试事件": "社会",
        "文化测试事件": "文化",
    }

    def fake_classify(conn, rows, *, client=None):
        return [
            {"domain": titles[str(row["title"])], "confidence": 0.95, "method": "test"}
            for row in rows
        ]

    monkeypatch.setattr(taxonomy, "classify_story_rows", fake_classify)
    conn = db.connect()
    try:
        _add_story(
            conn, "AI 测试事件", category="模型发布",
            keywords=["AI", "OpenAI"], published="2026-12-18T04:00:00+00:00",
        )
        for idx, title in enumerate(
            ("科技测试事件", "财经测试事件", "政治测试事件", "社会测试事件", "文化测试事件"),
            start=1,
        ):
            _add_story(
                conn, title, category="其他",
                published=f"2026-12-18T0{idx}:30:00+00:00",
            )
        _add_story(
            conn, "GitHub · demo/order-project", category="开源项目", status="mostly",
            source_key="github", kind="github", published="2026-12-18T02:00:00+00:00",
        )
        conn.execute(
            """INSERT INTO hot_snapshots
               (platform,platform_name,title,url,rank,snapshot_date,captured_at)
               VALUES('baidu','百度热搜','测试热榜','https://example.com/hot',1,
                      '2026-12-18','2026-12-18T01:00:00+00:00')"""
        )
        conn.commit()
    finally:
        conn.close()

    data = digest.build_digest("daily", "2026-12-18")
    assert [section["domain"] for section in data["sections"]] == list(taxonomy.SECTION_ORDER)
    kinds = {section["domain"]: section["kind"] for section in data["sections"]}
    for domain in CANONICAL:
        assert kinds[domain] == "topic"
    assert kinds["前沿"] == "research"
    assert kinds["热榜"] == "hot"


def test_bootstrap_topics_only_expose_canonical_domains(fresh_db):
    now = db.now()
    conn = db.connect()
    try:
        finance = _add_story(conn, "经济分类事件", category="经济", published=now)
        tech = _add_story(conn, "数学向量事件", category="研究论文", published=now)
        society = _add_story(conn, "其他向量事件", category="其他", published=now)
        politics = _add_story(conn, "军事分类事件", category="军事", published=now)
        conn.execute(
            """INSERT INTO story_vectors
               (story_id,domain,model,dim,vector,orth_vector,updated_at)
               VALUES(?,?,?,?,?,?,?)""",
            (tech, "数学", "test", 0, b"", b"", now),
        )
        conn.execute(
            """INSERT INTO story_vectors
               (story_id,domain,model,dim,vector,orth_vector,updated_at)
               VALUES(?,?,?,?,?,?,?)""",
            (society, "其他", "test", 0, b"", b"", now),
        )
        conn.commit()
    finally:
        conn.close()

    with TestClient(app) as client:
        response = client.get("/api/bootstrap")
    assert response.status_code == 200
    topics = response.json()["topics"]
    names = [topic["name"] for topic in topics]
    assert all(name in CANONICAL for name in names)
    assert set(names) == {"科技", "财经", "政治", "社会"}
    counts = {topic["name"]: topic["count"] for topic in topics}
    assert counts == {"科技": 1, "财经": 1, "政治": 1, "社会": 1}
    assert finance and politics


def test_candidates_normalize_topic_aliases_and_preserve_unknown():
    assert candidates._normalize_topic("ai") == "AI"
    assert candidates._normalize_topic("数学") == "科技"
    assert candidates._normalize_topic("科学") == "科技"
    assert candidates._normalize_topic("经济") == "财经"
    assert candidates._normalize_topic("军事") == "政治"
    assert candidates._normalize_topic("区域") == "社会"
    assert candidates._normalize_topic("其他") == "社会"
    assert candidates._normalize_topic("研究进展") == "前沿"
    assert candidates._normalize_topic("自定义领域") == "自定义领域"
    assert candidates._normalize_topic("all") is None
    assert candidates._normalize_topic("*") is None
    assert candidates._normalize_topic("") is None
    assert candidates._normalize_topic(None) is None
