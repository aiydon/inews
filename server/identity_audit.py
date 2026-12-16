from __future__ import annotations

import argparse
import json
from typing import Any

from . import db


def preview(conn=None) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
        migrated = "item_key" in cols
        legacy_index = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_items_url'"
        ).fetchone()
        if migrated:
            canonical_dupes = [dict(r) for r in conn.execute(
                """SELECT source_key, canonical_url, COUNT(*) AS n,
                          GROUP_CONCAT(COALESCE(NULLIF(item_key,''),'<empty>'), ' | ') AS keys
                   FROM items
                   WHERE COALESCE(canonical_url,'')!=''
                   GROUP BY source_key, canonical_url
                   HAVING COUNT(*)>1
                   ORDER BY n DESC, canonical_url LIMIT 50"""
            )]
            key_conflicts = [dict(r) for r in conn.execute(
                """SELECT item_key, COUNT(*) AS n FROM items
                   WHERE COALESCE(item_key,'')!='' GROUP BY item_key
                   HAVING COUNT(*)>1 ORDER BY n DESC LIMIT 50"""
            )]
            empty_keys = int(conn.execute(
                "SELECT COUNT(*) FROM items WHERE COALESCE(item_key,'')=''"
            ).fetchone()[0])
            fabricated = [dict(r) for r in conn.execute(
                """SELECT id, source_key, url, item_key FROM items
                   WHERE source_key='deepseek_updates' AND url LIKE '%?entry=%'
                   ORDER BY id LIMIT 50"""
            )]
        else:
            canonical_dupes = [dict(r) for r in conn.execute(
                """SELECT source_key, canonical_url, COUNT(*) AS n
                   FROM items WHERE COALESCE(canonical_url,'')!=''
                   GROUP BY source_key, canonical_url HAVING COUNT(*)>1
                   ORDER BY n DESC LIMIT 50"""
            )]
            key_conflicts = []
            empty_keys = int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])
            fabricated = [dict(r) for r in conn.execute(
                """SELECT id, source_key, url FROM items
                   WHERE source_key='deepseek_updates' AND url LIKE '%?entry=%'
                   ORDER BY id LIMIT 50"""
            )]
        return {
            "mode": "preview",
            "read_only": True,
            "schema_has_item_key": migrated,
            "legacy_unique_url_index": bool(legacy_index),
            "canonical_duplicate_groups": len(canonical_dupes),
            "canonical_duplicates": canonical_dupes,
            "item_key_conflicts": key_conflicts,
            "empty_item_keys": empty_keys,
            "fabricated_deepseek_urls": fabricated,
            "migration": {
                "old_behavior": "global UNIQUE(canonical_url) prevented same-page changelog entries",
                "new_behavior": "non-unique canonical_url + partial UNIQUE(item_key); item_key = source:identity",
                "old_data": "existing rows backfilled with source_key:url:<canonical_url>; no conflicts when old unique index held",
                "rollback": "restore the pre-migration SQLite backup; after removing same-URL multi-anchor rows, "
                            "recreate UNIQUE INDEX idx_items_url ON items(canonical_url) and drop idx_items_item_key",
            },
        }
    finally:
        if own:
            conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview changelog identity migration")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = preview()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(f"legacy unique index: {data['legacy_unique_url_index']}")
        print(f"canonical duplicate groups: {data['canonical_duplicate_groups']}")
        print(f"item_key conflicts: {len(data['item_key_conflicts'])}")
        print(f"empty item keys: {data['empty_item_keys']}")
        print(f"deepseek fabricated URLs: {len(data['fabricated_deepseek_urls'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
