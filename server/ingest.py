from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import json
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlparse

import feedparser
import httpx
import trafilatura
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from . import config, dates, db, net, provenance, source_registry
from . import media as media_mod

EN_TERMS = [
    "artificial intelligence", " ai ", "llm", "large language model", "openai", "anthropic",
    "deepseek", "gemini", "claude", "chatgpt", "deepmind", "machine learning", "neural",
    "agent", "agi", "nvidia", "gpu", "model", "robot", "transformer", "reasoning",
]
ZH_TERMS = [
    "人工智能", "大模型", "智能体", "多模态", "具身智能", "算力", "芯片", "机器学习",
    "深度学习", "神经网络", "生成式", "英伟达", "开源模型", "大语言模型", "推理模型",
]

FILTER_SOURCES = source_registry.FILTER_SOURCES

# Official / first-hand sites without a usable feed. Each entry is a path fragment
# that identifies an article link on the index page (source -> patterns).
HTML_LINK_PATHS = {
    "kimi_blog": ("/blog/",),
    "minimax_blog": ("/blog/", "/news/"),
    "anthropic_news": ("/news/",),
    "anthropic_research": ("/research/", "/conjectures", "/institute/"),
    "seed_blog": ("/zh/blog/",),
    "zhidx": ("/p/",),
    "sustech_news": ("/html/",),
    "sustech_math": ("/news/",),
}
HTML_LINK_EXCLUDES = {
    "anthropic_news": {
        "/news/announcements", "/news/features", "/news/security", "/news/policy",
        "/news/partnerships", "/news/economic-futures", "/news/rss.xml",
    },
}

# Public RSSHub instances can be rate-limited or down; try these in order.
RSS_MIRRORS: dict[str, tuple[str, ...]] = {
    "zhihu_rss_hot": (
        "https://rsshub.rssforever.com/zhihu/hot/total",
        "https://rsshub.ktachibana.party/zhihu/hot/total",
        "https://rsshub.liumingye.cn/zhihu/hot/total",
    ),
    "thepaper": (
        "https://rsshub.ktachibana.party/thepaper/channel/25950",
        "https://rsshub.liumingye.cn/thepaper/channel/25950",
        "https://rsshub.rssforever.com/thepaper/channel/25950",
    ),
    "kr36": (
        "https://rsshub.ktachibana.party/36kr/newsflashes",
        "https://rsshub.rssforever.com/36kr/newsflashes",
        "https://rsshub.liumingye.cn/36kr/newsflashes",
    ),
    "guancha": (
        "https://rsshub.rssforever.com/guancha/headline",
        "https://rsshub.ktachibana.party/guancha/headline",
        "https://rsshub.liumingye.cn/guancha/headline",
    ),
}

_AI_RE = re.compile(
    r"(?i)(?<![a-z])(ai|agi|llm|llms|openai|anthropic|deepseek|gemini|claude|chatgpt|"
    r"deepmind|nvidia|cuda|transformer|agentic|multimodal|gpt-?[0-9o]|qwen|llama)(?![a-z])"
    r"|人工智能|大模型|智能体|多模态|具身智能|算力|大语言模型|生成式|机器学习|深度学习|模型"
)


_TOPIC_TERMS: list[str] = []
_LATIN_TERM = re.compile(r"^[A-Za-z0-9 .+_-]+$")
GNEWS_NOISE = re.compile(
    r"采购|招标|中标|遴选|公示|资格证|证书|恢复开馆|开馆公告|关于.{0,24}(通知|公告|公示)"
)


def load_topic_terms() -> None:
    """Refresh the active watchlist once per cycle; feeds may add non-AI topics later."""
    global _TOPIC_TERMS
    try:
        conn = db.connect()
        try:
            _TOPIC_TERMS = [r["term"].strip() for r in conn.execute(
                "SELECT term FROM keywords WHERE enabled=1 ORDER BY id"
            ) if r["term"] and len(r["term"].strip()) > 1]
        finally:
            conn.close()
    except Exception:
        _TOPIC_TERMS = []


def is_relevant(text: str) -> bool:
    if not text:
        return False
    if is_ai_relevant(text):
        return True
    low = text.lower()
    for term in _TOPIC_TERMS:
        needle = term.lower()
        if _LATIN_TERM.match(term):
            if re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", low):
                return True
        elif needle in low:
            return True
    return False


def is_ai_relevant(text: str) -> bool:
    if not text:
        return False
    if _AI_RE.search(text):
        return True
    t = f" {text.lower()} "
    return any(k in t for k in EN_TERMS) or any(k in text for k in ZH_TERMS)


def clean_text(s: str | None, limit: int = 1200) -> str:
    if not s:
        return ""
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    if s.lower() in {"null", "none", "undefined"}:
        return ""
    return s[:limit]


def norm_title(t: str) -> str:
    t = html.unescape(t or "").lower()
    t = re.sub(r"[\s\u3000]+", "", t)
    t = re.sub(r"[|｜\-–—:：,，。.!！?？'\"“”‘’()（）\[\]【】]", "", t)
    return t


def fingerprint(t: str) -> str:
    return hashlib.sha1(norm_title(t).encode()).hexdigest()[:16]


def canonical_url(u: str) -> str:
    return provenance.canonical_url(u)


def iso(dt: datetime | None) -> str:
    if not dt:
        dt = datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_date(v: Any) -> str:
    if v is None or (isinstance(v, str) and not v.strip()):
        return ""
    if isinstance(v, str) and dates.date_precision(v) in {"month", "year"}:
        return ""
    try:
        if isinstance(v, datetime):
            return iso(v)
        if isinstance(v, (int, float)):
            return iso(datetime.fromtimestamp(v, UTC))
        dt = dateparser.parse(str(v).strip())
        if not dt:
            return ""
        return iso(dt)
    except Exception:
        return ""


