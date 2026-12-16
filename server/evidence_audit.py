from __future__ import annotations

import argparse
import json
from typing import Any

from . import db, provenance, verify


def _legacy_source_count(conn, sid: int) -> int:
    row = conn.execute(
        """SELECT COUNT(DISTINCT COALESCE(s.key, e.source_name)) AS n
           FROM evidence e
           JOIN claims c ON c.id=e.claim_id
           LEFT JOIN items i ON i.id=e.item_id
           LEFT JOIN sources s ON s.key=i.source_key
           WHERE c.story_id=? AND e.quote_ok=1""",
        (sid,),
    ).fetchone()
    return int(row["n"] or 0) if row else 0


def _provenance_classification(conn, sid: int, independent: int) -> str:
    rows = conn.execute(
        "SELECT i.*, s.name source_name, s.is_primary src_primary "
        "FROM items i LEFT JOIN sources s ON s.key=i.source_key WHERE i.story_id=?",
        (sid,),
    ).fetchall()
    provs = [provenance.resolve_item_provenance(dict(r)) for r in rows]
    origins = {p["origin_key"] for p in provs if p.get("origin_key")}
    publishers = {p["publisher_key"] for p in provs if p.get("publisher_key")}
    if independent >= 2:
        return "independent"
    if origins and len(origins) == 1:
        return "same_origin"
    if publishers and len(publishers) == 1 and not any(not p.get("known") for p in provs):
        return "same_publisher_channel"
    if not provs or any(not p.get("known") for p in provs):
        return "unknown"
    return "unknown"


def review_verified(conn=None, *, only_changed: bool = False) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute(
            """SELECT id,title,status,confidence,verification_reason,verification_kind,
                      source_count,first_published_at,first_seen,updated_at
               FROM stories WHERE status='verified' ORDER BY id"""
        ).fetchall()
        entries: list[dict[str, Any]] = []
        counts = {
            "total_verified": len(rows), "changed": 0, "unchanged": 0,
            "priority_probe": 0,
            "priority_classification": {"same_origin": 0, "same_publisher_channel": 0,
                                        "independent": 0, "unknown": 0},
        }
        for r in rows:
            verdict = verify.evaluate_story(conn, int(r["id"]))
            before = _legacy_source_count(conn, int(r["id"]))
            after = int(verdict.get("independent_sources") or 0)
            suggested = verdict.get("status") or "unverified"
            changed = suggested != r["status"]
            source_rows = conn.execute(
                """SELECT DISTINCT i.source_key, s.is_primary
                   FROM items i LEFT JOIN sources s ON s.key=i.source_key
                   WHERE i.story_id=?""",
                (r["id"],),
            ).fetchall()
            keys = sorted({str(x["source_key"] or "") for x in source_rows if x["source_key"]})
            has_primary = any(bool(x["is_primary"]) for x in source_rows)
            priority_probe = len(keys) == 2 and "aihot_all" in keys and not has_primary
            pclass = _provenance_classification(conn, int(r["id"]), after)
            if priority_probe:
                counts["priority_probe"] += 1
                counts["priority_classification"][pclass] = (
                    counts["priority_classification"].get(pclass, 0) + 1
                )
            if changed:
                counts["changed"] += 1
            else:
                counts["unchanged"] += 1
            if only_changed and not changed:
                continue
            entries.append({
                "story_id": int(r["id"]),
                "title": r["title"],
                "current_status": r["status"],
                "current_confidence": r["confidence"],
                "before_independent_sources": before,
                "after_independent_sources": after,
                "suggested_status": suggested,
                "suggested_confidence": verdict.get("confidence"),
                "confidence_absorbed_risk": before >= 2 and after < 2,
                "verification_kind": verdict.get("verification_kind") or "",
                "reason": verdict.get("reason") or "",
                "source_keys": keys,
                "probe_2_sources_with_aihot_no_primary": priority_probe,
                "provenance_classification": pclass,
                "first_published_at": r["first_published_at"] or "",
                "first_seen": r["first_seen"] or "",
                "review_reason": (
                    "same-origin or same-publisher evidence collapsed; status needs human review"
                    if after < before else (verdict.get("reason") or "matches current rule")
                ),
            })
        return {"read_only": True, "summary": counts, "entries": entries}
    finally:
        if own:
            conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only historical verified evidence audit")
    parser.add_argument("--only-changed", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = review_verified(only_changed=args.only_changed)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report["summary"], ensure_ascii=False))
        for e in report["entries"]:
            if e["suggested_status"] != e["current_status"]:
                print(
                    f"{e['story_id']}\t{e['current_status']}->{e['suggested_status']}\t"
                    f"independent {e['before_independent_sources']}->{e['after_independent_sources']}\t"
                    f"{e['reason']}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
