from __future__ import annotations

import asyncio
import hashlib
import html
import io
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup
from PIL import Image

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
    "youtube.com", "youtube-nocookie.com", "youtu.be", "bilibili.com", "vimeo.com",
    "v.qq.com", "youku.com", "ixigua.com", "douyin.com",
)
SKIP_IMAGE_RE = re.compile(
    r"(avatar|logo|icon|emoji|qrcode|qr[-_]?code|sprite|spacer|tracking|pixel|badge|"
    r"headshot|favicon|placeholder|spinner|loading|share|social|subscribe|advert|sponsor)",
    re.I,
)
SKIP_URL_RE = re.compile(
    r"(?:^|[/_.-])(logo|avatar|icon|sprite|qrcode|qr[-_]?code|favicon|headshot|tracking|pixel)"
    r"(?:[/_.-]|$)|\.svg(?:$|\?)|/1x1|/2x2|/emoji/|gravatar\.com|"
    r"s\.w\.org/images/core/emoji|/include/images/tracking/",
    re.I,
)
MAX_MEDIA_DIMENSION = 20_000
MIN_IMAGE_W = 240
MIN_IMAGE_H = 160
MIN_IMAGE_BYTES = 2000
MAX_IMAGE_PIXELS = 48_000_000
MIN_IMAGE_ASPECT = 0.22
MAX_IMAGE_ASPECT = 4.5
MIN_ANIMATED_GIF_BYTES = 15_000
MIN_VIDEO_W = 320
MIN_VIDEO_H = 180
MIN_VIDEO_SECONDS = 2.0
MIN_VIDEO_BYTES = 50_000
IMAGE_SCORE_WIDTH = 1600
IMAGE_SCORE_HEIGHT = 1000
VIDEO_SCORE_WIDTH = 1920
VIDEO_SCORE_HEIGHT = 1080
SCORE_WIDTH_WEIGHT = 0.6
SCORE_HEIGHT_WEIGHT = 0.4
IMAGE_FORMAT_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
    "AVIF": "image/avif",
}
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
        return n if 0 < n <= MAX_MEDIA_DIMENSION else None
    except Exception:
        return None


def _query_dims(url: str) -> tuple[int | None, int | None]:
    try:
        params = {k.lower(): v for k, v in parse_qsl(urlparse(url).query, keep_blank_values=False)}
    except Exception:
        return None, None
    w = _int_dim(params.get("w") or params.get("width") or params.get("resize_w"))
    h = _int_dim(params.get("h") or params.get("height") or params.get("resize_h"))
    return w, h


def inspect_image(data: bytes) -> tuple[dict[str, Any] | None, str]:
    """Validate an image payload by decoding its real dimensions, not URL metadata."""
    if len(data) < MIN_IMAGE_BYTES:
        return None, f"image too small ({len(data)} bytes)"
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = str(im.format or "").upper()
            width, height = im.size
            frames = int(getattr(im, "n_frames", 1) or 1)
            im.verify()
    except Exception as e:
        return None, f"invalid image: {type(e).__name__}"
    mime = IMAGE_FORMAT_MIME.get(fmt)
    if not mime:
        return None, f"unsupported image format {fmt or 'unknown'}"
    if width < MIN_IMAGE_W or height < MIN_IMAGE_H:
        return None, f"low resolution {width}x{height}"
    if width * height > MAX_IMAGE_PIXELS:
        return None, f"oversized image {width}x{height}"
    ratio = width / max(height, 1)
    if ratio < MIN_IMAGE_ASPECT or ratio > MAX_IMAGE_ASPECT:
        return None, f"extreme aspect ratio {width}x{height}"
    if fmt == "GIF" and (frames <= 1 and len(data) < MIN_ANIMATED_GIF_BYTES):
        return None, "small static gif"
    resolution = (
        SCORE_WIDTH_WEIGHT * min(width, IMAGE_SCORE_WIDTH) / IMAGE_SCORE_WIDTH
        + SCORE_HEIGHT_WEIGHT * min(height, IMAGE_SCORE_HEIGHT) / IMAGE_SCORE_HEIGHT
    ) * 100
    score = round(min(100.0, resolution), 1)
    return {"mime": mime, "width": width, "height": height,
            "duration": 0.0, "quality_score": score}, ""


