from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
RELIABLE = "reliable"
UPDATED_ONLY = "updated_only"
MISSING = "missing"
FALLBACK = "fallback"
VALID_DATE_STATUSES = {RELIABLE, UPDATED_ONLY, MISSING, FALLBACK}


def now_shanghai(now: datetime | None = None) -> datetime:
    base = now or datetime.now(UTC)
    if base.tzinfo is None:
        base = base.replace(tzinfo=UTC)
    return base.astimezone(TZ)


def today_shanghai(now: datetime | None = None) -> date:
    return now_shanghai(now).date()


def parse_day(value: str | None, *, default_previous: bool = False, now: datetime | None = None) -> date:
    if value:
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError("date must be YYYY-MM-DD") from exc
    today = today_shanghai(now)
    return today - timedelta(days=1) if default_previous else today


def day_window(anchor: date) -> dict[str, Any]:
    start_local = datetime.combine(anchor, time.min, tzinfo=TZ)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(UTC)
    end_utc = end_local.astimezone(UTC)
    return {
        "date": anchor.isoformat(),
        "timezone": "Asia/Shanghai",
        "start_local": start_local.isoformat(timespec="seconds"),
        "end_local": end_local.isoformat(timespec="seconds"),
        "start_utc": start_utc.isoformat(timespec="seconds"),
        "end_utc": end_utc.isoformat(timespec="seconds"),
        "start": start_utc.isoformat(timespec="seconds"),
        "end": end_utc.isoformat(timespec="seconds"),
    }


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _same_timestamp(a: Any, b: Any) -> bool:
    da, db = _parse_iso(a), _parse_iso(b)
    return da is not None and db is not None and da == db


def infer_item_date(row: Mapping[str, Any]) -> dict[str, Any]:
    """Classify an item's stored dates without mutating legacy rows.

    Explicit provenance columns win. Legacy rows without provenance are treated as
    reliable unless published_at exactly equals fetched_at, which is the historical
    fallback pattern and is surfaced as suspect instead of silently trusted.
    """
    published = str(row.get("published_at") or "").strip()
    fetched = str(row.get("fetched_at") or "").strip()
    updated = str(row.get("source_updated_at") or "").strip()
    status = str(row.get("date_status") or "").strip().lower()
    source = str(row.get("date_source") or "").strip()
    if status not in VALID_DATE_STATUSES:
        status = ""
    if not status:
        if published:
            if fetched and _same_timestamp(published, fetched):
                status = FALLBACK
                source = source or "legacy_fetch_fallback"
            else:
                status = RELIABLE
                source = source or "legacy_published"
        elif updated:
            status = UPDATED_ONLY
            source = source or "legacy_updated_only"
        else:
            status = MISSING
            source = source or "unknown"
    if status == RELIABLE and not published:
        status = UPDATED_ONLY if updated else MISSING
        source = source or "missing_published_value"
    reliable = status == RELIABLE and bool(published)
    return {
        "published_at": published,
        "effective_published_at": published if reliable else "",
        "source_updated_at": updated,
        "fetched_at": fetched,
        "date_status": status,
        "date_source": source,
        "date_reliable": reliable,
    }


def reliable_date_sql(alias: str = "i") -> str:
    """SQL expression returning a trustworthy publish timestamp or NULL."""
    a = alias
    return f"""CASE
      WHEN COALESCE({a}.published_at,'')='' THEN NULL
      WHEN COALESCE({a}.date_status,'') IN ('missing','updated_only','fallback') THEN NULL
      WHEN COALESCE({a}.date_status,'')=''
           AND COALESCE({a}.fetched_at,'')!=''
           AND ({a}.published_at={a}.fetched_at
                OR COALESCE(NULLIF({a}.source_updated_at,''),'')!='')
        THEN NULL
      ELSE {a}.published_at END"""


def aggregate_story_date(items: Sequence[Mapping[str, Any]], first_seen: str = "") -> dict[str, Any]:
    infos = [infer_item_date(it) for it in items]
    reliable = sorted(i["effective_published_at"] for i in infos if i["effective_published_at"])
    fetched = sorted(i["fetched_at"] for i in infos if i.get("fetched_at"))
    discovered = fetched[0] if fetched else (first_seen or "")
    statuses = {i["date_status"] for i in infos}
    if reliable:
        status = RELIABLE
        source = next((i["date_source"] for i in infos if i["effective_published_at"] == reliable[0]), "")
        published_at = reliable[0]
        reliable_flag = True
    else:
        if FALLBACK in statuses:
            status = FALLBACK
        elif UPDATED_ONLY in statuses:
            status = UPDATED_ONLY
        else:
            status = MISSING
        source = next((i["date_source"] for i in infos if i["date_status"] == status), "")
        published_at = ""
        reliable_flag = False
    return {
        "published_at": published_at,
        "first_seen": discovered,
        "date_status": status,
        "date_source": source,
        "date_reliable": reliable_flag,
        "reliable_items": len(reliable),
        "suspect_items": sum(1 for i in infos if not i["date_reliable"]),
    }


def discovery_date_sql(story_alias: str = "s") -> str:
    return (
        f"COALESCE((SELECT MIN(COALESCE(NULLIF(i.fetched_at,''), {story_alias}.first_seen)) "
        f"FROM items i WHERE i.story_id={story_alias}.id), {story_alias}.first_seen)"
    )
