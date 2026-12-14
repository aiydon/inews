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

from . import config, db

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
    "zhidx": ("/p/",),
}

_AI_RE = re.compile(
    r"(?i)(?<![a-z])(ai|agi|llm|llms|openai|anthropic|deepseek|gemini|claude|chatgpt|"
    r"deepmind|nvidia|cuda|transformer|agentic|multimodal|gpt-?[0-9o]|qwen|llama)(?![a-z])"
    r"|人工智能|大模型|智能体|多模态|具身智能|算力|大语言模型|生成式|机器学习|深度学习|模型"
)


_TOPIC_TERMS: list[str] = []
_LATIN_TERM = re.compile(r"^[A-Za-z0-9 .+_-]+$")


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
    if not v:
        return db.now()
    try:
        if isinstance(v, (int, float)):
            return iso(datetime.fromtimestamp(v, UTC))
        dt = dateparser.parse(str(v))
        return iso(dt)
    except Exception:
        return db.now()


def source_rows(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM sources WHERE enabled=1 ORDER BY key")]


def store_item(conn, *, source: dict[str, Any], url: str, title: str, excerpt: str = "",
               content: str = "", author: str = "", published_at: str | None = None,
               external_id: str = "", raw: str = "") -> int | None:
    title = clean_text(title, 400)
    if not title or not url:
        return None
    cu = canonical_url(url)
    if not cu.startswith("http"):
        return None
    existing = conn.execute("SELECT id FROM items WHERE canonical_url=?", (cu,)).fetchone()
    if existing:
        if content:
            conn.execute(
                "UPDATE items SET content=CASE WHEN length(content)<length(?) THEN ? ELSE content END WHERE id=?",
                (content, content, existing["id"]),
            )
        return None
    cur = conn.execute(
        """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
           published_at,fetched_at,lang,is_primary,fingerprint,title_norm,raw)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source["key"], external_id, url, cu, title, clean_text(excerpt, 2000), content,
         clean_text(author, 200), published_at or db.now(), db.now(), source["lang"],
         source["is_primary"], fingerprint(title), norm_title(title), raw[:6000]),
    )
    return int(cur.lastrowid) if cur.lastrowid else None


def _feed_entries(xml: bytes, source: dict[str, Any]) -> list[dict[str, Any]]:
    parsed = feedparser.parse(xml)
    out = []
    cutoff = datetime.now(UTC) - timedelta(days=5)
    limit = int(source.get("max_items") or 80)
    for e in parsed.entries[: max(limit, 1)]:
        title = e.get("title", "")
        link = e.get("link", "")
        summary = e.get("summary", "") or e.get("description", "")
        if not link:
            continue
        published = parse_date(e.get("published") or e.get("updated") or e.get("created_parsed"))
        try:
            if dateparser.parse(published) < cutoff:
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
            "author": e.get("author", ""), "published_at": published,
            "external_id": e.get("id", ""),
        })
    return out


async def fetch_rss(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT}, follow_redirects=True)
    r.raise_for_status()
    return _feed_entries(r.content, source)


def _html_links(html_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "lxml")
    base = source["url"]
    base_host = urlparse(base).netloc.replace("www.", "")
    patterns = HTML_LINK_PATHS.get(source["key"], ())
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
        if "/category/" in p.path or "/series/" in p.path:
            continue
        if p.path.rstrip("/") == urlparse(base).path.rstrip("/"):
            continue
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        title = re.sub(r"^(推荐|热点)\s+", "", title)
        if not (8 <= len(title) <= 180) or url in seen:
            continue
        published = ""
        m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", title)
        if m:
            published = parse_date(m.group(1))
            title = re.sub(r"\s+" + re.escape(m.group(1)) + r".*$", "", title).strip()
        title = re.sub(r"\s+Learn More\s*>?$", "", title, flags=re.I).strip()
        if len(title) < 8:
            continue
        seen.add(url)
        if source["key"] in FILTER_SOURCES and not is_relevant(title):
            continue
        out.append({
            "url": url, "title": title, "excerpt": "",
            "published_at": published or db.now(),
            "external_id": p.path,
        })
        if len(out) >= limit:
            break
    return out


async def fetch_html_links(client: httpx.AsyncClient, source: dict[str, Any]) -> list[dict[str, Any]]:
    r = await client.get(source["url"], headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    return _html_links(r.text, source)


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
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
        out.append({
            "url": f"{source['home']}?entry={date}-{slug}",
            "title": title[:300],
            "excerpt": clean_text(text, 1200),
            "content": clean_text(text, 8000),
            "published_at": parse_date(date),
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
            out.append({
                "url": link, "title": title,
                "excerpt": f"Hacker News 热度 {h.get('points', 0)} · {h.get('num_comments', 0)} 条评论",
                "author": h.get("author", ""),
                "published_at": parse_date(h.get("created_at_i")),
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
        out.append({
            "url": link, "title": title, "excerpt": summary,
            "content": clean_text(summary, 4000),
            "author": ", ".join(a.get("name", "") for a in e.get("authors", [])[:4]),
            "published_at": parse_date(e.get("published")),
            "external_id": e.get("id", ""),
        })
    return out


async def fetch_github(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    week = (datetime.now(UTC) - timedelta(days=10)).strftime("%Y-%m-%d")
    q = f"created:>{week} (AI OR LLM OR agent OR model) in:name,description stars:>30"
    url = f"https://api.github.com/search/repositories?q={httpx.QueryParams({'q': q})['q']}&sort=stars&order=desc&per_page=20"
    r = await client.get(url, headers={"Accept": "application/vnd.github+json", "User-Agent": config.USER_AGENT})
    if r.status_code != 200:
        raise RuntimeError(f"github search {r.status_code}")
    out = []
    for repo in r.json().get("items", []):
        name = repo.get("full_name", "")
        desc = repo.get("description") or ""
        if not name or not is_relevant(f"{name} {desc} {repo.get('topics', '')}"):
            continue
        out.append({
            "url": repo["html_url"], "title": f"GitHub · {name}", "excerpt": desc,
            "content": (
                f"{desc}\nStars: {repo.get('stargazers_count')} · Forks: {repo.get('forks_count')} · "
                f"Language: {repo.get('language')} · License: {(repo.get('license') or {}).get('spdx_id')}"
            ),
            "author": (repo.get("owner") or {}).get("login", ""),
            "published_at": parse_date(repo.get("created_at")),
            "external_id": name, "raw": json.dumps(repo, ensure_ascii=False)[:4000],
        })
    return out


# ---------------- Zhihu through kimi-webbridge ----------------

class BridgeError(RuntimeError):
    pass


_BRIDGE_LOCK = asyncio.Lock()
BRIDGE_ARTICLE_HOSTS = {
    "qbitai.com", "ithome.com", "leiphone.com", "infoq.cn", "tmtpost.com", "ifanr.com", "zhihu.com",
}


async def bridge(action: str, args: dict[str, Any]) -> Any:
    body = {"action": action, "args": args, "session": config.BRIDGE_SESSION}
    async with httpx.AsyncClient(timeout=90) as client:
        r = await client.post(f"{config.BRIDGE_URL}/command", json=body)
        r.raise_for_status()
        data = r.json()
    if not data.get("ok"):
        raise BridgeError(str(data.get("error"))[:400])
    return data.get("data")


async def bridge_eval(code: str) -> str:
    data = await bridge("evaluate", {"code": code})
    return data.get("value") or ""


async def fetch_zhihu_hot(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    async with _BRIDGE_LOCK:
        return await _fetch_zhihu_hot_inner()


async def _fetch_zhihu_hot_inner() -> list[dict[str, Any]]:
    try:
        await bridge("navigate", {
            "url": "https://www.zhihu.com/hot", "newTab": False, "group_title": "inews 采集",
        })
    except BridgeError:
        await bridge("navigate", {"url": "https://www.zhihu.com/hot", "newTab": True,
                                  "group_title": "inews 采集"})
    try:
        await bridge("wait", {"selector": ".HotItem", "timeout_ms": 9000})
    except BridgeError:
        await asyncio.sleep(2.2)
    code = """(() => {
      const items = [...document.querySelectorAll('.HotItem')].map(el => {
        const a = el.querySelector('a');
        const title = el.querySelector('.HotItem-title')?.innerText || '';
        const excerpt = el.querySelector('.HotItem-excerpt')?.innerText || '';
        return {title, excerpt, url: a ? a.href : ''};
      });
      return JSON.stringify(items.filter(x => x.title && x.url));
    })()"""
    raw = json.loads(await bridge_eval(code) or "[]")
    out = []
    for x in raw[:50]:
        if not is_relevant(f"{x['title']} {x.get('excerpt', '')}"):
            continue
        out.append({
            "url": x["url"].split("?")[0], "title": x["title"],
            "excerpt": x.get("excerpt", ""), "content": x.get("excerpt", ""),
            "published_at": db.now(),
        })
    return out


async def fetch_zhihu_topic(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    async with _BRIDGE_LOCK:
        return await _fetch_zhihu_topic_inner()


async def _fetch_zhihu_topic_inner() -> list[dict[str, Any]]:
    url = "https://www.zhihu.com/topic/19551275/hot"
    try:
        await bridge("navigate", {"url": url, "newTab": False, "group_title": "inews 采集"})
    except BridgeError:
        await bridge("navigate", {"url": url, "newTab": True, "group_title": "inews 采集"})
    try:
        await bridge("wait", {"selector": ".ContentItem", "timeout_ms": 9000})
    except BridgeError:
        await asyncio.sleep(2.5)
    code = """(() => {
      const cards = [...document.querySelectorAll('.ContentItem')].filter(c => !c.classList.contains('TopicMetaCard-item'));
      return JSON.stringify(cards.slice(0, 30).map(c => {
        const a = c.querySelector('.ContentItem-title a') || c.querySelector('a');
        const t = c.querySelector('.ContentItem-title')?.innerText || c.innerText.split('\\n')[0] || '';
        return {title: t.trim(), url: a ? a.href : '', excerpt: (c.innerText || '').slice(0, 500)};
      }));
    })()"""
    raw = json.loads(await bridge_eval(code) or "[]")
    out = []
    seen = set()
    for x in raw:
        title = x.get("title", "").strip()
        link = x.get("url", "")
        if not title or not link or title in seen:
            continue
        if not is_relevant(f"{title} {x.get('excerpt', '')[:200]}"):
            continue
        seen.add(title)
        out.append({
            "url": link.split("?")[0], "title": title[:300],
            "excerpt": x.get("excerpt", ""), "content": x.get("excerpt", ""),
            "published_at": db.now(),
        })
    return out[:20]


async def fetch_zhihu_search(client: httpx.AsyncClient, conn) -> list[dict[str, Any]]:
    kws = [r["term"] for r in conn.execute(
        "SELECT term FROM keywords WHERE enabled=1 ORDER BY id LIMIT 3")]
    if not kws:
        return []
    out = []
    for term in kws[:2]:
        from urllib.parse import quote
        url = f"https://www.zhihu.com/search?type=content&q={quote(term)}"
        try:
            await bridge("navigate", {"url": url, "newTab": False})
        except BridgeError:
            await bridge("navigate", {"url": url, "newTab": True})
        await asyncio.sleep(2.5)
        code = """(() => {
          const cards = [...document.querySelectorAll('.SearchResult-Card, .Card')];
          const items = cards.map(c => {
            const a = c.querySelector('a');
            return {text: (c.innerText || '').slice(0, 600), url: a ? a.href : ''};
          });
          return JSON.stringify(items);
        })()"""
        try:
            raw = json.loads(await bridge_eval(code) or "[]")
        except Exception:
            continue
        for x in raw[:15]:
            text = x.get("text", "").strip()
            link = x.get("url", "")
            if not text or "搜索结果" in text or not link:
                continue
            if not is_relevant(text):
                continue
            lines = [ln for ln in text.split("\n") if ln.strip()]
            title = max(lines[:3], key=len) if lines else term
            out.append({
                "url": link.split("?")[0], "title": title[:300],
                "excerpt": " ".join(lines)[:800], "content": " ".join(lines)[:4000],
                "published_at": db.now(),
            })
        await asyncio.sleep(1.5)
    return out


# ---------------- orchestration ----------------

async def ingest_all() -> dict[str, Any]:
    conn = db.connect()
    sources = source_rows(conn)
    conn.close()
    stats: dict[str, Any] = {"fetched": 0, "new_items": 0, "sources": {}, "errors": []}
    sem = asyncio.Semaphore(6)
    headers = {"User-Agent": config.USER_AGENT}
    load_topic_terms()

    async with httpx.AsyncClient(follow_redirects=True, timeout=45, headers=headers) as client:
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
                        rows = await fetch_html_links(client, source)
                    elif kind == "markdown_updates":
                        rows = await fetch_markdown_updates(client, source)
                    elif kind == "hackernews":
                        rows = await fetch_hn(client)
                    elif kind == "arxiv":
                        rows = await fetch_arxiv(client)
                    elif kind == "github":
                        rows = await fetch_github(client)
                    elif kind == "zhihu_hot":
                        rows = await fetch_zhihu_hot(client)
                    elif kind == "zhihu_topic":
                        rows = await fetch_zhihu_topic(client)
                    elif kind == "zhihu_search":
                        rows = await fetch_zhihu_search(client, conn)
                    else:
                        rows = []
                new = 0
                for row in rows:
                    if store_item(conn, source=source, **row):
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
                    (db.now(), str(e)[:400], source["key"]),
                )
                conn.commit()
                stats["sources"][source["key"]] = {"error": str(e)[:300]}
                stats["errors"].append(f"{source['key']}: {str(e)[:200]}")
            finally:
                conn.close()

        await asyncio.gather(*(run_source(s) for s in sources))
    return stats


async def bridge_read_page(url: str, max_chars: int = 12000) -> str:
    async with _BRIDGE_LOCK:
        try:
            await bridge("navigate", {"url": url, "newTab": False})
            await asyncio.sleep(1.8)
            data = await bridge("read_page", {"max_chars": max_chars})
            return (data.get("text") or "").strip()
        except Exception:
            return ""


async def enrich_content(item: dict[str, Any], conn=None) -> str:
    """Fetch and extract main article text; returns cached content when present."""
    if item.get("content") and len(item["content"]) > 400:
        return item["content"]
    url = item.get("canonical_url") or item.get("url")
    if not url or "zhihu.com" in url or "github.com" in url or "arxiv.org" in url:
        return item.get("content") or item.get("excerpt") or ""
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=25,
                                     headers={"User-Agent": config.USER_AGENT}) as client:
            r = await client.get(url)
            r.raise_for_status()
        text = trafilatura.extract(
            r.text, include_comments=False, include_tables=False,
            favor_precision=True,
        ) or ""
        text = re.sub(r"\s+", " ", text).strip()
    except Exception:
        text = ""
    if len(text) < 300 and any(h in url for h in BRIDGE_ARTICLE_HOSTS):
        bridge_text = await bridge_read_page(url)
        if len(bridge_text) > len(text):
            text = re.sub(r"[ \t]+", " ", bridge_text).strip()
    if conn is not None and text:
        conn.execute("UPDATE items SET content=? WHERE id=?", (text[:20000], item["id"]))
        conn.commit()
    return text[:20000]
