from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from . import dates, db, digest, source_registry

MIN_SAMPLE = 5
LOW_HEALTH = 40.0
LOW_QUALITY = 38.0


def _safe_rate(num: float, den: float) -> float:
    return round(num / den, 3) if den else 0.0


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _recency_score(last: str | None, interval_min: int, now: datetime) -> float:
    dt = _parse_dt(last)
    if dt is None:
        return 0.0
    expected = timedelta(minutes=max(interval_min * 2, 60))
    age = now - dt
    if age <= expected:
        return 100.0
    if age <= timedelta(days=7):
        return max(0.0, 100.0 * (1 - (age - expected) / (timedelta(days=7) - expected)))
    if age <= timedelta(days=90):
        return max(0.0, 35.0 * (1 - (age - timedelta(days=7)) / timedelta(days=83)))
    return 0.0


def _base_weight(role: str) -> float:
    return {
        "official": 0.95,
        "official_update": 0.85,
        "preprint": 0.78,
        "repository": 0.78,
        "independent_media": 0.68,
        "community": 0.45,
        "aggregator": 0.35,
        "hot_signal": 0.20,
    }.get(role, 0.6)


def _grade(score: float) -> tuple[str, str]:
    if score >= 80:
        return "A", "高质量"
    if score >= 60:
        return "B", "稳定"
    if score >= 40:
        return "C", "一般"
    return "D", "低质量"


