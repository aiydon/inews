from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest

from server import candidates, config, date_audit, db, digest, ingest, verify


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "factlayer-test.db")
    db.init_db()
    return tmp_path / "factlayer-test.db"


def _fp(title: str) -> str:
    return hashlib.sha1(title.lower().encode()).hexdigest()[:16]


def add_story(
    *,
    title: str,
    published_at: str = "",
    fetched_at: str = "2026-12-16T01:00:00+00:00",
    source_key: str = "openai",
    source_name: str = "OpenAI",
    status: str = "verified",
    category: str = "模型发布",
    confidence: int = 85,
    importance_sources: int = 2,
    source_updated_at: str = "",
    date_status: str | None = None,
    date_source: str | None = None,
    first_published_at: str | None = None,
    first_seen: str | None = None,
    keywords: list[str] | None = None,
    with_media: bool = False,
    source_primary: bool = True,
) -> tuple[int, int]:
    conn = db.connect()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO sources(key,name,kind,url,home,lang,is_primary,weight,topic)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (source_key, source_name, "rss", f"https://{source_key}.example/",
             f"https://{source_key}.example/", "en", int(source_primary), 0.9, "AI"),
        )
        now = db.now()
        first_seen = first_seen or fetched_at
        if first_published_at is not None:
            story_first = first_published_at
        elif published_at:
            story_first = published_at
        else:
            story_first = first_seen
        cur = conn.execute(
            """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,
               item_count,primary_url,keywords_json,fingerprint,first_seen,first_published_at,
               updated_at,verified_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (title, f"{title} summary", category, status, confidence, 10,
             importance_sources, 1, f"https://{source_key}.example/{_fp(title)}",
             json.dumps(keywords or [], ensure_ascii=False), _fp(title),
             first_seen, story_first, now, now if status in {"verified", "mostly"} else None),
        )
        sid = int(cur.lastrowid or 0)
        conn.execute(
            """INSERT OR IGNORE INTO sources(key,name,kind,url,home,lang,is_primary,weight,topic)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            ("mirror", "Mirror", "rss", "https://mirror.example/", "https://mirror.example/",
             "en", 0, 0.5, "AI"),
        )
        if date_status is None:
            date_status = "reliable" if published_at else ("updated_only" if source_updated_at else "missing")
        if date_source is None:
            date_source = "feed_published" if published_at else (
                "feed_updated_only" if source_updated_at else "feed_missing"
            )
        icur = conn.execute(
            """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,
               author,published_at,fetched_at,lang,is_primary,fingerprint,title_norm,story_id,
               date_status,date_source,source_updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (source_key, _fp(title), f"https://{source_key}.example/{_fp(title)}",
             f"https://{source_key}.example/{_fp(title)}", title, f"{title} summary", "",
             "", published_at, fetched_at, "en", int(source_primary), _fp(title), title.lower(),
             sid, date_status, date_source, source_updated_at),
        )
        iid = int(icur.lastrowid or 0)
        if with_media:
            conn.execute(
                """INSERT INTO media(canonical_url,url,kind,mime,width,height,bytes,local_path,
                   status,quality_score,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (f"https://media.example/{iid}.png", f"https://media.example/{iid}.png", "image",
                 "image/png", 1280, 720, 100000, f"aa/{iid}.png", "cached", 90, now, now),
            )
            mid = int(conn.execute("SELECT id FROM media WHERE canonical_url=?", 
                                   (f"https://media.example/{iid}.png",)).fetchone()[0])
            conn.execute(
                "INSERT OR IGNORE INTO item_media(item_id,media_id,position) VALUES(?,?,0)",
                (iid, mid),
            )
        conn.commit()
        return sid, iid
    finally:
        conn.close()


def test_offline_pagination_after_global_top_400_and_legacy_digest_compact(fresh_db):
    # 400 other-domain events deliberately have the strongest importance signal.
    for i in range(400):
        add_story(
            title=f"Culture report {i}",
            published_at="2026-12-16T04:00:00+00:00",
            source_key=f"culture_{i % 8}",
            source_name=f"Culture {i % 8}",
            status="verified",
            category="文化",
            confidence=100,
            importance_sources=6,
        )
    # 73 mutually independent AI events.
    ai_ids = []
    for i in range(73):
        sid, _ = add_story(
            title=f"AI release event {i}",
            published_at="2026-12-16T05:00:00+00:00",
            source_key=f"ai_source_{i}",
            source_name=f"AI Source {i}",
            status="verified" if i % 2 == 0 else "mostly",
            category="模型发布",
            confidence=50,
            importance_sources=1,
            keywords=[f"Org{i}"],
        )
        ai_ids.append(sid)

    pages = []
    for offset in (0, 50, 100):
        result = candidates.build_candidates(
            date="2026-12-16", topic="AI", status="verified,mostly",
            sort="diverse", limit=50, offset=offset,
        )
        assert result["total"] == 73
        assert result["total_before_pagination"] == 73
        assert result["count"] == len(result["items"])
        assert result["has_more"] == (offset + result["count"] < 73)
        pages.append([x["id"] for x in result["items"]])
    assert [len(p) for p in pages] == [50, 23, 0]
    assert pages[0] and pages[1]

    small_ids = []
    for offset in range(0, 80, 10):
        result = candidates.build_candidates(
            date="2026-12-16", topic="AI", status="verified,mostly",
            sort="diverse", limit=10, offset=offset,
        )
        assert result["total"] == 73
        small_ids.extend(x["id"] for x in result["items"])
    assert small_ids == pages[0] + pages[1]

    # Legacy digest behavior is checked separately with a compact fixture below.
    assert len(ai_ids) == 73


def test_digest_is_not_truncated_and_ranks_by_source_weight(fresh_db):
    ids = []
    for i in range(18):
        sid, _ = add_story(
            title=f"Full AI release {i}",
            published_at="2026-12-16T05:00:00+00:00",
            status="verified",
            category="模型发布",
            confidence=60,
            source_key=f"full_source_{i}",
            source_name=f"Full Source {i}",
        )
        ids.append(sid)
    conn = db.connect()
    conn.execute("UPDATE sources SET weight=0.1 WHERE key LIKE 'full_source_%'")
    conn.execute("UPDATE sources SET weight=1.0 WHERE key=?", ("full_source_17",))
    conn.commit()
    conn.close()
    result = digest.build_digest(period="daily", date="2026-12-16")
    ai_section = next(s for s in result["sections"] if s["topic"] == "AI")
    assert len(ai_section["stories"]) == 18
    assert result["story_count"] == 18
    assert result["eligible_count"] == 18
    assert ai_section["stories"][0]["id"] == ids[-1]
    assert "rank_score" in ai_section["stories"][0]
    assert all("media" in s for s in ai_section["stories"])


def test_beijing_day_boundary_and_cross_year_default(fresh_db):
    ids = {}
    for name, published in {
        "prev": "2026-12-30T15:59:59+00:00",
        "start": "2026-12-30T16:00:00+00:00",
        "end-1": "2026-12-31T15:59:59+00:00",
        "next": "2026-12-31T16:00:00+00:00",
    }.items():
        sid, _ = add_story(title=f"Boundary {name}", published_at=published)
        ids[name] = sid
    result = candidates.build_candidates(date="2026-12-31", topic="AI", limit=50)
    got = {x["id"] for x in result["items"]}
    assert got == {ids["start"], ids["end-1"]}
    assert result["window"]["start"] == "2026-12-30T16:00:00+00:00"
    assert result["window"]["end"] == "2026-12-31T16:00:00+00:00"
    # 2026-12-31 16:10 UTC is 2027-01-01 00:10 in Beijing; default previous day = 2026-12-31.
    defaulted = candidates.build_candidates(
        date=None, topic="AI", now=datetime(2026, 12, 31, 16, 10, tzinfo=UTC),
    )
    assert defaulted["date"] == "2026-12-31"
    assert {x["id"] for x in defaulted["items"]} == {ids["start"], ids["end-1"]}


def test_delayed_ingestion_reliable_date_wins_over_fallback(fresh_db):
    delayed, _ = add_story(
        title="Delayed AI launch",
        published_at="2026-12-10T04:00:00+00:00",
        fetched_at="2026-12-13T13:00:00+00:00",
        first_seen="2026-12-13T13:00:00+00:00",
        first_published_at="2026-12-10T04:00:00+00:00",
    )
    mixed, _ = add_story(
        title="Mixed provenance AI launch",
        published_at="2026-12-16T04:00:00+00:00",
        fetched_at="2026-12-16T04:00:00+00:00",
    )
    # Add a legacy fetch-time fallback item with an earlier date to the same story.
    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,
               author,published_at,fetched_at,lang,is_primary,fingerprint,title_norm,story_id,
               date_status,date_source,source_updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("mirror", "fallback", "https://mirror.example/fallback",
             "https://mirror.example/fallback", "Mixed provenance AI launch mirror", "",
             "", "", "2026-12-15T03:00:00+00:00", "2026-12-15T03:00:00+00:00",
             "en", 0, "fb", "mixed provenance ai launch", mixed,
             "", "", ""),
        )
        conn.commit()
    finally:
        conn.close()

    dec10 = candidates.build_candidates(date="2026-12-10", topic="AI", limit=20)
    assert delayed in {x["id"] for x in dec10["items"]}
    dec13 = candidates.build_candidates(date="2026-12-13", topic="AI", limit=20)
    assert delayed not in {x["id"] for x in dec13["items"]}
    dec16 = candidates.build_candidates(date="2026-12-16", topic="AI", limit=20)
    item = next(x for x in dec16["items"] if x["id"] == mixed)
    assert item["published_at"] == "2026-12-16T04:00:00+00:00"
    assert item["date_status"] == "reliable"
    assert item["date_reliable"] is True
    dec15 = candidates.build_candidates(date="2026-12-15", topic="AI", limit=20)
    assert mixed not in {x["id"] for x in dec15["items"]}
    review15 = candidates.build_candidates(date="2026-12-15", topic="AI", mode="date_review", limit=20)
    assert mixed not in {x["id"] for x in review15["items"]}