def _probe_video(path) -> dict[str, Any] | None:
    if not shutil.which("ffprobe"):
        return None
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=20, check=False,
        )
        if proc.returncode != 0:
            return None
        data = json.loads(proc.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        fmt = data.get("format") or {}
        return {
            "width": int(stream.get("width") or 0),
            "height": int(stream.get("height") or 0),
            "duration": float(fmt.get("duration") or 0),
        }
    except Exception:
        return None


def inspect_video(path, size: int) -> tuple[dict[str, Any] | None, str]:
    if size < MIN_VIDEO_BYTES:
        return None, f"video too small ({size} bytes)"
    meta = _probe_video(path)
    if meta is None:
        return None, "video probe failed"
    width = int(meta.get("width") or 0)
    height = int(meta.get("height") or 0)
    duration = float(meta.get("duration") or 0)
    if width < MIN_VIDEO_W or height < MIN_VIDEO_H:
        return None, f"low video resolution {width}x{height}"
    if duration and duration < MIN_VIDEO_SECONDS:
        return None, f"video too short ({duration:.1f}s)"
    resolution = (
        SCORE_WIDTH_WEIGHT * min(width, VIDEO_SCORE_WIDTH) / VIDEO_SCORE_WIDTH
        + SCORE_HEIGHT_WEIGHT * min(height, VIDEO_SCORE_HEIGHT) / VIDEO_SCORE_HEIGHT
    ) * 100
    return {"width": width, "height": height, "duration": round(duration, 2),
            "quality_score": round(min(100.0, resolution), 1)}, ""


def _is_video_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in VIDEO_HOSTS)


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
        qw, qh = _query_dims(url)
        w = w or qw
        h = h or qh
        if (w and w < 200) or (h and h < 160):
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
        before = len(out)
        _add(out, seen, url, kind, base_url, width=item.get("width"), height=item.get("height"), max_items=14)
        if kind == "image" and len(out) > before:
            has_content_image = True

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
            conn.execute(
                """UPDATE media SET
                     kind=CASE WHEN ?!='image' THEN ? ELSE kind END,
                     width=CASE WHEN COALESCE(width,0)=0 THEN COALESCE(NULLIF(?,0),width) ELSE width END,
                     height=CASE WHEN COALESCE(height,0)=0 THEN COALESCE(NULLIF(?,0),height) ELSE height END
                   WHERE id=?""",
                (kind, kind, _int_dim(cand.get("width")), _int_dim(cand.get("height")), media_id),
            )
        else:
            cur = conn.execute(
                """INSERT INTO media(canonical_url,url,kind,width,height,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (canon, url, kind, _int_dim(cand.get("width")), _int_dim(cand.get("height")),
                 "pending", now, now),
            )
            media_id = int(cur.lastrowid)
            saved += 1
        conn.execute(
            """INSERT INTO item_media(item_id,media_id,position,alt,caption,source_url)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(item_id,media_id) DO UPDATE SET
                 position=MIN(position, excluded.position),
                 alt=CASE WHEN COALESCE(alt,'')='' THEN excluded.alt ELSE alt END,
                 caption=CASE WHEN COALESCE(caption,'')='' THEN excluded.caption ELSE caption END,
                 source_url=CASE WHEN COALESCE(source_url,'')='' THEN excluded.source_url ELSE source_url END""",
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
                 AND COALESCE(i.media_attempts,0)<3
                 AND i.source_key!='github' AND i.source_key NOT LIKE 'arxiv%'
                 AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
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


def _media_rel(canonical: str, ext: str) -> str:
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:28]
    return f"{digest[:2]}/{digest}.{ext.lstrip('.') or 'bin'}"




def _store_bytes(canonical: str, data: bytes, ext: str) -> dict[str, str]:
    rel = _media_rel(canonical, ext)
    path = config.MEDIA / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return {"local_path": rel}


def _store_file(canonical: str, src: Path, ext: str) -> dict[str, str]:
    rel = _media_rel(canonical, ext)
    dest = config.MEDIA / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    shutil.move(str(src), dest)
    return {"local_path": rel}


def _inspect_video_bytes(data: bytes, ext: str) -> tuple[dict[str, Any] | None, str]:
    config.CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="media-check-", dir=config.CACHE) as tmpdir:
        path = Path(tmpdir) / f"video.{ext.lstrip('.') or 'mp4'}"
        path.write_bytes(data)
        return inspect_video(path, len(data))


def _ytdlp_watch_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]
    if "youtube" in host and len(parts) >= 2 and parts[0] == "embed":
        return f"https://www.youtube.com/watch?v={parts[1]}"
    if "youtu.be" in host and parts:
        return f"https://www.youtube.com/watch?v={parts[0]}"
    if "bilibili" in host:
        params = dict(parse_qsl(parsed.query, keep_blank_values=False))
        bvid = params.get("bvid")
        if bvid:
            return f"https://www.bilibili.com/video/{bvid}"
    return url


def _download_with_ytdlp(media_id: int, kind: str, url: str, canonical: str) -> dict[str, Any]:
    if not url or (kind == "embed" and not _is_video_host(url)):
        return _media_result(media_id, "rejected", error="unsupported embed host")
    config.CACHE.mkdir(parents=True, exist_ok=True)
    max_bytes = config.YTDLP_MAX_FILESIZE_MB * 1024 * 1024
    watch_url = _ytdlp_watch_url(url) if kind == "embed" else url
    host = (urlparse(watch_url).hostname or "").lower()
    has_cookies = bool(
        (config.YTDLP_COOKIES_FILE and Path(config.YTDLP_COOKIES_FILE).exists())
        or config.YTDLP_COOKIES_FROM_BROWSER
    )
    if ("youtube.com" in host or "youtu.be" in host) and not has_cookies:
        return _media_result(media_id, "failed", error="youtube embed requires YTDLP_COOKIES_FILE")
    try:
        with tempfile.TemporaryDirectory(prefix="ytdlp-", dir=config.CACHE) as tmpdir:
            cmd = [
                sys.executable, "-m", "yt_dlp",
                "--no-playlist", "--no-warnings", "--no-progress", "--quiet", "--no-part",
                "--restrict-filenames", "--merge-output-format", "mp4",
                "-f", (
                    "bv*[vcodec^=avc1][height<=720][ext=mp4]+ba[ext=m4a]/"
                    "b[vcodec^=avc1][height<=720][ext=mp4]/"
                    "bv*[vcodec^=avc1][height<=720]+ba/b[vcodec^=avc1][height<=720]/"
                    "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
                    "b[height<=720][ext=mp4]/bv*[height<=720]+ba/b[height<=720]"
                ),
                "--max-filesize", f"{config.YTDLP_MAX_FILESIZE_MB}M",
                "--match-filter", "duration < 1800",
                "--socket-timeout", "15", "--retries", "1", "--fragment-retries", "1",
                "-o", str(Path(tmpdir) / "video.%(ext)s"),
            ]
            if config.YTDLP_COOKIES_FILE and Path(config.YTDLP_COOKIES_FILE).exists():
                cmd += ["--cookies", config.YTDLP_COOKIES_FILE]
            elif config.YTDLP_COOKIES_FROM_BROWSER:
                cmd += ["--cookies-from-browser", config.YTDLP_COOKIES_FROM_BROWSER]
            cmd.append(watch_url)
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True,
                    timeout=config.YTDLP_TIMEOUT_SEC,
                )
            except subprocess.TimeoutExpired:
                return _media_result(media_id, "failed", error="yt-dlp timeout")
            except FileNotFoundError:
                return _media_result(media_id, "failed", error="yt-dlp unavailable")
            if proc.returncode != 0:
                lines = [x.strip() for x in (proc.stderr or proc.stdout or "").splitlines() if x.strip()]
                err = lines[-1] if lines else f"yt-dlp exit {proc.returncode}"
                return _media_result(media_id, "failed", error=err[:260])
            files = [
                p for p in Path(tmpdir).iterdir()
                if p.is_file() and p.stat().st_size > 0 and not p.name.endswith(".part")
            ]
            if not files:
                return _media_result(media_id, "failed", error="yt-dlp produced no file")
            src = max(files, key=lambda p: p.stat().st_size)
            size = src.stat().st_size
            if size > max_bytes:
                return _media_result(media_id, "rejected", bytes=size, error="video exceeds yt-dlp size limit")
            ext = src.suffix.lstrip(".").lower() or "mp4"
            meta, reason = inspect_video(src, size)
            if meta is None:
                return _media_result(media_id, "rejected", bytes=size, error=reason)
            stored = _store_file(canonical, src, ext)
            mime = "video/quicktime" if ext == "mov" else f"video/{ext}"
            return _media_result(
                media_id, "cached", kind="video", mime=mime, bytes=size,
                width=meta["width"], height=meta["height"],
                duration=meta["duration"], quality_score=meta["quality_score"], **stored,
            )
    except Exception as exc:
        return _media_result(media_id, "failed", error=f"yt-dlp: {type(exc).__name__}: {str(exc)[:160]}")


def _media_result(media_id: int, status: str, **kw: Any) -> dict[str, Any]:
    out = {
        "id": media_id, "status": status, "kind": "", "local_path": "",
        "mime": "", "bytes": 0, "width": 0, "height": 0,
        "duration": 0.0, "quality_score": 0.0, "error": "",
    }
    out.update(kw)
    return out


async def _download_media(client: httpx.AsyncClient, row: dict[str, Any]) -> dict[str, Any]:
    media_id = int(row["id"])
    kind = str(row.get("kind") or "image")
    url = str(row.get("url") or "")
    if kind == "embed":
        if not _is_video_host(url):
            return _media_result(media_id, "rejected", error="unsupported embed host")
        return await asyncio.to_thread(
            _download_with_ytdlp, media_id, kind, url, str(row.get("canonical_url") or url)
        )
    if not url or not await _host_ok(url):
        return _media_result(media_id, "failed", error="unsafe or empty media url")
    if kind == "image" and SKIP_URL_RE.search(url):
        return _media_result(media_id, "rejected", error="low quality image url")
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
                if ctype == "image/svg+xml" or (
                    ctype and not ctype.startswith("image/") and ctype != "application/octet-stream"
                ):
                    return _media_result(media_id, "rejected", mime=ctype,
                                         error=f"unsupported content type {ctype}")
                limit = config.MEDIA_MAX_IMAGE_BYTES
                if clen > limit:
                    return _media_result(media_id, "rejected", mime=ctype, error="image too large")
            else:
                limit = config.MEDIA_MAX_VIDEO_BYTES
                if clen > limit or not (ctype.startswith("video/") or VIDEO_URL_RE.search(url)):
                    return await asyncio.to_thread(
                        _download_with_ytdlp, media_id, kind, url,
                        str(row.get("canonical_url") or url),
                    )
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    if kind == "video":
                        return await asyncio.to_thread(
                            _download_with_ytdlp, media_id, kind, url,
                            str(row.get("canonical_url") or url),
                        )
                    return _media_result(media_id, "rejected", mime=ctype, bytes=total,
                                         error="media too large")
                chunks.append(chunk)
            data = b"".join(chunks)
            if not data:
                return _media_result(media_id, "failed", mime=ctype, error="empty response")
            if kind == "image":
                meta, reason = inspect_image(data)
                if meta is None:
                    return _media_result(media_id, "rejected", mime=ctype, bytes=len(data), error=reason)
                ext = IMAGE_TYPES.get(meta["mime"]) or "jpg"
                stored = await asyncio.to_thread(
                    _store_bytes, str(row.get("canonical_url") or url), data, ext
                )
                return _media_result(media_id, "cached", mime=meta["mime"],
                                     bytes=len(data), width=meta["width"], height=meta["height"],
                                     duration=0.0, quality_score=meta["quality_score"], **stored)
            ext = VIDEO_TYPES.get(ctype) or next(
                (e[1:] for e in (".mp4", ".webm", ".mov") if urlparse(url).path.lower().endswith(e)), "mp4"
            )
            meta, reason = await asyncio.to_thread(_inspect_video_bytes, data, ext)
            if meta is None:
                return _media_result(media_id, "rejected", mime=ctype, bytes=len(data), error=reason)
            stored = await asyncio.to_thread(
                _store_bytes, str(row.get("canonical_url") or url), data, ext
            )
            return _media_result(media_id, "cached", mime=ctype, bytes=len(data),
                                 width=meta["width"], height=meta["height"],
                                 duration=meta["duration"], quality_score=meta["quality_score"],
                                 **stored)
    except Exception as e:
        return _media_result(media_id, "failed", error=f"{type(e).__name__}: {str(e)[:180]}")


def _persist_media_results(results: list[dict[str, Any]]) -> dict[str, int]:
    now = db.now()
    counts = {"cached": 0, "remote": 0, "failed": 0, "rejected": 0, "embed": 0}
    conn = db.connect()
    try:
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            conn.execute(
                """UPDATE media SET status=?, kind=CASE WHEN ?!='' THEN ? ELSE kind END,
                          local_path=?, mime=?, bytes=?,
                          width=?, height=?, duration=?, quality_score=?, error=?, updated_at=?
                    WHERE id=?""",
                (r["status"], r.get("kind") or "", r.get("kind") or "",
                 r.get("local_path") or "", r.get("mime") or "",
                 int(r.get("bytes") or 0), int(r.get("width") or 0), int(r.get("height") or 0),
                 float(r.get("duration") or 0), float(r.get("quality_score") or 0),
                 r.get("error") or "", now, r["id"]),
            )
        conn.commit()
    finally:
        conn.close()
    return counts


async def _run_download_batch(
    rows: list[dict[str, Any]],
    concurrency: int = 5,
    ytdlp_concurrency: int = 2,
) -> dict[str, int]:
    counts = {"cached": 0, "remote": 0, "failed": 0, "rejected": 0, "embed": 0}
    if not rows:
        return {"checked": 0, **counts}
    sem = asyncio.Semaphore(concurrency)
    yt_sem = asyncio.Semaphore(ytdlp_concurrency)
    async with httpx.AsyncClient(follow_redirects=True, headers={"User-Agent": config.USER_AGENT}) as client:
        async def one(row: dict[str, Any]) -> None:
            if row.get("kind") == "embed":
                async with yt_sem:
                    result = await _download_media(client, row)
            else:
                async with sem:
                    result = await _download_media(client, row)
            persisted = _persist_media_results([result])
            for key, value in persisted.items():
                counts[key] = counts.get(key, 0) + value
        await asyncio.gather(*(one(row) for row in rows))
    return {"checked": len(rows), **counts}


def _pending_where(digest_only: bool, days: int) -> tuple[str, list[Any]]:
    if not digest_only:
        return "", []
    from datetime import UTC, datetime, timedelta
    cutoff = (datetime.now(UTC) - timedelta(days=max(1, days))).isoformat(timespec="seconds")
    return (
        """ AND EXISTS (
              SELECT 1 FROM item_media im2
              JOIN items i2 ON i2.id=im2.item_id
              JOIN stories s ON s.id=i2.story_id
              WHERE im2.media_id=m.id
                AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
                AND (s.status IN ('verified','mostly') OR s.category='开源项目')
            )""",
        [cutoff],
    )


async def cache_pending(
    limit: int = 40,
    digest_only: bool = False,
    days: int = 7,
    embed_limit: int | None = None,
) -> dict[str, Any]:
    extra, extra_args = _pending_where(digest_only, days)
    cap = config.YTDLP_PER_CALL if embed_limit is None else max(0, int(embed_limit))
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT m.*, (SELECT im.source_url FROM item_media im
                             WHERE im.media_id=m.id LIMIT 1) source_url
                FROM media m WHERE m.status='pending' AND m.kind!='embed' {extra}
                ORDER BY CASE WHEN m.kind='video' THEN 0 ELSE 1 END, m.id DESC LIMIT ?""",
            (*extra_args, limit),
        )]
        if cap > 0:
            rows += [dict(r) for r in conn.execute(
                f"""SELECT m.*, (SELECT im.source_url FROM item_media im
                                 WHERE im.media_id=m.id LIMIT 1) source_url
                    FROM media m WHERE m.status='pending' AND m.kind='embed' {extra}
                    ORDER BY m.id DESC LIMIT ?""",
                (*extra_args, cap),
            )]
    finally:
        conn.close()
    return await _run_download_batch(rows, concurrency=5, ytdlp_concurrency=2)


