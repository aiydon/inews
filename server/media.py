from __future__ import annotations

import asyncio
import hashlib
import html
import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

from . import config, db

IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/avif": "avif",
}
VIDEO_TYPES = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
}
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")
VIDEO_HOSTS = (
    "youtube.com", "youtu.be", "bilibili.com", "vimeo.com", "v.qq.com",
    "youku.com", "ixigua.com", "douyin.com",
)
SKIP_IMAGE_RE = re.compile(
    r"(avatar|logo|icon|emoji|qrcode|qr-code|sprite|spacer|tracking|pixel|badge)",
    re.I,
)
SKIP_URL_RE = re.compile(
    r"(?:^|[/_.-])(logo|avatar|icon|sprite|qrcode|qr-code)(?:[/_.-]|$)|\.svg(?:$|\?)|/1x1|/emoji/|gravatar\.com|s\.w\.org/images/core/emoji",
    re.I,
)
VIDEO_URL_RE = re.compile(r"\.(mp4|webm|mov)(?:$|\?)", re.I)


def _clean_url(raw: str | None, base: str = "") -> str:
    if not raw:
        return ""
    value = html.unescape(str(raw).strip().strip("\"'"))
    if not value or value.startswith(("data:", "blob:", "javascript:")):
        return ""
    if value.startswith("//"):
        value = "https:" + value
    try:
        url = urljoin(base, value) if base else value
        p = urlparse(url)
    except Exception:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    if p.netloc.lower() == "aihot.news" and p.path.startswith("/api/img-proxy"):
        params = dict(parse_qsl(p.query, keep_blank_values=False))
        original = params.get("u") or params.get("url") or ""
        if original.startswith(("http://", "https://")):
            return _clean_url(original)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
             if not k.lower().startswith("utm_")]
    return urlunparse((p.scheme, p.netloc.lower(), p.path, "", urlencode(query), ""))


def _canonical(url: str) -> str:
    return _clean_url(url) or url


def _int_dim(v: Any) -> int | None:
    try:
        n = int(str(v).strip().lower().replace("px", ""))
        return n if 0 < n <= 20000 else None
    except Exception:
        return None


