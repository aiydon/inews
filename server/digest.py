from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from datetime import date as day_cls
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

from . import dates, db, event_dedupe, queries, ranking, source_registry, subjects, taxonomy
from . import media as media_mod

PERIODS = {
    "daily": ("每日", 24),
    "weekly": ("每周", 24 * 7),
}
DOMAIN_ORDER = ("AI", "科技", "财经", "政治", "社会", "文化", "研究进展")
RESEARCH_DOMAIN = "研究进展"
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
AI_OFFICIAL_SOURCES = source_registry.AI_OFFICIAL_SOURCES
# A political leader/summit story that mentions AI in passing belongs in the
# politics/edge pool, not the default AI brief, unless it comes from a dedicated
# AI first-party source or a strict AI category.
POLITICAL_CONTEXT_TERMS = (
    "习近平", "特朗普", "拜登", "普京", "马克龙", "王毅", "g20", "二十国集团",
    "峰会", "总统", "首相", "总理", "白宫", "国务院", "外交部", "人大", "政协",
    "议会", "国会", "选举", "竞选", "民主党", "共和党", "制裁", "关税", "会晤",
    "会谈", "国事访问", "领导人",
)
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
        today = datetime.now(TZ).date()
        anchor = today - timedelta(days=1) if period == "daily" else today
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


@lru_cache(maxsize=64)
def _compiled_terms(terms: tuple[str, ...]) -> tuple[re.Pattern[str] | None, re.Pattern[str] | None]:
    ascii_terms = [t.casefold() for t in terms if t.isascii()]
    cjk_terms = sorted((t.casefold() for t in terms if not t.isascii()), key=len, reverse=True)
    pat = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(x) for x in ascii_terms) + r")(?![a-z0-9])") if ascii_terms else None
    cjk_pat = re.compile("|".join(re.escape(x) for x in cjk_terms)) if cjk_terms else None
    return pat, cjk_pat


def _has_term(text: str, terms: tuple[str, ...]) -> bool:
    pat, cjk = _compiled_terms(terms)
    if pat is not None and pat.search(text):
        return True
    return bool(cjk is not None and cjk.search(text))


def _domain_for(
    title: str,
    summary: str,
    keywords: list[Any],
    category: str,
    term_domains: dict[str, str] | None = None,
) -> str:
    return taxonomy.fallback_domain(
        title, summary, keywords if isinstance(keywords, list) else [], category, term_domains
    )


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
    if (
        _has_term(title_text, POLITICAL_CONTEXT_TERMS)
        and not (sources & AI_OFFICIAL_SOURCES)
        and cat not in STRICT_AI_CATEGORIES
    ):
        reasons.extend(core_reasons)
        reasons.append("political_context")
        core_reasons = []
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


