from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from . import cluster, db, digest, ingest, llm, provenance, source_registry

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


# Official first-party blogs and release notes can verify their own announcement
# without a second outlet. Bare repositories and papers are excluded: they prove
# the artifact exists, not that a news claim is true.
SOLO_OFFICIAL_KEYS = source_registry.OFFICIAL_SOURCE_KEYS


def quote_grounded(quote: str, text: str) -> bool:
    q, t = _norm(quote), _norm(text)
    if len(q) < 6:
        return False
    if q in t:
        return True
    # Tolerate elisions and quote-mark differences, require 85% of quote in contiguous text.
    q2 = re.sub(r"[“”\"'‘’《》「」『』…]", "", q)
    t2 = re.sub(r"[“”\"'‘’《》「」『』…]", "", t)
    return len(q2) >= 6 and q2 in t2


def _has_solo_official(conn, sid: int) -> bool:
    keys = sorted(SOLO_OFFICIAL_KEYS)
    row = conn.execute(
        """SELECT 1 FROM items i JOIN sources s ON s.key=i.source_key
           WHERE i.story_id=? AND s.key IN ({}) LIMIT 1""".format(",".join("?" for _ in keys)),
        (sid, *keys),
    ).fetchone()
    return row is not None


def _story_source_keys(conn, sid: int) -> set[str]:
    return {
        str(r["source_key"]) for r in conn.execute(
            "SELECT DISTINCT source_key FROM items WHERE story_id=?", (sid,)
        )
    }


def _story_core_ai(row: dict[str, Any]) -> bool:
    title = str(row.get("title_zh") or row.get("title") or "")
    summary = str(row.get("summary_zh") or row.get("summary") or "")
    category = str(row.get("category") or "")
    return digest.assess_relevance(title, summary, [], category, None, "AI")["relevance"] == "core"


