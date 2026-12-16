from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, time, timedelta
from datetime import date as day_cls
from typing import Any
from zoneinfo import ZoneInfo

from . import db

PERIODS = {
    "daily": ("每日", 24),
    "weekly": ("每周", 24 * 7),
}
TZ = ZoneInfo("Asia/Shanghai")
CATEGORY_DOMAIN = {
    "模型发布": "AI",
    "产品应用": "AI",
    "硬件算力": "AI",
    "开源项目": "AI",
    "公司商业": "经济",
    "政策监管": "政治",
    "研究论文": "科学",
    "观点分析": "社会",
}
HIDE_PURE_ARXIV = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key LIKE 'arxiv%'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key NOT LIKE 'arxiv%'
)) """

def normalize_period(period: str) -> str:
    period = (period or "daily").strip().lower()
    if period not in PERIODS:
        raise ValueError("period must be daily or weekly")
    return period


def _window(period: str, date: str | None = None) -> dict[str, Any]:
    period = normalize_period(period)
    _, hours = PERIODS[period]
    if date:
        try:
            anchor = day_cls.fromisoformat(date)
        except ValueError as exc:
            raise ValueError("date must be YYYY-MM-DD") from exc
    else:
        anchor = datetime.now(TZ).date()
    if period == "daily":
        start_day = anchor
        end_day = anchor + timedelta(days=1)
    else:
        start_day = anchor - timedelta(days=anchor.weekday())
        end_day = start_day + timedelta(days=7)
    start_local = datetime.combine(start_day, time.min, tzinfo=TZ)
    end_local = datetime.combine(end_day, time.min, tzinfo=TZ)
    start_utc = start_local.astimezone(UTC)
    end_utc = end_local.astimezone(UTC)
    last_day = end_day - timedelta(days=1)
    label = start_day.isoformat() if period == "daily" else f"{start_day.isoformat()} ~ {last_day.isoformat()}"
    return {
        "period": period,
        "anchor": anchor,
        "start_day": start_day,
        "end_day": last_day,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "hours": hours,
        "label": label,
    }


def _domain_for(
    keywords: list[Any],
    category: str,
    term_domains: dict[str, str] | None = None,
) -> str:
    values = {str(k).strip() for k in keywords if isinstance(k, str)}
    keyword_domains = {
        term_domains.get(k, "") for k in values
    } if term_domains else set()
    if "财经" in keyword_domains and category in ("经济", "其他", "公司商业", ""):
        return "财经"
    if category in CATEGORY_DOMAIN:
        return CATEGORY_DOMAIN[category]
    if category in db.ROOT_TERMS:
        return category
    for root in db.ROOT_TERMS:
        if root in values:
            return root
    if "财经" in keyword_domains:
        return "财经"
    return "社会"


def _keyword_domains(rows: list[Any]) -> dict[str, str]:
    parent_by_term = {
        str(r["term"]).strip(): str(r["parent"] or "").strip()
        for r in rows
        if str(r["term"] or "").strip()
    }
    resolved: dict[str, str] = {}

    def resolve(term: str) -> str:
        if term in resolved:
            return resolved[term]
        seen: set[str] = set()
        cur = term
        while cur and cur not in seen:
            seen.add(cur)
            if cur in db.ROOT_TERMS:
                resolved[term] = cur
                return cur
            cur = parent_by_term.get(cur, "")
        resolved[term] = ""
        return ""

    for term in parent_by_term:
        domain = resolve(term)
        if domain:
            resolved[term] = domain
    return {term: domain for term, domain in resolved.items() if domain}


def _domain_for_title(title: str, term_domains: dict[str, str]) -> str:
    text = (title or "").casefold()
    if not text:
        return "社会"
    for root in sorted(db.ROOT_TERMS, key=len, reverse=True):
        if root.casefold() in text:
            return root
    for term in sorted(term_domains, key=len, reverse=True):
        if len(term) >= 2 and term.casefold() in text:
            return term_domains[term]
    return "社会"


def _source_names(raw: str | None) -> list[str]:
    return [x for x in (raw or "").split("|") if x]


def build_digest(period: str = "daily", date: str | None = None) -> dict[str, Any]:
    win = _window(period, date)
    period = win["period"]
    _, hours = PERIODS[period]
    start_iso = win["start_utc"].isoformat(timespec="seconds")
    end_iso = win["end_utc"].isoformat(timespec="seconds")
    conn = db.connect()
    try:
        rows = conn.execute(
            f"""SELECT s.id, s.title, s.title_zh, s.summary, s.summary_zh,
                s.category, s.status, s.confidence,
                ({db.IMPORTANCE_SQL}) AS importance,
                s.source_count, s.first_published_at, s.first_seen,
                s.keywords_json, s.primary_url,
                (SELECT group_concat(name,'|') FROM (
                    SELECT src.name, MAX(src.is_primary) ip, MAX(src.weight) w,
                           MAX(i.published_at) latest
                    FROM items i JOIN sources src ON src.key=i.source_key
                    WHERE i.story_id=s.id
                    GROUP BY src.name
                    ORDER BY ip DESC, w DESC, latest DESC, src.name
                )) AS source_names
            FROM stories s
            WHERE COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
              AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)<?
              AND (s.status IN ('verified','mostly') OR s.category='开源项目')
              AND {HIDE_PURE_ARXIV}
            ORDER BY CASE s.status WHEN 'verified' THEN 0 ELSE 1 END,
                     importance DESC,
                     COALESCE(NULLIF(s.first_published_at,''), s.first_seen) DESC
            LIMIT 400""",
            (start_iso, end_iso),
        ).fetchall()
        eligible = conn.execute(
            f"""SELECT COUNT(*) FROM stories s
            WHERE COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
              AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)<?
              AND (s.status IN ('verified','mostly') OR s.category='开源项目') AND {HIDE_PURE_ARXIV}""",
            (start_iso, end_iso),
        ).fetchone()[0]

        max_total = 64 if period == "daily" else 120
        per_topic = 12 if period == "daily" else 24
        term_domains = _keyword_domains(
            conn.execute("SELECT term,parent FROM keywords").fetchall()
        )
        selected: list[dict[str, Any]] = []
        topic_counts: dict[str, int] = {}
        for r in rows:
            keywords = db.json_load(r["keywords_json"], [])
            if not isinstance(keywords, list):
                keywords = []
            topic = _domain_for(keywords, str(r["category"] or ""), term_domains)
            if topic_counts.get(topic, 0) >= per_topic:
                continue
            claims = [
                str(c["text"]) for c in conn.execute(
                    """SELECT text FROM claims WHERE story_id=? AND status='supported'
                       ORDER BY importance DESC, id LIMIT 3""",
                    (r["id"],),
                )
            ]
            selected.append({
                "id": r["id"],
                "title": str(r["title_zh"] or r["title"] or ""),
                "summary": str(r["summary_zh"] or r["summary"] or ""),
                "topic": topic,
                "domain": topic,
                "category": str(r["category"] or ""),
                "status": r["status"],
                "confidence": r["confidence"],
                "importance": round(float(r["importance"] or 0), 1),
                "source_count": r["source_count"],
                "published_at": r["first_published_at"] or r["first_seen"],
                "url": f"/story/{r['id']}",
                "primary_url": r["primary_url"] or "",
                "source_names": _source_names(r["source_names"]),
                "keywords": [str(k) for k in keywords[:8]],
                "claims": claims,
            })
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
            if len(selected) >= max_total:
                break
        hot_rows = conn.execute(
            """SELECT h.* FROM hot_items h
               JOIN (SELECT platform, MAX(last_seen) ls FROM hot_items GROUP BY platform) m
                 ON h.platform=m.platform AND h.last_seen=m.ls
               WHERE h.last_seen>=? AND h.last_seen<? AND h.rank<=8
               ORDER BY CASE h.platform
                   WHEN 'baidu' THEN 1 WHEN 'toutiao' THEN 2 WHEN 'bilibili' THEN 3
                   WHEN 'douyin' THEN 4 WHEN '163' THEN 5 WHEN 'juejin' THEN 6
                   WHEN 'zhihu' THEN 7 ELSE 9 END, h.rank, h.id
               LIMIT 160""",
            (start_iso, end_iso),
        ).fetchall()
        hot_term_domains = term_domains
        hot_by_platform: dict[str, int] = {}
        hot_entries: list[dict[str, Any]] = []
        max_hot = 18 if period == "daily" else 30
        for h in hot_rows:
            platform = str(h["platform"])
            if hot_by_platform.get(platform, 0) >= 2:
                continue
            hot_by_platform[platform] = hot_by_platform.get(platform, 0) + 1
            title = str(h["title"] or "")
            domain = _domain_for_title(title, hot_term_domains)
            hot_entries.append({
                "id": 1_000_000_000 + int(h["id"]),
                "title": title,
                "summary": f"{h['platform_name']} 第 {h['rank']} 位",
                "topic": domain,
                "domain": domain,
                "category": "热榜",
                "status": "hot",
                "confidence": 0,
                "importance": round(max(5.0, 25.0 - float(h["rank"])), 1),
                "source_count": 1,
                "published_at": h["last_seen"],
                "url": h["url"] or "",
                "primary_url": h["url"] or "",
                "source_names": [str(h["platform_name"] or "热榜")],
                "keywords": [],
                "claims": [],
                "external": True,
            })
            if len(hot_entries) >= max_hot:
                break
        selected.extend(hot_entries)
    finally:
        conn.close()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for story in selected:
        grouped.setdefault(story["domain"], []).append(story)
    sections: list[dict[str, Any]] = [
        {
            "topic": topic,
            "domain": topic,
            "stories": stories,
            "importance": round(sum(float(s["importance"]) for s in stories), 1),
        }
        for topic, stories in grouped.items()
    ]
    sections.sort(key=lambda s: (-s["importance"], -len(s["stories"]), s["topic"]))

    kw_counts: Counter[str] = Counter()
    for story in selected:
        for keyword in story["keywords"]:
            kw_counts[keyword] += 1
    top_words = [
        {"term": term, "weight": count, "count": count}
        for term, count in kw_counts.most_common(25)
    ]
    anchor_date = win["anchor"].isoformat()
    return {
        "period": period,
        "date": anchor_date,
        "label": win["label"],
        "range_label": win["label"],
        "window_hours": hours,
        "start": start_iso,
        "end": end_iso,
        "start_date": win["start_day"].isoformat(),
        "end_date": win["end_day"].isoformat(),
        "generated_at": db.now(),
        "story_count": len(selected),
        "eligible_count": eligible,
        "sections": sections,
        "keywords": top_words,
        "api_url": f"/api/digest?period={period}&date={anchor_date}",
    }
