from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from datetime import date as day_cls
from typing import Any
from zoneinfo import ZoneInfo

from . import dates, db
from . import media as media_mod

PERIODS = {
    "daily": ("每日", 24),
    "weekly": ("每周", 24 * 7),
}
TZ = ZoneInfo("Asia/Shanghai")
AI_CATEGORIES = {"模型发布", "产品应用", "硬件算力", "开源项目"}
FINANCE_CATEGORIES = {"财经", "经济", "公司商业"}
TECH_CATEGORIES = {"研究论文", "科技", "科学", "数学"}
POLITICS_CATEGORIES = {"政治", "政策监管", "军事"}
CULTURE_CATEGORIES = {"文化"}
AI_TERMS = (
    "人工智能", "大模型", "多模态", "智能体", "具身智能", "大语言模型",
    "生成式", "机器学习", "深度学习", "神经网络", "模型发布", "ai", "llm",
    "openai", "anthropic", "deepseek", "gemini", "claude", "deepmind",
    "agi", "gpt", "copilot", "codex", "nvidia", "英伟达", "算力",
)
# Terms that indicate the story itself is about AI/ML products, models, or
# research. Company names such as Nvidia and broad tech terms are intentionally
# not enough: a political scandal about Jensen Huang's testimony is adjacent
# industry news, not core AI news for an AI daily brief.
CORE_AI_TERMS = (
    "人工智能", "大模型", "多模态", "智能体", "具身智能", "大语言模型",
    "生成式", "机器学习", "深度学习", "神经网络", "模型发布", "ai", "llm",
    "openai", "anthropic", "deepseek", "gemini", "claude", "deepmind",
    "agi", "gpt", "copilot", "codex", "chatgpt", "sora", "llama", "qwen",
    "kimi", "minimax", "hugging face", "huggingface", "mistral", "grok",
    "推理模型", "开源模型",
)
STRICT_AI_CATEGORIES = {"模型发布", "开源项目"}
# Dedicated first-party AI product/research blogs. Broad technology desks and
# aggregators are excluded; their items still pass when the title/summary
# explicitly carries a core AI term.
AI_OFFICIAL_SOURCES = {
    "openai", "anthropic_news", "google_ai", "deepmind", "msr", "apple_ml",
    "nvidia_blog", "aws_ml", "huggingface", "kimi_blog", "minimax_blog",
    "deepseek_updates", "qwen_blog", "seed_blog", "runway_dev",
    "cursor_changelog", "gemini_api_changelog", "zcode_changelog",
    "siliconflow_updates",
}
GITHUB_HF_SOURCES = {"github", "github_blog", "github_changelog", "huggingface"}
FINANCE_TERMS = (
    "财经", "金融", "量化投资", "量化交易", "量化私募", "量化金融", "量化研究",
    "量化策略", "因子投资", "统计套利", "高频交易", "算法交易", "对冲基金",
    "投资组合", "风险管理", "a股", "港股", "美股", "债券", "期货", "期权",
    "基金", "券商", "财报", "ipo", "央行", "降息", "降准", "汇率", "黄金",
    "大宗商品", "融资", "抵押", "估值", "股价", "营收", "净利润", "市值",
    "证券", "银行", "保险",
)
TECH_TERMS = (
    "半导体", "芯片", "量子计算", "量子", "通信", "航天", "卫星", "火箭",
    "飞船", "发射", "双星", "机器人", "网络安全", "云计算", "计算机", "物理",
    "化学", "生物", "医学研究", "天文", "气候", "神经科学", "基因编辑", "论文",
)
POLITICS_TERMS = (
    "政策", "监管", "政府", "国务院", "人大", "政协", "外交", "选举", "议会",
    "国防", "军队", "军事", "军工", "地缘", "国际关系", "领导人", "习近平",
    "特朗普", "白宫", "国台办", "制裁", "关税", "冲突", "战争",
)
CULTURE_TERMS = (
    "影视", "电影", "音乐", "艺术", "游戏", "出版", "文学", "动漫", "设计",
    "短视频", "博物馆", "综艺", "演出", "戏曲", "非遗", "汉字",
)
SOCIAL_TERMS = (
    "地震", "救灾", "抗震", "救援", "事故", "学校", "教育", "医疗", "健康",
    "医院", "环境", "法律", "人口", "城市", "安全", "交通", "警方", "法院",
    "天气", "气象", "灾区", "民生",
)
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


