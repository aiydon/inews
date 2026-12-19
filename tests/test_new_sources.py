from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from server import db, ingest, provenance, verify


class FakeResponse:
    def __init__(self, *, payload=None, text: str = ""):
        self._payload = payload
        self.text = text

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, *, payload=None, text: str = ""):
        self._payload = payload
        self._text = text
        self.calls: list[dict] = []

    async def get(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return FakeResponse(payload=self._payload, text=self._text)


NEW_SOURCE_FIELDS = {
    "anthropic_research": ("html_links", "direct", "AI", 20, 1),
    "mistral_news": ("rss", "proxy", "AI", 30, 1),
    "google_research": ("rss", "proxy", "AI", 20, 1),
    "meta_newsroom_tech": ("rss", "direct", "AI", 20, 1),
    "together_blog": ("rss", "direct", "AI", 30, 1),
    "hf_daily_papers": ("hf_daily_papers", "proxy", "AI", 50, 0),
    "hf_models_trending": ("hf_models", "proxy", "AI", 12, 0),
    "youtube_pytorch": ("rss", "proxy", "AI", 15, 1),
    "youtube_huggingface": ("rss", "proxy", "AI", 15, 1),
    "vllm_blog": ("rss", "direct", "AI", 20, 1),
    "pytorch_blog": ("rss", "direct", "AI", 15, 1),
    "tensorflow_blog": ("rss", "proxy", "AI", 15, 1),
    "langchain_blog": ("rss", "direct", "AI", 15, 1),
    "simonwillison_ai": ("rss", "direct", "AI", 15, 0),
    "interconnects": ("rss", "direct", "AI", 12, 0),
    "latent_space_rss": ("rss", "direct", "AI", 12, 0),
    "gh_vllm": ("github_releases", "direct", "AI", 10, 1),
    "gh_pytorch": ("github_releases", "direct", "AI", 8, 1),
    "bbc_tech": ("rss", "proxy", "科技", 25, 0),
    "register_home": ("rss", "proxy", "AI", 40, 0),
    "heise_ai": ("rss", "proxy", "AI", 60, 0),
    "itmedia_aiplus": ("rss", "direct", "AI", 20, 0),
    "etnews_ai": ("rss", "direct", "AI", 30, 0),
    "economictimes_tech": ("rss", "proxy", "AI", 40, 0),
    "sciam": ("rss", "direct", "科学", 50, 0),
}


def test_seed_sources_are_unique_and_have_expected_proxy_modes():
    keys = [source["key"] for source in db.SEED_SOURCES]
    assert len(keys) == len(set(keys))

    by_key = {source["key"]: source for source in db.SEED_SOURCES}
    blocked = {
        "gnews_shandong", "gnews_beijing", "gnews_shanghai", "gnews_south",
        "gnews_central", "youtube_openai", "youtube_deepmind", "youtube_anthropic",
        "youtube_nvidia", "youtube_msr", "gemini_api_changelog",
    }
    for key in blocked:
        assert by_key[key].get("proxy_mode") == "proxy", key
    assert by_key["cursor_changelog"].get("proxy_mode", "direct") == "direct"


def test_seed_sources_new_keys_have_expected_fields():
    by_key = {source["key"]: source for source in db.SEED_SOURCES}
    for key, (kind, proxy_mode, topic, max_items, is_primary) in NEW_SOURCE_FIELDS.items():
        source = by_key[key]
        assert source["kind"] == kind, key
        assert source.get("proxy_mode", "direct") == proxy_mode, key
        assert source.get("topic", "AI") == topic, key
        assert int(source.get("max_items", 0) or 0) == max_items, key
        assert source["is_primary"] == is_primary, key
        assert source["url"].startswith("https://"), key
        assert source["home"].startswith("https://"), key
        assert source["name"], key
        assert source["lang"] in {"en", "de", "ja", "ko"}, key
        assert 0 < float(source["weight"]) <= 1.0, key

    for key in ("meta_newsroom_tech", "langchain_blog", "register_home", "economictimes_tech"):
        assert by_key[key].get("filter") == 1, key


def test_new_sources_publishers_and_official_verification_keys():
    expected_publishers = {
        "anthropic_research": "anthropic",
        "mistral_news": "mistral",
        "google_research": "google",
        "meta_newsroom_tech": "meta",
        "together_blog": "together",
        "hf_daily_papers": "huggingface",
        "hf_models_trending": "huggingface",
        "youtube_pytorch": "pytorch",
        "youtube_huggingface": "huggingface",
        "vllm_blog": "vllm",
        "pytorch_blog": "pytorch",
        "tensorflow_blog": "google",
        "langchain_blog": "langchain",
        "simonwillison_ai": "simonwillison",
        "interconnects": "interconnects",
        "latent_space_rss": "latent_space",
        "gh_vllm": "vllm",
        "gh_pytorch": "pytorch",
        "bbc_tech": "bbc",
        "register_home": "theregister",
        "heise_ai": "heise",
        "itmedia_aiplus": "itmedia",
        "etnews_ai": "etnews",
        "economictimes_tech": "economictimes",
        "sciam": "scientificamerican",
    }
    for key, publisher in expected_publishers.items():
        assert provenance.SOURCE_PUBLISHER[key] == publisher, key

    expected_official = {
        "anthropic_research", "google_research", "tensorflow_blog", "mistral_news",
        "meta_newsroom_tech", "together_blog", "vllm_blog", "gh_vllm", "pytorch_blog",
        "youtube_pytorch", "gh_pytorch", "youtube_huggingface", "langchain_blog",
    }
    assert expected_official <= verify.SOLO_OFFICIAL_KEYS


def test_seed_migrates_sources_and_updates_existing_rows(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        old_schema = db.SCHEMA.replace("  proxy_mode TEXT NOT NULL DEFAULT 'direct',\n", "")
        assert "proxy_mode" not in old_schema
        conn.executescript(old_schema)
        conn.execute(
            """INSERT INTO sources
               (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "bbc_tech", "Stale BBC", "rss", "https://stale.example/rss", "",
                "en", 0, "", 0.1, 1, "科技", 1,
            ),
        )
        conn.execute(
            """INSERT INTO sources
               (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "cursor_changelog", "Old Cursor", "rss", "https://stale.example/cursor", "",
                "en", 1, "", 0.1, 1, "AI", 1,
            ),
        )
        conn.commit()

        db.seed(conn)

        columns = {row[1] for row in conn.execute("PRAGMA table_info(sources)")}
        assert "proxy_mode" in columns

        bbc = conn.execute("SELECT * FROM sources WHERE key='bbc_tech'").fetchone()
        assert bbc["name"] == "BBC News · Technology"
        assert bbc["url"] == "https://feeds.bbci.co.uk/news/technology/rss.xml"
        assert bbc["max_items"] == 25
        assert bbc["proxy_mode"] == "proxy"

        cursor = conn.execute("SELECT * FROM sources WHERE key='cursor_changelog'").fetchone()
        assert cursor["proxy_mode"] == "direct"
        assert cursor["name"] == "Cursor Changelog"

        new_source = conn.execute(
            "SELECT * FROM sources WHERE key='anthropic_research'"
        ).fetchone()
        assert new_source is not None
        assert new_source["kind"] == "html_links"
        assert new_source["proxy_mode"] == "direct"
        assert new_source["max_items"] == 20
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Dec 17, 2026", "2026-12-17"),
        ("December 17th, 2026", "2026-12-17"),
        ("Sep 5 2026", "2026-09-05"),
        ("2026-12-17", "2026-12-17"),
        ("2026/12/17", "2026-12-17"),
        ("2026.12.17", "2026-12-17"),
        ("2026年12月17日", "2026-12-17"),
    ],
)
def test_html_date_match_handles_abbreviated_numeric_and_chinese_dates(raw, expected):
    found = ingest._html_date_match(raw)
    assert found is not None
    assert found[1] == expected
    assert ingest.parse_date(found[1]).startswith(expected)


