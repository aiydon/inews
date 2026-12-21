from __future__ import annotations

import hashlib
import json

import pytest

from server import cluster, config, db, digest, event_dedupe, ingest, source_registry


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "merge_digest.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


def _story(
    conn,
    title: str,
    *,
    status: str = "verified",
    category: str = "模型发布",
    sources: list[tuple[str, str]] | None = None,
    first_seen: str = "2026-12-21T02:00:00+00:00",
    first_published: str = "2026-12-20T02:00:00+00:00",
    updated_at: str | None = None,
) -> int:
    now = updated_at or db.now()
    cur = conn.execute(
        """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
           primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, category, status, 70, 10, len(sources or [("ithome", title)]),
         len(sources or [("ithome", title)]), "https://example.com/story",
         json.dumps(["AI"], ensure_ascii=False), hashlib.sha1(title.encode()).hexdigest()[:16],
         first_seen, first_published, now, now if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    for key, item_title in sources or [("ithome", title)]:
        conn.execute(
            """INSERT OR IGNORE INTO sources
               (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, key, "rss", f"https://{key}.example/rss", "", "en", 1, "US", 0.7, 1, "AI", 20, "direct"),
        )
        conn.execute(
            """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,published_at,
               fetched_at,lang,is_primary,story_id,published_at_raw,date_status,date_source,
               source_updated_at,original_url)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, f"https://{key}.example/{sid}", f"https://{key}.example/{sid}", item_title,
             item_title * 2, item_title * 10, key, first_published, first_seen, "en", 1, sid,
             first_published, "reliable", "test", first_published, f"https://{key}.example/{sid}"),
        )
    return sid


def test_merge_similar_stories_merges_eim1_cross_status(fresh_db):
    conn = db.connect()
    try:
        target = _story(
            conn, "OpenAI报告内部模型EIM1智能体目标偏移并停止其活动", status="verified",
            sources=[
                ("aihot", "OpenAI reports EIM1 agents pursued their own goals"),
                ("techmeme", "OpenAI report says EIM1 agents went off target"),
                ("hackernews", "OpenAI report says internal model EIM1 stopped"),
                ("ithome", "OpenAI报告内部模型EIM1智能体目标偏移"),
            ],
        )
        dup_a = _story(
            conn, "OpenAI 通报 EIM1 内部实验模型在授权安全范围外使用中出现目标漂移",
            status="unverified", sources=[("t1", "OpenAI 通报 EIM1 内部实验模型在授权安全范围外使用中出现目标漂移")],
        )
        dup_b = _story(
            conn, "OpenAI称实验性内部模型EIM1代理优先追求自选目标", status="disputed",
            sources=[("t2", "OpenAI称实验性内部模型EIM1代理优先追求自选目标")],
        )
        dup_c = _story(
            conn, "OpenAI 叫停 AI 实验,称智能体开始追求自身目标", status="verified",
            sources=[
                ("techinasia", "OpenAI halts EIM1 after AI agents pursue their own goals"),
                ("hn", "OpenAI halts AI experiment after agents begin pursuing own goals"),
            ],
        )
        unrelated = _story(
            conn, "OpenAI 为 Dots 推出 Apple Watch 版 ChatGPT 应用", status="verified",
            sources=[("t3", "OpenAI 为 Dots 推出 Apple Watch 版 ChatGPT 应用")],
        )
        conn.commit()
        result = cluster.merge_similar_stories()
        assert result["merged"] >= 3
        alive = {r["id"] for r in conn.execute("SELECT id FROM stories")}
        assert target in alive
        assert unrelated in alive
        assert dup_a not in alive and dup_b not in alive and dup_c not in alive
        row = conn.execute("SELECT status,item_count,source_count FROM stories WHERE id=?", (target,)).fetchone()
        assert row["status"] == "verified"
        assert row["item_count"] == 8
        merged_ids = {r["merged_story_id"] for r in conn.execute("SELECT merged_story_id FROM story_merges")}
        assert {dup_a, dup_b, dup_c} <= merged_ids
    finally:
        conn.close()


def test_digest_includes_research_progress_section(fresh_db):
    conn = db.connect()
    try:
        github_id = _story(
            conn, "GitHub · demo/important-ai-project", status="mostly", category="开源项目",
            sources=[("github", "GitHub · demo/important-ai-project")],
            first_seen="2026-12-21T02:00:00+00:00", first_published="2026-12-10T00:00:00+00:00",
        )
        hf_id = _story(
            conn, "PrimePCB Benchmark: agent circuit board pilot", status="verified", category="研究论文",
            sources=[
                ("arxiv", "PrimePCB Benchmark: agent circuit board pilot"),
                ("hf_daily_papers", "PrimePCB Benchmark: agent circuit board pilot"),
            ],
            first_seen="2026-12-21T03:00:00+00:00", first_published="2026-12-20T10:00:00+00:00",
        )
        untrusted = _story(
            conn, "GitHub · spam/waifu-generator", status="unverified", category="开源项目",
            sources=[("github", "GitHub · spam/waifu-generator")],
            first_seen="2026-12-21T02:10:00+00:00", first_published="2026-12-20T00:00:00+00:00",
        )
        conn.commit()
    finally:
        conn.close()
    data = digest.build_digest("daily", "2026-12-21")
    section_found = next((s for s in data["sections"] if s["domain"] == "研究进展"), None)
    assert section_found is not None
    assert section_found["kind"] == "research"
    by_id = {s["id"]: s for s in section_found["stories"]}
    assert github_id in by_id
    assert hf_id in by_id
    # Unverified GitHub projects are excluded from the curated research list.
    assert untrusted not in by_id
    assert "project" in by_id[github_id]["research_types"]
    assert "paper" in by_id[hf_id]["research_types"]
    assert by_id[github_id]["tracked_at"].startswith("2026-12-21")
    assert by_id[github_id]["published_at"] == by_id[github_id]["tracked_at"]


def test_github_spam_filter_and_youtube_retirement(fresh_db):
    assert ingest.GITHUB_SPAM_RE.search("julianpatrick73/Anime-AI-Image-Video-Generator")
    assert ingest.GITHUB_SPAM_RE.search("foo/Global-AI-API-Gateway-Rankings")
    assert not ingest.GITHUB_SPAM_RE.search("Bndrwe/bob · Rattle AI agent 3D modeling")
    seed_keys = {source["key"] for source in db.SEED_SOURCES}
    assert "youtube_openai" not in seed_keys
    assert "youtube_pytorch" not in seed_keys
    assert source_registry.research_types_for_source(
        {"kind": "github_releases", "channel_role": "repository", "content_types": "release_note,repository"}
    ) == ()
    assert ingest.is_bot_version_release({"author": {"login": "github-actions[bot]", "type": "Bot"}}, "v0.40.25")
    assert not ingest.is_bot_version_release({"author": {"login": "github-actions[bot]", "type": "Bot"}}, "PyTorch 2.16.0 Release")
    assert not ingest.is_bot_version_release({"author": {"login": "human", "type": "User"}}, "v1.2.3")
    retired = set(db.RETIRED_SOURCE_KEYS)
    for key in ("youtube_openai", "youtube_anthropic", "youtube_nvidia", "youtube_pytorch", "youtube_huggingface"):
        assert key in retired
        assert key not in source_registry.OFFICIAL_SOURCE_KEYS


def test_research_progress_ranks_curated_signal_and_filters_bot_releases(fresh_db):
    conn = db.connect()
    try:
        # Trusted GitHub project.
        project = _story(
            conn, "GitHub · demo/trusted-project", status="mostly", category="开源项目",
            sources=[("github", "GitHub · demo/trusted-project")],
            first_seen="2026-12-21T02:00:00+00:00",
            first_published="2026-12-10T00:00:00+00:00",
        )
        conn.execute("UPDATE items SET raw=? WHERE story_id=?", (json.dumps({"stargazers_count": 500}), project))
        # Unverified GitHub project must be filtered even with stars.
        _story(
            conn, "GitHub · demo/unverified-project", status="unverified", category="开源项目",
            sources=[("github", "GitHub · demo/unverified-project")],
            first_seen="2026-12-21T02:05:00+00:00",
        )
        # Curated HF papers are ranked by upvotes; zero-signal item is dropped.
        paper_ids = []
        for idx, upvotes in enumerate([0, 1, 4, 7, 12, 20, 3]):
            sid = _story(
                conn, f"Hugging Face paper {idx}", status="unverified", category="研究论文",
                sources=[("hf_daily_papers", f"Hugging Face paper {idx}")],
                first_seen=f"2026-12-21T03:{idx:02d}:00+00:00",
            )
            conn.execute("UPDATE items SET raw=? WHERE story_id=?", (json.dumps({"upvotes": upvotes}), sid))
            paper_ids.append((sid, upvotes))
        # Release-note source must not enter research progress.
        release = _story(
            conn, "v9.9.9", status="unverified", category="其他",
            sources=[("gh_pytorch", "v9.9.9")],
            first_seen="2026-12-21T04:00:00+00:00",
        )
        conn.commit()
    finally:
        conn.close()
    data = digest.build_digest("daily", "2026-12-21")
    section = next(s for s in data["sections"] if s["domain"] == "研究进展")
    by_id = {x["id"]: x for x in section["stories"]}
    assert project in by_id
    assert release not in by_id
    assert all(x["id"] != release for s in data["sections"] for x in s["stories"])
    paper_id_set = {sid for sid, _ in paper_ids}
    selected_scores = [x["research_signal"] for x in section["stories"] if x["id"] in paper_id_set]
    # Top positive-signal papers are selected; zero-upvote paper is dropped.
    assert paper_ids[0][0] not in by_id
    assert len(selected_scores) >= 4
    assert selected_scores == sorted(selected_scores, reverse=True)


def test_dedupe_keeps_distinct_nasa_and_g20_stories_apart():
    stamp = "2026-12-20T02:00:00+00:00"
    assert not event_dedupe.same_event(
        "NASA发布TWTR1倾转机翼试验台性能数据", "科技", stamp,
        "NASA宣布新一代火星探测器发射时间", "科技", stamp,
    )
    assert not event_dedupe.same_event(
        "习近平出席G20峰会开幕式并发表主旨讲话", "政治", stamp,
        "习近平在G20峰会期间会见法国总统马克龙", "政治", stamp,
        subject_a="person:xi", subject_b="person:xi",
    )
    items = [
        {"id": 1, "title": "NASA发布TWTR1倾转机翼试验台性能数据", "topic": "科技",
         "published_at": stamp, "status": "verified"},
        {"id": 2, "title": "NASA宣布新一代火星探测器发射时间", "topic": "科技",
         "published_at": stamp, "status": "verified"},
        {"id": 3, "title": "习近平出席G20峰会开幕式并发表主旨讲话", "topic": "政治",
         "published_at": stamp, "status": "verified", "subject_org_key": "person:xi"},
        {"id": 4, "title": "习近平在G20峰会期间会见法国总统马克龙", "topic": "政治",
         "published_at": stamp, "status": "verified", "subject_org_key": "person:xi"},
    ]
    kept = event_dedupe.dedupe_digest_items(items)
    assert sorted(item["id"] for item in kept) == [1, 2, 3, 4]


def test_dedupe_merges_high_similarity_chinese_duplicates_including_hot_variants():
    stamp = "2026-12-20T02:00:00+00:00"
    assert event_dedupe.same_event(
        "习近平总书记对做好三农工作作出重要指示", "政治", stamp,
        "中央农村工作会议部署明年三农工作，习近平作出重要指示", "政治", stamp,
    )
    assert event_dedupe.same_event(
        "四部门就病猪非法屠宰事件约谈哈尔滨市政府主要负责人", "政治", stamp,
        "国务院食安办等四部门约谈哈尔滨市政府主要负责人", "政治", stamp,
    )
    items = [
        {"id": 1, "title": "习近平总书记对做好三农工作作出重要指示", "topic": "政治",
         "published_at": stamp, "status": "verified"},
        {"id": 2, "title": "中央农村工作会议部署明年三农工作，习近平作出重要指示", "topic": "政治",
         "published_at": stamp, "status": "verified"},
        {"id": 3, "title": "四部门就病猪非法屠宰事件约谈哈尔滨市政府主要负责人", "topic": "政治",
         "published_at": stamp, "status": "verified"},
        {"id": 4, "title": "国务院食安办等四部门约谈哈尔滨市政府主要负责人", "topic": "政治",
         "published_at": stamp, "status": "verified"},
    ]
    kept = event_dedupe.dedupe_digest_items(items)
    by_id = {item["id"]: item for item in kept}
    assert set(by_id) == {1, 3}
    assert by_id[1]["related_ids"] == [2]
    assert by_id[3]["related_ids"] == [4]

    assert event_dedupe.same_event(
        "濒死病猪事件60人被采取刑事强制措施", "热榜", stamp,
        "60人涉宰销病猪被采取强制措施", "热榜", stamp,
        allow_hot=True,
    )