async def download_pending_videos(limit: int = 80) -> dict[str, Any]:
    """Try to download every pending video or embed locally via yt-dlp."""
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            """SELECT m.*, (SELECT im.source_url FROM item_media im
                            WHERE im.media_id=m.id LIMIT 1) source_url
               FROM media m WHERE m.status='pending' AND m.kind IN ('video','embed')
               ORDER BY CASE WHEN m.kind='embed' THEN 0 ELSE 1 END, m.id DESC LIMIT ?""",
            (limit,),
        )]
    finally:
        conn.close()
    result = await _run_download_batch(rows, concurrency=3, ytdlp_concurrency=2)
    return result


def audit_cached(limit: int | None = None) -> dict[str, Any]:
    """Validate cached/pending media and reject low quality or broken assets."""
    conn = db.connect()
    try:
        sql = """SELECT * FROM media WHERE status IN ('cached','pending')
                 ORDER BY id"""
        args: tuple[Any, ...] = ()
        if limit and limit > 0:
            sql += " LIMIT ?"
            args = (limit,)
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
        counts = {"checked": len(rows), "cached_ok": 0, "rejected": 0,
                  "pending_pruned": 0, "remote_ok": 0, "removed_files": 0}
        now = db.now()
        for r in rows:
            mid = int(r["id"])
            kind = str(r.get("kind") or "image")
            status = str(r.get("status") or "")
            url = str(r.get("url") or "")
            if status == "cached":
                rel = str(r.get("local_path") or "")
                path = config.MEDIA / rel if rel else None
                if not path or not path.exists():
                    conn.execute(
                        """UPDATE media SET status='rejected', local_path='', bytes=0,
                           quality_score=0, error=?, updated_at=? WHERE id=?""",
                        ("missing local media file", now, mid),
                    )
                    counts["rejected"] += 1
                    continue
                size = path.stat().st_size
                if kind == "image":
                    try:
                        data = path.read_bytes()
                    except Exception:
                        data = b""
                    meta, reason = inspect_image(data)
                    if meta is None:
                        path.unlink(missing_ok=True)
                        conn.execute(
                            """UPDATE media SET status='rejected', local_path='', bytes=0,
                               quality_score=0, error=?, updated_at=? WHERE id=?""",
                            (reason, now, mid),
                        )
                        counts["rejected"] += 1
                        counts["removed_files"] += 1
                    else:
                        conn.execute(
                            """UPDATE media SET status='cached', mime=?, bytes=?, width=?, height=?,
                               duration=0, quality_score=?, error='', updated_at=? WHERE id=?""",
                            (meta["mime"], len(data), meta["width"], meta["height"],
                             meta["quality_score"], now, mid),
                        )
                        counts["cached_ok"] += 1
                elif kind == "video":
                    meta, reason = inspect_video(path, size)
                    if meta is None:
                        path.unlink(missing_ok=True)
                        conn.execute(
                            """UPDATE media SET status='rejected', local_path='', bytes=0,
                               quality_score=0, error=?, updated_at=? WHERE id=?""",
                            (reason, now, mid),
                        )
                        counts["rejected"] += 1
                        counts["removed_files"] += 1
                    else:
                        conn.execute(
                            """UPDATE media SET status='cached', bytes=?, width=?, height=?,
                               duration=?, quality_score=?, error='', updated_at=? WHERE id=?""",
                            (size, meta["width"], meta["height"], meta["duration"],
                             meta["quality_score"], now, mid),
                        )
                        counts["cached_ok"] += 1
                else:
                    counts["cached_ok"] += 1
            elif status == "pending":
                bad = ""
                if kind == "image":
                    if SKIP_URL_RE.search(url):
                        bad = "low quality image url"
                    else:
                        qw, qh = _query_dims(url)
                        if (qw and qw < 200) or (qh and qh < 160):
                            bad = f"low resolution url {qw or '?'}x{qh or '?'}"
                elif kind == "embed" and not _is_video_host(url):
                    bad = "unsupported embed host"
                elif kind == "video" and not VIDEO_URL_RE.search(url) and not _is_video_host(url):
                    bad = "unsupported video url"
                if bad:
                    conn.execute(
                        """UPDATE media SET status='rejected', local_path='', bytes=0,
                           quality_score=0, error=?, updated_at=? WHERE id=?""",
                        (bad, now, mid),
                    )
                    counts["pending_pruned"] += 1
            elif status == "embed":
                if not _is_video_host(url):
                    conn.execute(
                        """UPDATE media SET status='rejected', quality_score=0, error=?,
                           updated_at=? WHERE id=?""",
                        ("unsupported embed host", now, mid),
                    )
                    counts["rejected"] += 1
                else:
                    conn.execute(
                        """UPDATE media SET quality_score=80, error='', updated_at=?
                           WHERE id=?""",
                        (now, mid),
                    )
                    counts["cached_ok"] += 1
            elif status == "remote":
                conn.execute(
                    """UPDATE media SET quality_score=CASE WHEN quality_score=0 THEN 55 ELSE
                       quality_score END, error='', updated_at=? WHERE id=?""",
                    (now, mid),
                )
                counts["remote_ok"] += 1
        conn.commit()
        return counts
    finally:
        conn.close()


