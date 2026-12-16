from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from . import dates, db


def _now_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def preview(conn) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT i.id, i.source_key, i.url, i.title, i.published_at, i.fetched_at,
                  i.date_status, i.date_source, i.story_id, s.first_seen
           FROM items i LEFT JOIN stories s ON s.id=i.story_id
           WHERE COALESCE(i.date_status,'')=''
             AND COALESCE(i.published_at,'')!=''
             AND COALESCE(i.fetched_at,'')!=''
           ORDER BY i.id"""
    ).fetchall()
    proposals = []
    for r in rows:
        if dates.infer_item_date(dict(r))["date_status"] != dates.FALLBACK:
            continue
        proposals.append({
            "item_id": int(r["id"]),
            "story_id": r["story_id"],
            "source_key": r["source_key"],
            "title": r["title"],
            "url": r["url"],
            "published_at": r["published_at"],
            "fetched_at": r["fetched_at"],
            "first_seen": r["first_seen"] or r["fetched_at"],
            "first_seen_date": dates.now_shanghai(
                datetime.fromisoformat(str(r["first_seen"] or r["fetched_at"]).replace("Z", "+00:00"))
            ).date().isoformat() if (r["first_seen"] or r["fetched_at"]) else "",
            "changes": {
                "date_status": {"old": "", "new": dates.FALLBACK},
                "date_source": {"old": "", "new": "legacy_fetch_fallback"},
            },
            "reason": "published_at normalizes to fetched_at; no explicit publish provenance, so treat as fetch-time fallback and keep raw record unchanged",
        })
    stories = sorted({int(p["story_id"]) for p in proposals if isinstance(p["story_id"], int)})
    by_source = Counter(str(p["source_key"]) for p in proposals)
    by_day = Counter(str(p["first_seen_date"]) for p in proposals)
    return {
        "mode": "preview",
        "read_only": True,
        "dry_run": True,
        "proposals": len(proposals),
        "affected_items": len(proposals),
        "affected_stories": len(stories),
        "story_ids": stories,
        "by_source": dict(by_source),
        "by_first_seen_date": dict(by_day),
        "changes": proposals,
        "rollback": "apply writes date_backfill_audit rows; rollback --run <run_id> restores prior values",
    }


def apply(conn, now: str | None = None) -> dict[str, Any]:
    plan = preview(conn)
    run_id = _now_id()
    now = now or db.now()
    applied = 0
    for change in plan["changes"]:
        item_id = change["item_id"]
        for field, values in change["changes"].items():
            conn.execute(
                """INSERT INTO date_backfill_audit(run_id,item_id,field,old_value,new_value,reason,applied_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (run_id, item_id, field, values["old"], values["new"], change["reason"], now),
            )
        conn.execute(
            "UPDATE items SET date_status=?, date_source=? WHERE id=?",
            (dates.FALLBACK, "legacy_fetch_fallback", item_id),
        )
        applied += 1
    conn.commit()
    return {
        "mode": "apply",
        "run_id": run_id,
        "applied_items": applied,
        "affected_stories": plan["affected_stories"],
        "preview_proposals": plan["proposals"],
        "rollback": f"python -m server.date_audit rollback --run {run_id}",
    }


def rollback(conn, run_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT id, item_id, field, old_value FROM date_backfill_audit
           WHERE run_id=? AND rolled_back_at IS NULL ORDER BY id""",
        (run_id,),
    ).fetchall()
    restored: set[int] = set()
    now = db.now()
    allowed = {"date_status", "date_source", "source_updated_at"}
    for r in rows:
        field = str(r["field"])
        if field not in allowed:
            continue
        conn.execute(
            f"UPDATE items SET {field}=? WHERE id=?",
            (r["old_value"] or "", int(r["item_id"])),
        )
        restored.add(int(r["item_id"]))
    conn.execute(
        "UPDATE date_backfill_audit SET rolled_back_at=? WHERE run_id=? AND rolled_back_at IS NULL",
        (now, run_id),
    )
    conn.commit()
    return {"mode": "rollback", "run_id": run_id, "restored_items": len(restored)}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "preview"
    conn = db.connect()
    try:
        if command == "preview":
            result = preview(conn)
        elif command == "apply":
            db.seed(conn)
            result = apply(conn)
        elif command == "rollback":
            run_id = ""
            if "--run" in args:
                idx = args.index("--run")
                if idx + 1 < len(args):
                    run_id = args[idx + 1]
            if not run_id:
                print("rollback requires --run <run_id>", file=sys.stderr)
                return 2
            result = rollback(conn, run_id)
        else:
            print("usage: python -m server.date_audit [preview|apply|rollback --run RUN_ID]", file=sys.stderr)
            return 2
    finally:
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
