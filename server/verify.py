from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from . import cluster, db, ingest, llm

SYSTEM = """你是「inews」的事实核查编辑。你的唯一信息来源是用户提供的 source 列表。
硬性规则：
1. 只能使用 sources 中的内容，不得引入外部知识、推测或补充背景。
2. 每条 evidence.quote 必须从对应 source 的 text/title 中逐字复制一段原文（不改写、不翻译、不拼接）。
3. 只有原文明确支持时 supports 才为 true；含糊、营销措辞、无来源转述都算不支持。
4. 写 3-5 条 claims。多源事件优先写两个以上来源都能覆盖的共同事实；单源官方发布只写该来源能逐字支持的事实。每条 claim 把所有支持它的来源都放进 evidence。
5. 只有单一来源的细节，importance 设为 1；核心事实 importance 设为 3。
6. 不要核查标题、摘要或任务本身；claims 只能来自 sources 中的事实陈述。
7. 若来源不足以下结论，claims 可以少写（至少 2 条），但不要编造；单源官方发布同样至少写 2 条能逐字验证的声明。
8. 冲突要单独列出，双方都要给原文。
9. summary 只写已逐字验证的事实，不要写评论；单源时用“官方称/宣布”限定。中文输出。
 10. 若 sources 中存在一手官方来源（is_primary=true），标题和摘要必须以该官方来源为主，采用官方原始表述，不要以后来的媒体/聚合转述作为标题来源，也不要在摘要中强调“某媒体转述了官方内容”。来源已按权威性排序，优先依据排在前面的官方来源。
 11. 标题只表达一个明确主题，不使用 A 与 B 式并列标题。句子直接陈述事实，少用不仅而且、一方面另一方面、然而、值得注意的是等连接词。除必要技术名称外，少用破折号、引号、括号、箭头、单横杠。
 输出严格 JSON（无 markdown）：
{
 "title": "12-30字中文标题，陈述事实、不标题党",
 "summary": "2-3句事实摘要",
 "category": "模型发布|产品应用|研究论文|开源项目|硬件算力|公司商业|政策监管|政治|经济|文化|观点分析|其他",
 "thread": "一句话事件脉络",
 "tags": ["最多5个"],
 "claims": [
   {"text":"可核查的事实陈述","importance":3,
    "evidence":[{"source":0,"quote":"原文逐字摘录","supports":true,"note":"该来源如何支持"}]}
 ],
 "contradictions": [
   {"text":"来源之间的冲突","evidence":[{"source":0,"quote":"原文","supports":false,"note":"冲突点"}]}
 ]
}"""


