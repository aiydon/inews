from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from . import dates, db

CN_STOP = set("的了和是在与及或对将已未从为被把向于这那个们我你他她它之中也就都而以及其对于通过一个我们他们可以")
EN_STOP = set(
    "the a an and or of to in for on with from by is are was were be been this that these those "
    "it its as at we you they he she his her their our new says said how why what who will can "
    "could should would about into after before over under more than just not".split()
)


def tokens(text: str) -> Counter[str]:
    t = (text or "").lower()
    out: Counter[str] = Counter()
    for w in re.findall(r"[a-z][a-z0-9.+-]{1,24}", t):
        if w not in EN_STOP and len(w) > 1:
            out[w] += 1.4
    for run in re.findall(r"[\u4e00-\u9fff]+", t):
        if len(run) == 1:
            continue
        for i in range(len(run) - 1):
            bg = run[i : i + 2]
            if bg[0] in CN_STOP and bg[1] in CN_STOP:
                continue
            out[bg] += 1.0
        for term in ("人工智能", "大模型", "智能体", "多模态", "英伟达", "开源", "推理", "算力"):
            if term in run:
                out[term] += 2.0
    for num in re.findall(r"\d+(?:\.\d+)?[%亿万亿]?", t):
        if len(num) > 1:
            out[num] += 2.5
    return out


