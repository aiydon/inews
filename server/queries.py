"""Shared SQL fragments for story queries.

Keeping these definitions in one module prevents app.py, digest.py,
wordcloud.py and backfill.py from drifting on story visibility filters or
source-name ordering.
"""

from __future__ import annotations

from . import db

TRUSTED_SQL = "('verified','mostly')"
TRUSTED_STATUSES = ("verified", "mostly")
STORY_STATUSES = ("verified", "mostly", "disputed", "unverified")
STATUS_RANK = {"verified": 0, "mostly": 1, "disputed": 2, "unverified": 3}

FIRST_TIME = "COALESCE(NULLIF(s.first_published_at,''), s.first_seen)"

HIDE_PURE_GITHUB = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key='github'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key!='github'
)) """

HIDE_PURE_ARXIV = """ NOT (s.source_count=1 AND EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key LIKE 'arxiv%'
) AND NOT EXISTS (
  SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key NOT LIKE 'arxiv%'
)) """


def source_names_sql(alias: str = "s") -> str:
    """Ordered publisher names for one story, most authoritative first."""
    return f"""(SELECT group_concat(name,'|') FROM (
      SELECT src.name, MAX(src.is_primary) ip, MAX(src.weight) w,
             MAX(i.published_at) latest
      FROM items i JOIN sources src ON src.key=i.source_key
      WHERE i.story_id={alias}.id
      GROUP BY src.name
      ORDER BY ip DESC, w DESC, latest DESC, src.name))"""


def publisher_names_sql(alias: str = "s") -> str:
    """Ordered meaningful publisher names, preferring original publishers over channel names."""
    return f"""(SELECT group_concat(p,'|') FROM (
      SELECT COALESCE(NULLIF(i.publisher,''), src.name) p,
             MAX(src.is_primary) ip, MAX(src.weight) w
      FROM items i JOIN sources src ON src.key=i.source_key
      WHERE i.story_id={alias}.id
      GROUP BY p
      ORDER BY ip DESC, w DESC, p))"""


def source_keys_sql(alias: str = "s") -> str:
    return f"""(SELECT group_concat(sk,'|') FROM (
      SELECT DISTINCT i.source_key sk FROM items i
      WHERE i.story_id={alias}.id ORDER BY i.source_key))"""


def primary_source_sql(alias: str = "s") -> str:
    return f"""COALESCE((
      SELECT i.source_key FROM items i JOIN sources src ON src.key=i.source_key
      WHERE i.story_id={alias}.id
      ORDER BY src.is_primary DESC, src.weight DESC, i.id DESC LIMIT 1
    ), '')"""


LIST_SQL = f"""
SELECT s.*,
  ({db.IMPORTANCE_SQL}) AS importance,
  (SELECT COUNT(*) FROM claims c WHERE c.story_id=s.id) claim_count,
  (SELECT COUNT(*) FROM claims c WHERE c.story_id=s.id AND c.status='supported') supported_count,
  (SELECT COUNT(*) FROM repo_checks rc WHERE rc.story_id=s.id) repo_count,
  {source_names_sql("s")} source_names,
  {publisher_names_sql("s")} publisher_names
FROM stories s
"""