def _safe_float(value: Any) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def _research_signal(data: dict[str, Any]) -> float:
    """Public curation signal from GitHub/Hugging Face metadata when present."""
    signal = 0.0
    upvotes = _safe_float(data.get("upvotes"))
    if upvotes:
        signal = max(signal, upvotes * 3.0)
    likes = _safe_float(data.get("likes"))
    if likes:
        signal = max(signal, math.log1p(likes) * 10.0)
    downloads = _safe_float(data.get("downloads"))
    if downloads:
        signal = max(signal, math.log1p(downloads) * 4.0)
    stars = _safe_float(data.get("stargazers_count"))
    if stars:
        signal = max(signal, math.log1p(stars) * 8.0)
    forks = _safe_float(data.get("forks_count"))
    if forks:
        signal = max(signal, math.log1p(forks) * 4.0)
    return round(signal, 2)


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
        source_meta = conn.execute(
            "SELECT key,kind,channel_role,content_types FROM sources"
        ).fetchall()
        research_source_types: dict[str, tuple[str, ...]] = {}
        for src in source_meta:
            types = source_registry.research_types_for_source(src)
            if types:
                research_source_types[str(src["key"])] = types
        research_exclude = ""
        research_exclude_args: tuple[Any, ...] = ()
        if research_source_types:
            marks = ",".join("?" for _ in research_source_types)
            research_exclude = (
                f" AND NOT EXISTS (SELECT 1 FROM items ri WHERE ri.story_id=s.id"
                f" AND ri.source_key IN ({marks}))"
            )
            research_exclude_args = tuple(research_source_types.keys())
        rows = conn.execute(
            f"""SELECT s.id, s.title, s.title_zh, s.summary, s.summary_zh,
                s.category, s.status, s.confidence,
                s.verification_kind, s.independent_source_count,
                ({db.IMPORTANCE_SQL}) AS importance,
                {story_rel} AS reliable_at,
                s.source_count, s.first_published_at, s.first_seen,
                s.keywords_json, s.primary_url,
                {queries.source_names_sql("s")} AS source_names,
                {queries.publisher_names_sql("s")} AS publisher_names,
                {queries.source_keys_sql("s")} AS source_keys,
                {queries.primary_source_sql("s")} AS primary_source_key
            FROM stories s
            WHERE {story_rel}>=?
              AND {story_rel}<?
              AND (s.status IN {queries.TRUSTED_SQL} OR s.category='开源项目')
              AND {queries.HIDE_PURE_ARXIV}
              {research_exclude}
            ORDER BY CASE s.status WHEN 'verified' THEN 0 ELSE 1 END,
                     importance DESC, {story_rel} DESC""",
            (start_iso, end_iso, *research_exclude_args),
        ).fetchall()
        now_utc = datetime.now(UTC)
        today_bj = dates.today_shanghai(now_utc)
        if win["anchor"] == today_bj:
            future_limit = min(
                datetime.fromisoformat(end_iso.replace("Z", "+00:00")),
                now_utc + timedelta(hours=2),
            ).isoformat(timespec="seconds")
            rows = [r for r in rows if str(r["reliable_at"] or "") <= future_limit]
        eligible = len(rows)
        story_classes = taxonomy.classify_story_rows(conn, rows)

        term_domains = _keyword_domains(
            conn.execute("SELECT term,parent FROM keywords").fetchall()
        )
        source_weights = {
            str(x["key"]): float(x["weight"] or 0.5)
            for x in conn.execute("SELECT key,weight FROM sources")
        }
        row_infos: list[dict[str, Any]] = []
        for idx, r in enumerate(rows):
            keywords = db.json_load(r["keywords_json"], [])
            if not isinstance(keywords, list):
                keywords = []
            title = str(r["title_zh"] or r["title"] or "")
            summary = str(r["summary_zh"] or r["summary"] or "")
            source_keys = [x for x in str(r["source_keys"] or "").split("|") if x]
            topic = str(story_classes[idx].get("domain") or "社会")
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
            source_names = _source_names(r["source_names"])
            profile = subjects.classify_subject(
                f"{r['title'] or ''} {r['title_zh'] or ''}".strip(),
                keywords,
                source_keys,
                source_names,
                [],
                summary,
            )
            row_infos.append({
                "row": r,
                "keywords": keywords,
                "title": title,
                "summary": summary,
                "topic": topic,
                "relevance": relevance,
                "source_keys": source_keys,
                "source_names": source_names,
                "publisher_names": _source_names(r["publisher_names"]),
                "subject_org_key": profile["subject_org_key"],
                "product_key": profile["product_key"],
                "primary_source_key": str(r["primary_source_key"] or ""),
                "importance": float(r["importance"] or 0),
            })
        # Rank within each topic with the shared diversity ranker.
        ordered_infos: list[dict[str, Any]] = []
        by_topic: dict[str, list[dict[str, Any]]] = {}
        for info in row_infos:
            by_topic.setdefault(info["topic"], []).append(info)
        for topic, infos in by_topic.items():
            ranked = ranking.rank_items(
                infos,
                id_of=lambda info: int(info["row"]["id"]),
                importance_of=lambda info: float(info["importance"]),
                source_weight_of=lambda info: float(
                    source_weights.get(
                        info["primary_source_key"]
                        or (info["source_keys"][0] if info["source_keys"] else ""),
                        ranking.DEFAULT_SOURCE_WEIGHT,
                    )
                ),
                github_hf_bonus_topic=topic,
            )
            for picked, score in ranked:
                picked["rank_score"] = round(score, 2)
                picked["primary_source_weight"] = round(
                    source_weights.get(
                        picked["primary_source_key"]
                        or (picked["source_keys"][0] if picked["source_keys"] else ""),
                        ranking.DEFAULT_SOURCE_WEIGHT,
                    ),
                    3,
                )
                ordered_infos.append(picked)
        selected: list[dict[str, Any]] = []
        for info in ordered_infos:
            r = info["row"]
            selected.append({
                "id": r["id"],
                "title": info["title"],
                "summary": info["summary"],
                "topic": info["topic"],
                "domain": info["topic"],
                "category": str(r["category"] or ""),
                "status": r["status"],
                "verification_kind": str(r["verification_kind"] or "") if "verification_kind" in r.keys() else "",
                "independent_source_count": int(r["independent_source_count"] or 0) if "independent_source_count" in r.keys() else 0,
                "confidence": r["confidence"],
                "importance": round(float(r["importance"] or 0), 1),
                "rank_score": info.get("rank_score", 0.0),
                "primary_source_weight": info.get("primary_source_weight", 0.5),
                "source_count": r["source_count"],
                "published_at": r["reliable_at"] or r["first_published_at"] or r["first_seen"],
                "url": f"/story/{r['id']}",
                "primary_url": r["primary_url"] or "",
                "source_names": info["source_names"],
                "publisher_names": info.get("publisher_names", []),
                "subject_org_key": info.get("subject_org_key", ""),
                "product_key": info.get("product_key", ""),
                "keywords": [str(k) for k in info["keywords"][:8]],
                "claims": [],
                "media": [],
            })
        if win["anchor"] >= today_bj:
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
        else:
            if period == "daily":
                date_args: tuple[Any, ...] = (win["anchor"].isoformat(),)
                date_where = "snapshot_date=?"
            else:
                date_args = (win["start_day"].isoformat(), win["end_day"].isoformat())
                date_where = "snapshot_date>=? AND snapshot_date<?"
            hot_rows = conn.execute(
                f"""SELECT h.rowid id,h.* FROM hot_snapshots h
                    WHERE {date_where} AND h.rank<=8
                    ORDER BY h.snapshot_date DESC, CASE h.platform
                        WHEN 'baidu' THEN 1 WHEN 'toutiao' THEN 2 WHEN 'bilibili' THEN 3
                        WHEN 'douyin' THEN 4 WHEN '163' THEN 5 WHEN 'juejin' THEN 6
                        WHEN 'zhihu' THEN 7 ELSE 9 END, h.rank, h.rowid
                    LIMIT 160""",
                date_args,
            ).fetchall()
            hot_rows = [dict(r) | {"last_seen": r["captured_at"]} for r in hot_rows]
        hot_term_domains = term_domains
        hot_classes = taxonomy.classify_entries_cached(
            conn,
            [
                {"title": str(h["title"] or ""), "summary": "", "text": str(h["title"] or ""),
                 "keywords": [], "category": ""}
                for h in hot_rows
            ],
        )
        hot_domain_by_title = {
            str(h["title"] or ""): str(cls.get("domain") or "社会")
            for h, cls in zip(hot_rows, hot_classes, strict=False)
        }
        hot_by_platform: dict[str, int] = {}
        hot_entries: list[dict[str, Any]] = []
        for h in hot_rows:
            platform = str(h["platform"])
            if hot_by_platform.get(platform, 0) >= 2:
                continue
            hot_by_platform[platform] = hot_by_platform.get(platform, 0) + 1
            title = str(h["title"] or "")
            domain = hot_domain_by_title.get(title) or taxonomy.fallback_domain(title)
            if domain == "AI":
                hot_rel = assess_relevance(title, "", [], "", hot_term_domains, "AI")
                if hot_rel["relevance"] != "core":
                    continue
            hot_entries.append({
                "id": f"hot:{platform}:{int(h['id'])}",
                "story_id": None,
                "hot_id": int(h["id"]),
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
        selected = event_dedupe.dedupe_digest_items(selected)

        # Research progress collection: papers, projects and models tracked in
        # this window. Curated sources are ranked by public signal; raw preprint
        # firehose items only enter when independently verified; release-note
        # bots are excluded; each tracked record appears in one issue only.
        research_rows: list[Any] = []
        research_tiers: dict[str, str] = {}
        curated_research_keys: list[str] = []
        for src in source_meta:
            key = str(src["key"])
            types = research_source_types.get(key)
            if not types:
                continue
            tier = source_registry.research_tier_for_source(src)
            if not tier:
                continue
            research_tiers[key] = tier
            if tier == "curated":
                curated_research_keys.append(key)
        if research_source_types:
            marks = ",".join("?" for _ in research_source_types)
            curated_clause = ""
            curated_args: tuple[Any, ...] = ()
            if curated_research_keys:
                cmarks = ",".join("?" for _ in curated_research_keys)
                curated_clause = (
                    f" OR EXISTS (SELECT 1 FROM items ci WHERE ci.story_id=s.id"
                    f" AND ci.source_key IN ({cmarks}))"
                )
                curated_args = tuple(curated_research_keys)
            research_rows = conn.execute(
                f"""SELECT s.id, s.title, s.title_zh, s.summary, s.summary_zh,
                    s.category, s.status, s.confidence,
                    s.verification_kind, s.independent_source_count,
                    ({db.IMPORTANCE_SQL}) AS importance,
                    s.source_count, s.first_published_at, s.first_seen,
                    s.keywords_json, s.primary_url,
                    {queries.source_names_sql("s")} AS source_names,
                    {queries.publisher_names_sql("s")} AS publisher_names,
                    {queries.source_keys_sql("s")} AS source_keys,
                    {queries.primary_source_sql("s")} AS primary_source_key,
                    rt.tracked_at AS tracked_at
                FROM stories s
                JOIN (
                    SELECT i.story_id,
                           MIN(COALESCE(NULLIF(i.fetched_at,''), '')) AS tracked_at
                    FROM items i
                    WHERE i.story_id IS NOT NULL
                      AND i.source_key IN ({marks})
                    GROUP BY i.story_id
                ) rt ON rt.story_id=s.id
                WHERE rt.tracked_at>=? AND rt.tracked_at<?
                  AND rt.tracked_at!=''
                  AND (s.status IN {queries.TRUSTED_SQL}{curated_clause})
                ORDER BY rt.tracked_at DESC,
                    CASE s.status
                    WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1
                    WHEN 'disputed' THEN 2 ELSE 3 END,
                    importance DESC, s.id DESC""",
                (*research_source_types.keys(), start_iso, end_iso, *curated_args),
            ).fetchall()
        research_signals: dict[int, float] = {}
        research_ids_candidate = [int(r["id"]) for r in research_rows]
        for start in range(0, len(research_ids_candidate), 300):
            chunk = research_ids_candidate[start:start + 300]
            placeholders = ",".join("?" for _ in chunk)
            for it in conn.execute(
                f"SELECT story_id,source_key,raw FROM items WHERE story_id IN ({placeholders})",
                tuple(chunk),
            ).fetchall():
                if str(it["source_key"] or "") not in research_source_types:
                    continue
                raw = str(it["raw"] or "")
                if not raw:
                    continue
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                sig = _research_signal(data)
                sid = int(it["story_id"])
                research_signals[sid] = max(research_signals.get(sid, 0.0), sig)
        seen_ids = {int(item["id"]) for item in selected if isinstance(item.get("id"), int)}
        trusted_statuses = set(queries.TRUSTED_STATUSES)
        research_limit = 12 if period == "daily" else 30
        type_quota = (
            {"paper": 6, "project": 4, "model": 3}
            if period == "daily"
            else {"paper": 14, "project": 8, "model": 7}
        )
        candidates: list[dict[str, Any]] = []
        for r in research_rows:
            sid = int(r["id"])
            if sid in seen_ids:
                continue
            status = str(r["status"] or "")
            if status == "disputed":
                continue
            keywords = db.json_load(r["keywords_json"], [])
            if not isinstance(keywords, list):
                keywords = []
            source_keys = [x for x in str(r["source_keys"] or "").split("|") if x]
            types: list[str] = []
            for key in source_keys:
                for kind in research_source_types.get(key, ()):
                    if kind not in types:
                        types.append(kind)
            if not types:
                continue
            curated = any(research_tiers.get(key) == "curated" for key in source_keys)
            trusted = status in trusted_statuses
            signal = research_signals.get(sid, 0.0)
            if not trusted:
                if not curated:
                    continue
                if "project" in types:
                    continue
                if signal <= 0:
                    continue
            primary_type = next((t for t in ("paper", "project", "model") if t in types), types[0])
            candidates.append({
                "row": r, "sid": sid, "keywords": keywords, "source_keys": source_keys,
                "types": types, "primary_type": primary_type, "trusted": trusted,
                "signal": signal, "importance": float(r["importance"] or 0),
            })
        trusted_candidates = [c for c in candidates if c["trusted"]]
        untrusted_candidates = sorted(
            [c for c in candidates if not c["trusted"]],
            key=lambda c: (-c["signal"], -c["importance"], str(c["row"]["tracked_at"] or "")),
        )
        selected_candidates = trusted_candidates[:]
        remaining = max(0, research_limit - len(selected_candidates))
        type_counts: dict[str, int] = {}
        for c in selected_candidates:
            type_counts[c["primary_type"]] = type_counts.get(c["primary_type"], 0) + 1
        for c in untrusted_candidates:
            if remaining <= 0:
                break
            tp = c["primary_type"]
            if type_counts.get(tp, 0) >= type_quota.get(tp, 3):
                continue
            selected_candidates.append(c)
            type_counts[tp] = type_counts.get(tp, 0) + 1
            remaining -= 1
        status_order = {"verified": 0, "mostly": 1, "unverified": 2}
        selected_candidates.sort(
            key=lambda c: (
                status_order.get(str(c["row"]["status"] or ""), 3),
                -c["signal"],
                -c["importance"],
                str(c["row"]["tracked_at"] or ""),
            )
        )
        research_ids: set[int] = set()
        for c in selected_candidates:
            r = c["row"]
            sid = c["sid"]
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
            research_ids.add(sid)
            title = str(r["title_zh"] or r["title"] or "")
            summary = str(r["summary_zh"] or r["summary"] or "")
            source_names = _source_names(r["source_names"])
            profile = subjects.classify_subject(
                f"{r['title'] or ''} {r['title_zh'] or ''}".strip(),
                c["keywords"], c["source_keys"], source_names, [], summary,
            )
            selected.append({
                "id": sid,
                "title": title,
                "summary": summary,
                "topic": RESEARCH_DOMAIN,
                "domain": RESEARCH_DOMAIN,
                "category": str(r["category"] or ""),
                "status": r["status"],
                "verification_kind": str(r["verification_kind"] or ""),
                "independent_source_count": int(r["independent_source_count"] or 0),
                "confidence": r["confidence"],
                "importance": round(c["importance"], 1),
                "rank_score": round(c["importance"], 2),
                "primary_source_weight": 0.7,
                "source_count": r["source_count"],
                "published_at": r["tracked_at"],
                "tracked_at": r["tracked_at"],
                "original_published_at": r["first_published_at"] or r["first_seen"],
                "url": f"/story/{sid}",
                "primary_url": r["primary_url"] or "",
                "source_names": source_names,
                "publisher_names": _source_names(r["publisher_names"]),
                "source_keys": c["source_keys"],
                "research_types": c["types"],
                "research_signal": round(c["signal"], 2),
                "subject_org_key": profile["subject_org_key"],
                "product_key": profile["product_key"],
                "keywords": [str(k) for k in c["keywords"][:8]],
                "claims": [],
                "media": [],
                "media_count": 0,
                "video_count": 0,
                "cover_url": "",
                "cover_kind": "",
            })

        final_ids: list[int] = []
        for item in selected:
            raw_sid = item.get("id")
            sid = int(raw_sid) if isinstance(raw_sid, int) else 0
            if 0 <= sid < 1_000_000_000 and sid not in research_ids:
                final_ids.append(sid)
            for rid in item.get("related_ids") or []:
                if isinstance(rid, int) and 0 <= rid < 1_000_000_000:
                    final_ids.append(rid)
        final_ids = sorted(set(final_ids))
        claims_by_story: dict[int, list[str]] = {}
        for start in range(0, len(final_ids), 400):
            chunk = final_ids[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            for c in conn.execute(
                f"""SELECT story_id,text FROM claims
                    WHERE story_id IN ({marks}) AND status='supported'
                    ORDER BY story_id,importance DESC,id""",
                tuple(chunk),
            ):
                claims_by_story.setdefault(int(c["story_id"]), []).append(str(c["text"]))
        for item in selected:
            raw_sid = item.get("id")
            sid = int(raw_sid) if isinstance(raw_sid, int) else 0
            if 0 <= sid < 1_000_000_000 and sid not in research_ids:
                related = [int(x) for x in (item.get("related_ids") or []) if isinstance(x, int) and x < 1_000_000_000]
                item["claims"] = [
                    text for k in [sid, *related] for text in claims_by_story.get(k, [])
                ]
        media_by_story = media_mod.for_stories_bulk(conn, final_ids, max_items=0)
        for item in selected:
            raw_sid = item.get("id")
            sid = int(raw_sid) if isinstance(raw_sid, int) else 0
            if 0 <= sid < 1_000_000_000 and sid not in research_ids:
                related = [int(x) for x in (item.get("related_ids") or []) if isinstance(x, int) and x < 1_000_000_000]
                media_items: list[dict[str, Any]] = []
                seen_media: set[int] = set()
                for k in [sid, *related]:
                    for m in media_by_story.get(k, []):
                        mid = int(m.get("id") or 0)
                        if mid in seen_media:
                            continue
                        seen_media.add(mid)
                        media_items.append(m)
                item["media"] = media_items
        media_mod.attach_media_summaries(
            conn, [item for item in selected if item.get("id") not in research_ids]
        )
    finally:
        conn.close()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for story in selected:
        grouped.setdefault(story["domain"], []).append(story)
    sections: list[dict[str, Any]] = [
        {
            "topic": topic,
            "domain": topic,
            "kind": "research" if topic == RESEARCH_DOMAIN else "topic",
            "stories": stories,
            "importance": round(sum(float(s["importance"]) for s in stories), 1),
        }
        for topic, stories in grouped.items()
    ]
    order_index = {name: idx for idx, name in enumerate(DOMAIN_ORDER)}
    sections.sort(key=lambda s: (order_index.get(s["topic"], 99), -s["importance"], s["topic"]))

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
