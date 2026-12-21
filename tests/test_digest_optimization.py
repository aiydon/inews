from __future__ import annotations

import hashlib
import json

import pytest

from server import config, db, digest, taxonomy


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "digest_optimization.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


@pytest.fixture(autouse=True)
def _no_embeddings(monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)


_SOURCE_KINDS = {
    "github": "github",
    "hf_daily_papers": "hf_daily_papers",
    "hf_models_trending": "hf_models",
    "arxiv": "arxiv",
    "gh_pytorch": "github_releases",
}


def _ensure_source(conn, key: str) -> None:
    kind = _SOURCE_KINDS.get(key, "rss")
    conn.execute(
        """INSERT OR IGNORE INTO sources
           (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (key, key, kind, f"https://{key}.example/rss", f"https://{key}.example", "en",
         1 if kind in {"github", "arxiv"} else 0, "US", 0.7, 1, "AI", 20, "direct"),
    )


def _add_story(
    conn,
    title: str,
    *,
    summary: str = "",
    category: str = "其他",
    status: str = "verified",
    published: str = "2026-12-18T02:00:00+00:00",
    fetched: str | None = None,
    first_seen: str | None = None,
    sources: list[tuple[str, str]] | None = None,
    keywords: list[str] | None = None,
    confidence: int = 70,
) -> tuple[int, list[int]]:
    fetched_at = fetched if fetched is not None else published
    seen_at = first_seen if first_seen is not None else fetched_at
    source_items = sources or [("ithome", title)]
    cur = conn.execute(
        """INSERT INTO stories(title,title_zh,summary,summary_zh,category,status,confidence,heat,
           source_count,item_count,primary_url,keywords_json,fingerprint,first_seen,
           first_published_at,updated_at,verified_at,independent_source_count)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, summary or title, summary or title, category, status, confidence, 10,
         len(source_items), len(source_items), "https://example.com/story",
         json.dumps(keywords if keywords is not None else ["AI"], ensure_ascii=False),
         hashlib.sha1(title.encode("utf-8")).hexdigest()[:16],
         seen_at, published, seen_at,
         seen_at if status in {"verified", "mostly"} else None, 1),
    )
    sid = int(cur.lastrowid or 0)
    item_ids: list[int] = []
    for idx, (key, item_title) in enumerate(source_items):
        _ensure_source(conn, key)
        url = f"https://{key}.example/{sid}/{idx}"
        item_cur = conn.execute(
            """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,
               published_at,fetched_at,lang,is_primary,story_id,published_at_raw,date_status,
               date_source,source_updated_at,original_url)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, url, url, item_title, item_title * 2, item_title * 10, key,
             published, fetched_at, "zh", 1, sid, published, "reliable", "test",
             published, url),
        )
        item_ids.append(int(item_cur.lastrowid or 0))
    return sid, item_ids


def _add_media(
    conn,
    *,
    url: str,
    kind: str,
    local_path: str = "",
    status: str = "cached",
) -> int:
    now = db.now()
    cur = conn.execute(
        """INSERT INTO media(canonical_url,url,kind,mime,width,height,duration,quality_score,
           bytes,local_path,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (url, url, kind, "image/png" if kind == "image" else "video/mp4", 640, 360,
         12.0 if kind == "video" else 0.0, 1.0, 2048, local_path, status, now, now),
    )
    return int(cur.lastrowid or 0)


def _attach_media(conn, item_id: int, media_id: int, position: int = 0) -> None:
    conn.execute(
        "INSERT INTO item_media(item_id,media_id,position) VALUES(?,?,?)",
        (item_id, media_id, position),
    )


def _all_stories(data: dict) -> list[dict]:
    return [story for section in data["sections"] for story in section["stories"]]


def test_weekly_digest_window_is_trailing_seven_days_inclusive(fresh_db):
    conn = db.connect()
    try:
        excluded, _ = _add_story(
            conn, "GPT 模型周报窗口前旧闻",
            published="2026-12-14T04:00:00+00:00", sources=[("ithome", "窗口前旧闻")],
        )
        start_day, _ = _add_story(
            conn, "GPT 模型周报窗口首日新闻",
            published="2026-12-15T01:00:00+00:00", sources=[("ithome", "窗口首日新闻")],
        )
        anchor_day, _ = _add_story(
            conn, "GPT 模型周报锚点日新闻",
            published="2026-12-21T00:30:00+00:00", sources=[("ithome", "锚点日新闻")],
        )
        conn.commit()
    finally:
        conn.close()

    weekly = digest.build_digest("weekly", "2026-12-21")
    assert weekly["period"] == "weekly"
    assert weekly["label"] == "2026-12-15 ~ 2026-12-21"
    assert weekly["range_label"] == "2026-12-15 ~ 2026-12-21"
    assert weekly["start_date"] == "2026-12-15"
    assert weekly["end_date"] == "2026-12-21"
    assert weekly["window_hours"] == 168
    assert weekly["start"] == "2026-12-14T16:00:00+00:00"
    assert weekly["end"] == "2026-12-21T16:00:00+00:00"
    weekly_ids = {story["id"] for story in _all_stories(weekly)}
    assert start_day in weekly_ids
    assert anchor_day in weekly_ids
    assert excluded not in weekly_ids

    daily = digest.build_digest("daily", "2026-12-21")
    assert daily["period"] == "daily"
    assert daily["label"] == "2026-12-21"
    assert daily["range_label"] == "2026-12-21"
    assert daily["start_date"] == "2026-12-21"
    assert daily["end_date"] == "2026-12-21"
    assert daily["window_hours"] == 24
    daily_ids = {story["id"] for story in _all_stories(daily)}
    assert anchor_day in daily_ids
    assert start_day not in daily_ids
    assert excluded not in daily_ids


def test_hot_items_are_isolated_deduped_and_counted(fresh_db):
    conn = db.connect()
    try:
        editorial_id, _ = _add_story(
            conn, "OpenAI 发布 GPT-6 模型", category="模型发布", status="verified",
            published="2026-12-18T02:00:00+00:00", sources=[("ithome", "OpenAI 发布 GPT-6 模型")],
        )
        hot_rows = [
            ("baidu", "百度热搜", "OpenAI 发布 GPT-6 模型", 1, "2026-12-18T03:00:00+00:00"),
            ("baidu", "百度热搜", "濒死病猪事件60人被采取刑事强制措施", 3, "2026-12-18T03:10:00+00:00"),
            ("toutiao", "今日头条", "60人涉宰销病猪被采取强制措施", 1, "2026-12-18T03:05:00+00:00"),
            ("douyin", "抖音热榜", "60人涉宰销病猪被采取强制措施", 2, "2026-12-18T03:06:00+00:00"),
            ("bilibili", "哔哩哔哩", "某科技公司发布新芯片", 3, "2026-12-18T03:15:00+00:00"),
        ]
        for platform, platform_name, title, rank, captured_at in hot_rows:
            conn.execute(
                """INSERT INTO hot_snapshots(platform,platform_name,title,url,rank,snapshot_date,captured_at)
                   VALUES(?,?,?,?,?,'2026-12-18',?)""",
                (platform, platform_name, title, f"https://example.com/{platform}/{rank}",
                 rank, captured_at),
            )
        conn.commit()
    finally:
        conn.close()

    data = digest.build_digest("daily", "2026-12-18")
    hot_sections = [section for section in data["sections"] if section["topic"] == "热榜"]
    assert len(hot_sections) == 1
    hot_section = hot_sections[0]
    assert hot_section["domain"] == "热榜"
    assert hot_section["kind"] == "hot"

    hot_stories = hot_section["stories"]
    assert hot_stories
    assert all(story["topic"] == "热榜" and story["domain"] == "热榜" for story in hot_stories)
    assert all(story["kind"] == "hot" and story["status"] == "hot" for story in hot_stories)
    assert all(story["captured_at"] for story in hot_stories)
    assert all(str(story["id"]).startswith("hot:") and story["story_id"] is None for story in hot_stories)
    assert all(story["status"] not in {"verified", "mostly", "disputed", "unverified"} for story in hot_stories)
    assert hot_section["captured_at"] == max(str(story["captured_at"]) for story in hot_stories)

    for section in data["sections"]:
        if section["topic"] == "热榜":
            continue
        assert all(story.get("status") != "hot" for story in section["stories"])
        assert all(not str(story.get("id")).startswith("hot:") for story in section["stories"])

    by_domain = {
        section["domain"]: {story["id"] for story in section["stories"]}
        for section in data["sections"]
    }
    assert editorial_id in by_domain.get("AI", set())
    assert editorial_id not in {story["id"] for story in hot_stories}

    pig_stories = [story for story in hot_stories if "病猪" in story["title"]]
    assert len(pig_stories) == 1
    pig_story = pig_stories[0]
    related_ids = list(pig_story.get("related_ids") or [])
    assert len(related_ids) >= 2
    assert any(str(rid).startswith("hot:douyin:") for rid in related_ids)
    assert any(str(rid).startswith("hot:baidu:") for rid in related_ids)
    assert int(pig_story.get("source_count") or 0) >= 2

    editorial_topics = set(digest.DOMAIN_ORDER) - {digest.RESEARCH_DOMAIN, digest.HOT_DOMAIN}
    expected_editorial = sum(
        len(section["stories"]) for section in data["sections"]
        if section["topic"] in editorial_topics
    )
    expected_research = sum(
        len(section["stories"]) for section in data["sections"]
        if section["topic"] == digest.RESEARCH_DOMAIN
    )
    expected_hot = sum(
        len(section["stories"]) for section in data["sections"]
        if section["topic"] == digest.HOT_DOMAIN
    )
    expected_story = sum(len(section["stories"]) for section in data["sections"])
    assert data["editorial_count"] == expected_editorial
    assert data["research_count"] == expected_research
    assert data["hot_count"] == expected_hot == len(hot_stories)
    assert data["story_count"] == expected_story
    assert data["eligible_count"] == data["editorial_count"]


def test_media_summary_matches_expanded_deduped_media_for_related_stories(fresh_db):
    conn = db.connect()
    try:
        primary_id, primary_items = _add_story(
            conn, "OpenAI 发布 GPT-6 模型", category="模型发布", status="verified",
            published="2026-12-18T02:00:00+00:00", sources=[("ithome", "OpenAI 发布 GPT-6 模型")],
        )
        duplicate_id, duplicate_items = _add_story(
            conn, "OpenAI 发布 GPT-6 模型", category="模型发布", status="verified",
            published="2026-12-18T02:00:00+00:00", sources=[("example", "OpenAI 发布 GPT-6 模型")],
        )
        video_id = _add_media(conn, url="https://example.com/v.mp4", kind="video", local_path="bb/v.mp4")
        image_id = _add_media(conn, url="https://example.com/i.png", kind="image", local_path="cc/i.png")
        _attach_media(conn, primary_items[0], video_id, 0)
        _attach_media(conn, duplicate_items[0], video_id, 0)
        _attach_media(conn, duplicate_items[0], image_id, 1)
        conn.commit()
    finally:
        conn.close()

    data = digest.build_digest("daily", "2026-12-18")
    matches = [
        story for story in _all_stories(data)
        if story["id"] in {primary_id, duplicate_id}
    ]
    assert len(matches) == 1
    story = matches[0]
    other_id = duplicate_id if story["id"] == primary_id else primary_id
    assert other_id in (story.get("related_ids") or [])
    media_ids = [int(item["id"]) for item in story["media"]]
    assert sorted(media_ids) == sorted([video_id, image_id])
    assert len(media_ids) == len(set(media_ids))
    assert story["media_count"] == len(media_ids) == 2
    assert story["video_count"] == 1
    assert story["cover_url"] == "/media/cc/i.png"
    assert story["cover_kind"] == "image"


def test_trusted_research_has_claims_and_media_while_unverified_curated_stays_empty(fresh_db):
    conn = db.connect()
    try:
        trusted_id, trusted_items = _add_story(
            conn, "GitHub · demo/trusted-media-project", category="开源项目", status="mostly",
            published="2026-12-18T02:00:00+00:00", sources=[("github", "GitHub · demo/trusted-media-project")],
        )
        image_id = _add_media(conn, url="https://example.com/cover.png", kind="image",
                              local_path="aa/cover.png")
        video_id = _add_media(conn, url="https://example.com/video.mp4", kind="video",
                              local_path="bb/video.mp4")
        pending_id = _add_media(conn, url="https://example.com/pending.png", kind="image",
                                local_path="", status="pending")
        for pos, mid in enumerate((image_id, video_id, pending_id)):
            _attach_media(conn, trusted_items[0], mid, pos)
        conn.execute(
            "INSERT INTO claims(story_id,text,importance,status) VALUES(?,?,?,'supported')",
            (trusted_id, "受信任项目声明", 5),
        )
        conn.execute(
            "INSERT INTO claims(story_id,text,importance,status) VALUES(?,?,?,'unsupported')",
            (trusted_id, "未支持声明", 1),
        )

        curated_id, curated_items = _add_story(
            conn, "Hugging Face 未核实论文", category="研究论文", status="unverified",
            published="2026-12-18T03:00:00+00:00", sources=[("hf_daily_papers", "Hugging Face 未核实论文")],
        )
        conn.execute(
            "UPDATE items SET raw=? WHERE id=?",
            (json.dumps({"upvotes": 5}), curated_items[0]),
        )
        _attach_media(
            conn, curated_items[0],
            _add_media(conn, url="https://example.com/curated.png", kind="image", local_path="dd/curated.png"),
            0,
        )
        conn.execute(
            "INSERT INTO claims(story_id,text,importance,status) VALUES(?,?,?,'supported')",
            (curated_id, "未核实论文声明", 3),
        )
        conn.commit()
    finally:
        conn.close()

    data = digest.build_digest("daily", "2026-12-18")
    section = next(section for section in data["sections"] if section["domain"] == "研究进展")
    by_id = {story["id"]: story for story in section["stories"]}
    assert trusted_id in by_id and curated_id in by_id

    trusted = by_id[trusted_id]
    assert trusted["claims"] == ["受信任项目声明"]
    assert {int(item["id"]) for item in trusted["media"]} == {image_id, video_id}
    assert trusted["media_count"] == 2
    assert trusted["video_count"] == 1
    assert trusted["cover_url"] == "/media/aa/cover.png"

    curated = by_id[curated_id]
    assert curated["status"] == "unverified"
    assert curated["claims"] == []
    assert curated["media"] == []
    assert curated["media_count"] == 0
    assert curated["video_count"] == 0
    assert curated["cover_url"] == ""


def test_research_signal_uses_repo_checks_when_raw_is_truncated(fresh_db):
    conn = db.connect()
    try:
        sid, items = _add_story(
            conn, "GitHub · demo/truncated-project", category="开源项目", status="mostly",
            published="2026-12-18T02:00:00+00:00", sources=[("github", "GitHub · demo/truncated-project")],
        )
        conn.execute(
            "UPDATE items SET raw=? WHERE id=?",
            ('{"name": "demo/truncated-project", "description": "cut off', items[0]),
        )
        conn.execute(
            """INSERT INTO repo_checks(story_id,repo,url,stars,forks,checked_at)
               VALUES(?,?,?,?,?,?)""",
            (sid, "demo/truncated-project", "https://github.com/demo/truncated-project",
             1200, 80, db.now()),
        )
        conn.commit()
    finally:
        conn.close()

    expected = digest._research_signal({"stargazers_count": 1200, "forks_count": 80})
    assert expected > 0
    data = digest.build_digest("daily", "2026-12-18")
    section = next(section for section in data["sections"] if section["domain"] == "研究进展")
    story = next(story for story in section["stories"] if story["id"] == sid)
    assert story["research_signal"] == expected


def test_research_total_limits_daily_and_weekly(fresh_db):
    conn = db.connect()
    try:
        for idx in range(14):
            _add_story(
                conn, f"GitHub · demo/daily-project-{idx:02d}", category="开源项目", status="mostly",
                published=f"2026-12-18T02:{idx:02d}:00+00:00",
                sources=[("github", f"GitHub · demo/daily-project-{idx:02d}")],
            )
        for idx in range(20):
            day = 14 if idx < 10 else 15
            _add_story(
                conn, f"GitHub · demo/weekly-project-{idx:02d}", category="开源项目", status="mostly",
                published=f"2026-12-{day}T02:{idx:02d}:00+00:00",
                sources=[("github", f"GitHub · demo/weekly-project-{idx:02d}")],
            )
        conn.commit()
    finally:
        conn.close()

    daily = digest.build_digest("daily", "2026-12-18")
    daily_section = next(section for section in daily["sections"] if section["domain"] == "研究进展")
    assert len(daily_section["stories"]) == 12
    assert daily["research_count"] == 12

    weekly = digest.build_digest("weekly", "2026-12-18")
    weekly_section = next(section for section in weekly["sections"] if section["domain"] == "研究进展")
    assert len(weekly_section["stories"]) == 30
    assert weekly["research_count"] == 30


def test_research_tracked_at_falls_back_and_ties_break_descending(fresh_db):
    conn = db.connect()
    try:
        fallback_id, _ = _add_story(
            conn, "GitHub · demo/fallback-tracked", category="开源项目", status="mostly",
            published="2026-12-17T20:00:00+00:00", fetched="",
            first_seen="2026-12-18T03:00:00+00:00",
            sources=[("github", "GitHub · demo/fallback-tracked")],
        )
        tie_times = "2026-12-18T04:00:00+00:00"
        low_id, _ = _add_story(
            conn, "GitHub · demo/tie-project-low", category="开源项目", status="mostly",
            published=tie_times, fetched=tie_times,
            sources=[("github", "GitHub · demo/tie-project-low")],
        )
        high_id, _ = _add_story(
            conn, "GitHub · demo/tie-project-high", category="开源项目", status="mostly",
            published=tie_times, fetched=tie_times,
            sources=[("github", "GitHub · demo/tie-project-high")],
        )
        conn.commit()
    finally:
        conn.close()

    assert high_id > low_id
    data = digest.build_digest("daily", "2026-12-18")
    section = next(section for section in data["sections"] if section["domain"] == "研究进展")
    rows = section["stories"]
    by_id = {story["id"]: story for story in rows}
    fallback = by_id[fallback_id]
    assert fallback["tracked_at"] == "2026-12-18T03:00:00+00:00"
    assert fallback["published_at"] == fallback["tracked_at"]
    pair_order = [story["id"] for story in rows if story["id"] in {low_id, high_id}]
    assert pair_order == [high_id, low_id]