def _norm(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", (s or "")).lower()


# Official first-party blogs can verify their own announcement without a
# second outlet. Repositories and papers are excluded: they prove the artifact
# exists, not that a news claim is true.
SOLO_OFFICIAL_KEYS = frozenset({
    "openai",
    "anthropic_news",
    "google_ai",
    "deepmind",
    "kimi_blog",
    "minimax_blog",
    "deepseek_updates",
    "nvidia_blog",
    "aws_ml",
    "huggingface",
    "sustech_news",
    "sustech_math",
})


def quote_grounded(quote: str, text: str) -> bool:
    q, t = _norm(quote), _norm(text)
    if len(q) < 6:
        return False
    if q in t:
        return True
    # Tolerate elisions and quote-mark differences, require 85% of quote in contiguous text.
    q2 = re.sub(r"[“”\"'‘’《》「」『』…·—\-]", "", q)
    t2 = re.sub(r"[“”\"'‘’《》「」『』…·—\-]", "", t)
    return len(q2) >= 6 and q2 in t2


def _has_solo_official(conn, sid: int) -> bool:
    keys = sorted(SOLO_OFFICIAL_KEYS)
    row = conn.execute(
        """SELECT 1 FROM items i JOIN sources s ON s.key=i.source_key
           WHERE i.story_id=? AND s.key IN ({}) LIMIT 1""".format(",".join("?" for _ in keys)),
        (sid, *keys),
    ).fetchone()
    return row is not None


def choose_stories(limit: int) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
        fresh_cutoff = (datetime.now(UTC) - timedelta(hours=6)).isoformat(timespec="seconds")
        official_keys = sorted(SOLO_OFFICIAL_KEYS)
        official_marks = ",".join("?" for _ in official_keys)
        rows = conn.execute(
            f"""SELECT s.*,
                 (SELECT COUNT(*) FROM items i WHERE i.story_id=s.id) n,
                 (SELECT COUNT(*) FROM repo_checks r WHERE r.story_id=s.id) repos
               FROM stories s
               WHERE s.updated_at>=?
                 AND (s.verified_at IS NULL OR s.verified_at<?)
                 AND (
                   s.source_count>=2 OR EXISTS (
                     SELECT 1 FROM items i JOIN sources src ON src.key=i.source_key
                     WHERE i.story_id=s.id AND src.key IN ({official_marks})
                   )
                 )
               ORDER BY CASE WHEN s.verified_at IS NULL THEN 0 ELSE 1 END,
                        s.heat DESC, s.updated_at DESC, s.id ASC
               LIMIT ?""",
            (cutoff, fresh_cutoff, *official_keys, max(240, int(limit) * 12)),
        ).fetchall()
        out = []
        for r in rows:
            verified_at = r["verified_at"]
            fresh = True
            if verified_at:
                try:
                    fresh = datetime.fromisoformat(verified_at) < datetime.now(UTC) - timedelta(hours=6)
                except Exception:
                    fresh = True
            if not fresh:
                continue
            pure_github = conn.execute(
                "SELECT 1 FROM items i WHERE i.story_id=? AND i.source_key='github' LIMIT 1", (r["id"],)
            ).fetchone() is not None and conn.execute(
                """SELECT 1 FROM items i WHERE i.story_id=? AND i.source_key!='github' LIMIT 1""",
                (r["id"],),
            ).fetchone() is None
            if pure_github and (r["source_count"] or 0) < 2:
                continue
            # A solo official post can verify its own announcement. Solo
            # media/repository items still cannot satisfy the cross-source rule, so they are skipped.
            if (r["source_count"] or 0) < 2 and not _has_solo_official(conn, r["id"]):
                continue
            if r["status"] == "unverified" or (r["n"] >= 2 and not verified_at):
                out.append(dict(r))
        out.sort(key=lambda s: (
            0 if not s.get("verified_at") else 1,
            -min(3, s["source_count"] or 0),
            -(s["heat"] or 0),
            s["id"],
        ))
        if not out:
            out = [dict(r) for r in rows if not r["verified_at"] and (r["source_count"] or 0) >= 2]
            out.sort(key=lambda s: (-(s["heat"] or 0), s["id"]))
        return out[:limit]
    finally:
        conn.close()


def _pick_sources(story_id: int, max_n: int = 4) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """SELECT i.*, s.name source_name, s.is_primary src_primary, s.weight
               FROM items i JOIN sources s ON s.key=i.source_key
               WHERE i.story_id=? ORDER BY s.is_primary DESC, s.weight DESC, i.published_at DESC""",
            (story_id,),
        ).fetchall()
        chosen, seen = [], set()
        for r in rows:
            if r["source_key"] in seen:
                continue
            seen.add(r["source_key"])
            chosen.append(dict(r))
            if len(chosen) >= max_n:
                break
        return chosen
    finally:
        conn.close()


