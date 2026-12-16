from __future__ import annotations

import re
import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from . import dates, db, digest
from . import media as media_mod

STORY_STATUSES = ("verified", "mostly", "disputed", "unverified")
STATUS_RANK = {"verified": 0, "mostly": 1, "disputed": 2, "unverified": 3}
GENERIC_ORG_WORDS = set(db.ROOT_TERMS) | {
    "人工智能", "大模型", "AI", "ai", "模型发布", "产品应用", "研究论文", "开源项目",
    "硬件算力", "公司商业", "政策监管", "政治", "经济", "文化", "观点分析", "其他",
    "热榜", "科技", "财经", "社会", "科学", "数学", "区域", "军事",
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
    if value.lower() == "ai":
        return "AI"
    return value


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
    text = f"{title} {' '.join(keywords)}".casefold()
    for aliases, label in ORG_ALIASES:
        for alias in aliases:
            needle = alias.casefold()
            if needle.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", text):
                    return f"org:{label.casefold()}", label
            elif needle in text:
                return f"org:{label.casefold()}", label
    for keyword in keywords:
        value = str(keyword).strip()
        if len(value) >= 2 and value not in GENERIC_ORG_WORDS:
            return f"kw:{value.casefold()}", value
    m = re.match(r"\s*([A-Za-z][A-Za-z0-9.+-]{2,})", title)
    if m and m.group(1).lower() not in {"the", "how", "why", "new", "from", "this"}:
        return f"entity:{m.group(1).casefold()}", m.group(1)
    if source_keys:
        label = source_names[0] if source_names else source_keys[0]
        return f"source:{source_keys[0]}", label
    return "unknown", "未知"


def _item_public(item: dict[str, Any]) -> dict[str, Any]:
    info = dates.infer_item_date(item)
    return {
        "id": int(item.get("id") or 0),
        "source_key": item.get("source_key") or "",
        "source_name": item.get("source_name") or item.get("source_key") or "",
        "is_primary": bool(item.get("src_primary") or item.get("is_primary")),
        "title": item.get("title") or "",
        "url": item.get("url") or item.get("canonical_url") or "",
        "canonical_url": item.get("canonical_url") or "",
        "published_at": info["published_at"],
        "published_at_effective": info["effective_published_at"],
        "source_updated_at": info["source_updated_at"],
        "fetched_at": info["fetched_at"],
        "date_status": info["date_status"],
        "date_source": info["date_source"],
        "date_reliable": info["date_reliable"],
    }


def _window_rows(conn, win: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    rel_item = dates.reliable_date_sql("i")
    rel_expr = f"(SELECT MIN({rel_item}) FROM items i WHERE i.story_id=s.id)"
    disc_expr = dates.discovery_date_sql("s")
    if mode == "published":
        where = f"{rel_expr}>=? AND {rel_expr}<?"
    else:
        where = f"{rel_expr} IS NULL AND {disc_expr}>=? AND {disc_expr}<?"
    sql = f"""SELECT s.*,
              {rel_expr} AS reliable_at,
              {disc_expr} AS discovery_at,
              ({db.IMPORTANCE_SQL}) AS importance
          FROM stories s
          WHERE {where}
          ORDER BY s.id"""
    return [dict(r) for r in conn.execute(sql, (win["start"], win["end"])).fetchall()]


def _fetch_items(conn, story_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = {}
    for start in range(0, len(story_ids), 400):
        chunk = story_ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""SELECT i.*, src.name source_name, src.is_primary src_primary,
                       src.weight src_weight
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


def _story_base(
    row: dict[str, Any],
    items: list[dict[str, Any]],
    term_domains: dict[str, str],
) -> dict[str, Any]:
    keywords = db.json_load(row.get("keywords_json"), [])
    if not isinstance(keywords, list):
        keywords = []
    keywords = [str(k) for k in keywords]
    title = str(row.get("title_zh") or row.get("title") or "")
    summary = str(row.get("summary_zh") or row.get("summary") or "")
    topic = digest._domain_for(
        title, summary, keywords, str(row.get("category") or ""), term_domains
    )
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
    item_ids = sorted(int(it["id"]) for it in items if it.get("id"))
    org_key, org_label = _detect_org(title, keywords, source_keys, source_names)
    published_at = story_date["published_at"]
    return {
        "id": int(row["id"]),
        "title": title,
        "summary": summary,
        "category": str(row.get("category") or ""),
        "topic": topic,
        "domain": topic,
        "status": str(row.get("status") or "unverified"),
        "confidence": int(row.get("confidence") or 0),
        "importance": round(float(row.get("importance") or 0), 1),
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
        "source_count": len(source_keys) or int(row.get("source_count") or 0),
        "item_count": len(item_ids) or int(row.get("item_count") or 0),
        "item_ids": item_ids,
        "keywords": keywords[:12],
        "org_key": org_key,
        "org_label": org_label,
        "_row": row,
        "_items": items,
        "_reliable_at": row.get("reliable_at"),
    }


def _dedupe_key(item: dict[str, Any]) -> str:
    row = item["_row"]
    title = str(row.get("title") or item.get("title") or "")
    normalized = _normalize_title(title)
    if normalized:
        return f"title:{normalized}"
    return f"fp:{row.get('fingerprint') or item['id']}"


def _merge_duplicate(primary: dict[str, Any], other: dict[str, Any]) -> None:
    related = primary.setdefault("related_ids", [])
    for sid in [other["id"], *other.get("related_ids", [])]:
        if sid != primary["id"] and sid not in related:
            related.append(sid)
    primary["item_ids"] = sorted(set(primary.get("item_ids", [])) | set(other.get("item_ids", [])))
    primary["source_names"] = list(dict.fromkeys([*primary["source_names"], *other["source_names"]]))
    primary["source_keys"] = list(dict.fromkeys([*primary["source_keys"], *other["source_keys"]]))
    primary["source_count"] = len(primary["source_keys"]) or max(primary["source_count"], other["source_count"])
    primary["item_count"] = len(primary["item_ids"]) or max(primary["item_count"], other["item_count"])
    primary["confidence"] = max(primary["confidence"], other["confidence"])
    primary["importance"] = max(primary["importance"], other["importance"])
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


def _dedupe(pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in pool:
        grouped.setdefault(_dedupe_key(item), []).append(item)
    out: list[dict[str, Any]] = []
    for group in grouped.values():
        if len(group) == 1:
            group[0].setdefault("related_ids", [])
            out.append(group[0])
            continue
        group.sort(key=lambda x: (STATUS_RANK.get(x["status"], 9), -x["importance"], x["id"]))
        primary = group[0]
        primary.setdefault("related_ids", [])
        for other in group[1:]:
            _merge_duplicate(primary, other)
        out.append(primary)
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


def _load_pool(
    conn,
    win: dict[str, Any],
    mode: str,
    topic: str | None,
    term_domains: dict[str, str],
) -> dict[str, Any]:
    rows = _window_rows(conn, win, mode)
    items_by_story = _fetch_items(conn, [int(r["id"]) for r in rows])
    dated_rows = []
    for row in rows:
        items = items_by_story.get(int(row["id"]), [])
        if not items:
            continue
        candidate = _story_base(row, items, term_domains)
        if topic is not None and candidate["topic"] != topic:
            continue
        dated_rows.append(candidate)
    deduped = _dedupe(dated_rows)
    return {
        "before_topic": len(rows),
        "topic_pool": dated_rows,
        "deduped": deduped,
        "items_by_story": items_by_story,
    }


def _sort_candidates(items: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if sort == "importance":
        return sorted(items, key=lambda x: (-x["importance"], x["id"]))
    remaining = sorted(items, key=lambda x: (-x["importance"], x["id"]))
    result: list[dict[str, Any]] = []
    org_counts: Counter[str] = Counter()
    penalty = 10.0
    while remaining:
        best_i = 0
        best_key = None
        for i, item in enumerate(remaining):
            score = float(item["importance"]) - penalty * org_counts[item["org_key"]]
            key = (-score, item["id"])
            if best_key is None or key < best_key:
                best_key, best_i = key, i
        chosen = remaining.pop(best_i)
        result.append(chosen)
        org_counts[chosen["org_key"]] += 1
    return result


def _top12_diversity(items: list[dict[str, Any]]) -> dict[str, Any]:
    first = items[:12]
    if not first:
        return {"top12_max_org": "", "top12_max_org_count": 0, "top12_max_org_share": 0.0}
    counts = Counter(x["org_key"] for x in first)
    org, count = counts.most_common(1)[0]
    label = next((x["org_label"] for x in first if x["org_key"] == org), org)
    return {
        "top12_max_org": label,
        "top12_max_org_count": count,
        "top12_max_org_share": round(count / len(first), 3),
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
        topic_count = sum(
            1 for r in rows
            if digest._domain_for_title(str(r["title"] or ""), term_domains) == topic
        )
    return {"hot_items_window": len(rows), "hot_topic_count": topic_count}


def _claims_for(
    conn,
    group_ids_by_primary: dict[int, list[int]],
) -> dict[int, list[dict[str, Any]]]:
    all_ids = sorted({sid for ids in group_ids_by_primary.values() for sid in ids})
    owner: dict[int, int] = {}
    for primary, ids in group_ids_by_primary.items():
        for sid in ids:
            owner[sid] = primary
    out: dict[int, list[dict[str, Any]]] = {primary: [] for primary in group_ids_by_primary}
    if not all_ids:
        return out
    claims_by_id: dict[int, dict[str, Any]] = {}
    for start in range(0, len(all_ids), 400):
        chunk = all_ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        for r in conn.execute(
            f"""SELECT c.id, c.story_id, c.text, c.importance, c.status, c.confidence
                FROM claims c
                WHERE c.story_id IN ({marks}) AND c.status='supported'
                ORDER BY c.importance DESC, c.id""",
            tuple(chunk),
        ).fetchall():
            primary = owner.get(int(r["story_id"]))
            if primary is None or len(out[primary]) >= 5:
                continue
            if any(x["id"] == int(r["id"]) for x in out[primary]):
                continue
            item = {
                "id": int(r["id"]),
                "text": r["text"],
                "importance": r["importance"],
                "confidence": r["confidence"],
                "evidence": [],
            }
            out[primary].append(item)
            claims_by_id[int(r["id"])] = item
    if claims_by_id:
        ids = list(claims_by_id)
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            for e in conn.execute(
                f"""SELECT claim_id, source_name, source_url, quote
                    FROM evidence
                    WHERE claim_id IN ({marks}) AND quote_ok=1 AND supports=1
                    ORDER BY id""",
                tuple(chunk),
            ).fetchall():
                target = claims_by_id.get(int(e["claim_id"]))
                if target is not None and len(target["evidence"]) < 3:
                    target["evidence"].append({
                        "source_name": e["source_name"] or "",
                        "source_url": e["source_url"] or "",
                        "quote": e["quote"] or "",
                    })
    for primary, claims in out.items():
        out[primary] = [c for c in claims if c["evidence"]]
    return out


def _public_candidate(
    item: dict[str, Any],
    *,
    source_items: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    lineage_ids: list[int],
    mode: str,
) -> dict[str, Any]:
    related = list(dict.fromkeys([*item.get("related_ids", []), *lineage_ids]))
    related = [sid for sid in related if sid != item["id"]]
    d = {k: v for k, v in item.items() if not k.startswith("_")}
    d["related_ids"] = related
    d["merged_story_ids"] = related
    d["source_items"] = source_items[:8]
    d["source_item_count"] = len(source_items)
    d["claims"] = claims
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


def build_candidates(
    *,
    date: str | None = None,
    topic: str | None = None,
    status: str | None = "verified,mostly",
    sort: str | None = "importance",
    limit: int = 50,
    offset: int = 0,
    mode: str = "published",
    now: datetime | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    mode = str(mode or "published").strip().lower()
    if mode not in {"published", "date_review"}:
        raise ValueError("mode must be published or date_review")
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    anchor = dates.parse_day(date, default_previous=True, now=now)
    win = dates.day_window(anchor)
    topic_value = _normalize_topic(topic)
    statuses = _parse_statuses(status)
    status_set = set(statuses)
    sort_key = _normalize_sort(sort)
    conn = db.connect()
    try:
        term_domains = digest._keyword_domains(conn.execute("SELECT term,parent FROM keywords").fetchall())
        main_pool = _load_pool(conn, win, mode, topic_value, term_domains)
        if mode == "published":
            review_pool = _load_pool(conn, win, "date_review", topic_value, term_domains)
        else:
            review_pool = main_pool

        deduped = main_pool["deduped"]
        status_counts_pool = Counter(x["status"] for x in deduped)
        filtered = [x for x in deduped if x["status"] in status_set]
        status_counts_filtered = Counter(x["status"] for x in filtered)
        sorted_items = _sort_candidates(filtered, sort_key)
        total = len(sorted_items)
        page_raw = sorted_items[offset: offset + limit]
        page_ids = [x["id"] for x in page_raw]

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

        public_page: list[dict[str, Any]] = []
        for item in page_raw:
            source_items = []
            source_ids = item.get("item_ids", [])
            for sid in group_ids.get(item["id"], [item["id"]]):
                source_ids = sorted(set(source_ids) | {int(r["id"]) for r in items_map.get(sid, [])})
            for iid in source_ids:
                raw_item = item_flat.get(iid)
                if raw_item:
                    source_items.append(_item_public(raw_item))
            public_page.append(_public_candidate(
                item,
                source_items=source_items,
                claims=claims_map.get(item["id"], []),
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
    finally:
        conn.close()

    diversity = _top12_diversity(sorted_items)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    page_count = len(public_page)
    return {
        "date": win["date"],
        "timezone": "Asia/Shanghai",
        "mode": mode,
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
                "topic: classify complete window with _domain_for before status filtering",
                "dedupe: merge events with identical fingerprint or normalized title, preserve related_ids and item_ids",
                "status: count all statuses, then apply requested status filter",
                "sort: importance or diverse on the complete filtered set with stable id tie-break",
                "paginate: apply offset and limit after full-set sorting",
            ],
            "raw_items_window": raw_items_window,
            "raw_items_topic_pool": len(topic_item_ids),
            "events_in_temporal_window": main_pool["before_topic"],
            "events_after_topic": main_pool["before_topic"] if topic_value is None else len(main_pool["topic_pool"]),
            "events_before_dedupe": len(main_pool["topic_pool"]),
            "events_after_dedupe": len(deduped),
            "events_after_status_filter": total,
            "dedupe_before": len(main_pool["topic_pool"]),
            "dedupe_after": len(deduped),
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
            "query_ms": elapsed_ms,
        },
    }