def test_html_links_extracts_dates_from_titles_and_context():
    html_text = """
    <div class="card">
      <a href="/research/paper-one">Scaling reasoning models Dec 17, 2026</a>
    </div>
    <div class="card">
      <a href="/research/paper-two">Efficient agents for science</a>
      <span>December 17th, 2026</span>
    </div>
    <div class="card">
      <a href="/research/paper-three">New benchmark 2026-12-16</a>
    </div>
    <div class="card">
      <a href="/research/paper-four">人工智能研究进展</a>
      <span>2026年12月15日</span>
    </div>
    """
    source = {
        "key": "anthropic_research",
        "url": "https://www.anthropic.com/research",
        "max_items": 10,
    }
    rows = ingest._html_links(html_text, source)
    by_path = {row["external_id"]: row for row in rows}

    title_row = by_path["/research/paper-one"]
    assert title_row["title"] == "Scaling reasoning models"
    assert title_row["published_at"].startswith("2026-12-17")
    assert title_row["date_source"] == "html_title_date"
    assert title_row["date_status"] == "reliable"
    assert title_row["date_precision"] == "date"

    context_row = by_path["/research/paper-two"]
    assert context_row["title"] == "Efficient agents for science"
    assert context_row["published_at"].startswith("2026-12-17")
    assert context_row["date_source"] == "html_context"
    assert context_row["date_precision"] == "date"

    numeric_row = by_path["/research/paper-three"]
    assert numeric_row["title"] == "New benchmark"
    assert numeric_row["published_at"].startswith("2026-12-16")

    chinese_row = by_path["/research/paper-four"]
    assert chinese_row["title"] == "人工智能研究进展"
    assert chinese_row["published_at"].startswith("2026-12-15")


