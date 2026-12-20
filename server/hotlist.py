from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from . import dates, db

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
    "Accept": "application/json,text/html,*/*",
}
PLATFORMS = [
    {"key": "baidu", "name": "百度热搜"},
    {"key": "toutiao", "name": "今日头条"},
    {"key": "bilibili", "name": "B站热搜"},
    {"key": "douyin", "name": "抖音热榜"},
    {"key": "163", "name": "网易热闻"},
    {"key": "juejin", "name": "掘金热文"},
    {"key": "zhihu", "name": "知乎热榜"},
]
def _item(rank: int, title: str, url: str, heat: Any = None, source: str = "") -> dict[str, Any]:
    if isinstance(heat, float):
        heat = int(heat)
    if isinstance(heat, int):
        heat = str(heat)
    return {
        "rank": rank,
        "title": str(title).strip()[:180],
        "url": str(url or "").strip(),
        "heat": str(heat or "").strip(),
        "source": str(source or "").strip(),
    }


def _parse_baidu(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cards = ((data.get("data") or {}).get("cards") or [])
    for card in cards:
        for block in (card.get("content") or []):
            items = block.get("content") if isinstance(block, dict) else block
            if not isinstance(items, list):
                items = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                title = it.get("word") or it.get("query") or ""
                if not title:
                    continue
                url = it.get("url") or f"https://www.baidu.com/s?wd={quote(title)}"
                rows.append(_item(len(rows) + 1, title, url))
                if len(rows) >= 20:
                    return rows
    return rows


def _parse_toutiao(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for it in (data.get("data") or [])[:20]:
        if not isinstance(it, dict) or not it.get("Title"):
            continue
        rows.append(_item(len(rows) + 1, it["Title"], it.get("Url", ""), it.get("HotValue")))
    return rows


def _parse_bilibili(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for it in (data.get("list") or [])[:20]:
        if not isinstance(it, dict):
            continue
        title = it.get("show_name") or it.get("keyword") or ""
        if not title:
            continue
        url = f"https://search.bilibili.com/all?keyword={quote(title)}"
        rows.append(_item(len(rows) + 1, title, url, it.get("heat_score")))
    return rows


def _parse_douyin(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    words = ((data.get("data") or {}).get("word_list") or [])
    for it in words[:20]:
        if not isinstance(it, dict):
            continue
        title = it.get("word") or ""
        if not title:
            continue
        url = f"https://www.douyin.com/search/{quote(title)}?type=general"
        rows.append(_item(len(rows) + 1, title, url, it.get("hot_value")))
    return rows


def _parse_163(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for it in ((data.get("data") or {}).get("list") or [])[:20]:
        if not isinstance(it, dict) or not it.get("title"):
            continue
        rows.append(_item(len(rows) + 1, it["title"], it.get("url", ""), "", it.get("source", "")))
    return rows


def _parse_juejin(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for it in (data.get("data") or [])[:20]:
        if not isinstance(it, dict):
            continue
        content = it.get("content") or {}
        title = content.get("title") or ""
        cid = content.get("content_id") or ""
        if not title:
            continue
        url = f"https://juejin.cn/post/{cid}" if cid else ""
        counter = it.get("content_counter") or {}
        heat = counter.get("view") or ""
        author = (it.get("author") or {}).get("name") or ""
        rows.append(_item(len(rows) + 1, title, url, heat, author))
    return rows


async def _get_json(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    last: Exception | None = None
    for attempt in range(2):
        try:
            r = await client.get(url, headers={**HEADERS, "Referer": url})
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


def _zhihu_from_items() -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT title, url FROM items WHERE source_key='zhihu_rss_hot'
               AND title!='' ORDER BY published_at DESC, id DESC LIMIT 20"""
        ).fetchall()
        return [_item(i + 1, r["title"], r["url"]) for i, r in enumerate(rows)]
    finally:
        conn.close()


async def _fetch_platform(client: httpx.AsyncClient, platform: dict[str, str]) -> dict[str, Any]:
    key = platform["key"]
    urls = {
        "baidu": "https://top.baidu.com/api/board?platform=wise&tab=realtime",
        "toutiao": "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc",
        "bilibili": "https://s.search.bilibili.com/main/hotword?limit=20",
        "douyin": "https://www.douyin.com/aweme/v1/web/hot/search/list/?device_platform=webapp&aid=6383&channel=channel_pc_web&detail_list=1",
        "163": "https://m.163.com/fe/api/hot/news/flow",
        "juejin": "https://api.juejin.cn/content_api/v1/content/article_rank?category_id=1&type=hot",
    }
    parsers = {
        "baidu": _parse_baidu,
        "toutiao": _parse_toutiao,
        "bilibili": _parse_bilibili,
        "douyin": _parse_douyin,
        "163": _parse_163,
        "juejin": _parse_juejin,
    }
    try:
        if key == "zhihu":
            items = _zhihu_from_items()
        else:
            data = await _get_json(client, urls[key])
            items = parsers[key](data)
        return {**platform, "items": items, "error": ""}
    except Exception as e:
        return {**platform, "items": [], "error": f"{type(e).__name__}: {e}"[:200]}


async def refresh() -> dict[str, Any]:
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=httpx.Timeout(20, connect=8), headers=HEADERS
    ) as client:
        results = await asyncio.gather(*(_fetch_platform(client, p) for p in PLATFORMS))
    now = db.now()
    payload = {"fetched_at": now, "platforms": results}
    conn = db.connect()
    try:
        for platform in results:
            for it in platform.get("items") or []:
                title = str(it.get("title") or "").strip()
                if not title:
                    continue
                conn.execute(
                    """INSERT INTO hot_items(platform,platform_name,title,url,heat,source,rank,
                       first_seen,last_seen,times_seen)
                       VALUES(?,?,?,?,?,?,?,?,?,1)
                       ON CONFLICT(platform,title,url) DO UPDATE SET
                         platform_name=excluded.platform_name,
                         heat=excluded.heat, source=excluded.source,
                         rank=excluded.rank, last_seen=excluded.last_seen,
                         times_seen=hot_items.times_seen+1""",
                    (
                        platform["key"], platform.get("name") or platform["key"], title,
                        str(it.get("url") or ""), str(it.get("heat") or ""),
                        str(it.get("source") or ""), int(it.get("rank") or 0),
                        now, now,
                    ),
                )
        snapshot_date = dates.now_shanghai().date().isoformat()
        for platform in results:
            if not (platform.get("items") or []) and platform.get("error"):
                continue
            conn.execute(
                "DELETE FROM hot_snapshots WHERE snapshot_date=? AND platform=?",
                (snapshot_date, platform["key"]),
            )
            for it in platform.get("items") or []:
                title = str(it.get("title") or "").strip()
                if not title:
                    continue
                conn.execute(
                    """INSERT OR REPLACE INTO hot_snapshots
                       (platform,platform_name,title,url,heat,source,rank,snapshot_date,captured_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        platform["key"], platform.get("name") or platform["key"], title,
                        str(it.get("url") or ""), str(it.get("heat") or ""),
                        str(it.get("source") or ""), int(it.get("rank") or 0),
                        snapshot_date, now,
                    ),
                )
        prune_cutoff = (
            datetime.now(UTC) - timedelta(days=30)
        ).isoformat(timespec="seconds")
        conn.execute("DELETE FROM hot_items WHERE last_seen < ?", (prune_cutoff,))
        db.meta_set(conn, "hotlists_json", json.dumps(payload, ensure_ascii=False))
        conn.commit()
    finally:
        conn.close()
    return {
        "platforms": len(results),
        "ok": sum(1 for x in results if not x.get("error")),
        "items": sum(len(x.get("items") or []) for x in results),
    }