def _has_term(text: str, terms: tuple[str, ...]) -> bool:
    for term in terms:
        needle = term.casefold()
        if needle.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", text):
                return True
        elif needle in text:
            return True
    return False


def _domain_for(
    title: str,
    summary: str,
    keywords: list[Any],
    category: str,
    term_domains: dict[str, str] | None = None,
) -> str:
    text = (title or "").casefold()
    values = {str(k).strip() for k in keywords if isinstance(k, str)}
    keyword_domains = {
        term_domains.get(k, "") for k in values
    } if term_domains else set()
    cat = (category or "").strip()
    if cat in AI_CATEGORIES or _has_term(text, AI_TERMS) or "AI" in keyword_domains:
        return "AI"
    if cat in FINANCE_CATEGORIES or _has_term(text, FINANCE_TERMS):
        return "财经"
    if cat in TECH_CATEGORIES or _has_term(text, TECH_TERMS):
        return "科技"
    if _has_term(text, SOCIAL_TERMS):
        return "社会"
    if cat in POLITICS_CATEGORIES or _has_term(text, POLITICS_TERMS):
        return "政治"
    if cat in CULTURE_CATEGORIES or _has_term(text, CULTURE_TERMS):
        return "文化"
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
    return _domain_for(title, "", [], "", term_domains)


