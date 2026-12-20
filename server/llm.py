from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from . import config, db


class BudgetExceeded(RuntimeError):
    pass


_cycle_start_spent: float | None = None
_reserved_cost: float = 0.0
_budget_lock: asyncio.Lock | None = None


def _lock() -> asyncio.Lock:
    global _budget_lock
    if _budget_lock is None:
        _budget_lock = asyncio.Lock()
    return _budget_lock


def start_cycle(spent: float) -> None:
    global _cycle_start_spent
    _cycle_start_spent = float(spent)


def end_cycle() -> None:
    global _cycle_start_spent, _reserved_cost
    _cycle_start_spent = None
    _reserved_cost = 0.0


def _guard() -> float:
    conn = db.connect()
    try:
        spent = db.total_cost(conn)
        today = datetime.now(UTC).date().isoformat()
        daily = float(conn.execute(
            "SELECT COALESCE(SUM(cost_cny),0) c FROM llm_calls WHERE substr(ts,1,10)=?",
            (today,),
        ).fetchone()["c"])
    finally:
        conn.close()
    reserved = _reserved_cost
    if spent + reserved >= config.BUDGET_STOP_CNY:
        raise BudgetExceeded(f"budget stop reached: ¥{spent + reserved:.2f} >= ¥{config.BUDGET_STOP_CNY:.2f}")
    if config.BUDGET_DAILY_CNY > 0 and daily + reserved >= config.BUDGET_DAILY_CNY:
        raise BudgetExceeded(f"daily budget reached: ¥{daily + reserved:.2f} >= ¥{config.BUDGET_DAILY_CNY:.2f}")
    if (
        _cycle_start_spent is not None
        and config.BUDGET_CYCLE_CNY > 0
        and spent + reserved - _cycle_start_spent >= config.BUDGET_CYCLE_CNY
    ):
        raise BudgetExceeded(
            f"cycle budget reached: ¥{spent + reserved - _cycle_start_spent:.2f} >= ¥{config.BUDGET_CYCLE_CNY:.2f}"
        )
    return spent + reserved


async def _reserve(max_tokens: int, input_chars: int = 0) -> float:
    global _reserved_cost
    estimate = config.cost_cny(min(12000, 400 + input_chars // 2), max_tokens, 0)
    async with _lock():
        _guard()
        _reserved_cost += estimate
        return estimate


async def _release(amount: float) -> None:
    global _reserved_cost
    async with _lock():
        _reserved_cost = max(0.0, _reserved_cost - amount)


def _log_call(
    purpose: str,
    engine: str,
    model: str,
    usage: dict[str, Any],
    latency_ms: int,
    story_id: int | None,
    meta: str = "",
) -> float:
    inp = int(usage.get("prompt_tokens") or usage.get("input") or 0)
    out = int(usage.get("completion_tokens") or usage.get("output") or 0)
    cached = int(usage.get("prompt_cache_hit_tokens") or usage.get("cacheRead") or 0)
    reasoning = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or usage.get("reasoning") or 0)
    if "cost" in usage and isinstance(usage["cost"], dict):
        cost = float(usage["cost"].get("total", 0))
        inp = int(usage.get("input", inp))
        out = int(usage.get("output", out))
        cached = int(usage.get("cacheRead", cached))
        reasoning = int(usage.get("reasoning", reasoning))
    else:
        cost = config.cost_cny(inp, out, cached)
    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO llm_calls
               (ts,purpose,engine,model,input_tokens,output_tokens,cache_read,reasoning_tokens,
                cost_cny,latency_ms,story_id,meta)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (db.now(), purpose, engine, model, inp, out, cached, reasoning, round(cost, 8),
             latency_ms, story_id, meta[:2000]),
        )
        conn.commit()
    finally:
        conn.close()
    return cost


def parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    raise ValueError(f"model did not return JSON: {text[:300]}")


async def chat_json(
    system: str,
    user: str,
    purpose: str,
    story_id: int | None = None,
    max_tokens: int = 2500,
    temperature: float = 0.15,
    retries: int = 2,
) -> dict[str, Any]:
    if not config.LLM_API_KEY:
        raise RuntimeError("LLM_API_KEY missing")
    reserved = await _reserve(max_tokens, len(system) + len(user))
    spent = max(0.0, _guard() - reserved)
    payload = {
        "model": config.LLM_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=180) as client:
                r = await client.post(f"{config.LLM_BASE_URL}/chat/completions", json=payload, headers=headers)
                r.raise_for_status()
                data = r.json()
            text = data["choices"][0]["message"].get("content") or ""
            usage = data.get("usage") or {}
            cost = _log_call(
                purpose, "api", config.LLM_MODEL, usage,
                int((time.monotonic() - t0) * 1000), story_id,
                meta=f"spend_before={spent:.4f}",
            )
            _ = cost
            await _release(reserved)
            return parse_json(text)
        except BudgetExceeded:
            await _release(reserved)
            raise
        except Exception as e:
            last_err = e
            if attempt < retries:
                await asyncio.sleep(1.5 * (attempt + 1))
    await _release(reserved)
    raise RuntimeError(f"LLM call failed ({purpose}): {last_err}")


PI_BIN = "pi"


async def pi_agent(
    prompt: str,
    cwd: str,
    purpose: str,
    story_id: int | None = None,
    timeout: int = 240,
) -> tuple[dict[str, Any], float]:
    """Run pi-coding-agent read-only inside a repo cache and return its JSON answer + cost."""
    _guard()
    args = [
        PI_BIN,
        "--print", "--mode", "json", "--no-session",
        "--no-context-files", "--no-extensions", "--no-skills", "--no-prompt-templates",
        "--tools", "read",
        "--model", f"deepseek/{config.LLM_MODEL}",
        "--api-key", config.LLM_API_KEY,
        prompt,
    ]
    t0 = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={**__import__("os").environ, "PI_OFFLINE": "1"},
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"pi agent timeout ({purpose})") from None
    latency = int((time.monotonic() - t0) * 1000)
    if proc.returncode != 0:
        raise RuntimeError(f"pi agent failed ({purpose}): {stderr.decode()[-500:]}")
    usage: dict[str, Any] = {}
    final_text = ""
    for line in stdout.decode().splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if ev.get("type") == "message_end" and (ev.get("message") or {}).get("role") == "assistant":
            msg = ev["message"]
            if msg.get("usage"):
                usage = msg["usage"]
            for part in msg.get("content") or []:
                if part.get("type") == "text":
                    final_text = part.get("text", "")
    cost = _log_call(purpose, "pi", f"pi/{config.LLM_MODEL}", usage, latency, story_id)
    try:
        return parse_json(final_text), cost
    except Exception:
        return {"raw": final_text}, cost