def source_directory(conn=None, days: int = 30) -> dict[str, Any]:
    """Compute source health, content, increment, value and resource scores.

    Scores are derived from independent observations (requests, parsed items,
    dates, provenance, evidence, field relevance) and deliberately do not use
    the current source weight as an input.
    """
    own = conn is None
    conn = conn or db.connect()
    now = datetime.now(UTC)
    try:
        cutoff = (now - timedelta(days=days)).isoformat(timespec="seconds")
        cutoff7 = (now - timedelta(days=7)).isoformat(timespec="seconds")
        cutoff90 = (now - timedelta(days=90)).isoformat(timespec="seconds")
        sources = [dict(r) for r in conn.execute(
            "SELECT * FROM sources ORDER BY is_primary DESC, weight DESC, name"
        )]
        rel_item = dates.reliable_date_sql("i")
        item_stats: dict[str, dict[str, Any]] = {}
        item_rows = conn.execute(
            f"""SELECT i.source_key,
                    COUNT(*) items_all,
                    SUM(CASE WHEN COALESCE(NULLIF(i.published_at,''), i.fetched_at)>=? THEN 1 ELSE 0 END) items_window,
                    SUM(CASE WHEN length(COALESCE(i.content,''))>=200 THEN 1 ELSE 0 END) valid_content,
                    SUM(CASE WHEN {rel_item} IS NOT NULL THEN 1 ELSE 0 END) reliable_dates,
                    SUM(CASE WHEN length(COALESCE(i.content,''))<200
                              AND length(COALESCE(i.excerpt,''))<120 THEN 1 ELSE 0 END) thin_items,
                    COUNT(DISTINCT CASE WHEN {rel_item} IS NOT NULL THEN {rel_item} END) distinct_days,
                    MAX(COALESCE(NULLIF({rel_item}, ''), NULLIF(i.published_at,''), i.fetched_at)) last_published
             FROM items i GROUP BY i.source_key""",
            (cutoff,),
        ).fetchall()
        for r in item_rows:
            item_stats[str(r["source_key"])] = dict(r)

        origins: dict[str, set[str]] = defaultdict(set)
        origin_by_source: dict[str, list[str]] = defaultdict(list)
        for r in conn.execute(
            """SELECT source_key, origin_key FROM items
               WHERE COALESCE(origin_key,'')!='' AND COALESCE(NULLIF(published_at,''),fetched_at)>=?""",
            (cutoff,),
        ):
            origin_by_source[str(r["source_key"])].append(str(r["origin_key"]))
            origins[str(r["origin_key"])].add(str(r["source_key"]))

        run_stats: dict[str, dict[str, Any]] = {}
        try:
            for r in conn.execute(
                """SELECT source_key,
                          COUNT(*) runs,
                          SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) ok_runs,
                          SUM(CASE WHEN status='ok' AND run_at>=? THEN 1 ELSE 0 END) ok_7d,
                          SUM(CASE WHEN run_at>=? THEN 1 ELSE 0 END) runs_7d,
                          SUM(CASE WHEN run_at>=? THEN 1 ELSE 0 END) runs_90d,
                          SUM(CASE WHEN status='ok' AND run_at>=? THEN 1 ELSE 0 END) ok_90d,
                          AVG(CASE WHEN latency_ms>0 THEN latency_ms END) avg_latency,
                          AVG(CASE WHEN status='ok' THEN items END) avg_items,
                          MAX(CASE WHEN status='ok' THEN run_at END) last_success
                   FROM source_runs GROUP BY source_key""",
                (cutoff7, cutoff7, cutoff90, cutoff90),
            ):
                run_stats[str(r["source_key"])] = dict(r)
        except Exception:
            run_stats = {}

        story_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {
            "stories": 0, "ai_domain": 0, "core": 0, "edge": 0, "none": 0, "non_ai": 0,
        })
        try:
            term_domains = digest._keyword_domains(
                conn.execute("SELECT term,parent FROM keywords").fetchall()
            )
            story_rows = conn.execute(
                """SELECT s.id,s.title,s.title_zh,s.summary,s.summary_zh,s.category,s.status,
                          s.keywords_json,s.first_published_at,s.first_seen,
                          (SELECT group_concat(sk,'|') FROM (
                              SELECT DISTINCT i.source_key sk FROM items i
                              WHERE i.story_id=s.id ORDER BY i.source_key
                          )) AS source_keys
                   FROM stories s
                   WHERE COALESCE(NULLIF(s.first_published_at,''),s.first_seen)>=?""",
                (cutoff,),
            ).fetchall()
            for r in story_rows:
                keys = [x for x in str(r["source_keys"] or "").split("|") if x]
                if not keys:
                    continue
                keywords = db.json_load(r["keywords_json"], []) or []
                title = str(r["title_zh"] or r["title"] or "")
                summary = str(r["summary_zh"] or r["summary"] or "")
                topic = digest._domain_for(
                    title, summary, keywords, str(r["category"] or ""), term_domains
                )
                if topic != "AI" and set(keys) & source_registry.AI_OFFICIAL_SOURCES:
                    topic = "AI"
                if topic == "AI":
                    relevance = digest.assess_relevance(
                        title, summary, keywords, str(r["category"] or ""), term_domains,
                        "AI", source_keys=keys,
                    )["relevance"]
                else:
                    relevance = "non_ai"
                for key in keys:
                    entry = story_stats[key]
                    entry["stories"] += 1
                    if topic == "AI":
                        entry["ai_domain"] += 1
                        entry[relevance] += 1
                    else:
                        entry["non_ai"] += 1
        except Exception:
            story_stats = defaultdict(lambda: {
                "stories": 0, "ai_domain": 0, "core": 0, "edge": 0, "none": 0, "non_ai": 0,
            })

        evidence_stats: dict[str, int] = {}
        try:
            for r in conn.execute(
                """SELECT i.source_key, COUNT(DISTINCT e.claim_id) n
                   FROM evidence e JOIN items i ON i.id=e.item_id
                   JOIN claims c ON c.id=e.claim_id
                   WHERE e.quote_ok=1 AND e.supports=1 AND c.checked_at>=?
                   GROUP BY i.source_key""",
                (cutoff,),
            ):
                evidence_stats[str(r["source_key"])] = int(r["n"])
        except Exception:
            evidence_stats = {}

        rows: list[dict[str, Any]] = []
        for s in sources:
            key = str(s["key"])
            kind = str(s.get("kind") or "")
            role = str(s.get("channel_role") or source_registry.channel_role(key, kind))
            ist = item_stats.get(key, {})
            rst = run_stats.get(key, {})
            st = story_stats.get(key) or {
                "stories": 0, "ai_domain": 0, "core": 0, "edge": 0, "none": 0, "non_ai": 0,
            }
            items_all = int(ist.get("items_all") or 0)
            items_window = int(ist.get("items_window") or 0)
            runs = int(rst.get("runs") or 0)
            ok_runs = int(rst.get("ok_runs") or 0)
            runs_7d = int(rst.get("runs_7d") or 0)
            ok_7d = int(rst.get("ok_7d") or 0)
            if runs:
                fetch_success_rate = _safe_rate(ok_runs, runs)
            else:
                fetch_success_rate = 1.0 if s.get("last_status") == "ok" else 0.0
            last_success = str(rst.get("last_success") or s.get("last_success_at") or s.get("last_run_at") or "")
            interval = int(s.get("fetch_interval_min") or 30)
            latency = float(rst.get("avg_latency") or s.get("avg_latency_ms") or 0.0)
            recency = _recency_score(last_success, interval, now)
            latency_score = max(0.0, 100.0 - min(100.0, latency / 50.0))
            health_score = round(
                0.60 * fetch_success_rate * 100 + 0.20 * latency_score + 0.20 * recency, 1
            )
            valid_rate = _safe_rate(int(ist.get("valid_content") or 0), items_all)
            date_rate = _safe_rate(int(ist.get("reliable_dates") or 0), items_all)
            thin_rate = _safe_rate(int(ist.get("thin_items") or 0), items_all)
            content_score = round(
                100 * (0.45 * valid_rate + 0.35 * date_rate + 0.20 * (1 - thin_rate)), 1
            )
            all_origins = origin_by_source.get(key, [])
            shared = sum(1 for o in all_origins if len(origins.get(o, set())) > 1)
            original_rate = _safe_rate(len(all_origins) - shared, len(all_origins)) if all_origins else 0.0
            duplicate_rate = _safe_rate(shared, len(all_origins)) if all_origins else 0.0
            unique_events = int(st.get("stories") or 0)
            event_ratio = min(1.0, unique_events / max(items_window, 1))
            increment_score = round(
                100 * (0.35 * event_ratio + 0.35 * original_rate + 0.30 * (1 - duplicate_rate)), 1
            )
            ai_domain = int(st.get("ai_domain") or 0)
            core = int(st.get("core") or 0)
            edge = int(st.get("edge") or 0)
            non_ai = int(st.get("non_ai") or 0)
            topic = str(s.get("topic") or "AI")
            ai_core_rate = _safe_rate(core, ai_domain)
            if topic == "AI":
                if ai_domain >= MIN_SAMPLE:
                    value_score = round(100 * ai_core_rate, 1)
                else:
                    value_score = 50.0
            else:
                value_score = round(100 * _safe_rate(non_ai, unique_events), 1) if unique_events else 50.0
            requests = max(runs or items_window or 1, 1)
            effective_per_request = unique_events / requests
            cost_score = round(min(100.0, 100.0 * effective_per_request), 1)
            quality_score = round(
                0.25 * health_score + 0.25 * content_score + 0.25 * increment_score
                + 0.15 * value_score + 0.10 * cost_score, 1
            )
            grade, grade_label = _grade(quality_score)
            current_weight = float(s.get("weight") or 0.5)
            base = _base_weight(role)
            delta = (quality_score - 62.0) / 100.0 * 0.30
            proposed_weight = round(max(0.15, min(1.0, base + delta)), 2)
            if quality_score < 35 and role in {"independent_media", "aggregator", "community"} and items_window >= 10:
                weight_action = "retire_candidate"
                reason = "低质量且已有足够的近期样本,建议暂停或退役"
            elif fetch_success_rate < 0.5 or health_score < LOW_HEALTH:
                weight_action = "pause_candidate"
                reason = "近期采集健康度偏低,检查入口、网络或解析"
            elif items_window < MIN_SAMPLE:
                weight_action = "insufficient_sample"
                reason = "观察窗口内样本不足,保留原权重并继续观察"
            elif proposed_weight >= current_weight + 0.05:
                weight_action = "raise_weight"
                reason = "多维质量评分高于当前权重对应水平"
            elif proposed_weight <= current_weight - 0.05:
                weight_action = "lower_weight"
                reason = "多维质量评分低于当前权重对应水平"
            else:
                weight_action = "keep"
                reason = "当前权重与质量评分基本匹配"
            ai_domain = int(st.get("ai_domain") or 0)
            core = int(st.get("core") or 0)
            edge = int(st.get("edge") or 0)
            ai_core_rate = _safe_rate(core, ai_domain)
            edge_rate = _safe_rate(edge, ai_domain)
            if bool(s.get("is_primary")) or key in source_registry.OFFICIAL_SOURCE_KEYS or key in source_registry.AI_OFFICIAL_SOURCES:
                action = "official_keep"
            elif str(s.get("topic") or "AI") != "AI":
                action = "other_topic_keep"
            elif ai_domain < MIN_SAMPLE:
                action = "insufficient_ai_sample"
            elif core == 0 and ai_domain >= 10:
                action = "candidate_remove"
            elif ai_core_rate < 0.65 or edge_rate > 0.35:
                action = "downgrade"
            else:
                action = "keep"
            rows.append({
                "source_key": key,
                "key": key,
                "name": s.get("name") or key,
                "publisher": s.get("publisher") or "",
                "publisher_key": s.get("publisher_key") or source_registry.publisher_key_for(key),
                "channel_role": role,
                "kind": kind,
                "lang": s.get("lang") or "",
                "country": s.get("country") or "",
                "topic": topic,
                "topics": [x for x in str(s.get("topics") or topic).split(",") if x],
                "content_types": [x for x in str(s.get("content_types") or "article").split(",") if x],
                "evidence_scope": s.get("evidence_scope") or source_registry.evidence_scope(key, kind, int(s.get("is_primary") or 0)),
                "is_primary": bool(s.get("is_primary")),
                "status": s.get("status") or "active",
                "enabled": bool(s.get("enabled", 1)),
                "url": s.get("url") or "",
                "home": s.get("home") or "",
                "max_items": int(s.get("max_items") or 0),
                "last_run_at": s.get("last_run_at"),
                "last_status": s.get("last_status"),
                "last_error": s.get("last_error") or "",
                "item_count": items_all,
                "fetch_interval_min": int(s.get("fetch_interval_min") or 30),
                "next_run_at": s.get("next_run_at") or "",
                "last_http_status": int(s.get("last_http_status") or 0),
                "consecutive_failures": int(s.get("consecutive_failures") or 0),
                "proxy_mode": s.get("proxy_mode") or "direct",
                "last_items_count": int(s.get("last_items_count") or 0),
                "review_reason": s.get("review_reason") or "",
                "reviewed_at": s.get("reviewed_at") or "",
                "current_weight": current_weight,
                "weight": current_weight,
                "proposed_weight": proposed_weight,
                "sample_size": items_window,
                "items": items_all,
                "items_30d": items_window,
                "items_7d": int(ist.get("items_window") or 0) if days == 7 else None,
                "fetch_success_rate": fetch_success_rate,
                "fetch_success_rate_7d": _safe_rate(ok_7d, runs_7d) if runs_7d else fetch_success_rate,
                "valid_content_rate": valid_rate,
                "reliable_date_rate": date_rate,
                "original_rate": original_rate,
                "duplicate_rate": duplicate_rate,
                "unique_event_count": unique_events,
                "stories": unique_events,
                "independent_evidence_count": evidence_stats.get(key, 0),
                "ai_domain": ai_domain,
                "core": core,
                "edge": edge,
                "none": int(st.get("none") or 0),
                "non_ai": non_ai,
                "ai_core_rate": ai_core_rate,
                "ai_edge_rate": _safe_rate(edge, ai_domain),
                "last_success": last_success,
                "last_success_at": last_success,
                "last_published": str(ist.get("last_published") or ""),
                "avg_latency_ms": round(latency, 1),
                "health_score": health_score,
                "content_score": content_score,
                "increment_score": increment_score,
                "value_score": value_score,
                "cost_score": cost_score,
                "quality_score": quality_score,
                "quality_grade": grade,
                "quality_label": grade_label,
                "suggested_action": action,
                "action": action,
                "weight_action": weight_action,
                "reason": reason,
            })
        rows.sort(key=lambda x: (not x["is_primary"], -float(x["weight"] or 0), str(x["source_key"])))
        counts: defaultdict[str, int] = defaultdict(int)
        for row in rows:
            counts[str(row["action"])] += 1
        return {
            "days": days,
            "generated_at": db.now(),
            "read_only": True,
            "counts": dict(counts),
            "sources": rows,
        }
    finally:
        if own:
            conn.close()


def audit_sources(conn=None, days: int = 14) -> dict[str, Any]:
    return source_directory(conn=conn, days=days)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit source quality (read-only)")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = audit_sources(days=args.days)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"window={report['days']}d counts={report['counts']}")
        for row in report["sources"]:
            print(
                f"{row['source_key']:<24} role={row['channel_role']:<16} "
                f"quality={row['quality_score']:>5} w={row['current_weight']}->{row['proposed_weight']} "
                f"action={row['action']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