def for_story(conn, story_id: int, max_items: int = 24) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT m.id, m.url, m.canonical_url, m.kind, m.mime, m.width, m.height,
                  m.duration, m.quality_score,
                  m.bytes, m.local_path, m.status,
                  im.alt, im.caption, im.source_url, im.position, im.item_id source_item_id,
                  i.url source_channel_url, i.original_url source_original_url, i.source_key source_key,
                  src.name source_name
           FROM media m
           JOIN item_media im ON im.media_id=m.id
           JOIN items i ON i.id=im.item_id
           LEFT JOIN sources src ON src.key=i.source_key
           WHERE i.story_id=? AND m.status='cached' AND COALESCE(m.local_path,'')!=''
           ORDER BY CASE m.kind WHEN 'video' THEN 0 WHEN 'embed' THEN 1 WHEN 'image' THEN 2 ELSE 3 END,
                    CASE m.status WHEN 'cached' THEN 0 WHEN 'remote' THEN 1
                                      WHEN 'embed' THEN 2 ELSE 3 END,
                    COALESCE(src.is_primary, 0) DESC, COALESCE(src.weight, 0) DESC,
                    COALESCE(m.quality_score, 0) DESC, im.position, m.id""",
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
        if max_items and len(out) >= max_items:
            break
        out.append(serialize_media(d))
    return out


EMPTY_MEDIA_SUMMARY: dict[str, Any] = {
    "media_count": 0,
    "video_count": 0,
    "cover_url": "",
    "cover_kind": "",
}


def serialize_media(row: dict[str, Any]) -> dict[str, Any]:
    """Serialize a media row using a relative URL for cached local assets."""
    original = str(row.get("url") or "")
    local_path = str(row.get("local_path") or "")
    local = bool(local_path)
    return {
        "id": int(row["id"]),
        "url": f"/media/{local_path}" if local else original,
        "original_url": original,
        "local": local,
        "kind": row.get("kind") or "image",
        "mime": row.get("mime") or "",
        "width": row.get("width"),
        "height": row.get("height"),
        "duration": float(row.get("duration") or 0),
        "quality_score": float(row.get("quality_score") or 0),
        "bytes": int(row.get("bytes") or 0),
        "status": row.get("status") or "pending",
        "alt": row.get("alt") or "",
        "caption": row.get("caption") or "",
        "source_url": row.get("source_url") or "",
        "source_name": row.get("source_name") or "",
        "source_item_id": row.get("source_item_id"),
        "source_channel_url": row.get("source_channel_url") or "",
        "source_original_url": row.get("source_original_url") or "",
        "source_key": row.get("source_key") or "",
    }


def story_media(conn, story_id: int, max_items: int = 24) -> list[dict[str, Any]]:
    return for_story(conn, story_id, max_items=max_items)


def for_stories_bulk(conn, story_ids: list[int] | set[int], max_items: int = 0) -> dict[int, list[dict[str, Any]]]:
    ids = sorted({int(sid) for sid in story_ids if isinstance(sid, int) and 0 <= sid < 1_000_000_000})
    out: dict[int, list[dict[str, Any]]] = {sid: [] for sid in ids}
    if not ids:
        return out
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT i.story_id, m.id, m.url, m.canonical_url, m.kind, m.mime, m.width, m.height,
                       m.duration, m.quality_score, m.bytes, m.local_path, m.status,
                       im.alt, im.caption, im.source_url, im.position, im.item_id source_item_id,
                       i.url source_channel_url, i.original_url source_original_url, i.source_key source_key,
                       src.name source_name
                FROM media m
                JOIN item_media im ON im.media_id=m.id
                JOIN items i ON i.id=im.item_id
                LEFT JOIN sources src ON src.key=i.source_key
                WHERE i.story_id IN ({marks}) AND m.status='cached' AND COALESCE(m.local_path,'')!=''
                ORDER BY i.story_id,
                         CASE m.kind WHEN 'video' THEN 0 WHEN 'embed' THEN 1 WHEN 'image' THEN 2 ELSE 3 END,
                         CASE m.status WHEN 'cached' THEN 0 WHEN 'remote' THEN 1 WHEN 'embed' THEN 2 ELSE 3 END,
                         COALESCE(src.is_primary, 0) DESC, COALESCE(src.weight, 0) DESC,
                         COALESCE(m.quality_score, 0) DESC, im.position, m.id""",
            tuple(chunk),
        ).fetchall()
        seen: set[tuple[int, int]] = set()
        for r in rows:
            sid = int(r["story_id"])
            mid = int(r["id"])
            if (sid, mid) in seen:
                continue
            seen.add((sid, mid))
            if max_items and len(out[sid]) >= max_items:
                continue
            d = dict(r)
            out[sid].append(serialize_media(d))
    return out