def test_missing_and_updated_only_dates_go_to_review_by_first_seen(fresh_db):
    missing, _ = add_story(
        title="Undated AI announcement",
        published_at="",
        fetched_at="2026-12-16T01:00:00+00:00",
        date_status="missing",
        date_source="feed_missing",
    )
    updated, _ = add_story(
        title="Updated-only AI announcement",
        published_at="",
        fetched_at="2026-12-16T02:00:00+00:00",
        source_updated_at="2026-12-15T10:00:00+00:00",
        date_status="updated_only",
        date_source="feed_updated_only",
    )
    main = candidates.build_candidates(date="2026-12-16", topic="AI", limit=50)
    assert main["items"] == []
    assert main["stats"]["date_review_count"] == 2
    review = candidates.build_candidates(date="2026-12-16", topic="AI", mode="date_review", limit=50)
    by_id = {x["id"]: x for x in review["items"]}
    assert set(by_id) == {missing, updated}
    assert by_id[missing]["published_at"] == ""
    assert by_id[missing]["date_status"] == "missing"
    assert by_id[updated]["date_status"] == "updated_only"
    assert by_id[updated]["source_items"][0]["source_updated_at"] == "2026-12-15T10:00:00+00:00"
    assert by_id[updated]["first_seen_date"] == "2026-12-16"


