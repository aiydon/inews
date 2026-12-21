from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid",
    "gclid", "ref", "source", "spm", "from", "share_token", "share_source",
}

AGGREGATOR_SOURCES = {"aihot_all", "aihot_hot", "aihot"}

SOURCE_PUBLISHER: dict[str, str] = {
    "openai": "openai",
    "youtube_openai": "openai",
    "anthropic_news": "anthropic",
    "anthropic_research": "anthropic",
    "youtube_anthropic": "anthropic",
    "google_ai": "google",
    "google_research": "google",
    "tensorflow_blog": "google",
    "deepmind": "google",
    "youtube_deepmind": "google",
    "aws_ml": "aws",
    "nvidia_blog": "nvidia",
    "youtube_nvidia": "nvidia",
    "msr": "microsoft",
    "youtube_msr": "microsoft",
    "mistral_news": "mistral",
    "meta_newsroom_tech": "meta",
    "together_blog": "together",
    "vllm_blog": "vllm",
    "gh_vllm": "vllm",
    "pytorch_blog": "pytorch",
    "youtube_pytorch": "pytorch",
    "gh_pytorch": "pytorch",
    "langchain_blog": "langchain",
    "simonwillison_ai": "simonwillison",
    "interconnects": "interconnects",
    "latent_space_rss": "latent_space",
    "bbc_tech": "bbc",
    "register_home": "theregister",
    "heise_ai": "heise",
    "itmedia_aiplus": "itmedia",
    "etnews_ai": "etnews",
    "economictimes_tech": "economictimes",
    "sciam": "scientificamerican",
    "github": "github",
    "github_blog": "github",
    "github_changelog": "github",
    "huggingface": "huggingface",
    "hf_daily_papers": "huggingface",
    "hf_models_trending": "huggingface",
    "youtube_huggingface": "huggingface",
    "sustech_news": "sustech",
    "sustech_math": "sustech",
    "kimi_blog": "moonshot",
    "minimax_blog": "minimax",
    "deepseek_updates": "deepseek",
    "qwen_blog": "alibaba",
    "chinanews_china": "chinanews",
    "chinanews_world": "chinanews",
    "chinanews_finance": "chinanews",
    "chinanews_culture": "chinanews",
    "chinanews_society": "chinanews",
    "zhihu_rss_hot": "zhihu",
    "runway_dev": "runway",
    "aiera": "aiera",
    "kexue": "kexue",
    "cursor_changelog": "cursor",
    "seed_blog": "bytedance",
    "bytedance_seed": "bytedance",
    "google_workspace_updates": "google",
    "claude_platform": "anthropic",
    "chatgpt_changelog": "openai",
    "gemini_api_changelog": "google",
    "zcode_changelog": "zhipu",
    "siliconflow_updates": "siliconflow",
    "ollama_releases": "ollama",
    "transformers_releases": "huggingface",
    "tencent_cloud_updates": "tencent",
 "stats_cn": "stats_cn",
 "nasa": "nasa",
 "bair": "uc_berkeley",
 "ai_snake_oil": "aisnakeoil",
 "openai_codex": "openai",
 "elevenlabs": "elevenlabs",
 "bilibili_chanpinjun": "chanpinjun",
}

