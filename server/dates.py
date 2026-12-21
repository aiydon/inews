from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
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


def parse_iso_day(value: str) -> date:
    text = str(value or "").strip()
    if not DAY_RE.fullmatch(text):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("date must be YYYY-MM-DD") from exc


def parse_day(value: str | None, *, default_previous: bool = False, now: datetime | None = None) -> date:
    if value:
        return parse_iso_day(value)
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


def canonical_iso(value: Any) -> str:
    dt = _parse_iso(value)
    return dt.isoformat(timespec="seconds") if dt else ""


def _same_timestamp(a: Any, b: Any) -> bool:
    da, db = _parse_iso(a), _parse_iso(b)
    return da is not None and db is not None and da == db


def date_precision(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if re.search(r"\d{1,2}:\d{2}", text):
        return "datetime"
    if re.fullmatch(
        r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2}",
        text, re.I,
    ):
        return "month"
    if re.fullmatch(r"20\d{2}[-/.\u5e74]\d{1,2}\u6708?", text):
        return "month"
    if re.fullmatch(r"20\d{2}\u5e74?", text):
        return "year"
    if re.search(r"(20\d{2})[-/.\u5e74]\d{1,2}[-/.\u6708]\d{1,2}", text):
        return "date"
    if re.search(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+20\d{2}\b", text, re.I):
        return "date"
    return "datetime" if _parse_iso(text) else ""


def infer_item_date(row: Mapping[str, Any]) -> dict[str, Any]:
    """Classify an item's stored dates consistently with SQL date filtering.

    Explicit provenance wins. Legacy rows are reliable unless a valid
    published_at normalizes to the same instant as fetched_at (the historical
    fallback pattern). source_updated_at is retained as update history and does
    not erase a distinct published_at.
    """
    published_raw = str(row.get("published_at") or "").strip()
    fetched_raw = str(row.get("fetched_at") or "").strip()
    updated_raw = str(row.get("source_updated_at") or "").strip()
    published = canonical_iso(published_raw)
    fetched = canonical_iso(fetched_raw)
    updated = canonical_iso(updated_raw)
    status = str(row.get("date_status") or "").strip().lower()
    source = str(row.get("date_source") or "").strip()
    if status not in VALID_DATE_STATUSES:
        status = ""
    if not status:
        if published:
            if fetched and published == fetched:
                status = FALLBACK
                source = source or "legacy_fetch_fallback"
            else:
                status = RELIABLE
                source = source or "legacy_published"
        elif updated:
            status = UPDATED_ONLY
            source = source or "legacy_updated_only"
        elif published_raw:
            status = MISSING
            source = source or "invalid_published_at"
        else:
            status = MISSING
            source = source or "unknown"
    if status == RELIABLE and not published:
        status = UPDATED_ONLY if updated else MISSING
        source = source or "missing_published_value"
    reliable = status == RELIABLE and bool(published)
    return {
        "published_at": published_raw,
        "effective_published_at": published if reliable else "",
        "source_updated_at": updated_raw,
        "source_updated_at_effective": updated,
        "fetched_at": fetched_raw,
        "fetched_at_effective": fetched,
        "date_status": status,
        "date_source": source,
        "date_precision": str(row.get("date_precision") or date_precision(published_raw)),
        "date_reliable": reliable,
    }


def reliable_date_sql(alias: str = "i") -> str:
    """SQL expression returning a UTC-normalized trustworthy publish timestamp."""
    a = alias
    return f"""CASE
      WHEN COALESCE({a}.published_at,'')='' THEN NULL
      WHEN COALESCE({a}.date_status,'') IN ('missing','updated_only','fallback') THEN NULL
      WHEN COALESCE({a}.date_status,'')=''
           AND julianday({a}.published_at) IS NOT NULL
           AND julianday({a}.fetched_at) IS NOT NULL
           AND julianday({a}.published_at)=julianday({a}.fetched_at)
        THEN NULL
      ELSE strftime('%Y-%m-%dT%H:%M:%S+00:00', {a}.published_at) END"""


def aggregate_story_date(items: Sequence[Mapping[str, Any]], first_seen: str = "") -> dict[str, Any]:
    infos = [infer_item_date(it) for it in items]
    reliable = sorted(i["effective_published_at"] for i in infos if i["effective_published_at"])
    fetched = sorted(i["fetched_at_effective"] for i in infos if i.get("fetched_at_effective"))
    discovered = fetched[0] if fetched else canonical_iso(first_seen)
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
        f"COALESCE((SELECT MIN(COALESCE("
        f"strftime('%Y-%m-%dT%H:%M:%S+00:00', i.fetched_at), "
        f"strftime('%Y-%m-%dT%H:%M:%S+00:00', {story_alias}.first_seen))) "
        f"FROM items i WHERE i.story_id={story_alias}.id), "
        f"strftime('%Y-%m-%dT%H:%M:%S+00:00', {story_alias}.first_seen))"
    )
