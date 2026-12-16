from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import feedparser
import httpx
import trafilatura
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from . import config, dates, db
from . import media as media_mod

TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid",
    "gclid", "ref", "source", "spm", "from", "share_token", "share_source",
}

EN_TERMS = [
    "artificial intelligence", " ai ", "llm", "large language model", "openai", "anthropic",
    "deepseek", "gemini", "claude", "chatgpt", "deepmind", "machine learning", "neural",
    "agent", "agi", "nvidia", "gpu", "model", "robot", "transformer", "reasoning",
]
ZH_TERMS = [
    "人工智能", "大模型", "智能体", "多模态", "具身智能", "算力", "芯片", "机器学习",
    "深度学习", "神经网络", "生成式", "英伟达", "开源模型", "大语言模型", "推理模型",
]

FILTER_SOURCES = {
    "ithome", "cnbc_tech", "leiphone", "infoq", "techcrunch_ai", "sifted", "techeu",
    "techinasia", "aimindia", "tmtpost", "ifanr", "nature", "science",
}

# Official / first-hand sites without a usable feed. Each entry is a path fragment
# that identifies an article link on the index page (source -> patterns).
HTML_LINK_PATHS = {
    "kimi_blog": ("/blog/",),
    "minimax_blog": ("/blog/", "/news/"),
    "anthropic_news": ("/news/",),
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
    try:
        p = urlparse(u.strip())
        if not p.scheme:
            return u.strip()
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False) if k.lower() not in TRACKING]
        path = p.path.rstrip("/") or "/"
        return urlunparse((p.scheme, p.netloc.lower(), path, "", urlencode(q), ""))
    except Exception:
        return u.strip()


def iso(dt: datetime | None) -> str:
    if not dt:
        dt = datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_date(v: Any) -> str:
    if v is None or (isinstance(v, str) and not v.strip()):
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
    if status != dates.UPDATED_ONLY:
        updated = ""
    return published, updated, status, source_name or status