def _is_video_host(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(h in host for h in VIDEO_HOSTS)


def _youtube_embed(url: str) -> str:
    try:
        p = urlparse(url)
    except Exception:
        return ""
    host = p.netloc.lower()
    vid = ""
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        if p.path.startswith("/watch"):
            vid = dict(parse_qsl(p.query)).get("v", "")
        elif p.path.startswith("/v/") or p.path.startswith("/embed/"):
            parts = [x for x in p.path.split("/") if x]
            vid = parts[1] if len(parts) > 1 else ""
    elif "youtu.be" in host:
        vid = p.path.lstrip("/").split("/")[0]
    if vid:
        return f"https://www.youtube.com/embed/{vid}"
    return ""


def _add(
    out: list[dict[str, Any]],
    seen: set[str],
    raw_url: Any,
    kind: str,
    base: str,
    alt: str = "",
    caption: str = "",
    width: Any = None,
    height: Any = None,
    max_items: int = 18,
) -> None:
    if len(out) >= max_items:
        return
    url = _clean_url(str(raw_url) if raw_url else "", base)
    if not url:
        return
    if kind == "image":
        if SKIP_URL_RE.search(url):
            return
        w, h = _int_dim(width), _int_dim(height)
        if (w and w < 60) or (h and h < 60):
            return
        width, height = w, h
    elif kind == "video":
        width, height = _int_dim(width), _int_dim(height)
    canon = _canonical(url)
    if canon in seen:
        return
    seen.add(canon)
    out.append({
        "url": url,
        "kind": kind,
        "alt": re.sub(r"\s+", " ", alt or "").strip()[:240],
        "caption": re.sub(r"\s+", " ", caption or "").strip()[:400],
        "width": width,
        "height": height,
    })


def extract_from_html(html_text: str, base_url: str = "") -> list[dict[str, Any]]:
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "lxml")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    for sel, attr in (
        ('meta[property="og:image"]', "content"),
        ('meta[property="og:image:secure_url"]', "content"),
        ('meta[name="twitter:image"]', "content"),
        ('meta[name="twitter:image:src"]', "content"),
        ('link[rel="image_src"]', "href"),
    ):
        for el in soup.select(sel)[:2]:
            _add(out, seen, el.get(attr), "image", base_url, max_items=6)

    for sel in ('meta[property="og:video"]', 'meta[property="og:video:secure_url"]',
                'meta[name="twitter:player:stream"]'):
        for el in soup.select(sel)[:2]:
            _add(out, seen, el.get("content"), "video", base_url, max_items=8)
    for el in soup.select('meta[name="twitter:player"]')[:2]:
        src = _clean_url(str(el.get("content") or ""), base_url)
        if src and _is_video_host(src):
            _add(out, seen, src, "embed", base_url, max_items=8)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or "{}")
        except Exception:
            continue

        def walk(node: Any) -> None:
            if isinstance(node, list):
                for item in node:
                    walk(item)
                return
            if not isinstance(node, dict):
                return
            types = node.get("@type")
            type_values = types if isinstance(types, list) else [types]
            if any(str(t).lower() == "videoobject" for t in type_values if t):
                _add(out, seen, node.get("thumbnailUrl"), "image", base_url, max_items=10)
                _add(out, seen, node.get("contentUrl"), "video", base_url,
                     alt=str(node.get("name") or ""), caption=str(node.get("description") or ""),
                     width=node.get("width"), height=node.get("height"), max_items=10)
                _add(out, seen, node.get("embedUrl"), "embed", base_url,
                     alt=str(node.get("name") or ""), caption=str(node.get("description") or ""),
                     max_items=10)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)

        walk(data)

    scope = (
        soup.select_one("article")
        or soup.select_one("main")
        or soup.select_one('[class*="article"], [class*="content"], [class*="post"], [class*="entry"]')
        or soup
    )
    for img in scope.find_all("img"):
        src = (
            img.get("data-src") or img.get("data-original") or img.get("data-lazy-src")
            or img.get("data-url") or img.get("src") or ""
        )
        if not src and img.get("srcset"):
            src = str(img["srcset"]).split(",")[0].strip().split(" ")[0]
        classes = " ".join(img.get("class") or [])
        if SKIP_IMAGE_RE.search(classes) or SKIP_IMAGE_RE.search(str(img.get("id") or "")):
            continue
        caption = ""
        parent = img.parent
        for _ in range(2):
            if parent is None:
                break
            cap = parent.find("figcaption") if hasattr(parent, "find") else None
            if cap:
                caption = cap.get_text(" ", strip=True)
                break
            parent = getattr(parent, "parent", None)
        _add(
            out, seen, src, "image", base_url,
            alt=str(img.get("alt") or ""),
            caption=caption,
            width=img.get("width"),
            height=img.get("height"),
        )

    for video in soup.find_all("video"):
        _add(out, seen, video.get("poster"), "image", base_url, max_items=20)
        for attr in ("src", "data-src", "data-lazy-src"):
            _add(out, seen, video.get(attr), "video", base_url, max_items=20)
        for source in video.find_all("source"):
            _add(out, seen, source.get("src") or source.get("data-src"), "video", base_url, max_items=20)

    for iframe in soup.find_all("iframe"):
        raw = iframe.get("src") or iframe.get("data-src") or iframe.get("data-lazy-src") or ""
        src = _clean_url(str(raw), base_url)
        if src and _is_video_host(src):
            _add(out, seen, src, "embed", base_url, caption=str(iframe.get("title") or ""), max_items=16)
    return out[:20]


