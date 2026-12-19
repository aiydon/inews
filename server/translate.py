from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from . import config, db, llm

_CJK = re.compile(r"[\u3400-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
BATCH_SIZE = 10
SUMMARY_CAP = 800

SYSTEM = """你是「inews」的新闻翻译编辑。把用户提供的 title / summary 翻译成简体中文。
要求：
1. 只翻译提供的字段，不添加解释、评论、新事实或背景。
2. 保留数字、日期、专有名词、模型名、公司名；必要时可保留英文原名。
3. 标题简洁自然、不标题党；摘要保持事实语气。
4. 标题只表达一个明确主题，不使用 A 与 B 式并列标题。句子直接陈述事实，少用不仅而且、一方面另一方面、然而、值得注意的是等连接词。除必要技术名称外，少用破折号、引号、括号、箭头、单横杠。
5. 严格输出 JSON：{"items":[{"id":原id,"title":"中文标题","summary":"中文摘要"}]}
只输出输入中实际出现的字段；没有提供的字段不要输出。"""


def _clean(text: str | None) -> str:
    s = (text or "").strip()
    return "" if s.lower() in {"null", "none", "undefined"} else s


def needs_chinese(text: str | None) -> bool:
    text = _clean(text)
    if not text:
        return False
    cjk = len(_CJK.findall(text))
    latin = len(_LATIN.findall(text))
    if cjk >= 4 or latin < 4:
        return False
    return cjk * 2 < latin


def _pending(limit: int) -> tuple[list[dict[str, Any]], int, int]:
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            """SELECT id,title,summary,title_zh,summary_zh
               FROM stories
               WHERE translated_at IS NULL
                 AND (status IN ('verified','mostly','disputed') OR category='开源项目')
               ORDER BY COALESCE(NULLIF(first_published_at,''), first_seen) DESC"""
        ).fetchall()]
        now = db.now()
        todo: list[dict[str, Any]] = []
        chinese = 0
        for r in rows:
            r["summary"] = _clean(r["summary"])
            need_title = needs_chinese(r["title"])
            need_summary = needs_chinese(r["summary"])
            if not need_title and not need_summary:
                conn.execute(
                    """UPDATE stories SET summary=?, title_zh=COALESCE(NULLIF(title_zh,''), title),
                       summary_zh=CASE WHEN COALESCE(summary_zh,'')='' THEN ? ELSE summary_zh END,
                       translated_at=? WHERE id=?""",
                    (r["summary"], r["summary"], now, r["id"]),
                )
                chinese += 1
            else:
                todo.append({**r, "need_title": need_title, "need_summary": need_summary})
        conn.commit()
        return (todo[:limit] if limit > 0 else todo), chinese, len(todo)
    finally:
        conn.close()


async def _translate_chunk(rows: list[dict[str, Any]]) -> int:
    entries = []
    for r in rows:
        entry: dict[str, Any] = {"id": r["id"]}
        if r["need_title"]:
            entry["title"] = r["title"][:400]
        if r["need_summary"] and r["summary"]:
            entry["summary"] = r["summary"][:SUMMARY_CAP]
        entries.append(entry)
    if not entries:
        return 0
    user = "请翻译以下条目：\n" + json.dumps({"items": entries}, ensure_ascii=False)
    result = await llm.chat_json(
        SYSTEM, user, purpose="translate_story", max_tokens=6000,
        temperature=0.05,
    )
    raw_items = result.get("items") if isinstance(result.get("items"), list) else []
    by_id: dict[int, dict[str, Any]] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            by_id[int(item.get("id"))] = item
        except Exception:
            continue
    now = db.now()
    conn = db.connect()
    updated = 0
    try:
        for r in rows:
            item = by_id.get(int(r["id"]))
            if not item:
                continue
            if r["need_title"] and not str(item.get("title") or "").strip():
                continue
            if r["need_summary"] and not str(item.get("summary") or "").strip():
                continue
            title_zh = str(item.get("title") or "").strip()[:400] if r["need_title"] else r["title"]
            summary_zh = (
                str(item.get("summary") or "").strip()[:1200] if r["need_summary"] else r["summary"]
            )
            conn.execute(
                "UPDATE stories SET summary=?,title_zh=?,summary_zh=?,translated_at=? WHERE id=?",
                (r["summary"], title_zh, summary_zh, now, r["id"]),
            )
            updated += 1
        conn.commit()
    finally:
        conn.close()
    return updated


async def translate_pending(limit: int | None = None) -> dict[str, int]:
    cap = config.MAX_TRANSLATE_PER_CYCLE if limit is None else limit
    todo, chinese, pending_total = _pending(cap)
    if not todo:
        return {"translated": 0, "batches": 0, "pending": 0, "already_chinese": chinese}
    chunks = [todo[i:i + BATCH_SIZE] for i in range(0, len(todo), BATCH_SIZE)]
    sem = asyncio.Semaphore(3)

    async def one(chunk: list[dict[str, Any]]) -> int:
        async with sem:
            try:
                return await _translate_chunk(chunk)
            except llm.BudgetExceeded:
                raise
            except Exception as e:
                print(f"[translate] batch failed: {type(e).__name__}: {str(e)[:160]}", flush=True)
                return 0

    done = await asyncio.gather(*(one(c) for c in chunks))
    translated = sum(done)
    return {
        "translated": translated,
        "batches": len(chunks),
        "pending": max(0, pending_total - translated),
        "already_chinese": chinese,
    }