def test_cross_source_duplicate_dedupes_and_preserves_related_ids(fresh_db):
    a, ia = add_story(
        title="Acme launches Model X",
        published_at="2026-12-16T04:00:00+00:00",
        source_key="openai", source_name="OpenAI", status="verified",
        keywords=["Acme"],
    )
    b, ib = add_story(
        title="Acme launches Model X",
        published_at="2026-12-16T05:00:00+00:00",
        source_key="reuters", source_name="Reuters", status="mostly",
        keywords=["Acme"],
    )
    result = candidates.build_candidates(date="2026-12-16", topic="AI", limit=50)
    assert result["total"] == 1
    assert result["stats"]["dedupe_before"] == 2
    assert result["stats"]["dedupe_after"] == 1
    item = result["items"][0]
    assert item["id"] == a
    assert b in item["related_ids"]
    assert {ia, ib}.issubset(set(item["item_ids"]))
    assert set(item["source_names"]) == {"OpenAI News", "Reuters"}
    assert item["source_item_count"] == 2
    assert item["status"] == "verified"


def test_same_vendor_independent_events_status_isolation_and_tie_sort(fresh_db):
    ids = []
    for suffix, status in [("v1", "verified"), ("v2", "verified"), ("old", "mostly")]:
        sid, _ = add_story(
            title=f"Acme launches Model {suffix}",
            published_at="2026-12-16T04:00:00+00:00",
            source_key="openai", source_name="OpenAI", status=status,
            confidence=80, keywords=["Acme"],
        )
        ids.append(sid)
    disputed, _ = add_story(
        title="Disputed AI claim", published_at="2026-12-16T04:00:00+00:00",
        status="disputed", keywords=["Acme"],
    )
    unverified, _ = add_story(
        title="Unverified AI claim", published_at="2026-12-16T04:00:00+00:00",
        status="unverified", keywords=["Acme"],
    )
    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO hot_items(platform,platform_name,title,url,source,rank,first_seen,last_seen)
               VALUES('weibo','微博','Acme AI hot topic','https://weibo.example/1','',1,?,?)""",
            ("2026-12-16T01:00:00+00:00", "2026-12-16T01:00:00+00:00"),
        )
        conn.commit()
    finally:
        conn.close()
    result = candidates.build_candidates(date="2026-12-16", topic="AI", status="verified,mostly", limit=50)
    got = {x["id"] for x in result["items"]}
    assert set(ids).issubset(got)
    assert disputed not in got and unverified not in got
    assert result["stats"]["hot_count"] >= 1
    assert result["stats"]["status_counts_pool"]["disputed"] == 1
    assert result["stats"]["status_counts_pool"]["unverified"] == 1

    only_disputed = candidates.build_candidates(
        date="2026-12-16", topic="AI", status="disputed", limit=50,
    )
    assert {x["id"] for x in only_disputed["items"]} == {disputed}
    only_unverified = candidates.build_candidates(
        date="2026-12-16", topic="AI", status="unverified", limit=50,
    )
    assert {x["id"] for x in only_unverified["items"]} == {unverified}

    # equal importance: importance sort uses stable ID ascending; diverse is page-size invariant.
    imp = candidates.build_candidates(date="2026-12-16", topic="AI", sort="importance", limit=50)
    assert [x["id"] for x in imp["items"]] == sorted(ids)
    d20 = candidates.build_candidates(date="2026-12-16", topic="AI", sort="diverse", limit=20)
    d10 = candidates.build_candidates(date="2026-12-16", topic="AI", sort="diverse", limit=10)
    assert [x["id"] for x in d10["items"]] == [x["id"] for x in d20["items"][:10]]
    assert result["stats"]["top12_max_org_share"] >= 0.5


def test_empty_result_and_no_media_candidate(fresh_db):
    empty = candidates.build_candidates(date="2026-12-20", topic="AI", limit=50)
    assert empty["total"] == 0
    assert empty["items"] == []
    assert empty["has_more"] is False
    assert empty["stats"]["dedupe_after"] == 0
    sid, _ = add_story(
        title="Text only AI event", published_at="2026-12-16T04:00:00+00:00",
        with_media=False,
    )
    result = candidates.build_candidates(date="2026-12-16", topic="AI", limit=50)
    item = next(x for x in result["items"] if x["id"] == sid)
    assert item["media_count"] == 0
    assert item["cover_url"] == ""
    assert item["media_summary"]["media_count"] == 0


def test_store_item_does_not_use_fetch_time_as_publish_and_rechecks_known_missing(fresh_db):
    conn = db.connect()
    try:
        source = {"key": "openai", "lang": "en", "is_primary": 1}
        # Undated primary item stays searchable as missing-date rather than fake-published.
        item_id = ingest.store_item(
            conn, source=source, url="https://openai.example/undated",
            title="Undated official post", published_at="",
            source_updated_at="", date_status="missing", date_source="feed_missing",
        )
        assert item_id is not None
        row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        assert row["published_at"] == ""
        assert row["date_status"] == "missing"
        assert row["fetched_at"]
        # Later HTML/article discovery can backfill a reliable date for the known URL.
        ingest.store_item(
            conn, source=source, url="https://openai.example/undated",
            title="Undated official post", published_at="2026-12-15T01:00:00+00:00",
        )
        row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        assert row["published_at"] == "2026-12-15T01:00:00+00:00"
        assert row["date_status"] == "reliable"
        conn.commit()
    finally:
        conn.close()
    # Feed updated-only is not published.
    xml = b"""<rss><channel><item><title>Update only</title><link>https://openai.example/u</link>
      <updated>2026-12-15T02:00:00Z</updated><description>text</description></item></channel></rss>"""
    rows = ingest._feed_entries(xml, {"key": "openai", "is_primary": 1, "max_items": 10})
    assert rows and rows[0]["published_at"] == ""
    assert rows[0]["date_status"] == "updated_only"
    assert rows[0]["source_updated_at"] == "2026-12-15T02:00:00+00:00"


def test_date_audit_preview_apply_rollback_is_idempotent(fresh_db):
    sid, _ = add_story(
        title="Legacy fallback item",
        published_at="2026-12-13T16:38:52+00:00",
        fetched_at="2026-12-13T16:38:52+00:00",
        first_seen="2026-12-13T16:42:20+00:00",
        first_published_at="2026-12-13T16:38:52+00:00",
        date_status="", date_source="",
        source_key="kimi_blog", source_name="Kimi",
    )
    conn = db.connect()
    try:
        plan = date_audit.preview(conn)
        assert plan["proposals"] == 1
        assert plan["story_ids"] == [sid]
        applied = date_audit.apply(conn)
        assert applied["applied_items"] == 1
        assert date_audit.preview(conn)["proposals"] == 0
        rollback = date_audit.rollback(conn, applied["run_id"])
        assert rollback["restored_items"] == 1
        assert date_audit.preview(conn)["proposals"] == 1
    finally:
        conn.close()
    # Legacy fallback is excluded from the reliable main day and appears in review by discovery.
    main = candidates.build_candidates(date="2026-12-14", topic="AI", limit=20)
    assert sid not in {x["id"] for x in main["items"]}
    review = candidates.build_candidates(date="2026-12-14", topic="AI", mode="date_review", limit=20)
    assert sid in {x["id"] for x in review["items"]}


def test_choose_stories_finds_eligible_after_many_ineligible_high_heat(fresh_db):
    # Many ineligible solo items must not occupy the pre-limit window.
    for i in range(150):
        add_story(
            title=f"Solo noise {i}", published_at="2026-12-16T04:00:00+00:00",
            source_key=f"solo_{i}", source_name=f"Solo {i}", status="unverified",
            confidence=20, importance_sources=1, source_primary=False,
        )
    conn = db.connect()
    try:
        conn.execute("UPDATE stories SET heat=1000 WHERE status='unverified'")
        conn.commit()
    finally:
        conn.close()
    eligible, _ = add_story(
        title="Eligible backlog", published_at="2026-12-16T04:00:00+00:00",
        source_key="openai", source_name="OpenAI", status="unverified",
        source_primary=True, importance_sources=2,
    )
    conn = db.connect()
    try:
        conn.execute("UPDATE stories SET source_count=2 WHERE id=?", (eligible,))
        conn.commit()
    finally:
        conn.close()
    picked = verify.choose_stories(5)
    assert eligible in {r["id"] for r in picked}