def jaccard(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    inter = sum(min(v, b[k]) for k, v in a.items() if k in b)
    union = sum(a.values()) + sum(b.values()) - inter
    return inter / union if union else 0.0


def containment(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    inter = sum(min(v, b[k]) for k, v in a.items() if k in b)
    return inter / min(sum(a.values()), sum(b.values()))


ENT_STOP = {"AI", "AGI", "HN", "Show", "Ask", "GitHub", "The", "New", "How", "Why", "What"}


def entities(text: str) -> set[str]:
    ents = set()
    for w in re.findall(r"[A-Z][A-Za-z0-9.+-]{2,}", text or ""):
        if w in ENT_STOP:
            continue
        low = w.lower()
        ents.add(low)
        if "-" in low:
            for part in low.split("-"):
                if len(part) >= 2:
                    ents.add(part)
    for w in re.findall(r"\b\d+(?:\.\d+)?\b", text or ""):
        if len(w) > 1:
            ents.add(w)
    return ents


def event_sim(a: str, b: str) -> tuple[float, int]:
    base = jaccard(tokens(a), tokens(b))
    shared = entities(a) & entities(b)
    return base + min(0.2, 0.05 * len(shared)), len(shared)


def sim(a: str, b: str) -> float:
    return jaccard(tokens(a), tokens(b))


def _term_hit(text: str, term: str) -> bool:
    if term.isascii():
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", text, re.I) is not None
    return term.lower() in text.lower()


def keywords_for(text: str, terms: list[str]) -> list[str]:
    return [t for t in terms if _term_hit(text or "", t)][:8]


def _valid_published(value: Any) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return ""
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    return text


def story_heat(source_count: int, item_count: int, latest: str, primary: bool) -> float:
    try:
        age_h = (datetime.now(UTC) - datetime.fromisoformat(latest.replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception:
        age_h = 24
    recency = math.exp(-max(age_h, 0) / 30)
    return round(10 * recency + 3 * min(source_count, 4) + 0.8 * math.log1p(item_count) + (4 if primary else 0), 2)


def run_clustering() -> dict[str, int]:
    conn = db.connect()
    stats = {"new_stories": 0, "linked": 0}
    try:
        cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
        rows = conn.execute(
            """SELECT * FROM items
               WHERE story_id IS NULL
                 AND COALESCE(NULLIF(published_at,''), fetched_at)>=?
               ORDER BY COALESCE(NULLIF(published_at,''), fetched_at) DESC LIMIT 600""",
            (cutoff,),
        ).fetchall()
        stories = conn.execute(
            """SELECT s.*, (SELECT source_key FROM items i WHERE i.story_id=s.id LIMIT 1) AS source_key
               FROM stories s WHERE s.updated_at>=? ORDER BY s.updated_at DESC LIMIT 400""",
            (cutoff,),
        ).fetchall()
        terms = [r["term"] for r in conn.execute("SELECT term FROM keywords WHERE enabled=1")]
        source_topics = {
            r["key"]: r["topic"]
            for r in conn.execute("SELECT key,topic FROM sources")
            if (r["topic"] or "") in db.ROOT_TERMS and r["topic"] != "AI"
        }
        index: list[dict[str, Any]] = []
        for s in stories:
            toks = tokens(s["title"] + " " + (s["summary"] or ""))
            index.append({"row": s, "tokens": toks})
        for it in rows:
            item_dict = dict(it)
            inferred = dates.infer_item_date(item_dict)
            published = inferred["effective_published_at"]
            discovered = str(it["fetched_at"] or db.now())
            title = it["title"]
            toks = tokens(title)
            best: dict[str, Any] | None = None
            best_score = 0.0
            best_shared = 0
            for cand in index:
                if it["source_key"] == "github" and cand["row"]["source_key"] == "github":
                    continue
                score, shared = event_sim(title, cand["row"]["title"])
                if score > best_score:
                    best_score, best_shared, best = score, shared, cand
            matched = best is not None and (best_score >= 0.45 or (best_score >= 0.3 and best_shared >= 2))
            if matched:
                sid = best["row"]["id"]
                conn.execute("UPDATE items SET story_id=? WHERE id=?", (sid, it["id"]))
                stats["linked"] += 1
                conn.execute(
                    """UPDATE stories SET item_count=(SELECT COUNT(*) FROM items WHERE story_id=?),
                       source_count=(SELECT COUNT(DISTINCT source_key) FROM items WHERE story_id=?),
                       updated_at=?,
                       first_seen=CASE
                         WHEN COALESCE(first_seen,'')='' OR first_seen>? THEN ?
                         ELSE first_seen END
                       WHERE id=?""",
                    (sid, sid, db.now(), discovered, discovered, sid),
                )
            else:
                now = db.now()
                kws = keywords_for(title, terms)
                topic = source_topics.get(it["source_key"])
                if topic:
                    kws = [topic] + [k for k in kws if k != topic]
                cat = ("开源项目" if it["source_key"] == "github" else
                       "研究论文" if it["source_key"].startswith("arxiv") else
                       source_topics.get(it["source_key"], "其他"))
                cur = conn.execute(
                    """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,
                       item_count,primary_url,keywords_json,fingerprint,first_seen,
                       first_published_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (title, it["excerpt"] or "", cat, "unverified", 20, 0, 1, 1,
                     it["canonical_url"], json.dumps(kws, ensure_ascii=False),
                     it["fingerprint"], discovered, published, now),
                )
                sid = int(cur.lastrowid)
                conn.execute("UPDATE items SET story_id=? WHERE id=?", (sid, it["id"]))
                index.append({"row": {"id": sid, "title": title, "summary": it["excerpt"] or "",
                                      "source_key": it["source_key"]},
                              "tokens": toks})
                stats["new_stories"] += 1
        # refresh counters and heat
        for s in conn.execute(
            "SELECT id, first_seen, first_published_at FROM stories WHERE updated_at>=?", (cutoff,)
        ).fetchall():
            sid = s["id"]
            items = conn.execute(
                """SELECT source_key, published_at, fetched_at, is_primary,
                          date_status, date_source, source_updated_at
                   FROM items WHERE story_id=?""",
                (sid,),
            ).fetchall()
            if not items:
                continue
            infos = [dates.infer_item_date(dict(row)) for row in items]
            reliable_dates = sorted(
                i["effective_published_at"] for i in infos if i["effective_published_at"]
            )
            fetched_dates = sorted(i["fetched_at"] for i in infos if i.get("fetched_at"))
            latest = reliable_dates[-1] if reliable_dates else (fetched_dates[-1] if fetched_dates else "")
            earliest = reliable_dates[0] if reliable_dates else ""
            n = len(items)
            sc = len({row["source_key"] for row in items})
            is_prim = any(row["is_primary"] for row in items)
            heat = story_heat(sc, n, latest or s["first_seen"], bool(is_prim))
            first_seen = fetched_dates[0] if fetched_dates else s["first_seen"]
            conn.execute(
                """UPDATE stories SET item_count=?,source_count=?,heat=?,
                   first_seen=?,first_published_at=? WHERE id=?""",
                (n, sc, heat, first_seen, earliest, sid),
            )
            if is_prim:
                conn.execute(
                    """UPDATE stories SET wash_risk='low',
                       wash_detail='含一手官方来源，不判定为洗稿'
                       WHERE id=? AND wash_risk IN ('medium','high')""",
                    (sid,),
                )
        conn.commit()
    finally:
        conn.close()
    return stats


def shingles(text: str, n: int = 5, cap: int = 800) -> set[str]:
    t = re.sub(r"\s+", "", (text or "").lower())
    if len(t) < n:
        return set()
    step = max(1, (len(t) - n) // cap)
    return {hashlib.md5(t[i : i + n].encode()).hexdigest()[:10] for i in range(0, len(t) - n + 1, step)}


def _parse_dt(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _story_priority(row: Any) -> tuple[int, int, int, int]:
    rank = {"verified": 0, "mostly": 1, "disputed": 2, "unverified": 3}.get(
        str(row["status"] or ""), 4
    )
    return (rank, -(int(row["source_count"] or 0)), -(int(row["item_count"] or 0)), int(row["id"]))


def merge_similar_stories() -> dict[str, int]:
    """Merge recent stories describing the same event, including cross-status duplicates."""
    conn = db.connect()
    merged = 0
    try:
        from . import event_dedupe

        cutoff = (datetime.now(UTC) - timedelta(days=4)).isoformat(timespec="seconds")
        for _ in range(4):
            rows = conn.execute(
                "SELECT * FROM stories WHERE updated_at>=? ORDER BY source_count DESC, heat DESC LIMIT 300",
                (cutoff,),
            ).fetchall()
            texts: dict[int, str] = {}
            seen_at: dict[int, datetime] = {}
            for row in rows:
                sid = int(row["id"])
                item_titles = [
                    str(x["title"] or "")
                    for x in conn.execute(
                        "SELECT title FROM items WHERE story_id=? ORDER BY id LIMIT 16", (sid,)
                    ).fetchall()
                ]
                texts[sid] = " ".join([str(row["title"] or ""), *item_titles])
                seen_at[sid] = (
                    _parse_dt(row["first_seen"])
                    or _parse_dt(row["first_published_at"])
                    or datetime.now(UTC)
                )
            dead: set[int] = set()
            for i, a in enumerate(rows):
                aid = int(a["id"])
                if aid in dead:
                    continue
                for b in rows[i + 1:]:
                    bid = int(b["id"])
                    if bid in dead:
                        continue
                    title_score, title_shared = event_sim(a["title"], b["title"])
                    same_status = str(a["status"]) == str(b["status"])
                    old_ok = same_status and (
                        title_score >= 0.5
                        or (title_score >= 0.12 and title_shared >= 3)
                        or (title_score >= 0.24 and title_shared >= 2)
                    )
                    rare_a = set(event_dedupe.rare_terms(texts[aid]))
                    rare_b = set(event_dedupe.rare_terms(texts[bid]))
                    time_ok = abs((seen_at[aid] - seen_at[bid]).total_seconds()) <= 72 * 3600
                    # A distinctive numbered entity (e.g. EIM1) shared across story/item titles,
                    # plus a genuinely similar headline within 24h, identifies cross-status duplicates.
                    specific_shared = {
                        t for t in (rare_a & rare_b) if any(ch.isdigit() for ch in t)
                    }
                    title_jac = jaccard(tokens(a["title"]), tokens(b["title"]))
                    entity_ok = (
                        bool(specific_shared)
                        and time_ok
                        and title_score >= 0.2
                        and title_jac >= 0.12
                    )
                    if not (old_ok or entity_ok):
                        continue
                    src_a = conn.execute(
                        "SELECT DISTINCT source_key FROM items WHERE story_id=?", (aid,)
                    ).fetchall()
                    src_b = conn.execute(
                        "SELECT DISTINCT source_key FROM items WHERE story_id=?", (bid,)
                    ).fetchall()
                    if len({r["source_key"] for r in src_a} | {r["source_key"] for r in src_b}) < 2:
                        continue
                    target, other = (a, b) if _story_priority(a) <= _story_priority(b) else (b, a)
                    tid, oid = int(target["id"]), int(other["id"])
                    conn.execute("UPDATE items SET story_id=? WHERE story_id=?", (tid, oid))
                    for c in conn.execute("SELECT id FROM claims WHERE story_id=?", (oid,)).fetchall():
                        conn.execute("DELETE FROM evidence WHERE claim_id=?", (c["id"],))
                    conn.execute("DELETE FROM claims WHERE story_id=?", (oid,))
                    conn.execute("DELETE FROM repo_checks WHERE story_id=?", (oid,))
                    conn.execute("DELETE FROM stories WHERE id=?", (oid,))
                    conn.execute(
                        "INSERT OR IGNORE INTO story_merges(target_story_id,merged_story_id,reason,merged_at) VALUES(?,?,?,?)",
                        (tid, oid, "similar_title" if old_ok else "same_event_entity", db.now()),
                    )
                    reliable_sql = dates.reliable_date_sql("i")
                    target_seen = _parse_dt(target["first_seen"])
                    other_seen = _parse_dt(other["first_seen"])
                    first_seen = min(
                        [x for x in (target_seen, other_seen) if x is not None] or [datetime.now(UTC)]
                    ).isoformat(timespec="seconds")
                    conn.execute(
                        f"""UPDATE stories SET item_count=(SELECT COUNT(*) FROM items WHERE story_id=?),
                           source_count=(SELECT COUNT(DISTINCT source_key) FROM items WHERE story_id=?),
                           first_seen=?, updated_at=?,
                           first_published_at=COALESCE(
                             (SELECT MIN({reliable_sql}) FROM items i WHERE i.story_id=?), '')
                           WHERE id=?""",
                        (tid, tid, first_seen, db.now(), tid, tid),
                    )
                    texts[tid] = f"{texts[aid]} {texts[bid]}"
                    seen_at[tid] = min(seen_at[aid], seen_at[bid])
                    dead.add(oid)
                    merged += 1
                    if oid == aid:
                        break
            conn.commit()
            if not dead:
                break
    finally:
        conn.close()
    return {"merged": merged}

def _merge_ids(conn, ids: list[int]) -> int:
    stories = [conn.execute("SELECT * FROM stories WHERE id=?", (i,)).fetchone() for i in ids]
    stories = [s for s in stories if s]
    if len(stories) < 2:
        return 0
    if len({str(s["status"]) for s in stories}) > 1:
        return 0
    source_keys = {r["source_key"] for r in conn.execute(
        f"SELECT DISTINCT source_key FROM items WHERE story_id IN ({','.join('?' for _ in stories)})",
        tuple(s["id"] for s in stories))}
    if len(source_keys) < 2:
        return 0
    target = stories[0]
    for c in conn.execute("SELECT id FROM claims WHERE story_id=?", (target["id"],)).fetchall():
        conn.execute("DELETE FROM evidence WHERE claim_id=?", (c["id"],))
    conn.execute("DELETE FROM claims WHERE story_id=?", (target["id"],))
    conn.execute("DELETE FROM repo_checks WHERE story_id=?", (target["id"],))
    merged = 0
    for other in stories[1:]:
        conn.execute(
            "INSERT OR IGNORE INTO story_merges(target_story_id,merged_story_id,reason,merged_at) VALUES(?,?,?,?)",
            (target["id"], other["id"], "llm_merge", db.now()),
        )
        conn.execute("UPDATE items SET story_id=? WHERE story_id=?", (target["id"], other["id"]))
        for c in conn.execute("SELECT id FROM claims WHERE story_id=?", (other["id"],)).fetchall():
            conn.execute("DELETE FROM evidence WHERE claim_id=?", (c["id"],))
        conn.execute("DELETE FROM claims WHERE story_id=?", (other["id"],))
        conn.execute("DELETE FROM repo_checks WHERE story_id=?", (other["id"],))
        conn.execute("DELETE FROM stories WHERE id=?", (other["id"],))
        merged += 1
    reliable_sql = dates.reliable_date_sql("i")
    conn.execute(
        f"""UPDATE stories SET item_count=(SELECT COUNT(*) FROM items WHERE story_id=?),
           source_count=(SELECT COUNT(DISTINCT source_key) FROM items WHERE story_id=?),
           status='unverified',confidence=12,verified_at=NULL,wash_risk='unknown',
           wash_detail='',updated_at=?,
           first_published_at=COALESCE(
             (SELECT MIN({reliable_sql}) FROM items i WHERE i.story_id=?), '')
           WHERE id=?""",
        (target["id"], target["id"], db.now(), target["id"], target["id"]),
    )
    conn.commit()
    return merged


async def merge_with_llm() -> dict[str, int]:
    """Second pass: let the model group leftover singleton headlines describing the same event."""
    from . import llm

    conn = db.connect()
    try:
        cutoff = (datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds")
        rows = conn.execute(
            """SELECT s.id,s.title,s.summary,s.heat,
                 (SELECT source_key FROM items i WHERE i.story_id=s.id LIMIT 1) source_key
                FROM stories s
                WHERE s.source_count=1 AND s.updated_at>=? AND s.status='unverified'
                  AND (COALESCE(s.merge_checked_at,'')='' OR s.updated_at > s.merge_checked_at)
                  AND (SELECT source_key FROM items i WHERE i.story_id=s.id LIMIT 1) NOT IN ('github','arxiv')
                ORDER BY s.heat DESC LIMIT 180""",
            (cutoff,),
        ).fetchall()
        entries = [{"id": r["id"], "title": r["title"], "source": r["source_key"],
                    "summary": (r["summary"] or "")[:120]} for r in rows]
    finally:
        conn.close()
    if len(entries) < 2:
        return {"merged": 0, "groups": 0}

    system = """你是新闻编辑。任务：找出明确在报道同一具体事件的标题。
严格规则：
- 只有同一事件（同一次发布/同一份报告/同一项调查）才能合并；
- 同一事件的中英文报道必须合并，不要因为语言不同而拆开；
- 同一公司、同一主题、同一模型的不同消息，不要合并；
- 不确定就不要合并；
- 每个组至少 2 条且来自不同来源。
输出严格 JSON：{"groups":[{"ids":[1,2],"reason":"一句话"}]}，没有则 {"groups":[]}"""
    groups: list[dict[str, Any]] = []
    checked_ids: set[int] = set()
    batch_size = 60
    for start in range(0, len(entries), batch_size):
        chunk = entries[start:start + batch_size]
        try:
            result = await llm.chat_json(
                system, json.dumps({"entries": chunk}, ensure_ascii=False),
                purpose="cluster_merge", max_tokens=6000)
        except Exception as e:
            print(f"[merge] batch {start // batch_size + 1} failed: {str(e)[:120]}", flush=True)
            continue
        if isinstance(result.get("groups"), list):
            groups.extend(result["groups"])
            checked_ids.update(int(e["id"]) for e in chunk)
    print(f"[merge] candidates={len(entries)} batches={(len(entries) + batch_size - 1) // batch_size} groups={len(groups)}", flush=True)
    valid_ids = {e["id"] for e in entries}
    merged = 0
    for g in groups[:20]:
        ids = [int(i) for i in (g.get("ids") or []) if str(i).isdigit() and int(i) in valid_ids]
        if len(ids) < 2:
            continue
        conn = db.connect()
        try:
            merged += _merge_ids(conn, ids)
        finally:
            conn.close()

    # Pair-focused pass: catches cross-language duplicates the grouping prompt misses.
    conn = db.connect()
    try:
        valid_alive = {r["id"] for r in conn.execute(
            f"SELECT id FROM stories WHERE id IN ({','.join('?' for _ in entries)})",
            tuple(e["id"] for e in entries))}
    finally:
        conn.close()
    entries = [e for e in entries if e["id"] in valid_alive]
    pairs = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            a, b = entries[i], entries[j]
            if a["source"] == b["source"]:
                continue
            score, shared = event_sim(a["title"], b["title"])
            if shared < 2 or score >= 0.45:
                continue
            cross = (bool(re.search(r"[\u4e00-\u9fff]", a["title"])) !=
                     bool(re.search(r"[\u4e00-\u9fff]", b["title"])))
            pairs.append((cross, shared, score, a, b))
    pairs.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    pairs = pairs[:24]
    if not pairs:
        _mark_merge_checked(checked_ids)
        return {"merged": merged, "groups": len(groups)}
    payload = [{"a": p[3]["id"], "b": p[4]["id"], "title_a": p[3]["title"],
                "title_b": p[4]["title"], "summary_a": p[3]["summary"],
                "summary_b": p[4]["summary"]} for p in pairs]
    try:
        decisions = await llm.chat_json(
            """判断每一对标题是否报道同一具体事件。中英文报道同一事件也算同一事件。
只输出 JSON：{"same":[{"a":1,"b":2,"reason":"一句话"}]}，不是同一事件则不要列出。""",
            json.dumps({"pairs": payload}, ensure_ascii=False),
            purpose="pair_merge", max_tokens=4000)
    except Exception as e:
        print(f"[merge] pair pass failed: {str(e)[:120]}", flush=True)
        _mark_merge_checked(checked_ids)
        return {"merged": merged, "groups": len(groups)}
    same = decisions.get("same") if isinstance(decisions.get("same"), list) else []
    pair_merged = 0
    conn = db.connect()
    try:
        for d in same[:24]:
            try:
                ids = [int(d["a"]), int(d["b"])]
            except Exception:
                continue
            pair_merged += _merge_ids(conn, ids)
    finally:
        conn.close()
    print(f"[merge] pairs={len(pairs)} same={len(same)} pair_merged={pair_merged}", flush=True)
    _mark_merge_checked(checked_ids)
    return {"merged": merged + pair_merged, "groups": len(groups), "pairs": len(pairs)}


def _mark_merge_checked(ids: set[int]) -> None:
    if not ids:
        return
    conn = db.connect()
    try:
        now = db.now()
        conn.executemany(
            "UPDATE stories SET merge_checked_at=? WHERE id=?",
            [(now, int(sid)) for sid in ids],
        )
        conn.commit()
    finally:
        conn.close()


def detect_wash(story_id: int) -> tuple[str, str]:
    conn = db.connect()
    try:
        has_primary = conn.execute(
            """SELECT 1 FROM items i JOIN sources s ON s.key=i.source_key
               WHERE i.story_id=? AND s.is_primary=1 LIMIT 1""",
            (story_id,),
        ).fetchone()
        if has_primary:
            return "low", "含一手官方来源，不判定为洗稿"
        rows = conn.execute(
            "SELECT i.id,i.source_key,i.title,COALESCE(NULLIF(i.content,''),i.excerpt) content,s.name "
            "FROM items i JOIN sources s ON s.key=i.source_key "
            "WHERE i.story_id=? AND LENGTH(COALESCE(NULLIF(i.content,''),i.excerpt))>150 "
            "ORDER BY s.is_primary DESC, s.weight DESC LIMIT 8", (story_id,)
        ).fetchall()
        if len(rows) < 2:
            return "unknown", "可用全文不足，无法做跨源洗稿比对"
        sets = [(r, shingles(r["content"])) for r in rows]
        worst = 0.0
        pair = ("", "")
        for i in range(len(sets)):
            for j in range(i + 1, len(sets)):
                a, b = sets[i][1], sets[j][1]
                if not a or not b:
                    continue
                overlap = len(a & b) / max(1, min(len(a), len(b)))
                if overlap > worst:
                    worst, pair = overlap, (sets[i][0]["name"], sets[j][0]["name"])
        if worst >= 0.55:
            return "high", f"{pair[0]} 与 {pair[1]} 正文重合 {worst:.0%}，存在转载/洗稿迹象"
        if worst >= 0.3:
            return "medium", f"{pair[0]} 与 {pair[1]} 正文重合 {worst:.0%}，需人工留意"
        return "low", f"跨源正文最高重合 {worst:.0%}，各源独立表述"
    finally:
        conn.close()
