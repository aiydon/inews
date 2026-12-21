from __future__ import annotations

import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from . import cluster, config, dates, db, digest, event_dedupe, provenance, ranking, subjects, taxonomy
from . import media as media_mod

STORY_STATUSES = config.STORY_STATUSES
STATUS_RANK = config.STATUS_RANK


class SnapshotMismatch(Exception):
    def __init__(self, expected: str, actual: str):
        self.expected = expected
        self.actual = actual
        super().__init__(f"snapshot_version mismatch: expected {expected}, actual {actual}")
GENERIC_ORG_WORDS = set(db.ROOT_TERMS) | set(taxonomy.LEGACY_ROOT_MAP) | set(taxonomy.LEGACY_ROOT_MAP.values()) | {
    "人工智能", "大模型", "AI", "ai", "模型发布", "产品应用", "研究论文", "开源项目",
    "硬件算力", "公司商业", "政策监管", "政治", "经济", "文化", "观点分析", "其他",
    "研究进展", "前沿", "热榜", "科技", "财经", "社会", "科学", "数学", "区域", "军事",
}
ORG_ALIASES: list[tuple[tuple[str, ...], str]] = [
    (("openai", "chatgpt", "gpt-", "sora"), "OpenAI"),
    (("anthropic", "claude"), "Anthropic"),
    (("google", "deepmind", "gemini", "google deepmind"), "Google"),
    (("meta", "llama"), "Meta"),
    (("microsoft", "msr", "copilot"), "Microsoft"),
    (("apple", "iphone", "ios"), "Apple"),
    (("nvidia", "英伟达", "gpu", "cuda"), "NVIDIA"),
    (("deepseek",), "DeepSeek"),
    (("kimi", "moonshot", "月之暗面"), "Moonshot"),
    (("minimax",), "MiniMax"),
    (("qwen", "通义", "阿里", "alibaba"), "Alibaba"),
    (("字节", "bytedance", "doubao", "豆包", "seed"), "ByteDance"),
    (("腾讯", "tencent", "混元"), "Tencent"),
    (("百度", "baidu", "文心"), "Baidu"),
    (("华为", "huawei", "昇腾", "ascend"), "Huawei"),
    (("智谱", "zhipu"), "Zhipu"),
    (("github",), "GitHub"),
    (("特斯拉", "tesla"), "Tesla"),
    (("mistral",), "Mistral"),
    (("cohere",), "Cohere"),
    (("perplexity",), "Perplexity"),
    (("xai", "grok"), "xAI"),
    (("sustech", "南方科技大学", "南科大"), "SUSTech"),
]


def _parse_statuses(raw: str | None) -> list[str]:
    values = [x.strip().lower() for x in str(raw or "verified,mostly").split(",") if x.strip()]
    if not values or "all" in values:
        return list(STORY_STATUSES)
    allowed = set(STORY_STATUSES) | {"hot"}
    unknown = [x for x in values if x not in allowed]
    if unknown:
        raise ValueError(f"unsupported status: {','.join(unknown)}")
    return list(dict.fromkeys(x for x in values if x in STORY_STATUSES))


def _normalize_topic(raw: str | None) -> str | None:
    value = str(raw or "").strip()
    if not value or value.lower() in {"all", "*"}:
        return None
    canonical = taxonomy.canonical_domain(value)
    return canonical if canonical is not None else value


def _normalize_sort(raw: str | None) -> str:
    value = str(raw or "importance").strip().lower()
    if value not in {"importance", "diverse"}:
        raise ValueError("sort must be importance or diverse")
    return value


def _local_date(iso_value: str | None) -> str:
    if not iso_value:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(dates.TZ).date().isoformat()
    except ValueError:
        return ""


def _normalize_title(value: str | None) -> str:
    return re.sub(r"[\s\u3000|｜\-–—:：,，。.!！?？'\"“”‘’()（）\[\]【】]", "", str(value or "").lower())


def _source_order(item: dict[str, Any]) -> tuple[int, float, int]:
    return (
        0 if item.get("src_primary") else 1,
        -float(item.get("src_weight") or 0),
        int(item.get("id") or 0),
    )


def _detect_org(title: str, keywords: list[str], source_keys: list[str], source_names: list[str]) -> tuple[str, str]:
    profile = subjects.classify_subject(title, keywords, source_keys, source_names)
    return str(profile["subject_org_key"]), str(profile["subject_org_label"])


def _item_public(item: dict[str, Any]) -> dict[str, Any]:
    info = dates.infer_item_date(item)
    prov = provenance.resolve_item_provenance(item)
    return {
        "id": int(item.get("id") or 0),
        "source_key": item.get("source_key") or "",
        "source_name": item.get("source_name") or item.get("source_key") or "",
        "channel_key": prov["channel_key"],
        "is_primary": bool(item.get("src_primary") or item.get("is_primary")),
        "title": item.get("title") or "",
        "url": item.get("url") or item.get("canonical_url") or "",
        "raw_url": item.get("raw_url") or item.get("url") or "",
        "request_url": item.get("request_url") or "",
        "canonical_url": item.get("canonical_url") or "",
        "original_url": prov["original_url"],
        "aggregate_url": prov["aggregate_url"],
        "origin_key": prov["origin_key"],
        "publisher": prov["publisher"],
        "publisher_key": prov["publisher_key"],
        "provenance_known": prov["known"],
        "section_anchor": item.get("section_anchor") or "",
        "published_at": info["published_at"],
        "published_at_raw": item.get("published_at_raw") or info["published_at"],
        "published_at_effective": info["effective_published_at"],
        "source_updated_at": info["source_updated_at"],
        "fetched_at": info["fetched_at"],
        "date_status": info["date_status"],
        "date_source": info["date_source"],
        "date_precision": info["date_precision"],
        "date_reliable": info["date_reliable"],
    }