DOMAIN_PUBLISHER: list[tuple[str, str]] = [
    ("aws.amazon.com", "aws"),
    ("amazon.com", "amazon"),
    ("blog.github.com", "github"),
    ("github.blog", "github"),
    ("github.com", "github"),
    ("ithome.com", "ithome"),
    ("the-decoder.com", "decoder"),
    ("openai.com", "openai"),
    ("chatgpt.com", "openai"),
    ("anthropic.com", "anthropic"),
    ("claude.com", "anthropic"),
    ("deepmind.google", "google"),
    ("deepmind.com", "google"),
    ("blog.google", "google"),
    ("googleblog.com", "google"),
    ("google.com", "google"),
    ("aistudio.google.com", "google"),
    ("microsoft.com", "microsoft"),
    ("learn.microsoft.com", "microsoft"),
    ("nvidia.com", "nvidia"),
    ("nvidianews.nvidia.com", "nvidia"),
    ("apple.com", "apple"),
    ("deepseek.com", "deepseek"),
    ("kimi.com", "moonshot"),
    ("moonshot.cn", "moonshot"),
    ("minimax.io", "minimax"),
    ("minimax.ai", "minimax"),
    ("aliyun.com", "alibaba"),
    ("alibabacloud.com", "alibaba"),
    ("qwen.ai", "alibaba"),
    ("siliconflow.cn", "siliconflow"),
    ("z.ai", "zhipu"),
    ("zhipuai.cn", "zhipu"),
    ("bigmodel.cn", "zhipu"),
    ("bytedance.com", "bytedance"),
    ("runwayml.com", "runway"),
    ("cursor.com", "cursor"),
    ("adobe.com", "adobe"),
    ("theverge.com", "theverge"),
    ("techcrunch.com", "techcrunch"),
    ("wired.com", "wired"),
    ("cnbc.com", "cnbc"),
    ("thepaper.cn", "thepaper"),
    ("36kr.com", "36kr"),
    ("chinanews.com.cn", "chinanews"),
    ("guancha.cn", "guancha"),
    ("zhihu.com", "zhihu"),
    ("huggingface.co", "huggingface"),
    ("hf-mirror.com", "huggingface"),
    ("sustech.edu.cn", "sustech"),
    ("nature.com", "nature"),
    ("science.org", "science"),
    ("arstechnica.com", "arstechnica"),
    ("techmeme.com", "techmeme"),
    ("news.ycombinator.com", "hackernews"),
    ("variety.com", "variety"),
    ("hollywoodreporter.com", "hollywoodreporter"),
    ("france24.com", "france24"),
    ("fortune.com", "fortune"),
    ("zdnet.com", "zdnet"),
    ("androidauthority.com", "androidauthority"),
    ("macrumors.com", "macrumors"),
    ("sixthtone.com", "sixthtone"),
    ("aiera.com.cn", "aiera"),
    ("kexue.fm", "kexue"),
    ("seed.bytedance.com", "bytedance"),
    ("zcode.z.ai", "zhipu"),
    ("siliconflow.cn", "siliconflow"),
    ("siliconflow.com", "siliconflow"),
    ("aistudio.google.com", "google"),
    ("runwayml.com", "runway"),
    ("cursor.com", "cursor"),
]

NAME_PUBLISHER: list[tuple[str, str]] = [
    ("github blog", "github"),
    ("github", "github"),
    ("aws machine learning", "aws"),
    ("aws", "aws"),
    ("the decoder", "decoder"),
    ("it之家", "ithome"),
    ("ithome", "ithome"),
    ("techcrunch", "techcrunch"),
    ("the verge", "theverge"),
    ("openai", "openai"),
    ("anthropic", "anthropic"),
    ("google", "google"),
    ("deepmind", "google"),
    ("microsoft", "microsoft"),
    ("nvidia", "nvidia"),
    ("adobe", "adobe"),
    ("36氪", "36kr"),
    ("中国新闻网", "chinanews"),
    ("澎湃", "thepaper"),
    ("观察者", "guancha"),
    ("量子位", "qbitai"),
    ("新智元", "aiera"),
    ("科学空间", "kexue"),
]

CHANGELOG_SOURCES = {
    "claude_platform",
    "chatgpt_changelog",
    "runway_dev",
    "cursor_changelog",
    "google_workspace_updates",
    "gemini_api_changelog",
    "zcode_changelog",
    "siliconflow_updates",
    "deepseek_updates",
    "github_changelog",
    "ollama_releases",
    "transformers_releases",
}
VERSIONED_PATH_RE = re.compile(r"/(?:changelog|release-notes|changelog\.xml|rss\.xml)(?:[/?#]|$)", re.I)
ANCHOR_RE = re.compile(r"^[^\s/#?&]{1,160}$")


def canonical_url(u: str) -> str:
    try:
        p = urlparse((u or "").strip())
        if not p.scheme:
            return (u or "").strip()
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
             if k.lower() not in TRACKING]
        path = p.path.rstrip("/") or "/"
        return urlunparse((p.scheme, p.netloc.lower(), path, "", urlencode(q), ""))
    except Exception:
        return (u or "").strip()


def _raw_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _host_key(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower().split("@")[-1]
        if ":" in host:
            host = host.split(":", 1)[0]
        return host.removeprefix("www.")
    except Exception:
        return ""


def _domain_publisher(url: str) -> str:
    host = _host_key(url)
    if not host:
        return ""
    for suffix, key in DOMAIN_PUBLISHER:
        if host == suffix or host.endswith("." + suffix):
            return key
    parts = host.split(".")
    return parts[-2] if len(parts) >= 2 else host


def _name_publisher(name: str) -> str:
    raw = re.sub(r"\s+", " ", (name or "").strip())
    if not raw:
        return ""
    base = re.split(r"[·：:（(]", raw, maxsplit=1)[0].strip()
    low = base.casefold()
    for needle, key in NAME_PUBLISHER:
        if needle in low:
            return key
    slug = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
    if slug:
        return slug
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:10]


