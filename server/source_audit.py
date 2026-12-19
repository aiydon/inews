from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from . import db, digest

MIN_AI_SAMPLE = 5
REMOVE_AI_SAMPLE = 10
CORE_RATE_KEEP = 0.65
EDGE_RATE_DOWNGRADE = 0.35


def audit_sources(conn=None, days: int = 14) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        term_domains = digest._keyword_domains(
            conn.execute("SELECT term,parent FROM keywords").fetchall()
        )
        rows = conn.execute(
            """SELECT s.id, s.title, s.title_zh, s.summary, s.summary_zh,
                      s.category, s.status, s.keywords_json, s.first_published_at,
                      s.first_seen,
                      (SELECT group_concat(sk,'|') FROM (
                          SELECT DISTINCT i.source_key sk FROM items i
                          WHERE i.story_id=s.id ORDER BY i.source_key
                      )) AS source_keys
               FROM stories s
               WHERE COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?""",
            (cutoff,),
        ).fetchall()
        source_meta = {
            str(r["key"]): dict(r)
            for r in conn.execute("SELECT key,name,topic,is_primary,weight,item_count FROM sources")
        }
        stats: dict[str, dict[str, Any]] = defaultdict(lambda: {
            "stories": 0, "ai_domain": 0, "core": 0, "edge": 0, "none": 0,
            "non_ai": 0, "examples": [],
        })
        for r in rows:
            keys = [x for x in str(r["source_keys"] or "").split("|") if x]
            if not keys:
                continue
            keywords = db.json_load(r["keywords_json"], []) or []
            title = str(r["title_zh"] or r["title"] or "")
            summary = str(r["summary_zh"] or r["summary"] or "")
            topic = digest._domain_for(
                title, summary, keywords, str(r["category"] or ""), term_domains
            )
            if topic != "AI" and set(keys) & digest.AI_OFFICIAL_SOURCES:
                topic = "AI"
            if topic == "AI":
                relevance = digest.assess_relevance(
                    title, summary, keywords, str(r["category"] or ""), term_domains,
                    "AI", source_keys=keys,
                )["relevance"]
            else:
                relevance = "non_ai"
            for key in keys:
                item = stats[key]
                item["stories"] += 1
                if topic == "AI":
                    item["ai_domain"] += 1
                    item[relevance] += 1
                    if relevance == "core" and len(item["examples"]) < 2:
                        item["examples"].append(title[:48])
                else:
                    item["non_ai"] += 1
        out_rows: list[dict[str, Any]] = []
        for key, item in stats.items():
            meta = source_meta.get(key, {})
            topic = str(meta.get("topic") or "")
            primary = bool(meta.get("is_primary"))
            ai_domain = int(item["ai_domain"])
            core = int(item["core"])
            edge = int(item["edge"])
            core_rate = round(core / ai_domain, 3) if ai_domain else 0.0
            edge_rate = round(edge / ai_domain, 3) if ai_domain else 0.0
            if primary or key in digest.AI_OFFICIAL_SOURCES:
                action = "official_keep"
            elif topic != "AI":
                action = "other_topic_keep"
            elif ai_domain < MIN_AI_SAMPLE:
                action = "insufficient_ai_sample"
            elif core == 0 and ai_domain >= REMOVE_AI_SAMPLE:
                action = "candidate_remove"
            elif core_rate < CORE_RATE_KEEP or edge_rate > EDGE_RATE_DOWNGRADE:
                action = "downgrade"
            else:
                action = "keep"
            out_rows.append({
                "key": key,
                "name": meta.get("name") or key,
                "topic": topic,
                "weight": meta.get("weight"),
                "is_primary": primary,
                "stories": item["stories"],
                "ai_domain": ai_domain,
                "core": core,
                "edge": edge,
                "none": item["none"],
                "non_ai": item["non_ai"],
                "ai_core_rate": core_rate,
                "ai_edge_rate": edge_rate,
                "suggested_action": action,
                "examples": item["examples"],
            })
        out_rows.sort(key=lambda x: (-int(x["ai_domain"]), -int(x["stories"]), str(x["key"])))
        counts: defaultdict[str, int] = defaultdict(int)
        for row in out_rows:
            counts[str(row["suggested_action"])] += 1
        return {
            "days": days,
            "generated_at": db.now(),
            "read_only": True,
            "counts": dict(counts),
            "sources": out_rows,
        }
    finally:
        if own:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit source AI precision (read-only)")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = audit_sources(days=args.days)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"window={report['days']}d counts={report['counts']}")
        for row in report["sources"]:
            if row["ai_domain"]:
                print(
                    f"{row['key']:<24} ai={row['ai_domain']:>3} core={row['core']:>3} "
                    f"edge={row['edge']:>3} rate={row['ai_core_rate']:.2f} "
                    f"w={row['weight']} action={row['suggested_action']}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
