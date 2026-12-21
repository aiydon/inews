"""Unified source metadata and evidence/ranking policy.

Source channel configuration (seed data) lives in ``db.SEED_SOURCES``.
This module is the single place that derives structured metadata and policy
from those rows: publisher identity, channel role, evidence eligibility,
content types, scheduling defaults, proxy/health fields and AI relevance
visibility.  Other modules import these functions instead of maintaining
parallel whitelist sets.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from . import taxonomy

REGISTRY_VERSION = "2026-12-21-source-registry-v10"
DEFAULT_INTERVAL_MIN = 30
LOW_FREQUENCY_INTERVAL_MIN = 180
HIGH_FREQUENCY_INTERVAL_MIN = 30

AGGREGATOR_KEYS = frozenset({
    "aihot", "aihot_all", "aihot_hot", "techmeme", "hn", "zhihu_rss_hot",
    "gnews_shandong", "gnews_beijing", "gnews_shanghai", "gnews_south", "gnews_central",
})
COMMUNITY_KEYS = frozenset({"hn", "zhihu_rss_hot"})
HOT_SIGNAL_KEYS = frozenset({"zhihu_rss_hot", "aihot_hot"})
REPOSITORY_KEYS = frozenset({
    "github", "github_blog", "github_changelog", "gh_vllm", "gh_pytorch",
    "ollama_releases", "transformers_releases",
})
PREPRINT_KEYS = frozenset({"arxiv", "arxiv_cs", "arxiv_math", "arxiv_stat", "hf_daily_papers"})
MODEL_PLATFORM_KEYS = frozenset({"hf_models_trending"})

# First-party announcements that may support their own release statements.
OFFICIAL_SOURCE_KEYS = frozenset({
    "openai", "anthropic_news", "anthropic_research", "google_ai", "google_research",
    "tensorflow_blog", "deepmind", "mistral_news", "meta_newsroom_tech",
    "together_blog", "vllm_blog", "gh_vllm", "pytorch_blog", "gh_pytorch",
    "langchain_blog", "kimi_blog",
    "minimax_blog", "deepseek_updates", "nvidia_blog", "aws_ml", "huggingface",
    "sustech_news", "sustech_math", "runway_dev", "cursor_changelog", "seed_blog",
    "gemini_api_changelog", "zcode_changelog", "siliconflow_updates", "kexue",
 "stats_cn", "nasa", "bair", "elevenlabs",
})
# Broad AI/relevance sources used for topic fallback (not all are official
# announcement channels; kept as one structured set).
AI_OFFICIAL_SOURCES = frozenset({
    "openai", "anthropic_news", "google_ai", "deepmind", "msr", "apple_ml",
    "nvidia_blog", "aws_ml", "huggingface", "kimi_blog", "minimax_blog",
    "deepseek_updates", "qwen_blog", "seed_blog", "runway_dev",
    "cursor_changelog", "gemini_api_changelog", "zcode_changelog",
    "siliconflow_updates",
 "bair", "openai_codex", "elevenlabs",
})
FILTER_SOURCES = frozenset({
    "ithome", "cnbc_tech", "leiphone", "infoq", "techcrunch_ai", "sifted", "techeu",
    "techinasia", "aimindia", "tmtpost", "ifanr", "nature", "science",
    "meta_newsroom_tech", "langchain_blog", "register_home", "economictimes_tech",
})
LOW_FREQUENCY_KEYS = frozenset({
    "cursor_changelog", "qwen_blog", "kimi_blog", "minimax_blog", "deepseek_updates",
    "zcode_changelog", "siliconflow_updates", "arxiv_math", "arxiv_stat",
    "ollama_releases", "transformers_releases", "gh_vllm", "gh_pytorch",

 "stats_cn", "bair", "ai_snake_oil", "openai_codex", "elevenlabs",
})

KIND_CONTENT_TYPES: dict[str, tuple[str, ...]] = {
    "rss": ("article",),
    "html_links": ("article",),
    "markdown_updates": ("release_note",),
    "hackernews": ("community",),
    "arxiv": ("paper",),
    "github": ("repository",),
    "aihot_items": ("aggregate",),
    "aihot_hot": ("hot_signal",),
    "github_releases": ("release_note", "repository"),
    "hf_daily_papers": ("paper",),
    "hf_models": ("model",),
    "gemini_changelog": ("release_note",),
    "zcode_changelog": ("release_note",),
    "siliconflow_updates": ("release_note",),
}


def publisher_key_for(source_key: str) -> str:
    """Resolve the publishing institution key for a source channel."""
    from . import provenance

    return str(provenance.SOURCE_PUBLISHER.get(source_key, source_key) or source_key)


def channel_role(source_key: str, kind: str = "") -> str:
    if source_key in AGGREGATOR_KEYS or kind in {"aihot_items", "aihot_hot"}:
        return "aggregator" if source_key not in HOT_SIGNAL_KEYS else "hot_signal"
    if source_key in HOT_SIGNAL_KEYS:
        return "hot_signal"
    if source_key in COMMUNITY_KEYS or kind == "hackernews":
        return "community"
    if source_key in PREPRINT_KEYS or kind == "arxiv":
        return "preprint"
    if source_key in REPOSITORY_KEYS or kind in {"github", "github_releases"}:
        return "repository"
    if kind in {"gemini_changelog", "zcode_changelog", "siliconflow_updates", "markdown_updates"}:
        return "official_update"
    if source_key in OFFICIAL_SOURCE_KEYS:
        return "official"
    return "independent_media"


def evidence_scope(source_key: str, kind: str = "", is_primary: int | bool = 0) -> str:
    role = channel_role(source_key, kind)
    if role == "preprint":
        return "preprint"
    if role == "repository":
        return "repository"
    if role in {"aggregator", "community", "hot_signal"}:
        return "discovery_only"
    if source_key in OFFICIAL_SOURCE_KEYS or (is_primary and role in {"official", "official_update"}):
        return "official_announcement"
    return "independent_media"


def content_types(source_key: str, kind: str, is_primary: int | bool = 0) -> tuple[str, ...]:

    if kind == "rss" and source_key in {"cursor_changelog", "runway_dev"}:
        return ("release_note",)
    return KIND_CONTENT_TYPES.get(kind, ("article",))


def default_interval_min(source_key: str, kind: str) -> int:
    if source_key in LOW_FREQUENCY_KEYS:
        return LOW_FREQUENCY_INTERVAL_MIN
    if source_key in {"gnews_shandong", "gnews_beijing", "gnews_shanghai", "gnews_south", "gnews_central"}:
        return 60
    return DEFAULT_INTERVAL_MIN


def _canonical_source_topic(value: Any, default: str = "AI") -> str:
    raw = str(value or "").strip() or default
    return str(taxonomy.canonical_domain(raw, "社会") or "社会")


def source_defaults(raw: dict[str, Any], country: str = "") -> dict[str, Any]:
    key = str(raw["key"])
    kind = str(raw.get("kind") or "rss")
    is_primary = int(raw.get("is_primary") or 0)
    topic = _canonical_source_topic(raw.get("topic"))
    raw_subtopics = raw.get("subtopics") or []
    if isinstance(raw_subtopics, str):
        raw_subtopics = raw_subtopics.split(",")
    subtopics: list[str] = []
    for sub in raw_subtopics:
        if not str(sub or "").strip():
            continue
        canonical = _canonical_source_topic(sub, "社会")
        if canonical != topic and canonical not in subtopics:
            subtopics.append(canonical)
    topics = [topic, *subtopics]
    pub_key = str(raw.get("publisher_key") or publisher_key_for(key))
    role = str(raw.get("channel_role") or channel_role(key, kind))
    scope = str(raw.get("evidence_scope") or evidence_scope(key, kind, is_primary))
    status = str(raw.get("status") or ("observe" if key in LOW_FREQUENCY_KEYS else "active"))
    return {
        "key": key,
        "publisher": str(raw.get("publisher") or raw.get("name") or key),
        "publisher_key": pub_key,
        "channel_role": role,
        "content_types": ",".join(content_types(key, kind, is_primary)),
        "evidence_scope": scope,
        "topic": topic,
        "topics": ",".join(topics),
        "status": status,
        "review_reason": str(raw.get("review_reason") or f"registry {REGISTRY_VERSION}; role={role}; scope={scope}"),
        "reviewed_at": str(raw.get("reviewed_at") or (datetime.now(UTC) + timedelta(hours=8)).date().isoformat()),
        "fetch_interval_min": int(raw.get("fetch_interval_min") or default_interval_min(key, kind)),
        "next_run_at": str(raw.get("next_run_at") or ""),
        "country": country or str(raw.get("country") or ""),
        "proxy_mode": str(raw.get("proxy_mode") or "direct"),
    }


def research_types_for_source(row: dict[str, Any] | Any) -> tuple[str, ...]:
    """Classify a configured source into research-progress content types.

    Uses source registry metadata rather than hardcoded source keys, so new
    paper, repository or model feeds automatically join the research section.
    """
    get = row.get if hasattr(row, "get") else lambda k, d=None: row[k] if k in row.keys() else d
    kind = str(get("kind", "") or "").strip().lower()
    role = str(get("channel_role", "") or "").strip().lower()
    raw_types = get("content_types", "") or ""
    if isinstance(raw_types, (list, tuple)):
        types = {str(x).strip().lower() for x in raw_types}
    else:
        types = {x.strip().lower() for x in str(raw_types).split(",") if x.strip()}
    # Release-note feeds are update logs, not research/project discoveries.
    if "release_note" in types:
        return ()
    out: list[str] = []
    if "repository" in types or kind == "github":
        out.append("project")
    if "paper" in types or role == "preprint" or kind in {"arxiv", "hf_daily_papers"}:
        out.append("paper")
    if "model" in types or kind == "hf_models":
        out.append("model")
    return tuple(dict.fromkeys(out))


RESEARCH_CURATED_KINDS = frozenset({"github", "hf_daily_papers", "hf_models"})


def research_tier_for_source(row: dict[str, Any] | Any) -> str:
    """Return curated, firehose, or empty for research-progress eligibility."""
    types = research_types_for_source(row)
    if not types:
        return ""
    get = row.get if hasattr(row, "get") else lambda k, d=None: row[k] if k in row.keys() else d
    kind = str(get("kind", "") or "").strip().lower()
    role = str(get("channel_role", "") or "").strip().lower()
    if kind in RESEARCH_CURATED_KINDS:
        return "curated"
    if kind == "arxiv" or role == "preprint":
        return "firehose"
    return "curated"


def is_official_evidence(scope: str) -> bool:
    return scope == "official_announcement"


def is_discovery_only(scope: str) -> bool:
    return scope in {"discovery_only", "community", "hot_signal"}


def retry_after_seconds(value: str | None) -> int:
    """Parse Retry-After header as seconds (bounded)."""
    if not value:
        return 0
    try:
        return max(0, min(3600, int(float(str(value).strip()))))
    except ValueError:
        return 0


def schedule_next_run(
    *,
    status: str,
    interval_min: int,
    failures: int,
    retry_after: int = 0,
    now: datetime | None = None,
    jitter_ratio: float = 0.08,
) -> str:
    """Compute next_run_at with exponential backoff and deterministic-ish jitter."""
    base = max(5, int(interval_min or DEFAULT_INTERVAL_MIN))
    if retry_after > 0:
        delay = min(3600, retry_after)
    elif failures > 0:
        delay = min(720, base * (2 ** min(failures - 1, 6)))
    else:
        delay = base
    jitter = max(0, int(delay * jitter_ratio * ((hash((status, failures, delay)) % 17) / 16)))
    at = (now or datetime.now(UTC)) + timedelta(minutes=delay) + timedelta(seconds=jitter)
    return at.astimezone(UTC).isoformat(timespec="seconds")


def registry_specs(seed_sources: list[dict[str, Any]], country_map: dict[str, str] | None = None) -> list[dict[str, Any]]:
    country_map = country_map or {}
    out: list[dict[str, Any]] = []
    for raw in seed_sources:
        merged = {**raw, **source_defaults(raw, country_map.get(str(raw["key"]), ""))}
        merged["topic"] = _canonical_source_topic(merged.get("topic"))
        # keep raw fields used by db seed (country, enabled, etc.)
        merged["country"] = country_map.get(str(raw["key"]), merged.get("country", ""))
        merged["enabled"] = int(raw.get("enabled", 1))
        out.append(merged)
    return out


def normalize_proxy_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in {"direct", "proxy", "auto"} else "direct"