def extract_from_feed(entry: Any, base_url: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    base = entry.get("link") if hasattr(entry, "get") else ""
    base = base or base_url
    yt_embed = _youtube_embed(str(base or ""))
    if yt_embed:
        _add(out, seen, yt_embed, "embed", base_url, max_items=14)

    has_content_image = False
    for item in entry.get("media_content") or []:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or item.get("href")
        medium = str(item.get("medium") or "").lower()
        mime = str(item.get("type") or "").lower()
        kind = "video" if medium == "video" or mime.startswith("video/") else "image"
        if medium == "audio" or mime.startswith("audio/"):
            continue
        embed_url = _youtube_embed(str(url or ""))
        if embed_url:
            kind = "embed"
            url = embed_url
        elif kind == "image":
            has_content_image = True
        _add(out, seen, url, kind, base_url, width=item.get("width"), height=item.get("height"), max_items=14)

    if not has_content_image:
        thumbs = list(entry.get("media_thumbnail") or []) + list(entry.get("media_thumbnails") or [])
        for item in thumbs:
            if isinstance(item, dict):
                _add(out, seen, item.get("url"), "image", base_url, width=item.get("width"),
                     height=item.get("height"), max_items=14)

    image_meta = entry.get("image")
    if isinstance(image_meta, dict):
        _add(out, seen, image_meta.get("href") or image_meta.get("url"), "image", base_url, max_items=14)

    for item in list(entry.get("enclosures") or []) + list(entry.get("links") or []):
        if not isinstance(item, dict):
            continue
        mime = str(item.get("type") or "").lower()
        rel = str(item.get("rel") or "").lower()
        href = item.get("href") or item.get("url")
        if not href:
            continue
        if mime.startswith("image/") or (rel == "enclosure" and href and href.lower().split("?")[0].endswith(IMAGE_EXTS)):
            _add(out, seen, href, "image", base_url, max_items=14)
        elif mime.startswith("video/") or (rel == "enclosure" and VIDEO_URL_RE.search(href)):
            _add(out, seen, href, "video", base_url, max_items=14)

    html_parts = [entry.get("summary") or entry.get("description") or ""]
    for c in entry.get("content") or []:
        if isinstance(c, dict) and c.get("value"):
            html_parts.append(c["value"])
    for part in html_parts[:2]:
        if isinstance(part, str) and part:
            for cand in extract_from_html(part, base_url=base)[:10]:
                _add(out, seen, cand["url"], cand["kind"], base_url, alt=cand.get("alt", ""),
                     caption=cand.get("caption", ""), width=cand.get("width"), height=cand.get("height"),
                     max_items=20)
    return out[:20]


def save_candidates(
    conn,
    item_id: int,
    candidates: list[dict[str, Any]] | None,
    source_url: str = "",
) -> int:
    if not candidates:
        return 0
    now = db.now()
    saved = 0
    for pos, cand in enumerate(candidates[: config.MAX_MEDIA_PER_ITEM]):
        kind = str(cand.get("kind") or "image")
        if kind not in {"image", "video", "embed"}:
            continue
        url = _clean_url(cand.get("url"), source_url)
        if not url:
            continue
        canon = _canonical(url)
        row = conn.execute("SELECT id FROM media WHERE canonical_url=?", (canon,)).fetchone()
        if row:
            media_id = int(row["id"])
        else:
            cur = conn.execute(
                """INSERT INTO media(canonical_url,url,kind,width,height,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (canon, url, kind, cand.get("width"), cand.get("height"),
                 "embed" if kind == "embed" else "pending", now, now),
            )
            media_id = int(cur.lastrowid)
            saved += 1
        conn.execute(
            """INSERT OR IGNORE INTO item_media(item_id,media_id,position,alt,caption,source_url)
               VALUES(?,?,?,?,?,?)""",
            (item_id, media_id, pos, str(cand.get("alt") or "")[:240],
             str(cand.get("caption") or "")[:400], source_url or ""),
        )
    return saved


def select_need_enrich(limit: int = 12, days: int = 7) -> list[dict[str, Any]]:
    from datetime import UTC, datetime, timedelta
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT i.id, i.url, i.canonical_url, i.content, i.story_id, i.source_key,
                      src.name source_name
               FROM items i
               JOIN stories s ON s.id=i.story_id
               JOIN sources src ON src.key=i.source_key
               WHERE i.media_checked_at IS NULL
                 AND i.source_key!='github' AND i.source_key NOT LIKE 'arxiv%'
                 AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
                 AND NOT EXISTS (SELECT 1 FROM item_media im WHERE im.item_id=i.id)
               ORDER BY CASE s.status WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1 ELSE 2 END,
                        s.heat DESC, i.published_at DESC
               LIMIT ?""",
            (cutoff, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _safe_host(host: str) -> bool:
    if not host:
        return False
    low = host.lower().strip("[]")
    if low in {"localhost", "localhost.localdomain"} or low.endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except Exception:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


async def _host_ok(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if not host:
        return False
    return await asyncio.to_thread(_safe_host, host)


def _save_bytes(canonical: str, data: bytes, ext: str) -> str:
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:28]
    sub = digest[:2]
    rel = f"{sub}/{digest}.{ext}"
    path = config.MEDIA / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return rel


async def _download_media(client: httpx.AsyncClient, row: dict[str, Any]) -> dict[str, Any]:
    media_id = int(row["id"])
    kind = str(row.get("kind") or "image")
    url = str(row.get("url") or "")
    if kind == "embed":
        return {"id": media_id, "status": "embed", "local_path": "", "mime": "", "bytes": 0, "error": ""}
    if not url or not await _host_ok(url):
        return {"id": media_id, "status": "failed", "local_path": "", "mime": "", "bytes": 0,
                "error": "unsafe or empty media url"}
    headers = {"User-Agent": config.USER_AGENT}
    if row.get("source_url"):
        try:
            headers["Referer"] = str(row["source_url"])
        except Exception:
            pass
    try:
        async with asyncio.timeout(25):
          async with client.stream("GET", url, headers=headers, timeout=httpx.Timeout(15, connect=7)) as resp:
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            clen = int(resp.headers.get("content-length") or 0)
            if kind == "image":
                if ctype == "image/svg+xml" or (ctype and not ctype.startswith("image/")):
                    return {"id": media_id, "status": "failed", "local_path": "", "mime": ctype,
                            "bytes": 0, "error": f"unsupported content type {ctype}"}
                limit = config.MEDIA_MAX_IMAGE_BYTES
                if clen > limit:
                    return {"id": media_id, "status": "failed", "local_path": "", "mime": ctype,
                            "bytes": 0, "error": "image too large"}
                ext = IMAGE_TYPES.get(ctype) or next(
                    (e[1:] for e in IMAGE_EXTS if urlparse(url).path.lower().endswith(e)), "jpg"
                )
            else:
                limit = config.MEDIA_MAX_VIDEO_BYTES
                if clen > limit or not (ctype.startswith("video/") or VIDEO_URL_RE.search(url)):
                    return {"id": media_id, "status": "remote", "local_path": "", "mime": ctype,
                            "bytes": clen, "error": ""}
                ext = VIDEO_TYPES.get(ctype) or next(
                    (e[1:] for e in (".mp4", ".webm", ".mov") if urlparse(url).path.lower().endswith(e)), "mp4"
                )
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    if kind == "video":
                        return {"id": media_id, "status": "remote", "local_path": "", "mime": ctype,
                                "bytes": clen or total, "error": ""}
                    return {"id": media_id, "status": "failed", "local_path": "", "mime": ctype,
                            "bytes": total, "error": "media too large"}
                chunks.append(chunk)
            data = b"".join(chunks)
            if not data:
                return {"id": media_id, "status": "failed", "local_path": "", "mime": ctype,
                        "bytes": 0, "error": "empty response"}
            rel = _save_bytes(str(row.get("canonical_url") or url), data, ext)
            return {"id": media_id, "status": "cached", "local_path": rel, "mime": ctype,
                    "bytes": len(data), "error": ""}
    except Exception as e:
        return {"id": media_id, "status": "failed", "local_path": "", "mime": "",
                "bytes": 0, "error": f"{type(e).__name__}: {str(e)[:180]}"}


async def cache_pending(
    limit: int = 40,
    digest_only: bool = False,
    days: int = 7,
) -> dict[str, Any]:
    from datetime import UTC, datetime, timedelta

    conn = db.connect()
    try:
        if digest_only:
            cutoff = (datetime.now(UTC) - timedelta(days=max(1, days))).isoformat(timespec="seconds")
            rows = [dict(r) for r in conn.execute(
                """SELECT m.*, (SELECT im.source_url FROM item_media im
                                WHERE im.media_id=m.id LIMIT 1) source_url
                   FROM media m WHERE m.status='pending'
                     AND EXISTS (
                       SELECT 1 FROM item_media im2
                       JOIN items i2 ON i2.id=im2.item_id
                       JOIN stories s ON s.id=i2.story_id
                       WHERE im2.media_id=m.id
                         AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
                         AND (s.status IN ('verified','mostly') OR s.category='开源项目')
                     )
                   ORDER BY m.id DESC LIMIT ?""",
                (cutoff, limit),
            )]
        else:
            rows = [dict(r) for r in conn.execute(
                """SELECT m.*, (SELECT im.source_url FROM item_media im
                                WHERE im.media_id=m.id LIMIT 1) source_url
                   FROM media m WHERE m.status='pending'
                   ORDER BY m.id DESC LIMIT ?""",
                (limit,),
            )]
    finally:
        conn.close()
    if not rows:
        return {"checked": 0, "cached": 0, "remote": 0, "failed": 0, "embed": 0}
    sem = asyncio.Semaphore(5)
    async with httpx.AsyncClient(follow_redirects=True, headers={"User-Agent": config.USER_AGENT}) as client:
        async def one(row: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                return await _download_media(client, row)
        results = await asyncio.gather(*(one(r) for r in rows))
    now = db.now()
    counts = {"cached": 0, "remote": 0, "failed": 0, "embed": 0}
    conn = db.connect()
    try:
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            conn.execute(
                """UPDATE media SET status=?, local_path=?, mime=?, bytes=?, error=?, updated_at=?
                   WHERE id=?""",
                (r["status"], r.get("local_path") or "", r.get("mime") or "",
                 int(r.get("bytes") or 0), r.get("error") or "", now, r["id"]),
            )
        conn.commit()
    finally:
        conn.close()
    return {"checked": len(rows), **counts}


def for_story(conn, story_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT m.id, m.url, m.canonical_url, m.kind, m.mime, m.width, m.height,
                  m.bytes, m.local_path, m.status,
                  im.alt, im.caption, im.source_url, im.position,
                  src.name source_name
           FROM media m
           JOIN item_media im ON im.media_id=m.id
           JOIN items i ON i.id=im.item_id
           LEFT JOIN sources src ON src.key=i.source_key
           WHERE i.story_id=? AND m.status IN ('cached','remote','embed')
           ORDER BY CASE m.kind WHEN 'video' THEN 0 WHEN 'embed' THEN 1 WHEN 'image' THEN 2 ELSE 3 END,
                    CASE m.status WHEN 'cached' THEN 0 WHEN 'remote' THEN 1
                                      WHEN 'embed' THEN 2 ELSE 3 END,
                    COALESCE(src.is_primary, 0) DESC, COALESCE(src.weight, 0) DESC,
                    im.position, m.id""",
        (story_id,),
    ).fetchall()
    seen: set[int] = set()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        mid = int(d["id"])
        if mid in seen:
            continue
        seen.add(mid)
        out.append({
            "id": mid,
            "url": d["url"],
            "local_path": d.get("local_path") or "",
            "kind": d.get("kind") or "image",
            "mime": d.get("mime") or "",
            "width": d.get("width"),
            "height": d.get("height"),
            "bytes": int(d.get("bytes") or 0),
            "status": d.get("status") or "pending",
            "alt": d.get("alt") or "",
            "caption": d.get("caption") or "",
            "source_url": d.get("source_url") or "",
            "source_name": d.get("source_name") or "",
        })
    return out