def assess_relevance(
    title: str,
    summary: str,
    keywords: list[Any],
    category: str,
    term_domains: dict[str, str] | None,
    topic: str,
    source_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Return core/edge relevance with explicit hit reasons.

    A generic AI watchlist tag or an incidental background mention in the
    summary is not enough to make a non-AI story a core AI item.
    """
    title_text = (title or "").casefold()
    summary_text = (summary or "").casefold()
    values = [str(k).strip() for k in keywords if isinstance(k, str) and str(k).strip()]
    keyword_domains = {term_domains.get(k, "") for k in values} if term_domains else set()
    cat = (category or "").strip()
    if topic != "AI":
        return {"relevance": "core", "reasons": [f"topic:{topic}"]}
    reasons: list[str] = []
    core_reasons: list[str] = []
    sources = {str(s) for s in (source_keys or []) if s}
    if cat in STRICT_AI_CATEGORIES:
        core_reasons.append(f"category:{cat}")
    if _has_term(title_text, CORE_AI_TERMS):
        core_reasons.append("title_ai_term")
    if sources & AI_OFFICIAL_SOURCES:
        core_reasons.append("official_ai_source")
    # Broad "产品应用", background mentions and a company watchlist tag are
    # kept as edge candidates, not silently promoted to the default AI brief.
    if cat in AI_CATEGORIES and not core_reasons:
        reasons.append(f"broad_category:{cat}")
    if _has_term(summary_text, AI_TERMS):
        reasons.append("summary_ai_term")
    if "AI" in keyword_domains:
        reasons.append("ai_domain_keyword")
    if any(str(k).casefold() in {t.casefold() for t in AI_TERMS} for k in values):
        reasons.append("generic_ai_tag")
    if core_reasons:
        return {"relevance": "core", "reasons": [*core_reasons, *reasons]}
    if reasons:
        return {"relevance": "edge", "reasons": reasons}
    return {"relevance": "none", "reasons": []}


def _source_names(raw: str | None) -> list[str]:
    return [x for x in (raw or "").split("|") if x]


def build_digest(
    period: str = "daily",
    date: str | None = None,
) -> dict[str, Any]:
    win = _window(period, date)
    period = win["period"]
    _, hours = PERIODS[period]
    start_iso = win["start_utc"].isoformat(timespec="seconds")
    end_iso = win["end_utc"].isoformat(timespec="seconds")
    conn = db.connect()
    rel_item = dates.reliable_date_sql("i")
    story_rel = (
        f"COALESCE((SELECT MIN({rel_item}) FROM items i WHERE i.story_id=s.id),"
        " CASE WHEN NOT EXISTS (SELECT 1 FROM items i2 WHERE i2.story_id=s.id)"
        " THEN NULLIF(s.first_published_at,'') END)"
    )
    try:
        rows = conn.execute(
            f"""SELECT s.id, s.title, s.title_zh, s.summary, s.summary_zh,
                s.category, s.status, s.confidence,
                ({db.IMPORTANCE_SQL}) AS importance,
                {story_rel} AS reliable_at,
                s.source_count, s.first_published_at, s.first_seen,
                s.keywords_json, s.primary_url,
                (SELECT group_concat(name,'|') FROM (
                    SELECT src.name, MAX(src.is_primary) ip, MAX(src.weight) w,
                           MAX(i.published_at) latest
                    FROM items i JOIN sources src ON src.key=i.source_key
                    WHERE i.story_id=s.id
                    GROUP BY src.name
                    ORDER BY ip DESC, w DESC, latest DESC, src.name
                )) AS source_names,
                (SELECT group_concat(sk,'|') FROM (
                    SELECT DISTINCT i.source_key sk FROM items i
                    WHERE i.story_id=s.id ORDER BY i.source_key
                )) AS source_keys,
                COALESCE((
                    SELECT i.source_key FROM items i JOIN sources src ON src.key=i.source_key
                    WHERE i.story_id=s.id
                    ORDER BY src.is_primary DESC, src.weight DESC, i.id DESC LIMIT 1
                ), '') AS primary_source_key
            FROM stories s
            WHERE {story_rel}>=?
              AND {story_rel}<?
              AND (s.status IN ('verified','mostly') OR s.category='开源项目')
              AND {HIDE_PURE_ARXIV}
            ORDER BY CASE s.status WHEN 'verified' THEN 0 ELSE 1 END,
                     importance DESC, {story_rel} DESC""",
            (start_iso, end_iso),
        ).fetchall()
        eligible = conn.execute(
            f"""SELECT COUNT(*) FROM stories s
            WHERE {story_rel}>=?
              AND {story_rel}<?
              AND (s.status IN ('verified','mostly') OR s.category='开源项目') AND {HIDE_PURE_ARXIV}""",
            (start_iso, end_iso),
        ).fetchone()[0]

        term_domains = _keyword_domains(
            conn.execute("SELECT term,parent FROM keywords").fetchall()
        )
        source_weights = {
            str(x["key"]): float(x["weight"] or 0.5)
            for x in conn.execute("SELECT key,weight FROM sources")
        }
        row_infos: list[dict[str, Any]] = []
        for r in rows:
            keywords = db.json_load(r["keywords_json"], [])
            if not isinstance(keywords, list):
                keywords = []
            title = str(r["title_zh"] or r["title"] or "")
            summary = str(r["summary_zh"] or r["summary"] or "")
            source_keys = [x for x in str(r["source_keys"] or "").split("|") if x]
            topic = _domain_for(
                title, summary, keywords, str(r["category"] or ""), term_domains
            )
            if topic != "AI" and set(source_keys) & AI_OFFICIAL_SOURCES:
                topic = "AI"
            relevance = {"relevance": "core", "reasons": []}
            if topic == "AI":
                relevance = assess_relevance(
                    title, summary, keywords, str(r["category"] or ""), term_domains, topic,
                    source_keys=source_keys,
                )
                if relevance["relevance"] != "core":
                    continue
            row_infos.append({
                "row": r,
                "keywords": keywords,
                "title": title,
                "summary": summary,
                "topic": topic,
                "relevance": relevance,
                "source_keys": source_keys,
                "primary_source_key": str(r["primary_source_key"] or ""),
                "importance": float(r["importance"] or 0),
            })
        # Rank within each topic with soft source diversity and a small
        # first-party GitHub/Hugging Face presence bonus. This keeps the
        # compact digest from being filled by one vendor blog while allowing
        # independent GitHub/Hugging Face updates to appear when available.
        ordered_infos: list[dict[str, Any]] = []
        by_topic: dict[str, list[dict[str, Any]]] = {}
        for info in row_infos:
            by_topic.setdefault(info["topic"], []).append(info)
        for topic, infos in by_topic.items():
            remaining = list(infos)
            anchor_counts: Counter[str] = Counter()
            all_counts: Counter[str] = Counter()
            github_hf_picked = 0
            while remaining:
                best_i = 0
                best_score = 0.0
                best_key: tuple[float, int] | None = None
                for idx, info in enumerate(remaining):
                    anchor = info["primary_source_key"] or (info["source_keys"][0] if info["source_keys"] else "")
                    keys_unique = set(info["source_keys"])
                    score = (
                        info["importance"]
                        - 6.0 * anchor_counts[anchor]
                        - 1.5 * sum(all_counts[k] for k in keys_unique)
                        + 10.0 * source_weights.get(anchor, 0.5)
                    )
                    is_github_hf = bool(keys_unique & GITHUB_HF_SOURCES)
                    if topic == "AI" and is_github_hf:
                        score += 8.0 if github_hf_picked == 0 else 4.0
                    key = (-score, int(info["row"]["id"]))
                    if best_key is None or key < best_key:
                        best_key = key
                        best_score = score
                        best_i = idx
                picked = remaining.pop(best_i)
                picked["rank_score"] = round(best_score, 2)
                picked["primary_source_weight"] = round(
                    source_weights.get(
                        picked["primary_source_key"] or (
                            picked["source_keys"][0] if picked["source_keys"] else ""
                        ),
                        0.5,
                    ),
                    3,
                )
                anchor = picked["primary_source_key"] or (
                    picked["source_keys"][0] if picked["source_keys"] else ""
                )
                anchor_counts[anchor] += 1
                for key in set(picked["source_keys"]):
                    all_counts[key] += 1
                if set(picked["source_keys"]) & GITHUB_HF_SOURCES:
                    github_hf_picked += 1
                ordered_infos.append(picked)
        selected: list[dict[str, Any]] = []
        for info in ordered_infos:
            r = info["row"]
            claims = [
                str(c["text"]) for c in conn.execute(
                    """SELECT text FROM claims WHERE story_id=? AND status='supported'
                       ORDER BY importance DESC, id""",
                    (r["id"],),
                )
            ]
            selected.append({
                "id": r["id"],
                "title": info["title"],
                "summary": info["summary"],
                "topic": info["topic"],
                "domain": info["topic"],
                "category": str(r["category"] or ""),
                "status": r["status"],
                "confidence": r["confidence"],
                "importance": round(float(r["importance"] or 0), 1),
                "rank_score": info.get("rank_score", 0.0),
                "primary_source_weight": info.get("primary_source_weight", 0.5),
                "source_count": r["source_count"],
                "published_at": r["reliable_at"] or r["first_published_at"] or r["first_seen"],
                "url": f"/story/{r['id']}",
                "primary_url": r["primary_url"] or "",
                "source_names": _source_names(r["source_names"]),
                "keywords": [str(k) for k in info["keywords"][:8]],
                "claims": claims,
                "media": media_mod.story_media(conn, int(r["id"]), max_items=0),
            })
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
        for h in hot_rows:
            platform = str(h["platform"])
            if hot_by_platform.get(platform, 0) >= 2:
                continue
            hot_by_platform[platform] = hot_by_platform.get(platform, 0) + 1
            title = str(h["title"] or "")
            domain = _domain_for_title(title, hot_term_domains)
            if domain == "AI":
                hot_rel = assess_relevance(title, "", [], "", hot_term_domains, "AI")
                if hot_rel["relevance"] != "core":
                    continue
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
                "media": [],
                "media_count": 0,
                "video_count": 0,
                "cover_url": "",
                "cover_kind": "",
                "external": True,
            })
        selected.extend(hot_entries)
        media_mod.attach_media_summaries(conn, selected)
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