async def verify_story(story: dict[str, Any]) -> dict[str, Any]:
    sid = story["id"]
    sources = _pick_sources(sid)
    if not sources:
        return {"ok": False, "reason": "no sources"}
    # Fetch article text for the strongest independent sources.
    for s in sources:
        if len(s.get("content") or "") < 500:
            s["content"] = await ingest.enrich_content(s)
        s["text"] = (s.get("content") or s.get("excerpt") or s.get("title") or "")[:2600]
        if len(s["text"]) < 200:
            s["text"] = (s["text"] + "\n" + (s.get("title") or ""))[:2600]
    sources = [s for s in sources if len(s.get("text") or "") > 40]
    if not sources:
        return {"ok": False, "reason": "no readable content"}

    payload = {
        "story_title": story["title"],
        "sources": [
            {
                "index": i, "name": s["source_name"], "url": s["canonical_url"],
                "title": s["title"], "published_at": s["published_at"],
                "is_primary": bool(s["src_primary"]), "text": s["text"],
            }
            for i, s in enumerate(sources)
        ],
    }
    user = "请核查以下事件，输出 JSON：\n" + json.dumps(payload, ensure_ascii=False, indent=1)
    cost_before = _story_cost(sid)
    result = await llm.chat_json(SYSTEM, user, purpose="verify_story", story_id=sid, max_tokens=6000)

    conn = db.connect()
    try:
        # Replace prior generated claims/evidence for idempotency.
        old = [r["id"] for r in conn.execute("SELECT id FROM claims WHERE story_id=?", (sid,))]
        for cid in old:
            conn.execute("DELETE FROM evidence WHERE claim_id=?", (cid,))
        conn.execute("DELETE FROM claims WHERE story_id=?", (sid,))

        claims = result.get("claims") or []
        contradictions = result.get("contradictions") or []
        all_claims = [c for c in claims if isinstance(c, dict) and c.get("text")]
        for c in contradictions:
            if isinstance(c, dict) and c.get("text"):
                all_claims.append({**c, "importance": 3, "is_conflict": True})
        if not all_claims:
            all_claims = [{"text": story["title"], "importance": 2, "evidence": []}]

        claim_stats: list[dict[str, Any]] = []
        for c in all_claims[:8]:
            importance = int(c.get("importance") or 2)
            status, conf, domains, primary_n = "unsupported", 20, 0, 0
            first_party_n = 0
            detail_ev = []
            seen_domains: set[str] = set()
            contradictory_domains: set[str] = set()
            for ev in (c.get("evidence") or [])[:6]:
                try:
                    idx = int(ev.get("source"))
                    src = sources[idx]
                except Exception:
                    continue
                quote = str(ev.get("quote") or "")[:1200]
                ok = quote_grounded(quote, (src.get("text") or "") + "\n" + (src.get("title") or ""))
                supports = bool(ev.get("supports", True))
                if ok:
                    seen_domains.add(src["source_key"])
                    if src["src_primary"]:
                        primary_n += 1
                    if src["src_primary"] and src["source_key"] in SOLO_OFFICIAL_KEYS:
                        first_party_n += 1
                    if not supports and len(src.get("text") or "") >= 200:
                        contradictory_domains.add(src["source_key"])
                detail_ev.append((src, quote, ok, supports))
            domains = len(seen_domains)
            contradicted = len(contradictory_domains) >= 2
            if contradicted:
                status, conf = "contradicted", 75
            elif domains >= 2:
                status, conf = "supported", 88 if primary_n else 78
            elif domains == 1 and first_party_n >= 1:
                # First-party announcement: the source is authoritative for
                # what it says, even when no second outlet repeats it.
                status, conf = "supported", 82
            elif domains == 1:
                status, conf = "partly", 55
            else:
                status, conf = "unsupported", 25
            cur = conn.execute(
                """INSERT INTO claims(story_id,text,importance,status,confidence,
                   support_count,source_count,note,checked_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (sid, str(c["text"])[:1000], importance, status, conf,
                 sum(1 for e in detail_ev if e[2] and e[3]), domains,
                 str(c.get("note") or "")[:500], db.now()),
            )
            cid = int(cur.lastrowid)
            for src, quote, ok, supports in detail_ev:
                conn.execute(
                    """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,
                       supports,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                    (cid, src["id"], src["canonical_url"], src["source_name"],
                     quote[:1500], int(ok), int(supports), db.now()),
                )
            claim_stats.append({"status": status, "importance": importance, "id": cid})

        verdict = evaluate_story(conn, sid)
        status = verdict["status"]
        confidence = verdict["confidence"]
        wash_risk, wash_detail = cluster.detect_wash(sid)
        if wash_risk == "high":
            confidence = min(confidence, 55)
            if status == "verified":
                status = "mostly"

        title = str(result.get("title") or story["title"])[:200]
        summary = str(result.get("summary") or "")[:800]
        category = str(result.get("category") or "其他")[:20]
        terms = [r["term"] for r in conn.execute("SELECT term FROM keywords WHERE enabled=1")]
        tags = result.get("tags") if isinstance(result.get("tags"), list) else []
        kws = list(dict.fromkeys([*(str(t)[:40] for t in tags[:5]), *cluster.keywords_for(
            title + " " + summary + " " + (story.get("summary") or ""), terms)]))[:8]

        cost_after = _story_cost(sid)
        conn.execute(
            """UPDATE stories SET title=?,summary=?,title_zh='',summary_zh='',translated_at=NULL,
               category=?,status=?,confidence=?,wash_risk=?,
               wash_detail=?,keywords_json=?,verified_at=?,cost_cny=cost_cny+? WHERE id=?""",
            (title, summary, category, status, confidence, wash_risk, wash_detail,
             json.dumps(kws, ensure_ascii=False), db.now(), max(0.0, cost_after - cost_before), sid),
        )
        conn.commit()
        return {"ok": True, "story_id": sid, "status": status, "claims": len(claim_stats),
                "confidence": confidence, "wash": wash_risk, "cost": round(cost_after - cost_before, 5)}
    finally:
        conn.close()