def _window_rows(conn, win: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    rel_item = dates.reliable_date_sql("i")
    if mode == "published":
        where = "t.reliable_at>=? AND t.reliable_at<? AND t.reliable_at<=?"
    else:
        where = "t.reliable_at IS NULL AND t.discovery_at>=? AND t.discovery_at<?"
    sql = f"""WITH item_times AS (
              SELECT i.story_id,
                     MIN({rel_item}) AS reliable_at,
                     MIN(strftime('%Y-%m-%dT%H:%M:%S+00:00', i.fetched_at)) AS discovery_at
              FROM items i GROUP BY i.story_id
            )
            SELECT s.*, t.reliable_at,
                   COALESCE(t.discovery_at,
                            strftime('%Y-%m-%dT%H:%M:%S+00:00', s.first_seen)) AS discovery_at
            FROM stories s JOIN item_times t ON t.story_id=s.id
            WHERE {where}
            ORDER BY s.id"""
    args: tuple[Any, ...] = (win["start"], win["end"])
    if mode == "published":
        args = (*args, win.get("future_limit") or win["end"])
    else:
        args = (win["start"], win["end"])
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _fetch_items(conn, story_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = {}
    for start in range(0, len(story_ids), 400):
        chunk = story_ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT i.id,i.story_id,i.source_key,i.external_id,i.url,i.canonical_url,
                       i.title,i.excerpt,i.author,i.published_at,i.fetched_at,i.lang,
                       i.is_primary,i.relation,i.raw,i.media_checked_at,i.media_attempts,
                       i.date_status,i.date_source,i.source_updated_at,i.original_url,
                       i.publisher,i.publisher_key,i.origin_key,i.raw_url,i.request_url,
                       i.item_key,i.section_anchor,i.date_precision,i.published_at_raw,
                       i.source_discovered_at, length(COALESCE(i.content,'')) AS content_len,
                       src.name source_name, src.is_primary src_primary, src.weight src_weight
                FROM items i LEFT JOIN sources src ON src.key=i.source_key
                WHERE i.story_id IN ({marks})
                ORDER BY i.story_id, COALESCE(src.is_primary,0) DESC,
                         COALESCE(src.weight,0) DESC, i.id""",
            tuple(chunk),
        ).fetchall()
        for row in rows:
            d = dict(row)
            out.setdefault(int(d["story_id"]), []).append(d)
    for rows in out.values():
        rows.sort(key=_source_order)
    return out


def _importance_value(row: dict[str, Any], items: list[dict[str, Any]], now: datetime) -> float:
    conf = float(row.get("confidence") or 0) * 0.30
    source_count = min(int(row.get("source_count") or 0), 8) * 2.5
    primary = 15 if any(it.get("src_primary") or it.get("is_primary") for it in items) else 0
    item_count = min(max(int(row.get("item_count") or 0), len(items)), 20) * 0.5
    status_bonus = {"verified": 15, "mostly": 10, "disputed": 2}.get(str(row.get("status") or ""), 0)
    stamp = str(row.get("first_published_at") or row.get("first_seen") or "")
    recency = 0.0
    if stamp:
        try:
            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            hours = max(0.0, (now - dt).total_seconds() / 3600)
            recency = 10.0 * max(0.0, min(1.0, 1.0 - hours / 72.0))
        except ValueError:
            recency = 0.0
    value = min(100.0, conf + source_count + primary + item_count + status_bonus + recency)
    if str(row.get("status") or "") == "disputed":
        value *= 0.75
    return round(value, 1)


def _story_base(
    row: dict[str, Any],
    items: list[dict[str, Any]],
    term_domains: dict[str, str],
    now: datetime | None = None,
    topic_hint: str | None = None,
) -> dict[str, Any]:
    keywords = db.json_load(row.get("keywords_json"), [])
    if not isinstance(keywords, list):
        keywords = []
    keywords = [str(k) for k in keywords]
    title = str(row.get("title_zh") or row.get("title") or "")
    summary = str(row.get("summary_zh") or row.get("summary") or "")
    hint = str(topic_hint or "").strip()
    if hint:
        topic = str(taxonomy.canonical_domain(hint, "社会") or "社会")
    else:
        topic = str(taxonomy.canonical_domain(
            digest._domain_for(title, summary, keywords, str(row.get("category") or ""), term_domains),
            "社会",
        ) or "社会")
    story_date = dates.aggregate_story_date(items, str(row.get("first_seen") or ""))
    if row.get("reliable_at"):
        story_date["published_at"] = str(row["reliable_at"])
        story_date["date_reliable"] = True
        story_date["date_status"] = dates.RELIABLE
    source_names: list[str] = []
    source_keys: list[str] = []
    for it in items:
        name = str(it.get("source_name") or it.get("source_key") or "")
        key = str(it.get("source_key") or "")
        if key and key not in source_keys:
            source_keys.append(key)
        if name and name not in source_names:
            source_names.append(name)
    if not source_names:
        source_names = [x for x in str(row.get("source_names") or "").split("|") if x]
    if topic != "AI" and set(source_keys) & digest.AI_OFFICIAL_SOURCES:
        topic = "AI"
    item_ids = sorted(int(it["id"]) for it in items if it.get("id"))
    primary_source_weight = float((items[0].get("src_weight") if items else 0) or 0.5)
    provs = [provenance.resolve_item_provenance(it) for it in items]
    publisher_keys: list[str] = []
    publisher_names: list[str] = []
    origin_keys: list[str] = []
    for prov in provs:
        pk = str(prov.get("publisher_key") or "")
        if pk and pk not in publisher_keys:
            publisher_keys.append(pk)
        pn = str(prov.get("publisher") or "")
        if pn and pn not in publisher_names:
            publisher_names.append(pn)
        ok = str(prov.get("origin_key") or "")
        if ok and ok not in origin_keys:
            origin_keys.append(ok)
    subject_title = f"{row.get('title') or ''} {row.get('title_zh') or ''}".strip()
    profile = subjects.classify_subject(
        subject_title, keywords, source_keys, source_names, publisher_keys, summary
    )
    relevance_info = digest.assess_relevance(
        title, summary, keywords, str(row.get("category") or ""), term_domains, topic,
        source_keys=source_keys,
    )
    org_key = str(profile["subject_org_key"])
    org_label = str(profile["subject_org_label"])
    published_at = story_date["published_at"]
    importance = _importance_value(row, items, now or datetime.now(UTC))
    return {
        "id": int(row["id"]),
        "title": title,
        "summary": summary,
        "category": str(row.get("category") or ""),
        "topic": topic,
        "domain": topic,
        "relevance": relevance_info["relevance"],
        "relevance_reasons": relevance_info["reasons"],
        "is_core": relevance_info["relevance"] == "core",
        "status": str(row.get("status") or "unverified"),
        "confidence": int(row.get("confidence") or 0),
        "importance": importance,
        "independent_source_count": int(row.get("independent_source_count") or 0),
        "verification_reason": str(row.get("verification_reason") or ""),
        "verification_kind": str(row.get("verification_kind") or ""),
        "published_at": published_at,
        "published_date": _local_date(published_at),
        "first_seen": story_date["first_seen"],
        "first_seen_date": _local_date(story_date["first_seen"]),
        "date_status": story_date["date_status"],
        "date_source": story_date["date_source"],
        "date_reliable": bool(story_date["date_reliable"]),
        "date_basis": {
            "event_published_at": published_at,
            "event_date_status": story_date["date_status"],
            "event_date_source": story_date["date_source"],
            "reliable_item_count": story_date["reliable_items"],
            "suspect_item_count": story_date["suspect_items"],
            "first_seen": story_date["first_seen"],
            "first_seen_date": _local_date(story_date["first_seen"]),
        },
        "url": f"/story/{int(row['id'])}",
        "primary_url": str(row.get("primary_url") or ""),
        "source_names": source_names,
        "source_keys": source_keys,
        "publisher_keys": publisher_keys,
        "publishers": publisher_names,
        "publisher_key": publisher_keys[0] if publisher_keys else "",
        "publisher_label": publisher_names[0] if publisher_names else "",
        "origin_keys": origin_keys,
        "source_count": len(source_keys) or int(row.get("source_count") or 0),
        "primary_source_weight": round(primary_source_weight, 3),
        "item_count": len(item_ids) or int(row.get("item_count") or 0),
        "item_ids": item_ids,
        "keywords": keywords[:12],
        "org_key": org_key,
        "org_label": org_label,
        "subject_org_key": org_key,
        "subject_org_label": org_label,
        "product_key": profile["product_key"],
        "product_label": profile["product_label"],
        "supplier_key": profile["supplier_key"],
        "supplier_label": profile["supplier_label"],
        "customer_key": profile["customer_key"],
        "customer_label": profile["customer_label"],
        "tutorial": bool(profile["tutorial"]),
        "related_ids": [],
        "conflict_ids": [],
        "_row": row,
        "_items": items,
        "_reliable_at": row.get("reliable_at"),
    }


def _status_class(status: str) -> str:
    return "trusted" if status in {"verified", "mostly"} else status


def _identity_keys(item: dict[str, Any]) -> list[str]:
    row = item["_row"]
    title = str(row.get("title") or item.get("title") or "")
    keys: list[str] = []
    normalized = _normalize_title(title)
    if normalized:
        keys.append(f"title:{normalized}")
    fp = row.get("fingerprint")
    if fp:
        keys.append(f"fp:{fp}")
    if not keys:
        keys.append(f"id:{item['id']}")
    return keys


def _merge_duplicate(primary: dict[str, Any], other: dict[str, Any]) -> None:
    """Link same-status duplicate records without borrowing confidence/support."""
    related = primary.setdefault("related_ids", [])
    for sid in [other["id"], *other.get("related_ids", [])]:
        if sid != primary["id"] and sid not in related:
            related.append(sid)
    primary["item_ids"] = sorted(set(primary.get("item_ids", [])) | set(other.get("item_ids", [])))
    primary["source_names"] = list(dict.fromkeys([*primary["source_names"], *other["source_names"]]))
    primary["source_keys"] = list(dict.fromkeys([*primary["source_keys"], *other["source_keys"]]))
    primary["publisher_keys"] = list(dict.fromkeys([*primary.get("publisher_keys", []), *other.get("publisher_keys", [])]))
    primary["publishers"] = list(dict.fromkeys([*primary.get("publishers", []), *other.get("publishers", [])]))
    primary["origin_keys"] = list(dict.fromkeys([*primary.get("origin_keys", []), *other.get("origin_keys", [])]))
    primary["source_count"] = len(primary["source_keys"]) or max(primary["source_count"], other["source_count"])
    primary["item_count"] = len(primary["item_ids"]) or max(primary["item_count"], other["item_count"])
    if other.get("_reliable_at") and (not primary.get("_reliable_at") or str(other["_reliable_at"]) < str(primary["_reliable_at"])):
        primary["_reliable_at"] = other["_reliable_at"]
        primary["published_at"] = str(other["_reliable_at"])
        primary["published_date"] = _local_date(primary["published_at"])
        primary["date_status"] = dates.RELIABLE
        primary["date_reliable"] = True
        primary["date_basis"]["event_published_at"] = primary["published_at"]
        primary["date_basis"]["event_date_status"] = dates.RELIABLE
    if other.get("first_seen") and (not primary.get("first_seen") or other["first_seen"] < primary["first_seen"]):
        primary["first_seen"] = other["first_seen"]
        primary["first_seen_date"] = _local_date(primary["first_seen"])
        primary["date_basis"]["first_seen"] = primary["first_seen"]
        primary["date_basis"]["first_seen_date"] = primary["first_seen_date"]
    primary["_items"] = [*(primary.get("_items") or []), *(other.get("_items") or [])]
    primary["_items"] = sorted(
        {int(it["id"]): it for it in primary["_items"] if it.get("id")}.values(),
        key=_source_order,
    )


def _event_dedupe_union(pool: list[dict[str, Any]], find, union) -> None:
    """Merge same-status same-topic event variants with the digest deduper."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in pool:
        title = str(item.get("title") or "")
        if not title:
            continue
        key = (_status_class(str(item.get("status") or "")), str(item.get("topic") or ""))
        groups.setdefault(key, []).append(item)
    for group in groups.values():
        if len(group) < 2:
            continue
        features: list[tuple[int, dict[str, Any]]] = []
        rare_buckets: dict[str, list[int]] = {}
        token_buckets: dict[str, list[int]] = {}
        for idx, item in enumerate(group):
            title = str(item.get("title") or "")
            features.append((int(item["id"]), item))
            for term in event_dedupe.rare_terms(title):
                rare_buckets.setdefault(term, []).append(idx)
            for token in set(cluster.tokens(title)):
                if token[:1].isdigit():
                    continue
                token_buckets.setdefault(token, []).append(idx)
        max_freq = max(12, min(60, len(group) // 5))
        token_index = {
            token: bucket for token, bucket in token_buckets.items()
            if 2 <= len(bucket) <= max_freq
        }
        seen: set[tuple[int, int]] = set()
        for bucket in [*rare_buckets.values(), *token_index.values()]:
            if len(bucket) < 2:
                continue
            for pos, i in enumerate(bucket):
                for j in bucket[pos + 1:]:
                    pair = (i, j) if i < j else (j, i)
                    if pair in seen:
                        continue
                    seen.add(pair)
                    sid_a, a = features[pair[0]]
                    sid_b, b = features[pair[1]]
                    if find(sid_a) == find(sid_b):
                        continue
                    if event_dedupe.same_event(
                        str(a.get("title") or ""), str(a.get("topic") or ""),
                        str(a.get("published_at") or ""),
                        str(b.get("title") or ""), str(b.get("topic") or ""),
                        str(b.get("published_at") or ""),
                        allow_hot=False,
                        subject_a=str(a.get("subject_org_key") or ""),
                        subject_b=str(b.get("subject_org_key") or ""),
                        product_a=str(a.get("product_key") or ""),
                        product_b=str(b.get("product_key") or ""),
                    ):
                        union(sid_a, sid_b)


def _dedupe(pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parent = {int(x["id"]): int(x["id"]) for x in pool}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    seen: dict[str, int] = {}
    for item in pool:
        for key in _identity_keys(item):
            scoped = f"{_status_class(str(item['status']))}|{key}"
            if scoped in seen:
                union(seen[scoped], int(item["id"]))
            else:
                seen[scoped] = int(item["id"])
    _event_dedupe_union(pool, find, union)
    grouped: dict[int, list[dict[str, Any]]] = {}
    for item in pool:
        grouped.setdefault(find(int(item["id"])), []).append(item)
    out: list[dict[str, Any]] = []
    for group in grouped.values():
        group.sort(key=lambda x: (STATUS_RANK.get(str(x["status"]), 9), x["id"]))
        primary = group[0]
        primary.setdefault("related_ids", [])
        for other in group[1:]:
            _merge_duplicate(primary, other)
        out.append(primary)

        # Preserve cross-class conflicts as separate records with explicit links.
    cross: dict[str, list[dict[str, Any]]] = {}
    for item in out:
        for key in _identity_keys(item):
            cross.setdefault(key, []).append(item)
    for item in out:
        conflicts: dict[int, str] = {}
        for key in _identity_keys(item):
            for other in cross.get(key, []):
                if other["id"] != item["id"] and _status_class(str(other["status"])) != _status_class(str(item["status"])):
                    conflicts[int(other["id"])] = str(other["status"])
        if conflicts:
            item["conflict_ids"] = sorted(conflicts)
            item["conflict_statuses"] = sorted(set(conflicts.values()))
            item["review_recommended"] = True
            item["review_reason"] = "same_title_cross_status_conflict"
        else:
            item.setdefault("conflict_ids", [])
            item.setdefault("conflict_statuses", [])
    return out


def _lineage(conn, story_ids: list[int]) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    if not story_ids:
        return out
    for start in range(0, len(story_ids), 400):
        chunk = story_ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT target_story_id, merged_story_id FROM story_merges WHERE target_story_id IN ({marks})",
            tuple(chunk),
        ).fetchall()
        for r in rows:
            out.setdefault(int(r["target_story_id"]), []).append(int(r["merged_story_id"]))
    return out


def _matches_entity(candidate: dict[str, Any], publisher: str | None, subject: str | None,
                    product: str | None) -> bool:
    if publisher:
        needle = publisher.casefold()
        hay = " ".join([
            str(candidate.get("publisher_key") or ""),
            str(candidate.get("publisher_label") or ""),
            *(str(x) for x in candidate.get("publisher_keys") or []),
        ]).casefold()
        if needle not in hay:
            return False
    if subject:
        needle = subject.casefold()
        hay = " ".join([
            str(candidate.get("subject_org_key") or candidate.get("org_key") or ""),
            str(candidate.get("subject_org_label") or candidate.get("org_label") or ""),
        ]).casefold()
        if needle not in hay:
            return False
    if product:
        needle = product.casefold()
        hay = " ".join([
            str(candidate.get("product_key") or ""),
            str(candidate.get("product_label") or ""),
        ]).casefold()
        if needle not in hay:
            return False
    return True


def _load_pool(
    conn,
    win: dict[str, Any],
    mode: str,
    topic: str | None,
    term_domains: dict[str, str],
    relevance: str = "all",
    now: datetime | None = None,
    publisher: str | None = None,
    subject: str | None = None,
    product: str | None = None,
) -> dict[str, Any]:
    rows = _window_rows(conn, win, mode)
    items_by_story = _fetch_items(conn, [int(r["id"]) for r in rows])
    usable_rows = [r for r in rows if items_by_story.get(int(r["id"]))]
    # Batch, persistent-cache classification shared with digest; no per-row
    # embedding calls.
    classes = taxonomy.classify_story_rows(conn, usable_rows)
    dated_rows = []
    for row, cls in zip(usable_rows, classes, strict=False):
        items = items_by_story.get(int(row["id"]), [])
        if not items:
            continue
        candidate = _story_base(
            row, items, term_domains, now=now,
            topic_hint=str(cls.get("domain") or ""),
        )
        if topic is not None and candidate["topic"] != topic:
            continue
        if not _matches_entity(candidate, publisher, subject, product):
            continue
        dated_rows.append(candidate)
    if topic == "AI" and relevance in {"core", "edge"}:
        filtered_rows = [x for x in dated_rows if x.get("relevance") == relevance]
    else:
        filtered_rows = dated_rows
    deduped = _dedupe(filtered_rows)
    return {
        "before_topic": len(rows),
        "topic_pool": dated_rows,
        "relevance_pool": filtered_rows,
        "deduped": deduped,
        "items_by_story": items_by_story,
    }


def _status_filtered(items: list[dict[str, Any]], statuses: set[str]) -> list[dict[str, Any]]:
    return [x for x in items if x["status"] in statuses]


def _same_announcement(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if _status_class(str(a.get("status") or "")) != _status_class(str(b.get("status") or "")):
        return False
    origins_a = set(a.get("origin_keys") or [])
    origins_b = set(b.get("origin_keys") or [])
    if origins_a & origins_b:
        return True
    subject_a = str(a.get("subject_org_key") or "")
    subject_b = str(b.get("subject_org_key") or "")
    if subject_a and subject_b and subject_a != subject_b:
        return False
    product_a = str(a.get("product_key") or "")
    product_b = str(b.get("product_key") or "")
    if product_a and product_b and product_a != product_b:
        return False
    same = event_dedupe.same_event(
        str(a.get("title") or ""),
        str(a.get("topic") or ""),
        str(a.get("published_at") or ""),
        str(b.get("title") or ""),
        str(b.get("topic") or ""),
        str(b.get("published_at") or ""),
        allow_hot=False,
        subject_a=subject_a,
        subject_b=subject_b,
        product_a=product_a,
        product_b=product_b,
    )
    if not same:
        return False
    # Avoid grouping two different announcements from the same vendor that
    # happen to share generic wording or a generic product family.
    return bool((subject_a and subject_a == subject_b) or (product_a and product_a == product_b))


def _group_announcements(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reversible display grouping for same announcement with different titles."""
    if len(items) < 2:
        return items
    parent = {int(x["id"]): int(x["id"]) for x in items}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if _same_announcement(a, b):
                union(int(a["id"]), int(b["id"]))
    grouped: dict[int, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(find(int(item["id"])), []).append(item)
    out: list[dict[str, Any]] = []
    for group in grouped.values():
        group.sort(key=lambda x: (STATUS_RANK.get(str(x["status"]), 9), x["id"]))
        primary = group[0]
        primary.setdefault("related_ids", [])
        if len(group) > 1:
            primary["announcement_group_size"] = len(group)
            primary["announcement_members"] = [
                {
                    "id": int(x["id"]), "title": x["title"], "status": x["status"],
                    "published_at": x.get("published_at") or "",
                    "primary_url": x.get("primary_url") or "",
                    "source_keys": x.get("source_keys") or [],
                }
                for x in group
            ]
        for other in group[1:]:
            _merge_duplicate(primary, other)
        out.append(primary)
    return out


def _sort_candidates(items: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if sort == "importance":
        return sorted(items, key=lambda x: (-x["importance"], x["id"]))
    ranked = ranking.rank_items(
        items,
        id_of=lambda item: int(item["id"]),
        importance_of=lambda item: float(item["importance"]),
        source_weight_of=lambda item: float(
            item.get("primary_source_weight") or ranking.DEFAULT_SOURCE_WEIGHT
        ),
        include_full_penalties=True,
    )
    return [item for item, _score in ranked]


def _top12_diversity(items: list[dict[str, Any]]) -> dict[str, Any]:
    first = items[:12]
    if not first:
        return {
            "top12_max_org": "", "top12_max_org_count": 0, "top12_max_org_share": 0.0,
            "top12_max_publisher": "", "top12_max_publisher_count": 0,
            "top12_max_publisher_share": 0.0, "top12_max_supplier": "",
            "top12_max_supplier_count": 0, "top12_max_supplier_share": 0.0,
            "top12_unique_events": 0, "top12_unique_publishers": 0,
            "top12_unique_subjects": 0, "top12_unique_suppliers": 0,
            "top12_topic_distribution": {},
        }
    counts = Counter((x.get("subject_org_key") or x.get("org_key") or "") for x in first)
    org, count = counts.most_common(1)[0]
    label = next((x["org_label"] for x in first if (x.get("subject_org_key") or x.get("org_key")) == org), org)
    pub_counts = Counter((x.get("publisher_key") or "unknown") for x in first)
    pub, pub_count = pub_counts.most_common(1)[0]
    pu_label = next((x.get("publisher_label") or x.get("publisher_key") for x in first
                     if (x.get("publisher_key") or "unknown") == pub), pub)
    sup_counts = Counter((x.get("supplier_key") or "unknown") for x in first)
    sup, sup_count = sup_counts.most_common(1)[0]
    sup_label = next((x.get("supplier_label") or x.get("supplier_key") for x in first
                      if (x.get("supplier_key") or "unknown") == sup), sup)
    return {
        "top12_max_org": label,
        "top12_max_org_count": count,
        "top12_max_org_share": round(count / len(first), 3),
        "top12_max_publisher": pu_label,
        "top12_max_publisher_count": pub_count,
        "top12_max_publisher_share": round(pub_count / len(first), 3),
        "top12_max_supplier": sup_label,
        "top12_max_supplier_count": sup_count,
        "top12_max_supplier_share": round(sup_count / len(first), 3),
        "top12_unique_events": len({x["id"] for x in first}),
        "top12_unique_publishers": len(pub_counts),
        "top12_unique_subjects": len(counts),
        "top12_unique_suppliers": len(sup_counts),
        "top12_topic_distribution": dict(Counter(x.get("topic") or "" for x in first)),
    }


def _hot_stats(
    conn,
    win: dict[str, Any],
    mode: str,
    topic: str | None,
    term_domains: dict[str, str],
) -> dict[str, int]:
    col = "last_seen" if mode == "published" else "first_seen"
    rows = conn.execute(
        f"SELECT id, title FROM hot_items WHERE {col}>=? AND {col}<?",
        (win["start"], win["end"]),
    ).fetchall()
    if topic is None:
        topic_count = len(rows)
    else:
        titles = [str(r["title"] or "") for r in rows]
        classes = taxonomy.classify_entries_cached(
            conn,
            [
                {"title": title, "summary": "", "text": title, "keywords": [], "category": ""}
                for title in titles
            ],
        )
        topic_count = sum(
            1 for cls in classes
            if taxonomy.canonical_domain(str(cls.get("domain") or "社会"), "社会") == topic
        )
    return {"hot_items_window": len(rows), "hot_topic_count": topic_count}


def _claims_for(
    conn,
    group_ids_by_primary: dict[int, list[int]],
) -> dict[int, list[dict[str, Any]]]:
    from . import verify

    all_ids = sorted({sid for ids in group_ids_by_primary.values() for sid in ids})
    owner: dict[int, int] = {}
    for primary, ids in group_ids_by_primary.items():
        for sid in ids:
            owner[sid] = primary
    out: dict[int, list[dict[str, Any]]] = {primary: [] for primary in group_ids_by_primary}
    if not all_ids:
        return out
    for start in range(0, len(all_ids), 400):
        chunk = all_ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT c.id, c.story_id, c.text, c.importance
                FROM claims c
                WHERE c.story_id IN ({marks})
                  AND EXISTS (
                    SELECT 1 FROM evidence e
                    WHERE e.claim_id=c.id AND e.quote_ok=1 AND e.supports=1
                  )
                ORDER BY c.importance DESC, c.id""",
            tuple(chunk),
        ).fetchall()
        for row in rows:
            primary = owner.get(int(row["story_id"]))
            if primary is None or len(out[primary]) >= 5:
                continue
            if any(x["id"] == int(row["id"]) for x in out[primary]):
                continue
            assessment = verify._assess_claim_evidence(conn, int(row["id"]))
            if assessment["support_count"] <= 0:
                continue
            independent_ids = {int(x.get("evidence_id") or 0) for x in assessment["support_origins"]}
            evidence_rows = [
                e for e in verify._evidence_provenance(conn, int(row["id"]))
                if e["quote_ok"] and e["supports"]
            ]
            evidence = []
            for e in evidence_rows[:4]:
                evidence.append({
                    "item_id": e.get("item_id"),
                    "story_id": e.get("story_id"),
                    "source_key": e.get("source_key") or "",
                    "source_name": e.get("source_name") or "",
                    "channel_key": e.get("channel_key") or "",
                    "publisher_key": e.get("publisher_key") or "",
                    "origin_key": e.get("origin_key") or "",
                    "source_url": e.get("source_url") or "",
                    "original_url": e.get("original_url") or "",
                    "quote": e.get("quote") or "",
                    "independent": int(e.get("evidence_id") or 0) in independent_ids,
                })
            out[primary].append({
                "id": int(row["id"]),
                "story_id": int(row["story_id"]),
                "text": row["text"],
                "importance": row["importance"],
                "status": assessment["status"],
                "confidence": assessment["confidence"],
                "support_count": assessment["support_count"],
                "independent_support_count": assessment["independent_support_count"],
                "contradiction_count": assessment["contradiction_count"],
                "reason": assessment["reason"],
                "evidence": evidence,
            })
    return out


def _claim_gap_state(
    conn,
    group_ids: list[int],
    source_keys: list[str],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    marks = ",".join("?" for _ in group_ids)
    total_claims = int(conn.execute(
        f"SELECT COUNT(*) FROM claims WHERE story_id IN ({marks})", tuple(group_ids)
    ).fetchone()[0]) if group_ids else 0
    supported_claims = int(conn.execute(
        f"SELECT COUNT(*) FROM claims WHERE story_id IN ({marks}) AND status='supported'",
        tuple(group_ids),
    ).fetchone()[0]) if group_ids else 0
    qualifying = int(conn.execute(
        f"""SELECT COUNT(DISTINCT c.id) FROM claims c
            WHERE c.story_id IN ({marks}) AND c.status='supported'
              AND EXISTS (SELECT 1 FROM evidence e WHERE e.claim_id=c.id
                          AND e.quote_ok=1 AND e.supports=1)""",
        tuple(group_ids),
    ).fetchone()[0]) if group_ids else 0
    repo_only = bool(source_keys) and all(k == "github" for k in source_keys)
    excerpt_only = bool(items) and all(
        (int(it.get("content_len") or 0) + len(str(it.get("excerpt") or ""))) < 300
        for it in items
    )
    if qualifying > 0:
        code, label = "has_qualifying_claims", "已有合格引文支持"
    elif repo_only:
        code, label = "repository_self_report", "来源仅有仓库自述"
    elif total_claims == 0:
        code, label = "not_checked", "尚未核查"
    elif excerpt_only:
        code, label = "list_excerpt_only", "列表截取缺少正文"
    else:
        code, label = "no_qualifying_evidence", "没有合格引文支持"
    return {
        "code": code,
        "label": label,
        "claims_total": total_claims,
        "supported_claims": supported_claims,
        "qualifying_claims": qualifying,
    }


def _public_candidate(
    item: dict[str, Any],
    *,
    source_items: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    claim_state: dict[str, Any],
    assessment: dict[str, Any],
    lineage_ids: list[int],
    mode: str,
) -> dict[str, Any]:
    related = list(dict.fromkeys([*item.get("related_ids", []), *lineage_ids]))
    related = [sid for sid in related if sid != item["id"]]
    conflict = [sid for sid in item.get("conflict_ids", []) if sid != item["id"] and sid not in related]
    d = {k: v for k, v in item.items() if not k.startswith("_")}
    d["kind"] = "story"
    d["story_id"] = int(item["id"])
    d["event_id"] = int(item["id"])
    d["detail_url"] = f"/api/stories/{int(item['id'])}"
    d["url"] = f"/story/{int(item['id'])}"
    d["related_ids"] = related
    d["merged_story_ids"] = related
    d["conflict_ids"] = conflict
    d["member_ids"] = sorted({int(item["id"]), *[int(x) for x in related]})
    d["all_member_ids"] = sorted({int(item["id"]), *[int(x) for x in related], *[int(x) for x in conflict]})
    d["source_items"] = source_items[:8]
    d["source_item_count"] = len(source_items)
    d["claims"] = claims
    d["claim_state"] = claim_state
    d["claim_gap_reason"] = claim_state["code"]
    d["independent_source_count"] = int(assessment.get("independent_sources") or 0)
    d["verification_reason"] = str(assessment.get("reason") or "")
    d["verification_kind"] = str(assessment.get("verification_kind") or "")
    d["evaluated_status"] = str(assessment.get("status") or "")
    d["verification_review_required"] = bool(
        assessment.get("status") not in {None, ""}
        and item.get("status") not in {"unverified"}
        and assessment.get("status") != item.get("status")
    )
    d["verification_suggestion"] = assessment.get("status") if d["verification_review_required"] else None
    d["core_basis"] = {
        "relevance": d.get("relevance"),
        "reasons": d.get("relevance_reasons") or [],
        "verification_reason": d["verification_reason"],
        "claim_state": claim_state,
    }
    d["media_count"] = 0
    d["video_count"] = 0
    d["cover_url"] = ""
    d["cover_kind"] = ""
    d["media_summary"] = {
        "media_count": 0, "video_count": 0, "cover_url": "", "cover_kind": ""
    }
    d["published_at_basis"] = d.get("date_basis")
    if mode == "date_review":
        d["date_review_date"] = d.get("first_seen_date") or ""
        d["published_at"] = ""
        d["published_date"] = ""
    return d


def _list_view_candidate(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "story",
        "id": item.get("id"),
        "story_id": item.get("story_id") or item.get("id"),
        "event_id": item.get("event_id") or item.get("id"),
        "detail_url": item.get("detail_url") or f"/api/stories/{item.get('id')}",
        "title": item.get("title"),
        "short_summary": str(item.get("summary") or "")[:180],
        "category": item.get("category"),
        "topic": item.get("topic"),
        "relevance": item.get("relevance"),
        "status": item.get("status"),
        "evaluated_status": item.get("evaluated_status"),
        "confidence": item.get("confidence"),
        "importance": item.get("importance"),
        "published_at": item.get("published_at"),
        "published_date": item.get("published_date"),
        "date_status": item.get("date_status"),
        "date_reliable": item.get("date_reliable"),
        "primary_url": item.get("primary_url"),
        "url": item.get("url"),
        "source_count": item.get("source_count"),
        "independent_source_count": item.get("independent_source_count"),
        "media_count": item.get("media_count", 0),
        "video_count": item.get("video_count", 0),
        "cover_url": item.get("cover_url", ""),
        "cover_kind": item.get("cover_kind", ""),
        "related_ids": item.get("related_ids") or [],
        "conflict_ids": item.get("conflict_ids") or [],
        "claim_state": item.get("claim_state"),
        "core_basis": item.get("core_basis"),
    }


def build_candidates(
    *,
    date: str | None = None,
    topic: str | None = None,
    status: str | None = "verified,mostly",
    sort: str | None = "importance",
    limit: int = 50,
    offset: int = 0,
    mode: str = "published",
    relevance: str | None = None,
    view: str | None = "full",
    now: datetime | None = None,
    snapshot_version: str | None = None,
    publisher: str | None = None,
    subject: str | None = None,
    product: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    mode = str(mode or "published").strip().lower()
    if mode not in {"published", "date_review"}:
        raise ValueError("mode must be published or date_review")
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    view_value = str(view or "full").strip().lower()
    if view_value not in {"full", "list"}:
        raise ValueError("view must be full or list")
    anchor = dates.parse_day(date, default_previous=True, now=now)
    win = dates.day_window(anchor)
    reference_now = now or datetime.now(UTC)
    if reference_now.tzinfo is None:
        reference_now = reference_now.replace(tzinfo=UTC)
    if anchor == dates.today_shanghai(reference_now):
        future_limit_dt = min(
            datetime.fromisoformat(str(win["end"]).replace("Z", "+00:00")),
            reference_now.astimezone(UTC) + timedelta(hours=2),
        )
        win["future_limit"] = future_limit_dt.astimezone(UTC).isoformat(timespec="seconds")
    else:
        win["future_limit"] = str(win["end"])
    topic_value = _normalize_topic(topic)
    statuses = _parse_statuses(status)
    status_set = set(statuses)
    sort_key = _normalize_sort(sort)
    relevance_raw = str(relevance or "").strip().lower()
    if topic_value == "AI":
        relevance_value = relevance_raw if relevance_raw in {"core", "edge", "all"} else "core"
    else:
        if relevance_raw and relevance_raw not in {"core", "edge", "all"}:
            raise ValueError("relevance must be core, edge or all")
        relevance_value = "all"
    conn = db.connect()
    try:
        conn.execute("BEGIN")
        current_snapshot = db.snapshot_version(conn)
        if snapshot_version and str(snapshot_version) != current_snapshot:
            raise SnapshotMismatch(str(snapshot_version), current_snapshot)
        term_domains = digest._keyword_domains(conn.execute("SELECT term,parent FROM keywords").fetchall())
        main_pool = _load_pool(
            conn, win, mode, topic_value, term_domains,
            relevance=relevance_value if mode == "published" and topic_value == "AI" else "all",
            now=reference_now, publisher=publisher, subject=subject, product=product,
        )
        if mode == "published":
            review_pool = _load_pool(
                conn, win, "date_review", topic_value, term_domains, relevance="all",
                now=reference_now, publisher=publisher, subject=subject, product=product,
            )
        else:
            review_pool = main_pool

        deduped = main_pool["deduped"]
        status_counts_pool = Counter(x["status"] for x in deduped)
        filtered_pre = [x for x in deduped if x["status"] in status_set]
        filtered = _group_announcements(filtered_pre)
        status_counts_filtered = Counter(x["status"] for x in filtered)
        sorted_items = _sort_candidates(filtered, sort_key)
        total = len(sorted_items)
        page_raw = sorted_items[offset: offset + limit]
        page_ids = [x["id"] for x in page_raw]

        public_page: list[dict[str, Any]] = []
        if view_value == "list":
            # Lightweight path: no claims/source_items/evaluate_story N+1 work.
            light_state: dict[int, dict[str, Any]] = {}
            if page_ids:
                marks = ",".join("?" for _ in page_ids)
                for row in conn.execute(
                    f"""SELECT c.story_id,
                              COUNT(*) total,
                              SUM(CASE WHEN c.status='supported' THEN 1 ELSE 0 END) supported,
                              SUM(CASE WHEN c.status='supported' AND EXISTS (
                                  SELECT 1 FROM evidence e WHERE e.claim_id=c.id
                                  AND e.quote_ok=1 AND e.supports=1) THEN 1 ELSE 0 END) qualifying
                           FROM claims c WHERE c.story_id IN ({marks}) GROUP BY c.story_id""",
                    tuple(page_ids),
                ).fetchall():
                    light_state[int(row["story_id"])] = {
                        "claims_total": int(row["total"] or 0),
                        "supported_claims": int(row["supported"] or 0),
                        "qualifying_claims": int(row["qualifying"] or 0),
                    }
            for item in page_raw:
                st = light_state.get(int(item["id"]), {})
                qualifying = st.get("qualifying_claims", 0)
                total_c = st.get("claims_total", 0)
                repo_only = bool(item.get("source_keys")) and all(
                    k in {"github", "gh_vllm", "gh_pytorch"} for k in item["source_keys"]
                )
                code = (
                    "has_qualifying_claims" if qualifying
                    else "repository_self_report" if repo_only
                    else "not_checked" if total_c == 0
                    else "no_qualifying_evidence"
                )
                claim_state = {
                    "code": code,
                    "label": {
                        "has_qualifying_claims": "已有合格引文支持",
                        "repository_self_report": "来源仅有仓库自述",
                        "not_checked": "尚未核查",
                        "no_qualifying_evidence": "没有合格引文支持",
                    }[code],
                    "claims_total": total_c,
                    "supported_claims": st.get("supported_claims", 0),
                    "qualifying_claims": qualifying,
                }
                assessment = {
                    "status": item.get("status") or "unverified",
                    "independent_sources": item.get("independent_source_count") or 0,
                    "reason": item.get("verification_reason") or "",
                    "verification_kind": item.get("verification_kind") or "",
                }
                public_page.append(_public_candidate(
                    item, source_items=[], claims=[], claim_state=claim_state,
                    assessment=assessment, lineage_ids=[], mode=mode,
                ))
            media_mod.attach_media_summaries(conn, public_page)
        else:
            relations = _lineage(conn, page_ids + [sid for x in page_raw for sid in x.get("related_ids", [])])
            group_ids: dict[int, list[int]] = {}
            for x in page_raw:
                ids = [x["id"], *x.get("related_ids", [])]
                for sid in relations.get(x["id"], []):
                    if sid not in ids:
                        ids.append(sid)
                group_ids[x["id"]] = ids
            claims_map = _claims_for(conn, group_ids)
            items_map = _fetch_items(conn, sorted({sid for ids in group_ids.values() for sid in ids}))
            item_flat: dict[int, dict[str, Any]] = {}
            for rows in items_map.values():
                for row in rows:
                    item_flat[int(row["id"])] = row

            from . import verify
            for item in page_raw:
                source_items = []
                group_ids_list = group_ids.get(item["id"], [item["id"]])
                group_items: list[dict[str, Any]] = []
                source_ids = set(item.get("item_ids", []))
                for sid in group_ids_list:
                    for row in items_map.get(sid, []):
                        group_items.append(row)
                        source_ids.add(int(row["id"]))
                for iid in sorted(source_ids):
                    raw_item = item_flat.get(iid)
                    if raw_item:
                        source_items.append(_item_public(raw_item))
                claim_state = _claim_gap_state(
                    conn, group_ids_list, item.get("source_keys") or [], group_items
                )
                assessment = verify.evaluate_story(conn, int(item["id"]))
                public_page.append(_public_candidate(
                    item,
                    source_items=source_items,
                    claims=claims_map.get(item["id"], []),
                    claim_state=claim_state,
                    assessment=assessment,
                    lineage_ids=relations.get(item["id"], []),
                    mode=mode,
                ))

            media_mod.attach_media_summaries(conn, public_page)
        for item in public_page:
            item["media_summary"] = {
                "media_count": item.get("media_count", 0),
                "video_count": item.get("video_count", 0),
                "cover_url": item.get("cover_url", ""),
                "cover_kind": item.get("cover_kind", ""),
            }
        if view_value == "list":
            public_page = [_list_view_candidate(x) for x in public_page]

        raw_items_window = 0
        rel_sql = dates.reliable_date_sql("i")
        if mode == "published":
            raw_items_window = int(conn.execute(
                f"SELECT COUNT(*) FROM items i WHERE {rel_sql}>=? AND {rel_sql}<?",
                (win["start"], win["end"]),
            ).fetchone()[0])
        else:
            all_review_item_ids = {
                int(iid) for x in main_pool["deduped"] for iid in x.get("item_ids", [])
            }
            raw_items_window = len(all_review_item_ids)
        topic_item_ids = {
            int(iid) for x in main_pool["topic_pool"] for iid in x.get("item_ids", [])
        }
        hot_stats = _hot_stats(conn, win, mode, topic_value, term_domains)
        review_deduped = review_pool["deduped"]
        review_filtered = [x for x in review_deduped if x["status"] in status_set]
        review_by_status = Counter(x["status"] for x in review_deduped)
        snapshot_version = current_snapshot
    finally:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()

    diversity = _top12_diversity(sorted_items)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    page_count = len(public_page)
    relevance_counts = Counter(x.get("relevance") for x in main_pool["topic_pool"])
    return {
        "date": win["date"],
        "timezone": "Asia/Shanghai",
        "mode": mode,
        "view": view_value,
        "relevance": relevance_value if topic_value == "AI" else "all",
        "snapshot_version": snapshot_version,
        "data_version": snapshot_version,
        "window": {
            "start": win["start"],
            "end": win["end"],
            "start_local": win["start_local"],
            "end_local": win["end_local"],
            "start_date": win["date"],
            "end_date": anchor.isoformat(),
            "date_basis": "reliable_published_at" if mode == "published" else "first_seen",
        },
        "generated_at": db.now(),
        "topic": topic_value,
        "status": statuses,
        "filters": {"publisher": publisher or "", "subject": subject or "", "product": product or ""},
        "sort": sort_key,
        "total": total,
        "total_before_pagination": total,
        "limit": limit,
        "offset": offset,
        "count": page_count,
        "page_count": page_count,
        "has_more": offset + page_count < total,
        "items": public_page,
        "stats": {
            "units": {
                "items": "source article records",
                "events": "deduplicated stories",
                "hot": "hot-list rows",
            },
            "filter_order": [
                "date window: reliable publication timestamp in [start,end) for published mode; first discovery timestamp for date_review mode",
                "topic and relevance: classify complete window with _domain_for and core/edge relevance before status filtering",
                "dedupe: merge same-status events sharing fingerprint or normalized title, preserve related_ids/item_ids; cross-status same-title links remain in conflict_ids",
                "announcement grouping: reversible grouping of same-subject, same-product, same-day announcement variants; member IDs preserved",
                "status: count all statuses, then apply requested status filter",
                "sort: importance or diverse on the complete filtered set with stable id tie-break",
                "paginate: apply offset and limit after full-set sorting",
            ],
            "raw_items_window": raw_items_window,
            "raw_items_topic_pool": len(topic_item_ids),
            "events_in_temporal_window": main_pool["before_topic"],
            "events_after_topic": len(main_pool["topic_pool"]),
            "events_after_relevance": len(main_pool["relevance_pool"]),
            "relevance_counts": {
                "core": int(relevance_counts.get("core", 0)),
                "edge": int(relevance_counts.get("edge", 0)),
                "none": int(relevance_counts.get("none", 0)),
            },
            "events_before_dedupe": len(main_pool["relevance_pool"]),
            "events_after_dedupe": len(deduped),
            "dedupe_before": len(main_pool["relevance_pool"]),
            "dedupe_after": len(deduped),
            "events_before_announcement_grouping": len(filtered_pre),
            "events_after_announcement_grouping": len(filtered),
            "duplicate_announcements_merged": max(0, len(filtered_pre) - len(filtered)),
            "events_after_status_filter": total,
            "status_counts_pool": {s: int(status_counts_pool.get(s, 0)) for s in STORY_STATUSES},
            "status_counts_filtered": {s: int(status_counts_filtered.get(s, 0)) for s in STORY_STATUSES},
            "date_review": {
                "count": len(review_filtered),
                "total": len(review_deduped),
                "by_status": {s: int(review_by_status.get(s, 0)) for s in STORY_STATUSES},
                "date_basis": "first_seen",
            },
            "date_review_count": len(review_filtered),
            "hot_items_window": hot_stats["hot_items_window"],
            "hot_topic_count": hot_stats["hot_topic_count"],
            "hot_count": hot_stats["hot_topic_count"],
            "top12_max_org": diversity["top12_max_org"],
            "top12_max_org_count": diversity["top12_max_org_count"],
            "top12_max_org_share": diversity["top12_max_org_share"],
            "top12_max_subject_org_share": diversity["top12_max_org_share"],
            "top12_max_publisher": diversity["top12_max_publisher"],
            "top12_max_publisher_count": diversity["top12_max_publisher_count"],
            "top12_max_publisher_share": diversity["top12_max_publisher_share"],
            "top12_max_supplier": diversity["top12_max_supplier"],
            "top12_max_supplier_count": diversity["top12_max_supplier_count"],
            "top12_max_supplier_share": diversity["top12_max_supplier_share"],
            "top12_unique_events": diversity["top12_unique_events"],
            "top12_independent_events": diversity["top12_unique_events"],
            "top12_unique_publishers": diversity["top12_unique_publishers"],
            "top12_unique_subjects": diversity["top12_unique_subjects"],
            "top12_unique_suppliers": diversity["top12_unique_suppliers"],
            "top12_topic_distribution": diversity["top12_topic_distribution"],
            "query_ms": elapsed_ms,
        },
    }