def source_rows(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM sources WHERE enabled=1 ORDER BY key")]


def due_source_rows(conn, now: str | None = None) -> list[dict[str, Any]]:
    stamp = now or db.now()
    return [dict(r) for r in conn.execute(
        """SELECT * FROM sources
           WHERE enabled=1 AND status NOT IN ('paused','retired')
             AND (COALESCE(next_run_at,'')='' OR datetime(next_run_at)<=datetime(?))
           ORDER BY key""",
        (stamp,),
    )]


class SourceFetchError(RuntimeError):
    def __init__(self, message: str, *, kind: str = "fetch_error", status_code: int = 0,
                 retry_after: int = 0):
        super().__init__(message)
        self.kind = kind
        self.status_code = int(status_code or 0)
        self.retry_after = int(retry_after or 0)


def _error_kind(exc: Exception) -> tuple[str, int, int]:
    if isinstance(exc, SourceFetchError):
        return exc.kind, exc.status_code, exc.retry_after
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", 0, 0
    if isinstance(exc, httpx.HTTPStatusError):
        status = int(exc.response.status_code)
        retry = source_registry.retry_after_seconds(exc.response.headers.get("Retry-After"))
        if status == 429:
            return "rate_limited", status, retry
        if status in {401, 403}:
            return "access_denied", status, retry
        if 400 <= status < 500:
            return "http_4xx", status, retry
        return "http_5xx", status, retry
    if isinstance(exc, httpx.TransportError):
        return "network", 0, 0
    if isinstance(exc, ValueError):
        return "parse_error", 0, 0
    return type(exc).__name__[:40], 0, 0


def proxy_mode_for_item(conn, item: dict[str, Any]) -> str:
    """Resolve the proxy mode for an item via its explicit value or source row."""
    if item.get("proxy_mode"):
        return net.normalize_proxy_mode(item.get("proxy_mode"))
    source_key = str(item.get("source_key") or "")
    if not source_key and item.get("id") is not None:
        row = conn.execute(
            "SELECT source_key FROM items WHERE id=?", (int(item["id"]),)
        ).fetchone()
        if row:
            source_key = str(row["source_key"] or "")
    if source_key:
        row = conn.execute(
            "SELECT proxy_mode FROM sources WHERE key=?", (source_key,)
        ).fetchone()
        if row:
            return net.normalize_proxy_mode(row["proxy_mode"])
    return "direct"


def _date_values(published_at: Any, source_updated_at: Any, date_status: str = "",
                 date_source: str = "") -> tuple[str, str, str, str]:
    published = parse_date(published_at)
    updated = parse_date(source_updated_at)
    status = (date_status or "").strip().lower()
    source_name = (date_source or "").strip()
    if status not in dates.VALID_DATE_STATUSES:
        status = dates.RELIABLE if published else (dates.UPDATED_ONLY if updated else dates.MISSING)
    if status == dates.RELIABLE and not published:
        status = dates.UPDATED_ONLY if updated else dates.MISSING
    if status != dates.RELIABLE:
        published = ""
    # Preserve update time separately even when a reliable publish time exists.
    return published, updated, status, source_name or status


def store_item(conn, *, source: dict[str, Any], url: str, title: str, excerpt: str = "",
               content: str = "", author: str = "", published_at: str | None = None,
               external_id: str = "", raw: str = "", refresh: bool = False,
               media: list[dict[str, Any]] | None = None,
               source_updated_at: str | None = None, date_status: str = "",
               date_source: str = "", original_url: str = "", publisher: str = "",
               publisher_key: str = "", raw_url: str = "", request_url: str = "",
               item_key: str = "", section_anchor: str = "", date_precision: str = "",
               published_at_raw: str = "", source_discovered_at: str = "",
               identity_kind: str = "", identity_value: str = "") -> int | None:
    title = clean_text(title, 400)
    if not title or not url:
        return None
    identity = provenance.item_identity(
        source, raw_url or url, external_id=external_id, title=title,
        published_at=str(published_at or ""), source_updated_at=str(source_updated_at or ""),
    )
    if item_key:
        identity["item_key"] = item_key
    if identity_kind:
        identity["identity_kind"] = identity_kind
    if identity_value:
        identity["identity_value"] = identity_value
    raw_url_value = raw_url or identity["raw_url"] or url
    request_url_value = identity["request_url"] or request_url or raw_url_value
    cu = canonical_url(url)
    if not cu.startswith("http"):
        return None
    new_published, new_updated, new_status, new_source = _date_values(
        published_at, source_updated_at, date_status, date_source
    )
    prov = provenance.resolve_item_provenance({
        "source_key": source.get("key") or "",
        "url": raw_url_value,
        "canonical_url": cu,
        "original_url": original_url,
        "publisher": publisher,
        "publisher_key": publisher_key,
        "author": author,
        "raw": raw,
    })
    new_precision = date_precision or dates.date_precision(published_at_raw or published_at)
    new_published_raw = str(published_at_raw or published_at or "")
    new_discovered = parse_date(source_discovered_at) if source_discovered_at else ""
    lookup_key = identity["item_key"]
    existing = conn.execute(
        """SELECT id, published_at, fetched_at, date_status, date_source, source_updated_at,
                  item_key, source_key, canonical_url
           FROM items
           WHERE (item_key=? AND item_key!='')
              OR (source_key=? AND canonical_url=? AND COALESCE(item_key,'')='')
              OR (source_key=? AND external_id=? AND COALESCE(external_id,'')!='')
           LIMIT 1""",
        (lookup_key, source["key"], cu, source["key"], external_id),
    ).fetchone()
    is_versioned = identity.get("identity_kind") in {"guid", "anchor", "fallback"}
    if existing:
        old = dates.infer_item_date(dict(existing))
        update_date = False
        if new_status == dates.RELIABLE and (refresh or is_versioned or not old["date_reliable"]):
            update_date = True
        elif new_status == dates.UPDATED_ONLY and not old["date_reliable"] and not old["source_updated_at"]:
            update_date = True
        rewrite = refresh or is_versioned
        core = (title, clean_text(excerpt, 2000), content, clean_text(author, 200),
                external_id, fingerprint(title), norm_title(title), raw[:6000])
        ident = (raw_url_value, request_url_value, lookup_key, identity["section_anchor"],
                 prov["original_url"], prov["publisher"], prov["publisher_key"], prov["origin_key"])
        if rewrite:
            if update_date:
                conn.execute(
                    """UPDATE items SET title=?, excerpt=?, content=?, author=?,
                       external_id=?, fingerprint=?, title_norm=?, raw=?,
                       url=?, raw_url=?, request_url=?, item_key=?, section_anchor=?,
                       original_url=?, publisher=?, publisher_key=?, origin_key=?,
                       published_at=?, source_updated_at=?, date_status=?, date_source=?,
                       date_precision=?, published_at_raw=?, source_discovered_at=? WHERE id=?""",
                    (*core, raw_url_value, *ident, new_published, new_updated, new_status, new_source,
                     new_precision, new_published_raw, new_discovered, existing["id"]),
                )
            else:
                conn.execute(
                    """UPDATE items SET title=?, excerpt=?, content=?, author=?,
                       external_id=?, fingerprint=?, title_norm=?, raw=?,
                       url=?, raw_url=?, request_url=?, item_key=?, section_anchor=?,
                       original_url=?, publisher=?, publisher_key=?, origin_key=?,
                       date_precision=?, published_at_raw=?, source_discovered_at=? WHERE id=?""",
                    (*core, raw_url_value, *ident, new_precision, new_published_raw, new_discovered, existing["id"]),
                )
        else:
            if content:
                conn.execute(
                    "UPDATE items SET content=CASE WHEN length(content)<length(?) THEN ? ELSE content END WHERE id=?",
                    (content, content, existing["id"]),
                )
            if update_date:
                conn.execute(
                    """UPDATE items SET published_at=?, source_updated_at=?, date_status=?,
                       date_source=?, date_precision=?, published_at_raw=?,
                       source_discovered_at=? WHERE id=?""",
                    (new_published, new_updated, new_status, new_source,
                     new_precision, new_published_raw, new_discovered, existing["id"]),
                )
            conn.execute(
                """UPDATE items SET raw_url=CASE WHEN COALESCE(raw_url,'')='' THEN ? ELSE raw_url END,
                   request_url=CASE WHEN COALESCE(request_url,'')='' THEN ? ELSE request_url END,
                   item_key=CASE WHEN COALESCE(item_key,'')='' THEN ? ELSE item_key END,
                   original_url=CASE WHEN COALESCE(original_url,'')='' THEN ? ELSE original_url END,
                   publisher=CASE WHEN COALESCE(publisher,'')='' THEN ? ELSE publisher END,
                   publisher_key=CASE WHEN COALESCE(publisher_key,'')='' THEN ? ELSE publisher_key END,
                   origin_key=CASE WHEN COALESCE(origin_key,'')='' THEN ? ELSE origin_key END
                   WHERE id=?""",
                (raw_url_value, request_url_value, lookup_key, prov["original_url"],
                 prov["publisher"], prov["publisher_key"], prov["origin_key"], existing["id"]),
            )
        if media:
            media_mod.save_candidates(conn, int(existing["id"]), media, source_url=raw_url_value)
        return None
    cur = conn.execute(
        """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
           published_at,fetched_at,lang,is_primary,fingerprint,title_norm,raw,
           date_status,date_source,source_updated_at,original_url,publisher,publisher_key,
           origin_key,raw_url,request_url,item_key,section_anchor,date_precision,
           published_at_raw,source_discovered_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source["key"], external_id, raw_url_value, cu, title, clean_text(excerpt, 2000), content,
         clean_text(author, 200), new_published, db.now(), source["lang"],
         source["is_primary"], fingerprint(title), norm_title(title), raw[:6000],
         new_status, new_source, new_updated, prov["original_url"], prov["publisher"],
         prov["publisher_key"], prov["origin_key"], raw_url_value, request_url_value,
         lookup_key, identity["section_anchor"], new_precision, new_published_raw, new_discovered),
    )
    item_id = int(cur.lastrowid) if cur.lastrowid else None
    if item_id and media:
        media_mod.save_candidates(conn, item_id, media, source_url=raw_url_value)
    return item_id


def _feed_entries(xml: bytes, source: dict[str, Any]) -> list[dict[str, Any]]:
    parsed = feedparser.parse(xml)
    out = []
    cutoff = datetime.now(UTC) - timedelta(days=7)
    limit = int(source.get("max_items") or 80)
    for e in parsed.entries[: max(limit, 1)]:
        title = e.get("title", "")
        link = e.get("link", "")
        summary = e.get("summary", "") or e.get("description", "")
        source_meta = e.get("source")
        source_title = source_meta.get("title", "") if isinstance(source_meta, dict) else ""
        if source["key"].startswith("gnews_") and source_title:
            suffix = f" - {source_title}"
            if title.endswith(suffix):
                title = title[: -len(suffix)].strip()
        if source["key"].startswith("gnews_") and GNEWS_NOISE.search(title):
            continue
        if source["key"].startswith("gnews_"):
            summary = ""
        if not link or not title:
            continue
        published_raw = e.get("published") or e.get("created") or ""
        updated_raw = e.get("updated") or ""
        published = parse_date(published_raw)
        source_updated = parse_date(updated_raw)
        if not published:
            try:
                if e.get("published_parsed"):
                    published = parse_date(datetime(*e.published_parsed[:6], tzinfo=UTC))
            except Exception:
                published = ""
        if not source_updated:
            try:
                if e.get("updated_parsed"):
                    source_updated = parse_date(datetime(*e.updated_parsed[:6], tzinfo=UTC))
            except Exception:
                source_updated = ""
        effective = published or source_updated
        if effective:
            try:
                if dateparser.parse(effective) < cutoff:
                    continue
            except Exception:
                pass
        if source["key"] in FILTER_SOURCES and not is_relevant(f"{title} {clean_text(summary, 160)}"):
            continue
        content = ""
        for c in (e.get("content") or []):
            if c.get("value"):
                content = clean_text(c["value"], 12000)
                break
        date_status = dates.RELIABLE if published else (
            dates.UPDATED_ONLY if source_updated else dates.MISSING
        )
        out.append({
            "url": link, "raw_url": link, "request_url": link, "title": title,
            "excerpt": summary, "content": content,
            "author": e.get("author", "") or source_title, "published_at": published,
            "published_at_raw": published_raw or updated_raw,
            "date_precision": dates.date_precision(published_raw or updated_raw),
            "source_updated_at": source_updated,
            "date_status": date_status,
            "date_source": "feed_published" if published else (
                "feed_updated_only" if source_updated else "feed_missing"
            ),
            "external_id": e.get("id", ""),
            "media": media_mod.extract_from_feed(e, link),
        })
    return out


async def fetch_rss(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    urls = list(dict.fromkeys([source["url"], *RSS_MIRRORS.get(source["key"], ())]))
    last_error: Exception | None = None
    base_headers = {"User-Agent": config.USER_AGENT}
    if source.get("etag"):
        base_headers["If-None-Match"] = str(source["etag"])
    if source.get("last_modified"):
        base_headers["If-Modified-Since"] = str(source["last_modified"])
    for attempt in range(3):
        for url in urls:
            try:
                r = await client.get(url, headers=base_headers, follow_redirects=True)
                source["_http_status"] = int(r.status_code)
                if r.status_code == 304:
                    return []
                if r.status_code == 429:
                    retry = source_registry.retry_after_seconds(r.headers.get("Retry-After"))
                    raise SourceFetchError(
                        "HTTP 429 rate limited", kind="rate_limited",
                        status_code=429, retry_after=retry,
                    )
                r.raise_for_status()
                if r.headers.get("etag"):
                    source["_etag"] = r.headers.get("etag")
                if r.headers.get("last-modified"):
                    source["_last_modified"] = r.headers.get("last-modified")
                rows = _feed_entries(r.content, source)
                if rows or len(urls) == 1:
                    return rows
            except SourceFetchError:
                raise
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as e:
                last_error = e
        if attempt < 2:
            await asyncio.sleep(0.5 * (attempt + 1))
    if last_error is not None:
        raise last_error
    raise RuntimeError("feed fetch failed")


_HTML_DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")
_HTML_ABBR_DATE_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})(?![0-9])",
    re.I,
)
_HTML_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _html_date_match(text: str) -> tuple[re.Match[str], str] | None:
    text = text or ""
    matches: list[tuple[re.Match[str], str]] = []
    m = _HTML_DATE_RE.search(text)
    if m:
        matches.append((m, f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"))
    m = _HTML_ABBR_DATE_RE.search(text)
    if m:
        month = _HTML_MONTHS.get(m.group(1)[:3].lower())
        if month:
            matches.append((m, f"{m.group(3)}-{month:02d}-{int(m.group(2)):02d}"))
    if not matches:
        return None
    return min(matches, key=lambda pair: pair[0].start())


def _html_context_date_raw(node: Any) -> str:
    cur = node
    for _ in range(3):
        cur = getattr(cur, "parent", None)
        if cur is None:
            break
        text = cur.get_text(" ", strip=True)
        if len(text) > 360:
            break
        found = _html_date_match(text)
        if found and parse_date(found[1]):
            return found[1]
    return ""


def _html_context_date(node: Any) -> str:
    raw = _html_context_date_raw(node)
    return parse_date(raw) if raw else ""


def _html_links(html_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "lxml")
    base = source["url"]
    base_host = urlparse(base).netloc.replace("www.", "")
    patterns = HTML_LINK_PATHS.get(source["key"], ())
    excludes = HTML_LINK_EXCLUDES.get(source["key"], set())
    limit = int(source.get("max_items") or 20)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        url = urljoin(base, a["href"])
        p = urlparse(url)
        if p.netloc.replace("www.", "") != base_host:
            continue
        if not any(frag in p.path for frag in patterns):
            continue
        if p.path.rstrip("/") in excludes or "/category/" in p.path or "/series/" in p.path:
            continue
        if p.path.rstrip("/") == urlparse(base).path.rstrip("/"):
            continue
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        title = re.sub(r"^(推荐|热点)\s+", "", title)
        if not (8 <= len(title) <= 180) or url in seen:
            continue
        published = ""
        published_raw = ""
        date_source = ""
        found = _html_date_match(title)
        if found:
            m, published_raw = found
            published = parse_date(published_raw)
            if published:
                date_source = "html_title_date"
                title = re.sub(
                    r"\s+", " ", (title[: m.start()] + " " + title[m.end():])
                ).strip()
                title = re.sub(r"\s*了解更多\s*$", "", title).strip()
        if not published:
            raw_date = _html_context_date_raw(a)
            if raw_date:
                published = parse_date(raw_date)
                if published:
                    date_source = "html_context"
                    published_raw = raw_date
        title = re.sub(r"\s+Learn More\s*>?$", "", title, flags=re.I).strip()
        if len(title) < 8:
            continue
        seen.add(url)
        if source["key"] in FILTER_SOURCES and not is_relevant(title):
            continue
        out.append({
            "url": url, "raw_url": url, "request_url": url, "title": title, "excerpt": "",
            "published_at": published, "published_at_raw": published_raw or published,
            "date_precision": dates.date_precision(published_raw) if published_raw else (
                "date" if published else ""
            ),
            "date_status": dates.RELIABLE if published else dates.MISSING,
            "date_source": date_source or "html_link_missing",
            "external_id": p.path,
        })
        if len(out) >= limit:
            break
    return out


def extract_section(html_text: str, anchor: str = "", title: str = "") -> tuple[str, str]:
    """Extract one changelog section page; never mix other versions' content/media."""
    if not html_text:
        return "", ""
    soup = BeautifulSoup(html_text, "lxml")
    target = None
    if anchor:
        target = soup.find(id=anchor) or soup.find(attrs={"name": anchor})
        if target is None:
            target = soup.find(id=re.compile(rf"^{re.escape(anchor)}$", re.I))
    if target is None and title:
        wanted = re.sub(r"\s+", " ", title).strip().casefold()[:120]
        for heading in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
            text = re.sub(r"\s+", " ", heading.get_text(" ", strip=True)).casefold()
            if wanted and (wanted[:50] in text or text[:50] in wanted):
                target = heading
                break
    if target is None:
        return "", ""
    parts = [str(target)]
    level = int(target.name[1]) if target.name and target.name.lower() in {"h1", "h2", "h3", "h4", "h5", "h6"} else 7
    if level <= 6:
        for sibling in target.find_next_siblings():
            if getattr(sibling, "name", None) in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                sib_level = int(sibling.name[1])
                if sib_level <= level:
                    break
            parts.append(str(sibling))
    fragment = "".join(parts)
    frag_soup = BeautifulSoup(fragment, "lxml")
    text = re.sub(r"\s+", " ", frag_soup.get_text(" ", strip=True)).strip()
    return text, fragment


def _article_date(html_text: str) -> str:
    m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html_text)
    if m:
        try:
            return parse_date(m.group(1))
        except Exception:
            pass
    soup = BeautifulSoup(html_text, "lxml")
    for sel in (
        'meta[property="article:published_time"]',
        'meta[name="pubdate"]', 'meta[name="publishdate"]', 'meta[name="date"]',
    ):
        el = soup.select_one(sel)
        if el and el.get("content"):
            try:
                return parse_date(el["content"])
            except Exception:
                pass
    for el in soup.find_all(class_=re.compile(r"(date|time|publish)", re.I)):
        text = el.get_text(" ", strip=True)
        if not text or len(text) > 120:
            continue
        found = _html_date_match(text)
        if found:
            try:
                return parse_date(found[1])
            except Exception:
                pass
    return ""


async def fetch_html_links(
    client: httpx.AsyncClient,
    source: dict[str, Any],
    known: set[str] | None = None,
) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    rows = _html_links(r.text, source)
    # Previously known URLs skipped date backfill forever; refetch missing dates
    # so an undated item can later gain a trustworthy publication timestamp.
    missing = [row for row in rows if not row.get("published_at")]
    if missing:
        sem = asyncio.Semaphore(4)

        async def fill_date(row: dict[str, Any]) -> None:
            async with sem:
                try:
                    rr = await client.get(
                        row["url"], headers={"User-Agent": config.USER_AGENT}, follow_redirects=True
                    )
                    rr.raise_for_status()
                    found = _article_date(rr.text)
                    if found:
                        row["published_at"] = found
                        row["date_status"] = dates.RELIABLE
                        row["date_source"] = "article_metadata"
                except Exception:
                    pass

        await asyncio.gather(*(fill_date(row) for row in missing))
    return rows


async def fetch_markdown_updates(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    limit = int(source.get("max_items") or 10)
    out: list[dict[str, Any]] = []
    current_date = ""
    sections: list[tuple[str, str, str]] = []
    body: list[str] = []
    title = ""
    for line in r.text.splitlines():
        if line.startswith("## Date:"):
            if title:
                sections.append((title, current_date, "\n".join(body).strip()))
            current_date = line.split("Date:", 1)[1].strip()
            title, body = "", []
        elif line.startswith("### "):
            if title:
                sections.append((title, current_date, "\n".join(body).strip()))
            title, body = line[4:].strip(), []
        elif title:
            body.append(line)
    if title:
        sections.append((title, current_date, "\n".join(body).strip()))
    for title, date, text in sections:
        if not title:
            continue
        published = parse_date(date)
        if not published and not source.get("is_primary"):
            continue
        source_url = source.get("url") or source.get("home") or ""
        out.append({
            "url": source_url, "raw_url": source_url, "request_url": source_url,
            "title": title[:300],
            "excerpt": clean_text(text, 1200),
            "content": clean_text(text, 8000),
            "published_at": published, "published_at_raw": date,
            "date_precision": dates.date_precision(date),
            "external_id": f"{date}:{title}",
            "date_source": "markdown_published_date",
        })
        if len(out) >= limit:
            break
    return out


def _recent_cutoff() -> datetime:
    return datetime.now(UTC) - timedelta(days=7)


def _as_date_precision(raw: str) -> str:
    return dates.date_precision(raw) or ("date" if parse_date(raw) else "")


async def fetch_gemini_changelog(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    text = html.unescape(r.text)
    limit = int(source.get("max_items") or 40)
    cutoff = _recent_cutoff()
    out: list[dict[str, Any]] = []
    pattern = re.compile(
        r"##\s+([A-Z][a-z]+ \d{1,2}, \d{4})\s+\{#([^}]+)\}(.*?)(?=\n##\s+[A-Z][a-z]+ \d{1,2}, \d{4}|\Z)",
        re.S,
    )
    for section in pattern.finditer(text):
        date_raw, anchor, body = section.groups()
        published = parse_date(date_raw)
        if not published or dateparser.parse(published) < cutoff:
            continue
        base_url = source["url"].split("#", 1)[0]
        bullets = re.split(r"\n(?=\s*[*\-]\s+)", body)
        for idx, bullet in enumerate(bullets):
            raw_bullet = bullet.strip()
            if not raw_bullet.startswith(("*", "-")):
                continue
            raw_bullet = re.sub(r"^[*\-]\s*", "", raw_bullet).strip()
            readable = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw_bullet)
            readable = readable.replace("**", "").replace("`", "")
            title = ""
            bold = re.search(r"\*\*([^*]{3,160})\*\*", raw_bullet)
            if bold:
                cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", bold.group(1))
                title = clean_text(cleaned.replace("**", "").rstrip(":"), 180)
            if not title:
                title = clean_text(readable, 120)
            if not title:
                continue
            content = clean_text(raw_bullet, 4000)
            out.append({
                "url": f"{base_url}#{anchor}",
                "raw_url": f"{base_url}#{anchor}",
                "request_url": base_url,
                "section_anchor": anchor,
                "title": title,
                "excerpt": clean_text(raw_bullet, 500),
                "content": content,
                "author": "Google AI Studio",
                "publisher": "Google AI Studio",
                "publisher_key": "google",
                "published_at": published,
                "published_at_raw": date_raw,
                "date_precision": _as_date_precision(date_raw),
                "date_status": dates.RELIABLE,
                "date_source": "gemini_changelog_date_heading",
                "external_id": f"gemini:{anchor}:{idx}:{fingerprint(title)}",
                "raw": json.dumps({"anchor": anchor, "date": date_raw}, ensure_ascii=False),
            })
    out.sort(key=lambda x: (x["published_at"], x["external_id"]), reverse=True)
    return out[:limit]


async def fetch_zcode_changelog(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    text = soup.get_text("\n", strip=True)
    cutoff = _recent_cutoff()
    pattern = re.compile(
        r"(?m)^(?:v)?(\d+\.\d+\.\d+)\s+(?:Released\s+)?([A-Z][a-z]+ \d{1,2}, \d{4})"
    )
    matches = list(pattern.finditer(text))
    out: list[dict[str, Any]] = []
    for i, m in enumerate(matches):
        version, date_raw = m.group(1), m.group(2)
        published = parse_date(date_raw)
        if not published or dateparser.parse(published) < cutoff:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end():end].strip()
        title = f"ZCode {version} 更新"
        out.append({
            "url": source["url"], "raw_url": source["url"], "request_url": source["url"],
            "title": title, "excerpt": clean_text(body, 500), "content": clean_text(body, 5000),
            "author": "Zhipu ZCode", "publisher": "Zhipu ZCode", "publisher_key": "zhipu",
            "published_at": published, "published_at_raw": date_raw,
            "date_precision": _as_date_precision(date_raw),
            "date_status": dates.RELIABLE, "date_source": "zcode_version_date",
            "external_id": f"zcode:{version}",
            "raw": json.dumps({"version": version, "date": date_raw}, ensure_ascii=False),
        })
    out.sort(key=lambda x: (x["published_at"], x["external_id"]), reverse=True)
    return out[: int(source.get("max_items") or 20)]


async def fetch_siliconflow_updates(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    cutoff = _recent_cutoff()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = str(a.get("href") or "")
        if not href.startswith("#") or len(href) < 2:
            continue
        anchor = href[1:].strip()
        if not anchor or anchor in seen:
            continue
        title = clean_text(a.get_text(" ", strip=True), 240)
        if not title:
            continue
        node = a
        container_text = ""
        for _ in range(3):
            node = getattr(node, "parent", None)
            if node is None:
                break
            txt = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
            if txt.startswith("20") and len(txt) > len(title):
                container_text = txt
                break
        m = re.match(r"^(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})\s*(.*)$", container_text)
        if not m:
            continue
        date_iso = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        published = parse_date(date_iso)
        if not published or dateparser.parse(published) < cutoff:
            continue
        content = m.group(4).strip()
        if content.startswith(title):
            content = content[len(title):].strip()
        seen.add(anchor)
        url = urljoin(source["url"].split("#", 1)[0], href)
        out.append({
            "url": url, "raw_url": url, "request_url": source["url"].split("#", 1)[0],
            "section_anchor": anchor, "title": title,
            "excerpt": clean_text(content, 500), "content": clean_text(content, 5000),
            "author": "SiliconFlow", "publisher": "SiliconFlow", "publisher_key": "siliconflow",
            "published_at": published, "published_at_raw": date_iso,
            "date_precision": "date", "date_status": dates.RELIABLE,
            "date_source": "siliconflow_anchor_date",
            "external_id": f"siliconflow:{anchor}",
            "raw": json.dumps({"anchor": anchor, "date": date_iso}, ensure_ascii=False),
        })
    out.sort(key=lambda x: (x["published_at"], x["external_id"]), reverse=True)
    return out[: int(source.get("max_items") or 20)]


async def fetch_github_releases(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={
        "User-Agent": config.USER_AGENT, "Accept": "application/vnd.github+json",
    })
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise RuntimeError("github releases response is not a list")
    out: list[dict[str, Any]] = []
    for rel in data[: int(source.get("max_items") or 20)]:
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            continue
        published_raw = rel.get("published_at") or rel.get("created_at")
        published = parse_date(published_raw)
        if not published:
            continue
        tag = str(rel.get("tag_name") or "")
        name = str(rel.get("name") or tag)
        html_url = str(rel.get("html_url") or "")
        body = clean_text(str(rel.get("body") or ""), 6000)
        if not html_url or not (tag or name):
            continue
        if dateparser.parse(published) < _recent_cutoff():
            continue
        author = (rel.get("author") or {}).get("login") if isinstance(rel.get("author"), dict) else ""
        out.append({
            "url": html_url, "raw_url": html_url, "request_url": html_url,
            "title": (name if name != tag else tag).strip()[:300], "excerpt": body[:600],
            "content": body, "author": str(author or source.get("name") or ""),
            "published_at": published, "published_at_raw": str(published_raw or ""),
            "date_precision": dates.date_precision(published_raw),
            "source_discovered_at": parse_date(rel.get("created_at") or ""),
            "date_status": dates.RELIABLE, "date_source": "github_releases_published_at",
            "external_id": f"release:{rel.get('id')}:{tag}",
            "raw": json.dumps(rel, ensure_ascii=False)[:6000],
        })
    out.sort(key=lambda x: (x["published_at"], x["external_id"]), reverse=True)
    return out


async def _fetch_json_list(client: httpx.AsyncClient, source: dict[str, Any]) -> list[Any]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise RuntimeError(f"{source.get('key') or 'source'} response is not a list")
    return data


async def fetch_hf_daily_papers(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    data = await _fetch_json_list(client, source)
    limit = int(source.get("max_items") or 50)
    cutoff = _recent_cutoff()
    out: list[dict[str, Any]] = []
    for it in data:
        if not isinstance(it, dict):
            continue
        paper = it.get("paper") if isinstance(it.get("paper"), dict) else {}
        title = clean_text(str(it.get("title") or paper.get("title") or ""), 400)
        paper_id = str(paper.get("id") or it.get("id") or "").strip()
        provided_url = str(it.get("url") or paper.get("url") or "").strip()
        url = provided_url or (f"https://huggingface.co/papers/{paper_id}" if paper_id else "")
        if not title or not url:
            continue
        dated_field = "hf_published_at"
        published_raw = str(paper.get("publishedAt") or it.get("publishedAt") or "").strip()
        if not published_raw:
            published_raw = str(
                paper.get("submittedOnDailyAt") or it.get("submittedOnDailyAt") or ""
            ).strip()
            dated_field = "hf_submitted_on_daily_at"
        published = parse_date(published_raw)
        if not published:
            continue
        try:
            if dateparser.parse(published) < cutoff:
                continue
        except Exception:
            pass
        summary = clean_text(str(it.get("summary") or paper.get("summary") or ""), 4000)
        authors = paper.get("authors") or it.get("authors") or []
        names: list[str] = []
        if isinstance(authors, list):
            for a in authors[:8]:
                name = str(a.get("name") or a.get("username") or "") if isinstance(a, dict) else str(a or "")
                if name.strip():
                    names.append(name.strip())
        upvotes = paper.get("upvotes")
        if upvotes is None:
            upvotes = it.get("upvotes")
        organization = paper.get("organization") or it.get("organization") or {}
        org_name = str(organization.get("name") or "") if isinstance(organization, dict) else ""
        thumbnail = str(it.get("thumbnail") or paper.get("thumbnail") or "").strip()
        github_repo = str(
            paper.get("githubRepo") or paper.get("github_repo") or it.get("githubRepo") or ""
        ).strip()
        project_page = str(
            paper.get("projectPage") or paper.get("project_page") or it.get("projectPage") or ""
        ).strip()
        media_urls = it.get("mediaUrls") or paper.get("mediaUrls") or []
        meta_parts = []
        if upvotes is not None:
            meta_parts.append(f"Upvotes: {upvotes}")
        if org_name:
            meta_parts.append(f"Organization: {org_name}")
        if github_repo:
            meta_parts.append(f"GitHub: {github_repo}")
        if project_page:
            meta_parts.append(f"Project: {project_page}")
        content = summary
        if meta_parts:
            content = (content + "\n\n" if content else "") + " · ".join(meta_parts)
        media: list[dict[str, Any]] = []
        seen_media: set[str] = set()
        for candidate in [thumbnail, *[u for u in media_urls if isinstance(u, str)]]:
            if candidate and candidate.startswith("http") and candidate not in seen_media:
                seen_media.add(candidate)
                media.append({"url": candidate, "kind": "image"})
        raw_obj = {
            "paper_id": paper_id,
            "title": title,
            "authors": names,
            "publishedAt": published_raw,
            "upvotes": upvotes,
            "organization": org_name,
            "thumbnail": thumbnail,
            "mediaUrls": media_urls,
            "githubRepo": github_repo,
            "projectPage": project_page,
        }
        out.append({
            "url": url, "raw_url": url, "request_url": url, "title": title,
            "excerpt": summary[:1200], "content": clean_text(content, 6000),
            "author": ", ".join(names),
            "published_at": published, "published_at_raw": published_raw,
            "date_precision": dates.date_precision(published_raw) or "date",
            "date_status": dates.RELIABLE, "date_source": dated_field,
            "external_id": paper_id or url,
            "raw": json.dumps(raw_obj, ensure_ascii=False),
            "media": media[:6],
        })
    out.sort(key=lambda r: (r["published_at"], r["external_id"]), reverse=True)
    return out[:limit]


_HF_DERIVATIVE_RE = re.compile(
    r"(?i)(?<![a-z0-9])"
    r"(gguf|awq|gptq|int4|int8|quant(?:ized)?|uncensored|abliterated|fp8|4bit|8bit)"
    r"(?![a-z0-9])"
)


_BILI_MIXIN = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
               27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
               37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
               22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52]


def _bili_wbi_key(img_url: str, sub_url: str) -> str:
    raw = img_url.rsplit("/", 1)[-1].split(".")[0] + sub_url.rsplit("/", 1)[-1].split(".")[0]
    return "".join(raw[i] for i in _BILI_MIXIN if i < len(raw))[:32]


async def _fetch_bilibili_direct(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch recent Bilibili uploads using the signed public WBI arc endpoint."""
    from urllib.parse import parse_qs

    parsed = urlparse(str(source.get("url") or ""))
    params_in = parse_qs(parsed.query)
    mid = str((params_in.get("mid") or params_in.get("host_mid") or [""])[0])
    if not mid and source.get("home"):
        m = re.search(r"space\.bilibili\.com/(\d+)", str(source.get("home")))
        mid = m.group(1) if m else ""
    if not mid:
        raise RuntimeError("bilibili source missing mid")
    ua = config.USER_AGENT
    base_headers = {
        "User-Agent": ua,
        "Accept": "application/json, text/plain, */*",
        "Referer": f"https://space.bilibili.com/{mid}",
        "Origin": "https://space.bilibili.com",
    }
    spi_resp = await client.get("https://api.bilibili.com/x/frontend/finger/spi", headers=base_headers)
    spi_resp.raise_for_status()
    spi = (spi_resp.json().get("data") or {})
    now_ts = int(time.time())
    cookie = "; ".join(
        f"{k}={v}" for k, v in {
            "buvid3": spi.get("b_3") or "",
            "buvid4": spi.get("b_4") or "",
            "b_nut": str(now_ts),
            "b_lsid": f"{now_ts:08X}-1234-1234-1234-1234567890AB",
        }.items() if v
    )
    headers = {**base_headers, "Cookie": cookie}
    nav_resp = await client.get("https://api.bilibili.com/x/web-interface/nav", headers=headers)
    nav_resp.raise_for_status()
    wbi = ((nav_resp.json().get("data") or {}).get("wbi_img") or {})
    key = _bili_wbi_key(str(wbi.get("img_url") or ""), str(wbi.get("sub_url") or ""))
    if len(key) < 32:
        raise RuntimeError("bilibili wbi key unavailable")
    limit = int(source.get("max_items") or 30)
    params: dict[str, Any] = {
        "mid": mid,
        "ps": str(max(1, min(limit, 30))),
        "pn": "1",
        "order": "pubdate",
        "platform": "web",
        "web_location": "1550101",
        "wts": str(int(time.time())),
    }
    params = {k: "".join(ch for ch in str(v) if ch not in "!'()*") for k, v in params.items()}
    query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    params["w_rid"] = hashlib.md5((query + key).encode()).hexdigest()
    last_error = ""
    payload: dict[str, Any] = {}
    for attempt in range(3):
        resp = await client.get("https://api.bilibili.com/x/space/wbi/arc/search", params=params, headers=headers)
        if resp.status_code in {412, 429}:
            last_error = f"HTTP {resp.status_code}"
            if attempt < 2:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            raise RuntimeError(f"bilibili feed {last_error}")
        resp.raise_for_status()
        payload = resp.json()
        code = int(payload.get("code") or 0)
        if code == 0:
            break
        last_error = f"error {code}: {str(payload.get('message') or '')[:120]}"
        if code not in {-352, -412} or attempt == 2:
            raise RuntimeError(f"bilibili feed {last_error}")
        await asyncio.sleep(0.8 * (attempt + 1))
    vlist = (((payload.get("data") or {}).get("list") or {}).get("vlist") or [])
    out: list[dict[str, Any]] = []
    for v in vlist[:limit]:
        bvid = str(v.get("bvid") or "").strip()
        title = clean_text(str(v.get("title") or ""), 400)
        if not bvid or not title:
            continue
        desc = clean_text(str(v.get("desc") or v.get("description") or ""), 2000)
        created = v.get("created")
        published = ""
        try:
            if created:
                published = datetime.fromtimestamp(int(created), UTC).isoformat(timespec="seconds")
        except (TypeError, ValueError, OSError):
            published = ""
        url = f"https://www.bilibili.com/video/{bvid}"
        raw = json.dumps(
            {
                "bvid": bvid,
                "aid": v.get("aid"),
                "cover": v.get("pic"),
                "duration": v.get("length"),
                "play": v.get("play"),
                "comment": v.get("comment"),
            },
            ensure_ascii=False,
        )
        out.append({
            "url": url,
            "raw_url": url,
            "request_url": url,
            "original_url": url,
            "title": title,
            "excerpt": desc[:2000],
            "content": desc,
            "author": "产品君",
            "published_at": published,
            "published_at_raw": str(created or ""),
            "date_precision": "datetime" if published else "",
            "external_id": bvid,
            "raw": raw,
        })
    return out


def _bilibili_rows_from_dynamic(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    items = ((payload.get("data") or {}).get("items") or [])
    limit = int(source.get("max_items") or 30)
    out: list[dict[str, Any]] = []
    for item in items:
        if item.get("type") != "DYNAMIC_TYPE_AV":
            continue
        modules = item.get("modules") or {}
        author = modules.get("module_author") or {}
        dynamic = modules.get("module_dynamic") or {}
        archive = (dynamic.get("major") or {}).get("archive") or {}
        bvid = str(archive.get("bvid") or "").strip()
        title = clean_text(str(archive.get("title") or ""), 400)
        if not bvid or not title:
            continue
        desc = clean_text(
            str(archive.get("desc") or (dynamic.get("desc") or {}).get("text") or ""),
            2000,
        )
        pub_ts = author.get("pub_ts")
        published = ""
        try:
            if pub_ts:
                published = datetime.fromtimestamp(int(pub_ts), UTC).isoformat(timespec="seconds")
        except (TypeError, ValueError, OSError):
            published = ""
        url = f"https://www.bilibili.com/video/{bvid}"
        raw = json.dumps(
            {
                "bvid": bvid,
                "aid": archive.get("aid"),
                "cover": archive.get("cover"),
                "pub_time": author.get("pub_time"),
                "duration": archive.get("duration_text"),
                "stat": archive.get("stat"),
            },
            ensure_ascii=False,
        )
        out.append({
            "url": url,
            "raw_url": url,
            "request_url": url,
            "original_url": url,
            "title": title,
            "excerpt": desc[:2000],
            "content": desc,
            "author": clean_text(str(author.get("name") or ""), 200) or "产品君",
            "published_at": published,
            "published_at_raw": str(pub_ts or ""),
            "date_precision": "datetime" if published else "",
            "external_id": bvid,
            "raw": raw,
        })
        if len(out) >= limit:
            break
    return out


async def _bilibili_bridge_fetch(mid: str) -> dict[str, Any]:
    """Fallback through the local Kimi WebBridge Chrome session when Bilibili bans direct IPs."""
    import os

    endpoint = os.getenv("KIMI_WEBBRIDGE_URL", "http://127.0.0.1:10086").rstrip("/") + "/command"
    session = f"inews-bilibili-{mid}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(35, connect=3)) as bridge:
        nav = await bridge.post(endpoint, json={
            "action": "navigate",
            "args": {
                "url": f"https://space.bilibili.com/{mid}/video",
                "newTab": True,
                "group_title": "inews 信源抓取",
            },
            "session": session,
        })
        nav.raise_for_status()
        nav_payload = nav.json()
        if not nav_payload.get("ok"):
            raise RuntimeError(f"webbridge navigate failed: {str(nav_payload.get('error'))[:120]}")
        await asyncio.sleep(1.0)
        code = (
            "(() => fetch('https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space?host_mid="
            + mid
            + "',{credentials:'include'}).then(r=>r.text()).catch(e=>'ERR '+e))()"
        )
        try:
            ev = await bridge.post(endpoint, json={
                "action": "evaluate",
                "args": {"code": code},
                "session": session,
            })
            ev.raise_for_status()
            ev_payload = ev.json()
            if not ev_payload.get("ok"):
                raise RuntimeError(f"webbridge evaluate failed: {str(ev_payload.get('error'))[:120]}")
            value = (ev_payload.get("data") or {}).get("value")
            if isinstance(value, str):
                if value.startswith("ERR "):
                    raise RuntimeError(value[:160])
                value = json.loads(value)
            if not isinstance(value, dict):
                raise RuntimeError("webbridge returned non-object payload")
            if int(value.get("code") or 0) != 0:
                raise RuntimeError(f"bilibili bridge error {value.get('code')}: {value.get('message')}")
            return value
        finally:
            try:
                await bridge.post(endpoint, json={
                    "action": "close_session",
                    "args": {"mode": "explicit"},
                    "session": session,
                })
            except Exception:
                pass


async def fetch_bilibili_user(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch Bilibili videos; use direct signed API, fall back to local WebBridge Chrome."""
    try:
        return await _fetch_bilibili_direct(client, source)
    except Exception as exc:
        from urllib.parse import parse_qs

        parsed = urlparse(str(source.get("url") or ""))
        params_in = parse_qs(parsed.query)
        mid = str((params_in.get("mid") or params_in.get("host_mid") or [""])[0])
        if not mid and source.get("home"):
            m = re.search(r"space\.bilibili\.com/(\d+)", str(source.get("home")))
            mid = m.group(1) if m else ""
        if not mid:
            raise
        try:
            payload = await _bilibili_bridge_fetch(mid)
            rows = _bilibili_rows_from_dynamic(payload, source)
            if rows:
                return rows
        except Exception as bridge_exc:
            raise RuntimeError(f"{exc}; webbridge fallback failed: {bridge_exc}") from None
        raise


async def fetch_hf_models(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    data = await _fetch_json_list(client, source)
    limit = int(source.get("max_items") or 12)
    cutoff = _recent_cutoff()
    out: list[dict[str, Any]] = []
    for it in data:
        if not isinstance(it, dict):
            continue
        model_id = str(it.get("id") or it.get("modelId") or it.get("_id") or "").strip().strip("/")
        if not model_id:
            continue
        tags = [str(t) for t in (it.get("tags") or []) if t]
        if _HF_DERIVATIVE_RE.search(f"{model_id} {' '.join(tags)}"):
            continue
        created_raw = str(it.get("createdAt") or "").strip()
        published = parse_date(created_raw)
        if not published:
            continue
        try:
            if dateparser.parse(published) < cutoff:
                continue
        except Exception:
            pass
        meta = []
        for key in ("pipeline_tag", "library_name"):
            val = str(it.get(key) or "").strip()
            if val:
                meta.append(val)
        if it.get("likes") is not None:
            meta.append(f"{it.get('likes')} likes")
        if it.get("downloads") is not None:
            meta.append(f"{it.get('downloads')} downloads")
        if tags:
            meta.append(", ".join(tags[:10]))
        excerpt = clean_text(" · ".join(meta), 600) or f"Hugging Face trending model {model_id}"
        raw_obj = {
            k: it.get(k)
            for k in ("id", "createdAt", "pipeline_tag", "library_name", "likes", "downloads", "tags")
            if k in it
        }
        out.append({
            "url": f"https://huggingface.co/{model_id}",
            "raw_url": f"https://huggingface.co/{model_id}",
            "request_url": f"https://huggingface.co/{model_id}",
            "title": model_id,
            "excerpt": excerpt,
            "content": clean_text(f"{model_id}\n{excerpt}", 2000),
            "author": model_id.split("/", 1)[0] if "/" in model_id else "",
            "published_at": published, "published_at_raw": created_raw,
            "date_precision": dates.date_precision(created_raw) or "date",
            "date_status": dates.RELIABLE, "date_source": "hf_created_at",
            "external_id": model_id,
            "raw": json.dumps(raw_obj, ensure_ascii=False),
        })
        if len(out) >= limit:
            break
    return out


async def fetch_hn(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    since = int((datetime.now(UTC) - timedelta(days=3)).timestamp())
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q in ("AI", "LLM", "OpenAI"):
        url = (
            "https://hn.algolia.com/api/v1/search?query=" + q +
            f"&tags=story&hitsPerPage=40&numericFilters=created_at_i>{since},points>25"
        )
        r = await client.get(url)
        r.raise_for_status()
        for h in r.json().get("hits", []):
            title = h.get("title") or ""
            if not title or title in seen:
                continue
            link = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
            seen.add(title)
            if not is_relevant(title):
                continue
            published = parse_date(h.get("created_at_i"))
            if not published:
                continue
            out.append({
                "url": link, "title": title,
                "excerpt": f"Hacker News 热度 {h.get('points', 0)} · {h.get('num_comments', 0)} 条评论",
                "author": h.get("author", ""),
                "published_at": published,
                "external_id": str(h.get("objectID", "")),
                "raw": json.dumps(h, ensure_ascii=False)[:3000],
            })
    return out[:50]


async def fetch_arxiv(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    url = (
        "https://export.arxiv.org/api/query?search_query=cat:cs.AI"
        "&sortBy=submittedDate&sortOrder=descending&max_results=25"
    )
    r = await client.get(url, headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries:
        title = re.sub(r"\s+", " ", e.get("title", "")).strip()
        link = e.get("link", "")
        summary = e.get("summary", "")
        if not title or not link:
            continue
        published = parse_date(e.get("published"))
        if not published:
            continue
        out.append({
            "url": link, "title": title, "excerpt": summary,
            "content": clean_text(summary, 4000),
            "author": ", ".join(a.get("name", "") for a in e.get("authors", [])[:4]),
            "published_at": published,
            "external_id": e.get("id", ""),
        })
    return out


AIHOT_API_USER_AGENT = "aihot-api/2.0.0"


async def _aihot_json(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    last: Exception | None = None
    for attempt in range(2):
        try:
            r = await client.get(url, headers={"User-Agent": AIHOT_API_USER_AGENT})
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, dict) else {}
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as e:
            last = e
            if attempt == 0:
                await asyncio.sleep(0.5)
    if last is not None:
        raise last
    return {}


async def fetch_aihot_items(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    data = await _aihot_json(client, source["url"])
    out: list[dict[str, Any]] = []
    limit = int(source.get("max_items") or 100)
    for it in (data.get("items") or [])[:limit]:
        links = it.get("links") or {}
        url = links.get("aihot") or (f"https://aihot.news/items/{it.get('id','')}" if it.get("id") else "")
        title = clean_text(it.get("title") or "", 400)
        if not url or not title:
            continue
        summary = clean_text(it.get("summary") or "", 2000)
        reason = clean_text(it.get("reason") or "", 600)
        content = "\n".join(p for p in (summary, reason) if p)
        published_raw = it.get("publishedAt") or ""
        published = parse_date(published_raw)
        discovered = parse_date(it.get("discoveredAt") or "")
        latest = parse_date(it.get("latestAt") or "")
        source_name = ((it.get("source") or {}).get("name") or "")
        out.append({
            "url": url, "raw_url": url, "request_url": url, "title": title,
            "excerpt": summary, "content": content,
            "author": source_name,
            "publisher": source_name,
            "original_url": str(links.get("original") or ""),
            "published_at": published, "published_at_raw": str(published_raw or ""),
            "date_precision": dates.date_precision(published_raw) if published_raw else "",
            "source_discovered_at": discovered,
            "source_updated_at": latest,
            "date_status": dates.RELIABLE if published else dates.MISSING,
            "date_source": "aihot_published_at" if published else "aihot_missing_published",
            "external_id": str(it.get("id") or ""),
            "raw": json.dumps(it, ensure_ascii=False),
        })
    return out


async def fetch_aihot_hot(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    data = await _aihot_json(client, source["url"])
    out: list[dict[str, Any]] = []
    for it in (data.get("items") or [])[: int(source.get("max_items") or 10)]:
        links = it.get("links") or {}
        url = links.get("story") or links.get("aihot") or ""
        title = clean_text(it.get("title") or "", 400)
        if not url or not title:
            continue
        rank = int(it.get("rank") or 0)
        source_count = int(it.get("sourceCount") or 0)
        signal_count = int(it.get("signalCount") or 0)
        participant_count = int(it.get("participantCount") or 0)
        names = [str(x) for x in (it.get("sourceNames") or []) if x]
        excerpt = (f"热点榜 #{rank} · {source_count} 个信源 · "
                   f"{signal_count} 条信号 · {participant_count} 人参与")
        content = excerpt + ("\n" + " / ".join(names[:12]) if names else "")
        published_raw = it.get("publishedAt") or ""
        published = parse_date(published_raw)
        latest = parse_date(it.get("latestAt") or "")
        discovered = parse_date(it.get("discoveredAt") or "")
        out.append({
            "url": url, "raw_url": url, "request_url": url, "title": title,
            "excerpt": excerpt, "content": content,
            "author": "AIHOT 热点榜",
            "published_at": published, "published_at_raw": str(published_raw or ""),
            "date_precision": dates.date_precision(published_raw) if published_raw else "",
            "source_updated_at": latest, "source_discovered_at": discovered,
            "date_status": dates.RELIABLE if published else dates.MISSING,
            "date_source": "aihot_published_at" if published else "aihot_latest_discovered_only",
            "external_id": str(it.get("storyPublicId") or it.get("id") or ""),
            "raw": json.dumps(it, ensure_ascii=False),
        })
    return out


_README_NAMES = ("README.md", "readme.md", "README.rst", "README", "README.zh-CN.md", "README_CN.md")
_MD_CODE_RE = re.compile(r"```.*?```", re.S)
_MD_HTML_RE = re.compile(r"<[^>]+>")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_URL_RE = re.compile(r"https?://\S+")


def _markdown_excerpt(text: str, limit: int = 700) -> str:
    text = _MD_CODE_RE.sub(" ", text or "")
    text = _MD_HTML_RE.sub(" ", text)
    text = _MD_IMAGE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _MD_URL_RE.sub(" ", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}|[-*+>|]+)\s*", " ", text)
    text = re.sub(r"[`*_~]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


async def _repo_readme(client: httpx.AsyncClient, full_name: str) -> str:
    for name in _README_NAMES:
        url = f"https://raw.githubusercontent.com/{full_name}/HEAD/{name}"
        try:
            r = await client.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=8.0)
            if r.status_code == 200 and r.text.strip():
                return r.text
        except (httpx.TimeoutException, httpx.TransportError):
            continue
    return ""


async def fetch_github(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    week = (datetime.now(UTC) - timedelta(days=10)).strftime("%Y-%m-%d")
    q = f"created:>{week} (AI OR LLM OR agent OR model) in:name,description stars:>30"
    url = f"https://api.github.com/search/repositories?q={httpx.QueryParams({'q': q})['q']}&sort=stars&order=desc&per_page=20"
    r = await client.get(url, headers={"Accept": "application/vnd.github+json", "User-Agent": config.USER_AGENT})
    if r.status_code != 200:
        raise RuntimeError(f"github search {r.status_code}")
    conn = db.connect()
    try:
        known = {row["canonical_url"] for row in conn.execute(
            "SELECT canonical_url FROM items WHERE source_key='github'"
        )}
    finally:
        conn.close()
    sem = asyncio.Semaphore(4)

    async def one(repo: dict[str, Any]) -> dict[str, Any] | None:
        name = repo.get("full_name", "")
        desc = repo.get("description") or ""
        if not name or not is_relevant(f"{name} {desc} {repo.get('topics', '')}"):
            return None
        html_url = repo["html_url"]
        published = parse_date(repo.get("created_at"))
        if not published:
            return None
        readme = ""
        if canonical_url(html_url) not in known:
            async with sem:
                readme = await _repo_readme(client, name)
        excerpt = _markdown_excerpt(readme) or desc
        meta = (
            f"Stars: {repo.get('stargazers_count')} · Forks: {repo.get('forks_count')} · "
            f"Language: {repo.get('language')} · License: {(repo.get('license') or {}).get('spdx_id')}"
        )
        body = _markdown_excerpt(readme, 4000)
        return {
            "url": html_url, "title": f"GitHub · {name}", "excerpt": excerpt,
            "content": f"{body or desc}\n\n{desc}\n{meta}".strip(),
            "author": (repo.get("owner") or {}).get("login", ""),
            "published_at": published,
            "external_id": name, "raw": json.dumps(repo, ensure_ascii=False)[:4000],
        }

    rows = await asyncio.gather(*(one(repo) for repo in r.json().get("items", [])))
    return [row for row in rows if row]


# ---------------- orchestration ----------------

async def ingest_all(due_only: bool = True, force_all: bool = False) -> dict[str, Any]:
    conn = db.connect()
    all_sources = source_rows(conn)
    sources = all_sources if (force_all or not due_only) else due_source_rows(conn)
    conn.close()
    stats: dict[str, Any] = {
        "fetched": 0, "new_items": 0, "sources": {}, "errors": [],
        "skipped_not_due": max(0, len(all_sources) - len(sources)),
    }
    sem = asyncio.Semaphore(8)
    host_sems: dict[str, asyncio.Semaphore] = {}
    headers = {"User-Agent": config.USER_AGENT}
    load_topic_terms()
    proxy_url = net.resolve_proxy_url()

    async with contextlib.AsyncExitStack() as stack:
        direct_client = await stack.enter_async_context(
            net.open_client(
                "direct", follow_redirects=True,
                timeout=httpx.Timeout(30, connect=10), headers=headers,
            )
        )
        proxy_client = None
        if proxy_url:
            proxy_client = await stack.enter_async_context(
                net.open_client(
                    "proxy", proxy_url=proxy_url, follow_redirects=True, headers=headers,
                )
            )

        async def fetch_with_mode(source: dict[str, Any], fetch) -> list[dict[str, Any]]:
            mode = net.normalize_proxy_mode(source.get("proxy_mode"))
            if mode == "proxy" and proxy_client is not None:
                return await fetch(proxy_client)
            if mode == "auto" and proxy_client is not None:
                try:
                    return await fetch(direct_client)
                except Exception as exc:
                    if not net.is_network_error(exc):
                        raise
                return await fetch(proxy_client)
            return await fetch(direct_client)

        async def run_source(source: dict[str, Any]) -> None:
            nonlocal stats
            started = time.monotonic()
            conn = db.connect()
            try:
                kind = source["kind"]
                host = urlparse(str(source.get("url") or "")).netloc.lower()
                host_sem = host_sems.setdefault(host, asyncio.Semaphore(2))
                async with host_sem:
                    async with sem:

                        async def fetch(client: httpx.AsyncClient) -> list[dict[str, Any]]:
                            if kind == "rss":
                                return await fetch_rss(client, source)
                            if kind == "html_links":
                                known = {
                                    r["url"] for r in conn.execute(
                                        "SELECT url FROM items WHERE source_key=?",
                                        (source["key"],),
                                    )
                                }
                                return await fetch_html_links(client, source, known)
                            if kind == "markdown_updates":
                                return await fetch_markdown_updates(client, source)
                            if kind == "hackernews":
                                return await fetch_hn(client)
                            if kind == "arxiv":
                                return await fetch_arxiv(client)
                            if kind == "github":
                                return await fetch_github(client)
                            if kind == "aihot_items":
                                return await fetch_aihot_items(client, source)
                            if kind == "aihot_hot":
                                return await fetch_aihot_hot(client, source)
                            if kind == "gemini_changelog":
                                return await fetch_gemini_changelog(client, source)
                            if kind == "zcode_changelog":
                                return await fetch_zcode_changelog(client, source)
                            if kind == "siliconflow_updates":
                                return await fetch_siliconflow_updates(client, source)
                            if kind == "github_releases":
                                return await fetch_github_releases(client, source)
                            if kind == "hf_daily_papers":
                                return await fetch_hf_daily_papers(client, source)
                            if kind == "hf_models":
                                return await fetch_hf_models(client, source)
                            if kind == "bilibili_user":
                                return await fetch_bilibili_user(client, source)
                            return []

                        rows = await fetch_with_mode(source, fetch)
                new = 0
                refresh = kind in {"aihot_items", "aihot_hot"}
                for row in rows:
                    if store_item(conn, source=source, refresh=refresh, **row):
                        new += 1
                finished = db.now()
                latency_ms = int((time.monotonic() - started) * 1000)
                old_avg = float(source.get("avg_latency_ms") or 0)
                avg_latency = round(latency_ms if old_avg <= 0 else old_avg * 0.7 + latency_ms * 0.3, 1)
                interval = int(source.get("fetch_interval_min") or source_registry.default_interval_min(source["key"], kind))
                next_run = source_registry.schedule_next_run(
                    status="ok", interval_min=interval, failures=0,
                )
                http_status = int(source.get("_http_status") or 200)
                etag = str(source.get("_etag") or source.get("etag") or "")
                last_modified = str(source.get("_last_modified") or source.get("last_modified") or "")
                conn.execute(
                    """UPDATE sources SET last_run_at=?, last_status='ok', last_error='',
                       item_count=(SELECT COUNT(*) FROM items WHERE source_key=?),
                       last_success_at=?, last_http_status=?, etag=?, last_modified=?,
                       consecutive_failures=0, avg_latency_ms=?, last_items_count=?,
                       next_run_at=? WHERE key=?""",
                    (finished, source["key"], finished, http_status, etag, last_modified,
                     avg_latency, len(rows), next_run, source["key"]),
                )
                conn.execute(
                    """INSERT INTO source_runs(source_key,run_at,status,http_status,latency_ms,items,new_items,error_kind,error)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (source["key"], finished, "ok", http_status, latency_ms, len(rows), new, "", ""),
                )
                conn.commit()
                stats["fetched"] += len(rows)
                stats["new_items"] += new
                stats["sources"][source["key"]] = {
                    "items": len(rows), "new": new, "ms": latency_ms,
                    "http_status": http_status, "next_run_at": next_run,
                }
            except Exception as e:
                conn.rollback()
                finished = db.now()
                latency_ms = int((time.monotonic() - started) * 1000)
                err_kind, http_status, retry_after = _error_kind(e)
                failures = int(source.get("consecutive_failures") or 0) + 1
                interval = int(source.get("fetch_interval_min") or source_registry.default_interval_min(
                    source["key"], kind
                ))
                next_run = source_registry.schedule_next_run(
                    status="error", interval_min=interval, failures=failures,
                    retry_after=retry_after,
                )
                err_text = f"{type(e).__name__}: {e}"[:400]
                conn.execute(
                    """UPDATE sources SET last_run_at=?, last_status='error', last_error=?,
                       consecutive_failures=?, next_run_at=?, last_http_status=? WHERE key=?""",
                    (finished, err_text, failures, next_run, http_status, source["key"]),
                )
                conn.execute(
                    """INSERT INTO source_runs(source_key,run_at,status,http_status,latency_ms,items,new_items,error_kind,error)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (source["key"], finished, "error", http_status, latency_ms, 0, 0, err_kind, err_text),
                )
                conn.commit()
                stats["sources"][source["key"]] = {
                    "error": str(e)[:300], "error_kind": err_kind, "failures": failures,
                    "next_run_at": next_run, "ms": latency_ms,
                }
                stats["errors"].append(f"{source['key']}: {err_kind}: {str(e)[:180]}")
            finally:
                conn.close()

        await asyncio.gather(*(run_source(s) for s in sources))
    return stats


async def enrich_content(item: dict[str, Any], conn=None, force: bool = False, client=None) -> str:
    """Fetch and extract main article text and media; returns cached content when present."""
    if not force and item.get("content") and len(item["content"]) > 400:
        return item["content"]
    url = (item.get("request_url") or item.get("canonical_url") or item.get("url"))
    if not url or "github.com" in url or "arxiv.org" in url:
        return item.get("content") or item.get("excerpt") or ""
    fetched = False
    text = ""
    media_rows: list[dict[str, Any]] = []
    own_client = client is None
    if own_client:
        lookup_conn = conn or db.connect()
        own_lookup = conn is None
        try:
            mode = proxy_mode_for_item(lookup_conn, item)
        finally:
            if own_lookup:
                lookup_conn.close()

        async def get_page(c: httpx.AsyncClient) -> str:
            rr = await c.get(
                url, headers={"User-Agent": config.USER_AGENT}, follow_redirects=True
            )
            rr.raise_for_status()
            return rr.text
    try:
        if own_client:
            html_text = await net.run_with_mode(
                mode, get_page, follow_redirects=True,
                timeout=httpx.Timeout(15, connect=4),
                headers={"User-Agent": config.USER_AGENT},
            )
        else:
            r = await client.get(url)
            r.raise_for_status()
            html_text = r.text
        anchor = str(item.get("section_anchor") or "")
        if anchor:
            section_text, section_html = extract_section(
                html_text, anchor=anchor, title=str(item.get("title") or "")
            )
            if section_html:
                text = section_text or trafilatura.extract(
                    section_html, include_comments=False, include_tables=False,
                    favor_precision=True,
                ) or ""
                media_rows = media_mod.extract_from_html(section_html, url)
            else:
                # A fragment link points to one version; do not fall back to the whole page.
                text = ""
                media_rows = []
        else:
            text = trafilatura.extract(
                html_text, include_comments=False, include_tables=False,
                favor_precision=True,
            ) or ""
            text = re.sub(r"\s+", " ", text).strip()
            media_rows = media_mod.extract_from_html(html_text, url)
        fetched = True
    except Exception:
        text = ""
    own = conn is None
    target = conn or db.connect()
    try:
        if fetched:
            target.execute(
                """UPDATE items SET
                     content=CASE WHEN length(COALESCE(content,''))<length(?) THEN ? ELSE content END,
                     media_checked_at=?, media_attempts=COALESCE(media_attempts,0)+1 WHERE id=?""",
                (text[:20000], text[:20000], db.now(), item["id"]),
            )
            if media_rows:
                media_mod.save_candidates(target, int(item["id"]), media_rows, source_url=url)
        else:
            target.execute(
                "UPDATE items SET media_attempts=COALESCE(media_attempts,0)+1 WHERE id=?",
                (item["id"],),
            )
        target.commit()
    finally:
        if own:
            target.close()
    return text[:20000]
