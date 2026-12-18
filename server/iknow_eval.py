from __future__ import annotations

import argparse
import json
import re
from typing import Any

from . import config, db, digest, iknow

DEFAULT_QUERIES = [
    "最近人工智能、大模型、智能体和机器学习的重要新闻、模型发布与产品更新",
    "人工智能芯片、算力、数据中心和大型模型训练",
    "生成式人工智能、机器人、多模态和开源模型",
]

ITEM_PATH_RE = re.compile(r"/(\d+)\.md$")


def _item_id(path: str) -> int | None:
    match = ITEM_PATH_RE.search(path or "")
    return int(match.group(1)) if match else None


def _labels(conn, item_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not item_ids:
        return {}
    ids = sorted(set(item_ids))
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT i.id, i.title, i.excerpt, i.content, i.source_key, i.story_id,
                   COALESCE(s.category,'') category, COALESCE(s.keywords_json,'[]') keywords_json
            FROM items i LEFT JOIN stories s ON s.id=i.story_id
            WHERE i.id IN ({marks})""",
        ids,
    ).fetchall()
    term_domains = digest._keyword_domains(
        conn.execute("SELECT term,parent FROM keywords").fetchall()
    )
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        keywords = db.json_load(r["keywords_json"], []) or []
        title = str(r["title"] or "")
        summary = str(r["excerpt"] or r["content"] or "")[:500]
        relevance = digest.assess_relevance(
            title, summary, keywords, str(r["category"] or ""), term_domains,
            "AI", source_keys=[str(r["source_key"] or "")],
        )
        out[int(r["id"])] = {
            "title": title,
            "relevance": relevance["relevance"],
            "reasons": relevance["reasons"],
            "category": r["category"],
            "source_key": r["source_key"],
        }
    return out


def evaluate_semantic(
    conn=None,
    *,
    queries: list[str] | None = None,
    prefix: str | None = None,
    limit: int = 20,
    mode: str = "hybrid",
) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        use_prefix = prefix or f"{config.IKNOW_PREFIX.rstrip('/')}/articles"
        query_list = queries or DEFAULT_QUERIES
        results: list[dict[str, Any]] = []
        total_core = total_edge = total_non = total_unknown = 0
        with iknow.client() as client:
            for query in query_list:
                response = client.search(
                    query, mode=mode, prefix=use_prefix, limit=min(100, max(1, limit)),
                )
                hits = response.get("hits") or []
                ids = [i for i in (_item_id(h.get("path", "")) for h in hits) if i]
                labels = _labels(conn, ids)
                scored_hits = []
                core = edge = non = unknown = 0
                for rank, hit in enumerate(hits, start=1):
                    iid = _item_id(hit.get("path", ""))
                    label = labels.get(iid) if iid else None
                    rel = label["relevance"] if label else "unknown"
                    if rel == "core":
                        core += 1
                    elif rel == "edge":
                        edge += 1
                    elif rel == "none":
                        non += 1
                    else:
                        unknown += 1
                    scored_hits.append({
                        "rank": rank,
                        "path": hit.get("path", ""),
                        "score": round(float(hit.get("score") or 0), 4),
                        "title": label["title"][:80] if label else "",
                        "relevance": rel,
                        "source_key": label["source_key"] if label else "",
                    })
                total_core += core
                total_edge += edge
                total_non += non
                total_unknown += unknown
                returned = len(scored_hits)
                results.append({
                    "query": query,
                    "mode": mode,
                    "total": response.get("total"),
                    "truncated": response.get("truncated"),
                    "returned": returned,
                    "core": core,
                    "edge": edge,
                    "non_ai": non,
                    "unknown": unknown,
                    "core_precision": round(core / returned, 3) if returned else 0.0,
                    "top_hits": scored_hits[:10],
                })
        total_returned = total_core + total_edge + total_non + total_unknown
        return {
            "prefix": use_prefix,
            "mode": mode,
            "limit": limit,
            "queries": results,
            "aggregate": {
                "returned": total_returned,
                "core": total_core,
                "edge": total_edge,
                "non_ai": total_non,
                "unknown": total_unknown,
                "core_precision": round(total_core / total_returned, 3) if total_returned else 0.0,
            },
            "note": (
                "单次试采评估，只代表当前已解析文章样本；语义检索用于辅助检索和召回，"
                "不作为核心 AI 相关性硬门槛，因为不少通用行业/社会文档也有 0.5-0.65 相似分。"
            ),
        }
    finally:
        if own:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate iknow semantic search against AI relevance labels")
    parser.add_argument("--query", action="append", default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--mode", choices=["hybrid", "keyword"], default="hybrid")
    parser.add_argument("--prefix", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = evaluate_semantic(
        queries=args.query, prefix=args.prefix, limit=args.limit, mode=args.mode,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report["aggregate"], ensure_ascii=False))
        for item in report["queries"]:
            print(f"{item['query'][:36]} precision={item['core_precision']} total={item['total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