def media_summaries(conn, story_ids: list[int] | set[int]) -> dict[int, dict[str, Any]]:
    """Return media summaries for story ids, with zero defaults for every requested id."""
    ids = sorted({int(sid) for sid in story_ids if isinstance(sid, int) and sid >= 0})
    out: dict[int, dict[str, Any]] = {sid: dict(EMPTY_MEDIA_SUMMARY) for sid in ids}
    if not ids:
        return out
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT i.story_id, m.id, m.url, m.kind, m.mime, m.width, m.height,
                       m.duration, m.quality_score, m.bytes, m.local_path, m.status,
                       im.alt, im.caption, im.source_url, im.position,
                       src.name source_name,
                       COALESCE(src.is_primary, 0) src_primary,
                       COALESCE(src.weight, 0) src_weight
                FROM media m
                JOIN item_media im ON im.media_id=m.id
                JOIN items i ON i.id=im.item_id
                LEFT JOIN sources src ON src.key=i.source_key
                WHERE i.story_id IN ({placeholders})
                  AND m.status='cached' AND COALESCE(m.local_path,'')!=''
                ORDER BY i.story_id,
                         CASE m.kind WHEN 'video' THEN 0 WHEN 'embed' THEN 1
                                     WHEN 'image' THEN 2 ELSE 3 END,
                         CASE m.status WHEN 'cached' THEN 0 WHEN 'remote' THEN 1
                                       WHEN 'embed' THEN 2 ELSE 3 END,
                         src_primary DESC, src_weight DESC,
                         COALESCE(m.quality_score, 0) DESC, im.position, m.id""",
            chunk,
        ).fetchall()
        seen: set[tuple[int, int]] = set()
        for r in rows:
            sid = int(r["story_id"])
            mid = int(r["id"])
            if (sid, mid) in seen:
                continue
            seen.add((sid, mid))
            summary = out[sid]
            summary["media_count"] += 1
            kind = r["kind"] or "image"
            if kind in {"video", "embed"}:
                summary["video_count"] += 1
            if kind == "image" and not summary["cover_url"]:
                summary["cover_url"] = serialize_media(dict(r))["url"]
                summary["cover_kind"] = "image"
    return out


def _media_entries_by_story(conn, story_ids: list[int]) -> dict[int, list[tuple[int, str, str]]]:
    out: dict[int, list[tuple[int, str, str]]] = {sid: [] for sid in story_ids}
    if not story_ids:
        return out
    for start in range(0, len(story_ids), 500):
        chunk = story_ids[start:start + 500]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT i.story_id, m.id, m.url, m.kind, m.local_path
                FROM media m
                JOIN item_media im ON im.media_id=m.id
                JOIN items i ON i.id=im.item_id
                LEFT JOIN sources src ON src.key=i.source_key
                WHERE i.story_id IN ({placeholders})
                  AND m.status='cached' AND COALESCE(m.local_path,'')!=''
                ORDER BY i.story_id,
                         CASE m.kind WHEN 'video' THEN 0 WHEN 'embed' THEN 1
                                     WHEN 'image' THEN 2 ELSE 3 END,
                         CASE m.status WHEN 'cached' THEN 0 WHEN 'remote' THEN 1
                                       WHEN 'embed' THEN 2 ELSE 3 END,
                         COALESCE(src.is_primary, 0) DESC, COALESCE(src.weight, 0) DESC,
                         COALESCE(m.quality_score, 0) DESC, im.position, m.id""",
            chunk,
        ).fetchall()
        seen: set[tuple[int, int]] = set()
        for r in rows:
            sid = int(r["story_id"])
            mid = int(r["id"])
            if (sid, mid) in seen:
                continue
            seen.add((sid, mid))
            kind = r["kind"] or "image"
            local_path = str(r["local_path"] or "")
            url = f"/media/{local_path}" if local_path else str(r["url"] or "")
            out[sid].append((mid, kind, url))
    return out