def test_fetch_hf_daily_papers_parses_nested_papers_and_fallback_dates():
    now = datetime.now(UTC)
    fresh = (now - timedelta(days=1)).isoformat(timespec="seconds")
    fresh2 = (now - timedelta(days=2)).isoformat(timespec="seconds")
    old = (now - timedelta(days=10)).isoformat(timespec="seconds")
    authors = [{"name": "Alice"}, {"username": "bob"}] + [
        {"name": f"Author {i}"} for i in range(2, 9)
    ]
    payload = [
        {
            "paper": {
                "id": "2601.00001",
                "title": "Nested paper",
                "summary": "<p>Great model</p> &amp; more",
                "authors": authors,
                "publishedAt": fresh,
                "submittedOnDailyAt": fresh2,
                "upvotes": 42,
                "organization": {"name": "MIT"},
                "githubRepo": "https://github.com/example/repo",
                "projectPage": "https://project.example/demo",
                "thumbnail": "https://img.example/a.png",
                "mediaUrls": [
                    "https://img.example/a.png",
                    "https://img.example/b.png",
                    "ftp://invalid.example/c.png",
                ],
            },
        },
        {
            "paper": {
                "id": "2601.00002",
                "title": "Fallback date paper",
                "submittedOnDailyAt": fresh2,
            },
            "url": "https://huggingface.co/papers/custom-two",
            "summary": "Fallback summary",
            "authors": ["Carol"],
            "thumbnail": "https://img.example/c.png",
        },
        {"paper": {"id": "2601.old", "title": "Old paper", "publishedAt": old}},
        {"paper": {"id": "2601.notitle", "publishedAt": fresh}},
    ]
    source = {
        "key": "hf_daily_papers",
        "url": "https://huggingface.co/api/daily_papers?limit=50",
        "max_items": 50,
    }

    rows = asyncio.run(ingest.fetch_hf_daily_papers(FakeClient(payload=payload), source))

    assert [row["external_id"] for row in rows] == ["2601.00001", "2601.00002"]
    first = rows[0]
    assert first["url"] == "https://huggingface.co/papers/2601.00001"
    assert first["title"] == "Nested paper"
    assert first["excerpt"] == "Great model & more"
    assert first["author"] == "Alice, bob, Author 2, Author 3, Author 4, Author 5, Author 6, Author 7"
    assert first["published_at"] == ingest.parse_date(fresh)
    assert first["published_at_raw"] == fresh
    assert first["date_status"] == "reliable"
    assert first["date_source"] == "hf_published_at"
    assert first["date_precision"] == "datetime"
    assert first["media"] == [
        {"url": "https://img.example/a.png", "kind": "image"},
        {"url": "https://img.example/b.png", "kind": "image"},
    ]
    assert "Upvotes: 42" in first["content"]
    assert "Organization: MIT" in first["content"]
    assert "GitHub: https://github.com/example/repo" in first["content"]
    assert "Project: https://project.example/demo" in first["content"]
    raw = json.loads(first["raw"])
    assert raw["paper_id"] == "2601.00001"
    assert raw["githubRepo"] == "https://github.com/example/repo"
    assert raw["projectPage"] == "https://project.example/demo"
    assert raw["authors"][-1] == "Author 7"

    second = rows[1]
    assert second["url"] == "https://huggingface.co/papers/custom-two"
    assert second["title"] == "Fallback date paper"
    assert second["author"] == "Carol"
    assert second["published_at"] == ingest.parse_date(fresh2)
    assert second["published_at_raw"] == fresh2
    assert second["date_source"] == "hf_submitted_on_daily_at"
    assert second["media"] == [{"url": "https://img.example/c.png", "kind": "image"}]

    limited = asyncio.run(
        ingest.fetch_hf_daily_papers(
            FakeClient(payload=payload), {**source, "max_items": 1}
        )
    )
    assert [row["external_id"] for row in limited] == ["2601.00001"]