def _potential_independent_sources(conn, sid: int) -> int:
    rows = conn.execute(
        """SELECT i.*, s.name source_name, s.is_primary src_primary
           FROM items i LEFT JOIN sources s ON s.key=i.source_key
           WHERE i.story_id=?""",
        (sid,),
    ).fetchall()
    entries = []
    for row in rows:
        item = dict(row)
        prov = provenance.resolve_item_provenance(item)
        entries.append({
            **prov,
            "item_id": item.get("id"),
            "is_primary": bool(item.get("src_primary") or item.get("is_primary")),
        })
    return len(provenance.independent_origins(entries))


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
                 (SELECT COUNT(*) FROM repo_checks r WHERE r.story_id=s.id) repos,
                 CASE WHEN EXISTS (
                     SELECT 1 FROM items i WHERE i.story_id=s.id
                       AND i.source_key IN ('github_blog','github_changelog','huggingface')
                 ) THEN 1 ELSE 0 END priority_first_party
               FROM stories s
               WHERE s.updated_at>=?
                 AND (s.verified_at IS NULL OR s.verified_at<?)
                 AND (
                   s.source_count>=2 OR EXISTS (
                     SELECT 1 FROM items i JOIN sources src ON src.key=i.source_key
                     WHERE i.story_id=s.id AND src.key IN ({official_marks})
                   )
                   OR EXISTS (
                     SELECT 1 FROM items i
                     WHERE i.story_id=s.id AND i.source_key IN ('github_blog','github_changelog')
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
            key_set = _story_source_keys(conn, r["id"])
            github_official_core = bool(key_set & {"github_blog", "github_changelog"}) and _story_core_ai(dict(r))
            solo_official = _has_solo_official(conn, r["id"]) or github_official_core
            # A solo official post can verify its own announcement. Generic
            # GitHub product changelog posts still need AI relevance or a
            # second independent source so verification budget is not spent on
            # billing/security housekeeping.
            if (r["source_count"] or 0) < 2 and not solo_official:
                continue
            if not solo_official and _potential_independent_sources(conn, r["id"]) < 2:
                continue
            if r["status"] == "unverified" or (r["n"] >= 2 and not verified_at):
                item = dict(r)
                item["priority_first_party"] = 1 if (
                    "huggingface" in key_set or github_official_core
                ) else 0
                out.append(item)
        out.sort(key=lambda s: (
            0 if not s.get("verified_at") else 1,
            -min(3, s["source_count"] or 0),
            -(s["heat"] or 0),
            s["id"],
        ))
        priority = [s for s in out if int(s.get("priority_first_party") or 0) == 1]
        if priority:
            priority_ids = {s["id"] for s in priority}
            selected_priority = priority[: min(2, limit)]
            rest = [s for s in out if s["id"] not in priority_ids]
            result = [*selected_priority, *rest[: max(0, limit - len(selected_priority))]]
            if len(result) < limit:
                used = {s["id"] for s in result}
                result.extend(s for s in priority[2:] if s["id"] not in used)
                result = result[:limit]
            return result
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
                "index": i, "name": s["source_name"],
                "url": s["canonical_url"],
                "original_url": provenance.resolve_item_provenance(s).get("original_url") or "",
                "publisher": provenance.resolve_item_provenance(s).get("publisher_key") or "",
                "channel": s["source_key"],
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
        source_prov = {int(s["id"]): provenance.resolve_item_provenance(s) for s in sources}
        for c in all_claims[:8]:
            importance = int(c.get("importance") or 2)
            detail_ev: list[tuple[dict[str, Any], str, bool, bool]] = []
            for ev in (c.get("evidence") or [])[:6]:
                try:
                    idx = int(ev.get("source"))
                    src = sources[idx]
                except Exception:
                    continue
                quote = str(ev.get("quote") or "")[:1200]
                ok = quote_grounded(quote, (src.get("text") or "") + "\n" + (src.get("title") or ""))
                supports = bool(ev.get("supports", True))
                detail_ev.append((src, quote, ok, supports))
            cur = conn.execute(
                """INSERT INTO claims(story_id,text,importance,status,confidence,
                   support_count,source_count,note,checked_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (sid, str(c["text"])[:1000], importance, "unsupported", 20,
                 sum(1 for e in detail_ev if e[2] and e[3]), 0,
                 str(c.get("note") or "")[:500], db.now()),
            )
            cid = int(cur.lastrowid)
            for src, quote, ok, supports in detail_ev:
                prov = source_prov.get(int(src["id"]), {})
                conn.execute(
                    """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,
                       supports,origin_url,publisher,publisher_key,origin_key,channel_key,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cid, src["id"], src["canonical_url"], src["source_name"],
                     quote[:1500], int(ok), int(supports), prov.get("original_url") or "",
                     prov.get("publisher") or "", prov.get("publisher_key") or "",
                     prov.get("origin_key") or "", prov.get("channel_key") or "", db.now()),
                )
            claim_stats.append({"id": cid})
        refreshed_claims = _refresh_claim_verdicts(conn, sid)
        for stat in claim_stats:
            item = next((x for x in refreshed_claims if x["id"] == stat["id"]), None)
            if item:
                stat.update({"status": item["status"], "importance": int(
                    next((r["importance"] for r in conn.execute(
                        "SELECT importance FROM claims WHERE id=?", (stat["id"],)
                    ).fetchall()), 1)
                )})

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
               wash_detail=?,keywords_json=?,verified_at=?,cost_cny=cost_cny+?,
               independent_source_count=?,verification_reason=?,verification_kind=? WHERE id=?""",
            (title, summary, category, status, confidence, wash_risk, wash_detail,
             json.dumps(kws, ensure_ascii=False), db.now(), max(0.0, cost_after - cost_before),
             int(verdict.get("independent_sources") or 0), str(verdict.get("reason") or ""),
             str(verdict.get("verification_kind") or ""), sid),
        )
        conn.commit()
        return {"ok": True, "story_id": sid, "status": status, "claims": len(claim_stats),
                "confidence": confidence, "wash": wash_risk, "cost": round(cost_after - cost_before, 5)}
    finally:
        conn.close()


OFFICIAL_PUBLISHERS = frozenset({
    provenance.SOURCE_PUBLISHER.get(k, k) for k in SOLO_OFFICIAL_KEYS
}) | frozenset(SOLO_OFFICIAL_KEYS)


def _evidence_provenance(conn, claim_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT e.id eid, e.item_id, e.source_url e_source_url, e.source_name e_source_name,
                  e.quote, e.quote_ok, e.supports, e.origin_url e_origin_url,
                  e.publisher e_publisher, e.publisher_key e_publisher_key,
                  e.origin_key e_origin_key, e.channel_key e_channel_key,
                  i.id iid, i.source_key, i.url, i.canonical_url, i.original_url,
                  i.publisher, i.publisher_key, i.origin_key, i.raw, i.author, i.story_id,
                  s.name s_name, s.is_primary s_primary
           FROM evidence e
           LEFT JOIN items i ON i.id=e.item_id
           LEFT JOIN sources s ON s.key=i.source_key
           WHERE e.claim_id=? ORDER BY e.id""",
        (claim_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        item = {
            "source_key": d.get("source_key") or d.get("e_channel_key") or "",
            "url": d.get("url") or "",
            "canonical_url": d.get("canonical_url") or "",
            "original_url": d.get("original_url") or d.get("e_origin_url") or "",
            "publisher": d.get("publisher") or d.get("e_publisher") or d.get("e_source_name") or "",
            "publisher_key": d.get("publisher_key") or d.get("e_publisher_key") or "",
            "origin_key": d.get("origin_key") or d.get("e_origin_key") or "",
            "raw": d.get("raw") or "",
            "author": d.get("author") or "",
            "source_name": d.get("s_name") or d.get("e_source_name") or "",
            "src_primary": d.get("s_primary"),
        }
        prov = provenance.resolve_item_provenance(item)
        original_url = prov.get("original_url") or d.get("e_origin_url") or ""
        publisher_key = prov.get("publisher_key") or d.get("e_publisher_key") or ""
        origin_key = prov.get("origin_key") or d.get("e_origin_key") or ""
        channel_key = prov.get("channel_key") or d.get("e_channel_key") or d.get("source_key") or ""
        source_name = d.get("s_name") or d.get("e_source_name") or channel_key
        is_primary = bool(d.get("s_primary")) or publisher_key in OFFICIAL_PUBLISHERS
        out.append({
            "evidence_id": int(d.get("eid") or 0),
            "item_id": d.get("item_id") or d.get("iid"),
            "story_id": d.get("story_id"),
            "channel_key": channel_key,
            "source_key": d.get("source_key") or channel_key,
            "source_name": source_name,
            "source_url": d.get("e_source_url") or original_url or "",
            "original_url": original_url,
            "publisher": d.get("publisher") or d.get("e_publisher") or source_name,
            "publisher_key": publisher_key,
            "origin_key": origin_key,
            "known": bool(origin_key and publisher_key),
            "is_primary": is_primary,
            "quote": d.get("quote") or "",
            "quote_ok": bool(d.get("quote_ok")),
            "supports": bool(d.get("supports")),
        })
    return out


def _assess_claim_evidence(conn, claim_id: int) -> dict[str, Any]:
    evidence = _evidence_provenance(conn, claim_id)
    supporting = [e for e in evidence if e["quote_ok"] and e["supports"]]
    contradicting = [e for e in evidence if e["quote_ok"] and not e["supports"]]
    independent_support = provenance.independent_origins(supporting)
    independent_contradiction = provenance.independent_origins(contradicting)
    channel_keys = sorted({e["channel_key"] for e in supporting if e["channel_key"]})
    official_support = [
        e for e in independent_support
        if e["is_primary"] and source_registry.evidence_scope(
            str(e.get("channel_key") or ""), "", 1
        ) == "official_announcement"
    ]
    non_official_support = [e for e in independent_support if e not in official_support]
    indep_n = len(independent_support)
    contra_n = len(independent_contradiction)
    claim_row = conn.execute("SELECT text FROM claims WHERE id=?", (claim_id,)).fetchone()
    claim_text = str(claim_row["text"] if claim_row else "")
    scopes = {
        source_registry.evidence_scope(str(e.get("channel_key") or ""), "", int(e.get("is_primary") or 0))
        for e in independent_support
    }
    self_claim = bool(re.search(
        r"(证明|解决|突破|第一|领先|提升|降低|优于|超过|\d+%|\d+\s*倍|"
        r"prove|solves?|outperform|state-of-the-art|breakthrough|faster|\b\d+x\b)",
        claim_text, re.I,
    )) and not re.search(r"(发布|开源|公开|available|release|publish|open.?source)", claim_text, re.I)
    self_claimed_artifact = bool(independent_support) and scopes.issubset({"preprint", "repository"})
    conflict = contra_n >= 1 and indep_n >= 1
    if contra_n >= 2:
        status, confidence = "contradicted", 75
        reason = f"contradicted: {contra_n} independent origins explicitly dispute this claim"
    elif indep_n >= 2:
        status, confidence = "supported", 88 if official_support else 78
        reason = f"supported: {indep_n} independent supporting origins"
    elif indep_n == 1 and official_support and self_claimed_artifact and self_claim:
        status, confidence = "partly", 52
        reason = "partly: author or repository self-claim about results/performance requires independent verification"
    elif indep_n == 1 and official_support:
        status, confidence = "supported", 82
        reason = "supported: single first-party official statement; official self-report"
    elif indep_n == 1:
        status, confidence = "partly", 55
        reason = "partly: only one independent origin supports this claim"
    else:
        status, confidence = "unsupported", 25
        if supporting:
            reason = "unsupported: supporting evidence shares origin or publisher, or provenance unknown"
        elif contradicting:
            reason = "unsupported: only contradicting or non-supporting quotes"
        else:
            reason = "unsupported: no quote-grounded supporting evidence"
    return {
        "status": status,
        "confidence": confidence,
        "support_count": len(supporting),
        "source_count": len(channel_keys),
        "independent_support_count": indep_n,
        "contradiction_count": contra_n,
        "support_origins": independent_support,
        "official_count": len(official_support),
        "non_official_count": len(non_official_support),
        "official_only": bool(official_support and not non_official_support),
        "conflict": conflict,
        "reason": reason + ("; direct conflicting evidence requires review" if conflict else ""),
    }


def _refresh_claim_verdicts(conn, sid: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id,status,importance FROM claims WHERE story_id=? ORDER BY id", (sid,)
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        assessment = _assess_claim_evidence(conn, int(row["id"]))
        conn.execute(
            """UPDATE claims SET status=?,confidence=?,support_count=?,source_count=?,
               independent_support_count=?,support_origins_json=?,contradiction_count=?,
               reason=? WHERE id=?""",
            (assessment["status"], assessment["confidence"], assessment["support_count"],
             assessment["source_count"], assessment["independent_support_count"],
             json.dumps(assessment["support_origins"], ensure_ascii=False),
             assessment["contradiction_count"], assessment["reason"], int(row["id"])),
        )
        out.append({"id": int(row["id"]), "importance": int(row["importance"]), **assessment})
    return out


def evaluate_story(conn, sid: int) -> dict[str, Any]:
    """Apply the deterministic evidence rule consistently across all callers."""
    rows = conn.execute(
        "SELECT id,status,importance FROM claims WHERE story_id=? ORDER BY id", (sid,)
    ).fetchall()
    if not rows:
        return {"status": "unverified", "confidence": 12, "domains": 0,
                "grounded": 0, "supported": 0, "ratio": 0.0,
                "independent_sources": 0, "reason": "no_claims",
                "verification_kind": "", "claims": []}
    assessments = [
        {"id": int(c["id"]), "importance": int(c["importance"]),
         **_assess_claim_evidence(conn, int(c["id"]))}
        for c in rows
    ]
    total_w = sum(c["importance"] for c in assessments) or 1
    supported_rows = [c for c in assessments if c["status"] == "supported"]
    supported_w = sum(c["importance"] for c in supported_rows)
    n_supported = len(supported_rows)
    partly_rows = [c for c in assessments if c["status"] == "partly"]
    qualified_w = supported_w + sum(c["importance"] for c in partly_rows)
    qualified_ratio = qualified_w / total_w
    disputed = any(c["status"] == "contradicted" or c.get("conflict") for c in assessments)
    ratio = supported_w / total_w
    qualified_rows = [*supported_rows, *partly_rows]
    max_independent = max((c["independent_support_count"] for c in assessments), default=0)
    grounded_ev = sum(c["support_count"] for c in assessments)
    supporting_channels = {
        str(origin.get("channel_key") or "")
        for c in assessments for origin in c["support_origins"]
        if origin.get("channel_key")
    }
    any_official = any(c["official_count"] >= 1 for c in qualified_rows)
    any_non_official = any(c["non_official_count"] >= 1 for c in qualified_rows)
    solo_official = bool(any_official and max_independent <= 1 and not any_non_official)

    if disputed:
        status = "disputed"
        kind = "conflict"
    elif n_supported >= 1 and max_independent >= 2 and ratio >= 0.3:
        status = "verified"
        kind = "independent_verification"
    elif solo_official and n_supported >= 1 and ratio >= 0.5:
        status = "verified"
        kind = "official_self_report"
    elif n_supported >= 1 and ratio >= 0.2:
        status = "mostly"
        kind = "single_origin"
    elif partly_rows and qualified_ratio >= 0.2:
        status = "mostly"
        kind = "single_origin"
    elif len(supporting_channels) >= 2 and grounded_ev >= 2:
        status = "mostly"
        kind = "single_origin"
    else:
        status = "unverified"
        kind = ""

    wash_risk, _ = cluster.detect_wash(sid)
    confidence = int(round(45 * ratio + 12 * min(max_independent, 4)
                           + (8 if wash_risk == "low" else 0)
                           - (12 if wash_risk == "high" else 0)))
    confidence = max(5, min(96, confidence))
    if status == "verified":
        confidence = max(confidence, 60)
    elif status == "mostly":
        confidence = max(confidence, 45)
    elif status == "disputed":
        confidence = max(confidence, 35)
    reason = (
        f"{status}: supported={n_supported}/{len(assessments)}, "
        f"max_independent={max_independent}, ratio={ratio:.2f}, kind={kind or 'none'}"
    )
    return {
        "status": status,
        "confidence": confidence,
        "domains": len(supporting_channels),
        "grounded": grounded_ev,
        "supported": n_supported,
        "ratio": round(ratio, 4),
        "independent_sources": max_independent,
        "reason": reason,
        "verification_kind": kind,
        "claims": assessments,
    }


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
                   verified_at=COALESCE(verified_at,?), independent_source_count=?,
                   verification_reason=?, verification_kind=? WHERE id=?""",
                (verdict["confidence"], db.now(), verdict["independent_sources"],
                 verdict["reason"], verdict["verification_kind"], r["id"]),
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