def resolve_item_provenance(item: dict[str, Any] | Any | None) -> dict[str, Any]:
    if isinstance(item, dict):
        d = item
    elif item is None:
        d = {}
    else:
        try:
            d = dict(item)
        except Exception:
            d = {}
    raw_info: dict[str, Any] = _raw_json(str(d.get("raw") or ""))
    raw_links = raw_info.get("links")
    links: dict[str, Any] = raw_links if isinstance(raw_links, dict) else {}
    raw_source_value = raw_info.get("source")
    raw_source: dict[str, Any] = raw_source_value if isinstance(raw_source_value, dict) else {}
    source_key = str(d.get("source_key") or "")
    is_aggregator = source_key in AGGREGATOR_SOURCES
    original_url = str(d.get("original_url") or "").strip()
    if not original_url and links.get("original"):
        original_url = str(links.get("original") or "").strip()
    if not original_url and not is_aggregator:
        original_url = str(d.get("url") or d.get("canonical_url") or "").strip()
    origin_key = str(d.get("origin_key") or "").strip()
    if not origin_key and original_url:
        origin_key = canonical_url(original_url)
    channel_key = source_key or "unknown"
    publisher = str(d.get("publisher") or "").strip()
    if not publisher:
        publisher = str(raw_source.get("name") or d.get("author") or d.get("source_name") or "").strip()
    publisher_key = str(d.get("publisher_key") or "").strip()
    if not publisher_key:
        if not is_aggregator and source_key:
            publisher_key = SOURCE_PUBLISHER.get(source_key, source_key)
        elif original_url:
            publisher_key = _domain_publisher(original_url)
        if not publisher_key and publisher:
            publisher_key = _name_publisher(publisher)
    known = bool(origin_key and publisher_key)
    return {
        "channel_key": channel_key,
        "original_url": original_url,
        "origin_key": origin_key,
        "publisher": publisher,
        "publisher_key": publisher_key,
        "known": known,
        "aggregator": is_aggregator,
        "aggregate_url": (
            str(d.get("url") or links.get("aihot") or links.get("story") or "")
            if is_aggregator else ""
        ),
    }


def independent_origins(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select non-overlapping independent supporting origins.

    Items from the same original URL, or from the same publishing institution
    across different channels, are never counted twice. Unknown provenance is
    retained in the input/output metadata but cannot be counted as independent.
    """
    chosen: list[dict[str, Any]] = []
    seen_origins: set[str] = set()
    seen_publishers: set[str] = set()
    for entry in entries:
        origin_key = str(entry.get("origin_key") or "")
        publisher_key = str(entry.get("publisher_key") or "")
        known = bool(entry.get("known")) and bool(origin_key) and bool(publisher_key)
        if not known:
            continue
        if origin_key in seen_origins or publisher_key in seen_publishers:
            continue
        seen_origins.add(origin_key)
        seen_publishers.add(publisher_key)
        chosen.append(entry)
    return chosen


def item_identity(
    source: dict[str, Any],
    url: str,
    external_id: str = "",
    title: str = "",
    published_at: str = "",
    source_updated_at: str = "",
) -> dict[str, str]:
    source_key = str(source.get("key") or "unknown")
    raw_url = str(url or "").strip()
    parsed = urlparse(raw_url)
    page_url = urlunparse(parsed._replace(fragment=""))
    canonical_page = canonical_url(raw_url)
    anchor = parsed.fragment.strip()
    key_path = parsed.path + ("?" + parsed.query if parsed.query else "")
    versioned = (
        source_key in CHANGELOG_SOURCES
        or bool(VERSIONED_PATH_RE.search(key_path))
        or bool(anchor and external_id and (anchor in str(external_id) or str(external_id) in raw_url))
    )
    if not versioned:
        return {
            "item_key": f"{source_key}:url:{canonical_page}",
            "raw_url": raw_url,
            "request_url": page_url,
            "section_anchor": "",
            "identity_kind": "url",
            "identity_value": canonical_page,
        }
    ext = str(external_id or "").strip()
    if ext.startswith("http"):
        ext_parsed = urlparse(ext)
        ext_fragment = ext_parsed.fragment
        ext = canonical_url(ext) + (f"#{ext_fragment}" if ext_fragment else "")
    else:
        ext_fragment = ""
    if ext and (ext_fragment or "#" in ext or (ext != canonical_page and ext != page_url)):
        value = ext + (f"#{anchor}" if anchor and anchor not in ext else "")
        kind = "guid"
    elif anchor and ANCHOR_RE.match(anchor):
        kind, value = "anchor", anchor
    else:
        stamp = str(published_at or source_updated_at or "")[:10]
        norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", (title or "").casefold()).strip("-")[:80]
        kind, value = "fallback", f"{stamp}:{norm or 'untitled'}"
    return {
        "item_key": f"{source_key}:{kind}:{value}",
        "raw_url": raw_url,
        "request_url": page_url,
        "section_anchor": anchor if kind == "anchor" or ext_fragment == anchor else anchor,
        "identity_kind": kind,
        "identity_value": value,
    }
