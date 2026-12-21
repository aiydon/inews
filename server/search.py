from __future__ import annotations

import time
from typing import Any

from . import queries


def _escape_like(term: str) -> str:
    return term.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _terms(query: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in str(query or "").strip().split():
        term = raw.strip()
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(term)
        if len(out) >= 8:
            break
    return out


def _match_and_score(
    hay: str,
    terms: list[str],
    phrase: str,
) -> tuple[str, str, list[Any], list[Any]]:
    """Build (where_sql, score_sql, score_params, where_params).

    Multi-word queries require most terms to match so common numeric fragments
    such as "1.5" do not pull in the whole corpus, while still allowing a
    verified follow-up story that omits one detail like "30B".
    """
    if not terms:
        return "0", "0", [], []
    match_parts: list[str] = []
    count_parts: list[str] = []
    term_patterns: list[str] = []
    for term in terms:
        pattern = f"%{_escape_like(term)}%"
        cond = f"({hay} LIKE ? ESCAPE '!')"
        match_parts.append(cond)
        count_parts.append(f"CASE WHEN {cond} THEN 1 ELSE 0 END")
        term_patterns.append(pattern)
    count_expr = "(" + " + ".join(count_parts) + ")"
    phrase_pattern = f"%{_escape_like(phrase)}%"
    phrase_expr = f"CASE WHEN ({hay} LIKE ? ESCAPE '!') THEN 2 ELSE 0 END"
    score_sql = f"({count_expr} + {phrase_expr})"
    score_params: list[Any] = [*term_patterns, phrase_pattern]
    if len(terms) <= 2:
        min_match = len(terms)
    elif len(terms) <= 4:
        min_match = len(terms) - 1
    else:
        min_match = max(2, len(terms) - 2)
    where_sql = f"({count_expr} >= ?) AND ({' OR '.join(match_parts)})"
    where_params: list[Any] = [*term_patterns, min_match, *term_patterns]
    return where_sql, score_sql, score_params, where_params


def search_all(conn, query: str, *, limit: int = 20) -> dict[str, Any]:
    started = time.perf_counter()
    q = str(query or "").strip()[:120]
    terms = _terms(q)
    limit = max(1, min(int(limit or 20), 50))
    out: dict[str, Any] = {
        "query": q,
        "terms": terms,
        "stories": [],
        "story_count": 0,
        "items": [],
        "item_count": 0,
        "claims": [],
        "claim_count": 0,
        "sources": [],
        "source_count": 0,
    }
    if not terms:
        out["took_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return out

    # 1) Stories: match title/summary/url, rank by number of matched terms and phrase.
    story_hay = (
        "COALESCE(s.title,'') || ' ' || COALESCE(s.title_zh,'') || ' ' || "
        "COALESCE(s.summary,'') || ' ' || COALESCE(s.summary_zh,'') || ' ' || "
        "COALESCE(s.primary_url,'')"
    )
    where_sql, score_sql, score_p, where_p = _match_and_score(story_hay, terms, q)
    story_count = int(conn.execute(
        f"SELECT COUNT(*) FROM stories s WHERE {where_sql}", where_p
    ).fetchone()[0])
    ranked = conn.execute(
        f"""SELECT s.id, ({score_sql}) AS search_score
            FROM stories s
            WHERE {where_sql}
            ORDER BY search_score DESC,
              CASE s.status WHEN 'verified' THEN 0 WHEN 'mostly' THEN 1
                WHEN 'disputed' THEN 2 ELSE 3 END,
              COALESCE(NULLIF(s.first_published_at,''), s.first_seen) DESC,
              s.id DESC
            LIMIT ?""",
        (*score_p, *where_p, limit),
    ).fetchall()
    story_ids = [int(r["id"]) for r in ranked]
    if story_ids:
        marks = ",".join("?" for _ in story_ids)
        rows = conn.execute(
            queries.LIST_SQL + f" WHERE s.id IN ({marks})", tuple(story_ids)
        ).fetchall()
        by_id = {int(r["id"]): r for r in rows}
        out["stories"] = [by_id[sid] for sid in story_ids if sid in by_id]
    out["story_count"] = story_count

    # 2) Raw items: match title/excerpt/source name/publisher.
    item_hay = (
        "COALESCE(i.title,'') || ' ' || COALESCE(i.excerpt,'') || ' ' || "
        "COALESCE(src.name,'') || ' ' || COALESCE(i.publisher,'')"
    )
    where_sql, score_sql, score_p, where_p = _match_and_score(item_hay, terms, q)
    item_from = (
        "FROM items i LEFT JOIN sources src ON src.key=i.source_key "
        "LEFT JOIN stories s ON s.id=i.story_id"
    )
    item_count = int(conn.execute(
        f"SELECT COUNT(*) {item_from} WHERE {where_sql}", where_p
    ).fetchone()[0])
    item_rows = conn.execute(
        f"""SELECT i.id, i.story_id, i.source_key, i.title,
                   substr(COALESCE(i.excerpt,''),1,360) AS excerpt,
                   i.url, i.original_url, i.published_at, i.fetched_at,
                   i.date_status, i.publisher, i.publisher_key,
                   src.name AS source_name,
                   s.title AS story_title, s.title_zh AS story_title_zh,
                   s.status AS story_status,
                   ({score_sql}) AS search_score
            {item_from}
            WHERE {where_sql}
            ORDER BY search_score DESC,
                     COALESCE(NULLIF(i.published_at,''), i.fetched_at) DESC,
                     i.id DESC
            LIMIT ?""",
        (*score_p, *where_p, limit),
    ).fetchall()
    out["items"] = [dict(r) for r in item_rows]
    out["item_count"] = item_count

    # 3) Claims: match claim text, show linked story context.
    claim_hay = "COALESCE(c.text,'')"
    where_sql, score_sql, score_p, where_p = _match_and_score(claim_hay, terms, q)
    claim_from = "FROM claims c JOIN stories s ON s.id=c.story_id"
    claim_count = int(conn.execute(
        f"SELECT COUNT(*) {claim_from} WHERE {where_sql}", where_p
    ).fetchone()[0])
    claim_rows = conn.execute(
        f"""SELECT c.id, c.story_id, c.text, c.status, c.importance, c.confidence,
                   c.independent_support_count, c.contradiction_count, c.checked_at,
                   s.title AS story_title, s.title_zh AS story_title_zh,
                   s.status AS story_status,
                   ({score_sql}) AS search_score
            {claim_from}
            WHERE {where_sql}
            ORDER BY search_score DESC, c.importance DESC, c.id DESC
            LIMIT ?""",
        (*score_p, *where_p, min(limit, 20)),
    ).fetchall()
    out["claims"] = [dict(r) for r in claim_rows]
    out["claim_count"] = claim_count

    # 4) Sources: help locating publisher / channel configuration.
    source_hay = (
        "COALESCE(name,'') || ' ' || COALESCE(publisher,'') || ' ' || "
        "COALESCE(key,'') || ' ' || COALESCE(publisher_key,'') || ' ' || "
        "COALESCE(home,'') || ' ' || COALESCE(url,'')"
    )
    where_sql, score_sql, score_p, where_p = _match_and_score(source_hay, terms, q)
    source_count = int(conn.execute(
        f"SELECT COUNT(*) FROM sources WHERE {where_sql}", where_p
    ).fetchone()[0])
    source_rows = conn.execute(
        f"""SELECT key, name, kind, url, home, lang, country, topic,
                   publisher, publisher_key, channel_role, last_status,
                   last_success_at, weight, item_count, status, review_reason,
                   ({score_sql}) AS search_score
            FROM sources
            WHERE {where_sql}
            ORDER BY search_score DESC, weight DESC, name
            LIMIT ?""",
        (*score_p, *where_p, min(limit, 10)),
    ).fetchall()
    out["sources"] = [dict(r) for r in source_rows]
    out["source_count"] = source_count
    out["took_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return out