def evaluate_story(conn, sid: int) -> dict[str, Any]:
    """Apply the deterministic verdict to already stored claims/evidence.

    Kept separate from the LLM call so rule changes can be replayed over the
    archive without paying for another verification pass.
    """
    rows = conn.execute(
        "SELECT id,status,importance FROM claims WHERE story_id=? ORDER BY id", (sid,)
    ).fetchall()
    if not rows:
        return {"status": "unverified", "confidence": 12, "domains": 0,
                "grounded": 0, "supported": 0, "ratio": 0.0}

    total_w = sum(c["importance"] for c in rows) or 1
    supported_w = sum(c["importance"] for c in rows if c["status"] == "supported")
    n_supported = sum(1 for c in rows if c["status"] == "supported")
    disputed = any(c["status"] == "contradicted" for c in rows)
    ratio = supported_w / total_w

    grounded_ev = 0
    primary_grounded = 0
    domains: set[str] = set()
    for c in rows:
        ev = conn.execute(
            """SELECT e.quote_ok,e.supports,COALESCE(s.key,e.source_name) domain,s.is_primary
               FROM evidence e
               LEFT JOIN items i ON i.id=e.item_id
               LEFT JOIN sources s ON s.key=i.source_key
               WHERE e.claim_id=? AND e.quote_ok=1""",
            (c["id"],),
        ).fetchall()
        for e in ev:
            if e["domain"]:
                domains.add(e["domain"])
            if e["supports"]:
                grounded_ev += 1
                if e["is_primary"]:
                    primary_grounded += 1

    has_primary = conn.execute(
        """SELECT 1 FROM items i JOIN sources s ON s.key=i.source_key
           WHERE i.story_id=? AND s.is_primary=1 LIMIT 1""",
        (sid,),
    ).fetchone() is not None
    solo_official = len(domains) == 1 and next(iter(domains)) in SOLO_OFFICIAL_KEYS

    if disputed:
        status = "disputed"
    elif n_supported >= 1 and len(domains) >= 2 and has_primary and ratio >= 0.3:
        status = "verified"
    elif n_supported >= 2 and len(domains) >= 3 and ratio >= 0.5:
        status = "verified"
    # Two independent outlets quoting the same fact is enough without a
    # first-party source; requiring three made most corroborated stories stall.
    elif n_supported >= 2 and len(domains) >= 2 and ratio >= 0.5:
        status = "verified"
    # A first-party announcement is authoritative for what the company says.
    elif solo_official and n_supported >= 1 and primary_grounded >= 1 and ratio >= 0.5:
        status = "verified"
    elif n_supported >= 1 and ratio >= 0.2:
        status = "mostly"
    elif len(domains) >= 2 and grounded_ev >= 2:
        status = "mostly"
    else:
        status = "unverified"

    wash_risk, _ = cluster.detect_wash(sid)
    confidence = int(round(45 * ratio + 12 * min(len(domains), 4)
                           + (8 if wash_risk == "low" else 0)
                           - (12 if wash_risk == "high" else 0)))
    confidence = max(5, min(96, confidence))
    if status == "verified":
        confidence = max(confidence, 60)
    elif status == "mostly":
        confidence = max(confidence, 45)
    elif status == "disputed":
        confidence = max(confidence, 35)
    return {"status": status, "confidence": confidence, "domains": len(domains),
            "grounded": grounded_ev, "supported": n_supported, "ratio": ratio}


def promote_verdicts() -> dict[str, int]:
    """Replay stored evidence under the current rules, promoting only upward."""
    conn = db.connect()
    promoted: list[tuple[int, str]] = []
    try:
        rows = conn.execute(
            """SELECT s.id,s.status FROM stories s
               WHERE s.status IN ('mostly','unverified')
                 AND EXISTS (SELECT 1 FROM claims c WHERE c.story_id=s.id)"""
        ).fetchall()
        for r in rows:
            verdict = evaluate_story(conn, r["id"])
            if verdict["status"] != "verified":
                continue
            conn.execute(
                """UPDATE stories SET status='verified',confidence=MAX(confidence,?),
                   verified_at=COALESCE(verified_at,?) WHERE id=?""",
                (verdict["confidence"], db.now(), r["id"]),
            )
            promoted.append((r["id"], r["status"]))
        conn.commit()
        return {"checked": len(rows), "promoted": len(promoted)}
    finally:
        conn.close()


def _story_cost(sid: int) -> float:
    conn = db.connect()
    try:
        r = conn.execute("SELECT COALESCE(SUM(cost_cny),0) c FROM llm_calls WHERE story_id=?", (sid,)).fetchone()
        return float(r["c"])
    finally:
        conn.close()