def _summary_from_entries(entries: list[tuple[int, str, str]]) -> dict[str, Any]:
    summary = dict(EMPTY_MEDIA_SUMMARY)
    seen_media: set[int] = set()
    for mid, kind, url in entries:
        if mid in seen_media:
            continue
        seen_media.add(mid)
        summary["media_count"] += 1
        if kind in {"video", "embed"}:
            summary["video_count"] += 1
        if kind == "image" and not summary["cover_url"]:
            summary["cover_url"] = url
            summary["cover_kind"] = "image"
    return summary


def attach_media_summaries(conn, rows: list[dict[str, Any]], id_key: str = "id") -> list[dict[str, Any]]:
    """Attach summary media fields to story-like dict rows in place.

    A row's summary covers its own story plus `related_ids` members, deduped in
    the same order as the digest media list, so counts and covers agree with it.
    """
    groups: dict[int, list[int]] = {}
    all_ids: set[int] = set()
    for idx, row in enumerate(rows):
        group: list[int] = []
        raw = row.get(id_key)
        if isinstance(raw, int) and 0 < raw < 1_000_000_000:
            group.append(raw)
        related = row.get("related_ids")
        if isinstance(related, (list, tuple, set)):
            for value in related:
                if (
                    isinstance(value, int)
                    and 0 < value < 1_000_000_000
                    and value not in group
                ):
                    group.append(value)
        groups[idx] = group
        all_ids.update(group)
    by_story = _media_entries_by_story(conn, sorted(all_ids))
    for idx, row in enumerate(rows):
        group = groups[idx]
        if not group:
            row.update(EMPTY_MEDIA_SUMMARY)
            continue
        entries: list[tuple[int, str, str]] = []
        for sid in group:
            entries.extend(by_story.get(sid, ()))
        row.update(_summary_from_entries(entries))
    return rows


if __name__ == "__main__":
    db.init_db()
    if "--videos" in sys.argv:
        print(json.dumps(asyncio.run(download_pending_videos()), ensure_ascii=False))
    else:
        print(json.dumps(audit_cached(), ensure_ascii=False))