def test_fetch_hf_models_filters_derivatives_old_and_missing_dates():
    now = datetime.now(UTC)
    recent = (now - timedelta(days=1)).isoformat(timespec="seconds")
    recent2 = (now - timedelta(days=2)).isoformat(timespec="seconds")
    old = (now - timedelta(days=10)).isoformat(timespec="seconds")
    payload = [
        {
            "id": "org/GoodModel",
            "createdAt": recent,
            "pipeline_tag": "text-generation",
            "library_name": "transformers",
            "likes": 123,
            "downloads": 456,
            "tags": ["transformers", "safetensors"],
        },
        {"id": "org/model-GGUF", "createdAt": recent, "tags": ["gguf"]},
        {"id": "org/model-AWQ", "createdAt": recent, "tags": []},
        {"id": "org/my-quantized-model", "createdAt": recent},
        {"id": "org/some-model", "createdAt": recent, "tags": ["quantized"]},
        {"id": "org/my-uncensored-model", "createdAt": recent},
        {"id": "org/int4-model", "createdAt": recent},
        {"id": "org/OldModel", "createdAt": old},
        {"id": "org/NoDate"},
        {"id": "org/SecondRecent", "createdAt": recent2, "tags": ["pytorch"]},
        {"createdAt": recent},
    ]
    source = {
        "key": "hf_models_trending",
        "url": "https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=50",
        "max_items": 12,
    }

    rows = asyncio.run(ingest.fetch_hf_models(FakeClient(payload=payload), source))

    assert [row["external_id"] for row in rows] == ["org/GoodModel", "org/SecondRecent"]
    first = rows[0]
    assert first["url"] == "https://huggingface.co/org/GoodModel"
    assert first["title"] == "org/GoodModel"
    assert first["author"] == "org"
    assert first["published_at"] == ingest.parse_date(recent)
    assert first["published_at_raw"] == recent
    assert first["date_status"] == "reliable"
    assert first["date_source"] == "hf_created_at"
    assert first["date_precision"] == "datetime"
    assert "text-generation" in first["excerpt"]
    assert "transformers" in first["excerpt"]
    assert "123 likes" in first["excerpt"]
    assert "456 downloads" in first["excerpt"]
    raw = json.loads(first["raw"])
    assert raw["id"] == "org/GoodModel"
    assert raw["createdAt"] == recent

    limited = asyncio.run(
        ingest.fetch_hf_models(FakeClient(payload=payload), {**source, "max_items": 1})
    )
    assert [row["external_id"] for row in limited] == ["org/GoodModel"]
