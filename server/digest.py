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
CATEGORY_TOPIC = {
    "模型发布": "AI",
    "产品应用": "AI",
    "硬件算力": "AI",
    "公司商业": "经济",
    "政策监管": "政治",
    "开源项目": "科技",
    "研究论文": "科学",
    "观点分析": "其他",
}
HIDE_PURE_ARXIV = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key LIKE 'arxiv%'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key NOT LIKE 'arxiv%'
)) """

PROMPT_TEMPLATE = """你是中文新闻短视频策划/编导。
数据来源接口：GET {api_url}
输入是接口返回的 JSON digest(period={period}, date={date}, range={range_label}),其中 sections 已按主题归类,每条包含标题、摘要、关键声明 claims、来源和链接。
请把该时段新闻制作成一条 60-90 秒中文竖屏视频脚本。要求:
1. 只使用 digest 中的事件和 claims;不要补充外部事实;不要把 unverified 内容说成确定事实。
2. 按 sections 的主题归类,从每个主题挑选重要事件;总事件数 5-8 个,优先 verified 和重要度高的条目。
3. 每条包含:主题、标题、1-2 句口播文案、画面建议、来源名称;数字、日期、公司名、模型名必须与输入一致。
4. 开头 3 秒给出最强钩子,结尾用一句话总结;语言自然、口语化、适合 TTS;不要标题党。
5. 输出严格 JSON,不要 Markdown 代码围栏或额外解释:
{{"title":"...","duration_sec":75,"hook":"...","segments":[{{"topic":"...","headline":"...","voiceover":"...","visual":"...","sources":["..."],"story_ids":[1]}}],"sources":[{{"name":"...","url":"..."}}]}}
6. 只能在 sources 中引用 digest 提供的来源,不要编造链接。"""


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


def build_prompt(period: str = "daily", date: str | None = None) -> str:
    win = _window(period, date)
    api_url = f"/api/digest?period={win['period']}&date={win['anchor'].isoformat()}"
    return (
        PROMPT_TEMPLATE
        .replace("{api_url}", api_url)
        .replace("{period}", win["period"])
        .replace("{date}", win["anchor"].isoformat())
        .replace("{range_label}", win["label"])
    )


def _topic_for(keywords: list[Any], category: str) -> str:
    values = {str(k) for k in keywords if isinstance(k, str)}
    for root in db.ROOT_TERMS:
        if root in values:
            return root
    if category in db.ROOT_TERMS:
        return category
    if category in CATEGORY_TOPIC:
        return CATEGORY_TOPIC[category]
    if category:
        return category
    return "其他"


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
              AND s.status IN ('verified','mostly')
              AND {HIDE_PURE_ARXIV}
            ORDER BY CASE s.status WHEN 'verified' THEN 0 ELSE 1 END,
                     importance DESC,
                     COALESCE(NULLIF(s.first_published_at,''), s.first_seen) DESC
            LIMIT 160""",
            (start_iso, end_iso),
        ).fetchall()
        eligible = conn.execute(
            f"""SELECT COUNT(*) FROM stories s
            WHERE COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
              AND COALESCE(NULLIF(s.first_published_at,''), s.first_seen)<?
              AND s.status IN ('verified','mostly') AND {HIDE_PURE_ARXIV}""",
            (start_iso, end_iso),
        ).fetchone()[0]

        max_total = 18 if period == "daily" else 32
        per_topic = 5 if period == "daily" else 8
        selected: list[dict[str, Any]] = []
        topic_counts: dict[str, int] = {}
        for r in rows:
            keywords = db.json_load(r["keywords_json"], [])
            if not isinstance(keywords, list):
                keywords = []
            topic = _topic_for(keywords, str(r["category"] or ""))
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
    finally:
        conn.close()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for story in selected:
        grouped.setdefault(story["topic"], []).append(story)
    sections: list[dict[str, Any]] = [
        {
            "topic": topic,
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
        "prompt_url": f"/api/digest/prompt?period={period}&date={anchor_date}",
        "prompt": build_prompt(period, anchor_date),
    }