def store_item(conn, *, source: dict[str, Any], url: str, title: str, excerpt: str = "",
               content: str = "", author: str = "", published_at: str | None = None,
               external_id: str = "", raw: str = "", refresh: bool = False,
               media: list[dict[str, Any]] | None = None,
               source_updated_at: str | None = None, date_status: str = "",
               date_source: str = "") -> int | None:
    title = clean_text(title, 400)
    if not title or not url:
        return None
    cu = canonical_url(url)
    if not cu.startswith("http"):
        return None
    new_published, new_updated, new_status, new_source = _date_values(
        published_at, source_updated_at, date_status, date_source
    )
    existing = conn.execute(
        """SELECT id, published_at, fetched_at, date_status, date_source, source_updated_at
           FROM items WHERE canonical_url=?""",
        (cu,),
    ).fetchone()
    if existing:
        old = dates.infer_item_date(dict(existing))
        update_date = False
        if new_status == dates.RELIABLE and (refresh or not old["date_reliable"]):
            update_date = True
        elif new_status == dates.UPDATED_ONLY and not old["date_reliable"] and not old["source_updated_at"]:
            update_date = True
        if refresh:
            if update_date:
                conn.execute(
                    """UPDATE items SET title=?, excerpt=?, content=?, author=?, published_at=?,
                       source_updated_at=?, date_status=?, date_source=?,
                       external_id=?, fingerprint=?, title_norm=?, raw=? WHERE id=?""",
                    (title, clean_text(excerpt, 2000), content, clean_text(author, 200),
                     new_published, new_updated, new_status, new_source,
                     external_id, fingerprint(title), norm_title(title), raw[:6000], existing["id"]),
                )
            else:
                conn.execute(
                    """UPDATE items SET title=?, excerpt=?, content=?, author=?,
                       external_id=?, fingerprint=?, title_norm=?, raw=? WHERE id=?""",
                    (title, clean_text(excerpt, 2000), content, clean_text(author, 200),
                     external_id, fingerprint(title), norm_title(title), raw[:6000], existing["id"]),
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
                       date_source=? WHERE id=?""",
                    (new_published, new_updated, new_status, new_source, existing["id"]),
                )
        if media:
            media_mod.save_candidates(conn, int(existing["id"]), media, source_url=url)
        return None
    cur = conn.execute(
        """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
           published_at,fetched_at,lang,is_primary,fingerprint,title_norm,raw,
           date_status,date_source,source_updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source["key"], external_id, url, cu, title, clean_text(excerpt, 2000), content,
         clean_text(author, 200), new_published, db.now(), source["lang"],
         source["is_primary"], fingerprint(title), norm_title(title), raw[:6000],
         new_status, new_source, new_updated),
    )
    item_id = int(cur.lastrowid) if cur.lastrowid else None
    if item_id and media:
        media_mod.save_candidates(conn, item_id, media, source_url=url)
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
        out.append({
            "url": link, "title": title, "excerpt": summary, "content": content,
            "author": e.get("author", "") or source_title, "published_at": published,
            "source_updated_at": source_updated,
            "date_status": dates.RELIABLE if published else (
                dates.UPDATED_ONLY if source_updated else dates.MISSING
            ),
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
    for attempt in range(3):
        for url in urls:
            try:
                r = await client.get(
                    url, headers={"User-Agent": config.USER_AGENT}, follow_redirects=True
                )
                r.raise_for_status()
                rows = _feed_entries(r.content, source)
                if rows or len(urls) == 1:
                    return rows
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as e:
                last_error = e
        if attempt < 2:
            await asyncio.sleep(0.5 * (attempt + 1))
    if last_error is not None:
        raise last_error
    raise RuntimeError("feed fetch failed")


_HTML_DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")


def _html_context_date(node: Any) -> str:
    cur = node
    for _ in range(3):
        cur = getattr(cur, "parent", None)
        if cur is None:
            break
        text = cur.get_text(" ", strip=True)
        if len(text) > 360:
            break
        m = _HTML_DATE_RE.search(text)
        if m:
            try:
                return parse_date(f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")
            except Exception:
                pass
    return ""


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
        date_source = ""
        m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", title)
        if m:
            published = parse_date(m.group(1))
            date_source = "html_title_date"
            title = re.sub(r"\s+" + re.escape(m.group(1)) + r".*$", "", title).strip()
        if not published:
            published = _html_context_date(a)
            if published:
                date_source = "html_context"
        title = re.sub(r"\s+Learn More\s*>?$", "", title, flags=re.I).strip()
        if len(title) < 8:
            continue
        seen.add(url)
        if source["key"] in FILTER_SOURCES and not is_relevant(title):
            continue
        out.append({
            "url": url, "title": title, "excerpt": "",
            "published_at": published,
            "date_status": dates.RELIABLE if published else dates.MISSING,
            "date_source": date_source or "html_link_missing",
            "external_id": p.path,
        })
        if len(out) >= limit:
            break
    return out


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
        m = _HTML_DATE_RE.search(text)
        if m:
            try:
                return parse_date(f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")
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
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
        out.append({
            "url": f"{source['home']}?entry={date}-{slug}",
            "title": title[:300],
            "excerpt": clean_text(text, 1200),
            "content": clean_text(text, 8000),
            "published_at": published,
            "external_id": f"{date}:{title}",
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
        published = parse_date(it.get("publishedAt") or it.get("discoveredAt"))
        if not published:
            continue
        out.append({
            "url": url, "title": title, "excerpt": summary, "content": content,
            "author": ((it.get("source") or {}).get("name") or ""),
            "published_at": published,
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
        published = parse_date(it.get("latestAt") or it.get("discoveredAt"))
        if not published:
            continue
        out.append({
            "url": url, "title": title, "excerpt": excerpt, "content": content,
            "author": "AIHOT 热点榜",
            "published_at": published,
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

async def ingest_all() -> dict[str, Any]:
    conn = db.connect()
    sources = source_rows(conn)
    conn.close()
    stats: dict[str, Any] = {"fetched": 0, "new_items": 0, "sources": {}, "errors": []}
    sem = asyncio.Semaphore(6)
    headers = {"User-Agent": config.USER_AGENT}
    load_topic_terms()

    async with httpx.AsyncClient(
        follow_redirects=True, timeout=httpx.Timeout(30, connect=10), headers=headers
    ) as client:
        async def run_source(source: dict[str, Any]) -> None:
            nonlocal stats
            started = time.monotonic()
            conn = db.connect()
            try:
                async with sem:
                    kind = source["kind"]
                    if kind == "rss":
                        rows = await fetch_rss(client, source)
                    elif kind == "html_links":
                        known = {
                            r["url"] for r in conn.execute(
                                "SELECT url FROM items WHERE source_key=?", (source["key"],)
                            )
                        }
                        rows = await fetch_html_links(client, source, known)
                    elif kind == "markdown_updates":
                        rows = await fetch_markdown_updates(client, source)
                    elif kind == "hackernews":
                        rows = await fetch_hn(client)
                    elif kind == "arxiv":
                        rows = await fetch_arxiv(client)
                    elif kind == "github":
                        rows = await fetch_github(client)
                    elif kind == "aihot_items":
                        rows = await fetch_aihot_items(client, source)
                    elif kind == "aihot_hot":
                        rows = await fetch_aihot_hot(client, source)
                    else:
                        rows = []
                new = 0
                refresh = kind in {"aihot_items", "aihot_hot"}
                for row in rows:
                    if store_item(conn, source=source, refresh=refresh, **row):
                        new += 1
                conn.execute(
                    """UPDATE sources SET last_run_at=?, last_status='ok', last_error='',
                       item_count=(SELECT COUNT(*) FROM items WHERE source_key=?) WHERE key=?""",
                    (db.now(), source["key"], source["key"]),
                )
                conn.commit()
                stats["fetched"] += len(rows)
                stats["new_items"] += new
                stats["sources"][source["key"]] = {"items": len(rows), "new": new,
                                                   "ms": int((time.monotonic() - started) * 1000)}
            except Exception as e:
                conn.rollback()
                conn.execute(
                    "UPDATE sources SET last_run_at=?, last_status='error', last_error=? WHERE key=?",
                    (db.now(), f"{type(e).__name__}: {e}"[:400], source["key"]),
                )
                conn.commit()
                stats["sources"][source["key"]] = {"error": str(e)[:300]}
                stats["errors"].append(
                    f"{source['key']}: {type(e).__name__}: {str(e)[:180]}"
                )
            finally:
                conn.close()

        await asyncio.gather(*(run_source(s) for s in sources))
    return stats


async def enrich_content(item: dict[str, Any], conn=None, force: bool = False, client=None) -> str:
    """Fetch and extract main article text and media; returns cached content when present."""
    if not force and item.get("content") and len(item["content"]) > 400:
        return item["content"]
    url = item.get("canonical_url") or item.get("url")
    if not url or "github.com" in url or "arxiv.org" in url:
        return item.get("content") or item.get("excerpt") or ""
    fetched = False
    text = ""
    media_rows: list[dict[str, Any]] = []
    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(15, connect=4),
            headers={"User-Agent": config.USER_AGENT},
        )
    try:
        r = await client.get(url)
        r.raise_for_status()
        text = trafilatura.extract(
            r.text, include_comments=False, include_tables=False,
            favor_precision=True,
        ) or ""
        text = re.sub(r"\s+", " ", text).strip()
        media_rows = media_mod.extract_from_html(r.text, url)
        fetched = True
    except Exception:
        text = ""
    finally:
        if own_client:
            await client.aclose()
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
