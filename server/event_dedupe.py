from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from . import cluster, dates

GENERIC_ACRONYMS = {
    "AI", "AGI", "LLM", "API", "GPU", "CPU", "CEO", "CFO", "CTO", "IPO",
    "ETF", "US", "UK", "EU", "UN", "G20", "G7", "GDP", "IT", "VR", "AR",
    "XR", "TV", "PC", "APP", "SDK", "ML", "NLP", "CV", "PR", "HR", "Q1",
    "Q2", "Q3", "Q4", "USD", "CNY", "RMB", "URL", "HTML", "CSS", "SQL",
}
ACRONYM_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?:[-.][A-Z0-9]+)*(?![A-Za-z0-9])")
VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*[-.]\d+(?:\.\d+)+(?![A-Za-z0-9])")
# Generic model/version-ish tokens: Brand 3.5, Brand-4.2, K2.6. Month names are
# excluded so "Dec 20" is not treated as a model identity.
MODEL_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:[A-Z][A-Za-z0-9]*\d+(?:\.\d+)*|[A-Z][A-Za-z0-9]*\s+\d+(?:\.\d+)*)"
    r"(?![A-Za-z0-9])"
)
MONTH_WORDS = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}


def rare_terms(text: str) -> set[str]:
    """Terms distinctive enough to identify an event across short rephrasings."""
    title = str(text or "")
    out: set[str] = set()
    for match in ACRONYM_RE.findall(title):
        if match.upper() not in GENERIC_ACRONYMS:
            out.add(match.casefold())
    for match in VERSION_RE.findall(title):
        out.add(match.casefold())
    for match in MODEL_TOKEN_RE.findall(title):
        token = re.sub(r"\s+", " ", match).casefold()
        first = re.match(r"[a-z]+", token)
        if first and first.group(0) in MONTH_WORDS:
            continue
        if token.upper() in GENERIC_ACRONYMS or token in {"ai", "llm"}:
            continue
        out.add(token)
    return out


def _normalize_title(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text or "").casefold())


def _number_signature(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+(?:\.\d+)*", str(text or "")))


def _time_ok(a: str, b: str, max_hours: float = 72.0) -> bool:
    da = dates.canonical_iso(a)
    db = dates.canonical_iso(b)
    if not da or not db:
        return True
    try:
        ta = datetime.fromisoformat(da).astimezone(UTC)
        tb = datetime.fromisoformat(db).astimezone(UTC)
    except ValueError:
        return True
    return abs((ta - tb).total_seconds()) <= max_hours * 3600


def same_event(
    title_a: str,
    domain_a: str,
    time_a: str,
    title_b: str,
    domain_b: str,
    time_b: str,
    *,
    allow_hot: bool = False,
    subject_a: str = "",
    subject_b: str = "",
    product_a: str = "",
    product_b: str = "",
) -> bool:
    if (domain_a or "").strip() != (domain_b or "").strip():
        return False
    if not _time_ok(time_a, time_b):
        return False
    if _normalize_title(title_a) == _normalize_title(title_b):
        return True
    shared_rare = rare_terms(title_a) & rare_terms(title_b)
    numbers_a, numbers_b = _number_signature(title_a), _number_signature(title_b)
    if numbers_a and numbers_b and numbers_a != numbers_b and not shared_rare:
        return False
    ta = cluster.tokens(str(title_a or ""))
    tb = cluster.tokens(str(title_b or ""))
    similarity = cluster.jaccard(ta, tb)
    same_subject = bool(subject_a and subject_b and subject_a == subject_b)
    same_product = bool(product_a and product_b and product_a == product_b)
    if shared_rare and (allow_hot or same_subject or similarity >= 0.18):
        return True
    if same_subject and same_product and similarity >= 0.32:
        return True
    return False


def dedupe_digest_items(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate stories and hot-list echoes in one topic."""
    rank = {"verified": 0, "mostly": 1, "disputed": 2, "unverified": 3, "hot": 9}

    def priority(item: dict[str, Any]) -> tuple[Any, ...]:
        return (
            rank.get(str(item.get("status") or ""), 8),
            0 if not item.get("external") else 1,
            -int(item.get("source_count") or 0),
            -float(item.get("importance") or 0),
            int(item.get("id") or 0),
        )

    items = list(items)
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if same_event(
                str(items[i].get("title") or ""),
                str(items[i].get("topic") or ""),
                str(items[i].get("published_at") or ""),
                str(items[j].get("title") or ""),
                str(items[j].get("topic") or ""),
                str(items[j].get("published_at") or ""),
                allow_hot=bool(items[i].get("external") or items[j].get("external")),
                subject_a=str(items[i].get("subject_org_key") or ""),
                subject_b=str(items[j].get("subject_org_key") or ""),
                product_a=str(items[i].get("product_key") or ""),
                product_b=str(items[j].get("product_key") or ""),
            ):
                union(i, j)
    groups: dict[int, list[int]] = {}
    for idx in range(len(items)):
        groups.setdefault(find(idx), []).append(idx)
    kept: list[dict[str, Any]] = []
    emitted: set[int] = set()
    for idx, _item in enumerate(items):
        root = find(idx)
        if root in emitted:
            continue
        emitted.add(root)
        members = [items[i] for i in groups[root]]
        primary = min(members, key=priority)
        related = list(primary.get("related_ids") or [])
        primary_id = int(primary.get("id") or 0)
        for other in members:
            other_id = int(other.get("id") or 0)
            if other is not primary and other_id and other_id != primary_id:
                related.append(other_id)
        if related:
            primary["related_ids"] = sorted(set(related))
        kept.append(primary)
    return kept
