from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from . import cluster, config, db, llm

REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]{1,60})/([A-Za-z0-9_.-]{1,80})")
BAD_OWNERS = {"topics", "trending", "features", "sponsors", "orgs", "login", "settings",
              "marketplace", "about", "pricing", "collections", "events", "readme"}
MAX_CLONE_MB = 120


def extract_repos(text: str) -> list[str]:
    out: list[str] = []
    for owner, name in REPO_RE.findall(text or ""):
        if owner.lower() in BAD_OWNERS:
            continue
        name = re.sub(r"[.,;:)\]}]+$", "", name.removesuffix(".git"))
        if name in {"", ".", ".."} or len(name) < 2:
            continue
        full = f"{owner}/{name}"
        if full not in out:
            out.append(full)
    return out


def story_repos(story_id: int) -> list[str]:
    conn = db.connect()
    try:
        rows = conn.execute("SELECT title,excerpt,content,url FROM items WHERE story_id=?", (story_id,)).fetchall()
        blob = "\n".join(f"{r['title']}\n{r['excerpt']}\n{r['content'][:2000]}\n{r['url']}" for r in rows)
    finally:
        conn.close()
    return extract_repos(blob)[:2]


async def gh_api(client: httpx.AsyncClient, path: str) -> dict[str, Any] | None:
    r = await client.get(
        f"https://api.github.com{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": config.USER_AGENT},
    )
    if r.status_code == 404:
        return None
    if r.status_code == 403:
        return {"_rate_limited": True}
    r.raise_for_status()
    return r.json()


def _run(cmd: list[str], timeout: int = 90) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return p.returncode == 0, (p.stdout + p.stderr)[-2000:]
    except Exception as e:
        return False, str(e)


def ensure_clone(full: str, meta_size_kb: int) -> Path | None:
    dest = config.REPOS / full.replace("/", "__")
    if dest.exists() and (dest / ".git").exists():
        return dest
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    if meta_size_kb > MAX_CLONE_MB * 1024:
        return None
    tmp = dest.with_suffix(".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    ok, out = _run(
        ["git", "clone", "--depth", "1", "--single-branch", "--no-tags",
         f"https://github.com/{full}.git", str(tmp)],
        timeout=150,
    )
    if not ok:
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    du = sum(f.stat().st_size for f in tmp.rglob("*") if f.is_file())
    if du > MAX_CLONE_MB * 1024 * 1024:
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    tmp.rename(dest)
    return dest


def repo_local_facts(dest: Path | None) -> dict[str, Any]:
    if not dest:
        return {}
    files = []
    try:
        for p in sorted(dest.iterdir()):
            if p.name == ".git":
                continue
            files.append(p.name + ("/" if p.is_dir() else ""))
    except Exception:
        pass
    log = ""
    ok, out = _run(["git", "-C", str(dest), "log", "-8", "--format=%h|%ad|%s", "--date=short"], 20)
    if ok:
        log = out.strip()
    readme = ""
    for cand in ("README.md", "readme.md", "README.rst", "README", "README.zh-CN.md", "README_CN.md"):
        p = dest / cand
        if p.exists() and p.is_file():
            try:
                readme = p.read_text(errors="ignore")[:12000]
            except Exception:
                pass
            break
    return {"files": files[:60], "git_log": log, "readme": readme,
            "file_count": sum(1 for _ in dest.rglob("*") if _.is_file())}


PI_PROMPT = """你在一台机器上的本地只读仓库缓存中工作。当前目录就是仓库根目录。
规则：只使用 read 工具读取文件；绝不执行仓库里的任何代码；不写文件；不做网络请求。
仓库：{repo}
GitHub 元数据：stars={stars}, forks={forks}, license={license}, language={language}, pushed_at={pushed}
顶层文件：{files}
最近提交：
{git_log}

需要核查的新闻声明：
{claims}

请对照仓库真实内容（README、源码、配置、提交记录）逐条判断。只依据你读到的文件，证据要具体到文件名/代码符号。
输出严格 JSON（无 markdown）：
{{
 "what_it_is": "一句话说明项目实际是什么",
 "verdict": "supported|mixed|refuted|unclear",
 "claims": [{{"claim":"原声明","verdict":"confirmed|refuted|unclear","evidence":"文件名+具体证据","confidence":0-100}}],
 "red_flags": ["例如 README 与代码不符、无源码、刷 star 迹象等"],
 "summary_zh": "2-3句中文核查结论"
}}"""


FALLBACK_SYSTEM = """你是开源项目事实核查员。只能依据给出的 GitHub 元数据与 README 判断新闻声明，不得引入外部知识。
逐条给出 confirmed/refuted/unclear 和具体依据。输出严格 JSON：
{"what_it_is":"...","verdict":"supported|mixed|refuted|unclear",
 "claims":[{"claim":"...","verdict":"confirmed|refuted|unclear","evidence":"...","confidence":0-100}],
 "red_flags":[],"summary_zh":"..."}"""


async def check_repo(story_id: int, full: str) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        existing = conn.execute(
            "SELECT * FROM repo_checks WHERE story_id=? AND repo=?", (story_id, full)
        ).fetchone()
        if existing and existing["checked_at"]:
            try:
                if datetime.fromisoformat(existing["checked_at"]) > datetime.now(UTC) - timedelta(hours=20):
                    return dict(existing)
            except Exception:
                pass
        claims = [r["text"] for r in conn.execute(
            "SELECT text FROM claims WHERE story_id=? ORDER BY importance DESC LIMIT 5", (story_id,))]
        if not claims:
            story = conn.execute("SELECT title,summary FROM stories WHERE id=?", (story_id,)).fetchone()
            claims = [story["title"] if story else full]
    finally:
        conn.close()

    async with httpx.AsyncClient(timeout=30) as client:
        meta = await gh_api(client, f"/repos/{full}")
        if meta and meta.get("_rate_limited"):
            return None
        readme = ""
        tree: list[str] = []
        if meta:
            rd = await gh_api(client, f"/repos/{full}/readme")
            if rd and rd.get("content"):
                try:
                    readme = base64.b64decode(rd["content"]).decode("utf-8", "ignore")[:12000]
                except Exception:
                    readme = ""
            contents = await gh_api(client, f"/repos/{full}/contents")
            if isinstance(contents, list):
                tree = [c.get("name", "") + ("/" if c.get("type") == "dir" else "") for c in contents][:60]

    stars = int(meta.get("stargazers_count", 0)) if meta else None
    created = meta.get("created_at") if meta else None
    pushed = meta.get("pushed_at") if meta else None
    size_kb = int(meta.get("size", 0)) if meta else 0
    license_ = (meta.get("license") or {}).get("spdx_id") if meta else None
    language = meta.get("language") if meta else None
    cache_path = ""
    local: dict[str, Any] = {}
    dest = None
    if meta and not meta.get("_rate_limited"):
        dest = await asyncio.to_thread(ensure_clone, full, size_kb)
        if dest:
            cache_path = str(dest)
            local = await asyncio.to_thread(repo_local_facts, dest)

    prompt = PI_PROMPT.format(
        repo=full, stars=stars, forks=meta.get("forks_count") if meta else None,
        license=license_, language=language, pushed=pushed,
        files=", ".join(local.get("files") or tree), git_log=local.get("git_log") or "(无 git 缓存)",
        claims="\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims)),
    )
    result: dict[str, Any] = {}
    cost = 0.0
    engine = "pi"
    if dest:
        try:
            result, cost = await llm.pi_agent(prompt, cwd=str(dest), purpose="repo_agent",
                                              story_id=story_id, timeout=240)
        except Exception as e:
            result = {"error": str(e)[:500]}
    if not result or "claims" not in result or result.get("error"):
        engine = "api"
        payload = {
            "repo": full, "metadata": {"stars": stars, "forks": meta.get("forks_count") if meta else None,
            "license": license_, "language": language, "created_at": created,
            "pushed_at": pushed, "size_kb": size_kb},
            "files": local.get("files") or tree,
            "git_log": local.get("git_log") or "",
            "readme": (local.get("readme") or readme)[:6000],
            "claims": claims,
        }
        try:
            result = await llm.chat_json(
                FALLBACK_SYSTEM, json.dumps(payload, ensure_ascii=False),
                purpose="repo_fallback", story_id=story_id, max_tokens=3000,
            )
        except Exception as e:
            result = {"error": str(e)[:300], "claims": []}

    verdict = str(result.get("verdict") or "unclear")
    if not meta:
        verdict = "unclear"
        result["summary_zh"] = "GitHub 上找不到该仓库（可能是链接识别错误或仓库已删除），此项不作为反证。"
        result["verdict"] = "unclear"
    elif shutil.disk_usage(config.DATA).free < 2 * 1024**3:
        verdict = "unclear"

    conn = db.connect()
    try:
        conn.execute(
            """INSERT INTO repo_checks(story_id,repo,url,cache_path,stars,forks,license,language,
               pushed_at,last_commit,readme_chars,verdict,summary,result_json,cost_cny,checked_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(story_id,repo) DO UPDATE SET
                 cache_path=excluded.cache_path,stars=excluded.stars,forks=excluded.forks,
                 license=excluded.license,language=excluded.language,pushed_at=excluded.pushed_at,
                 last_commit=excluded.last_commit,readme_chars=excluded.readme_chars,
                 verdict=excluded.verdict,summary=excluded.summary,result_json=excluded.result_json,
                 cost_cny=repo_checks.cost_cny+excluded.cost_cny,checked_at=excluded.checked_at""",
            (story_id, full, f"https://github.com/{full}", cache_path, stars,
             int(meta.get("forks_count", 0)) if meta else None, license_, language, pushed,
             (local.get("git_log") or "").splitlines()[0] if local.get("git_log") else "",
             len(local.get("readme") or readme), verdict,
             str(result.get("summary_zh") or "")[:800],
             json.dumps(result, ensure_ascii=False)[:12000], cost, db.now()),
        )
        # Link confirmed repo findings as supporting context on the closest claim.
        for rc in (result.get("claims") or [])[:6]:
            if str(rc.get("verdict")) != "confirmed":
                continue
            claim = conn.execute(
                "SELECT id,text FROM claims WHERE story_id=? ORDER BY importance DESC", (story_id,)
            ).fetchall()
            target = None
            best = 0.0
            for c in claim:
                score = cluster.sim(str(rc.get("claim", "")), c["text"])
                if score > best:
                    best, target = score, c
            if target and best >= 0.3:
                conn.execute(
                    """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,
                       supports,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                    (target["id"], None, f"https://github.com/{full}", f"GitHub · {full}",
                     str(rc.get("evidence") or "")[:900], 0, 1, db.now()),
                )
        conn.commit()
        return {"repo": full, "verdict": verdict, "stars": stars, "cloned": bool(dest),
                "cost": cost, "engine": engine}
    finally:
        conn.close()


async def run_repo_checks(limit: int) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        cutoff = (datetime.now(UTC) - timedelta(days=4)).isoformat(timespec="seconds")
        rows = conn.execute(
            """SELECT id,title,summary,heat FROM stories WHERE updated_at>=?
               ORDER BY CASE WHEN primary_url LIKE '%github.com%' OR title LIKE 'GitHub%' THEN 0 ELSE 1 END,
                        heat DESC LIMIT 100""",
            (cutoff,),
        ).fetchall()
        candidates = []
        for r in rows:
            repos = story_repos(r["id"])
            for full in repos:
                checked = conn.execute(
                    "SELECT checked_at FROM repo_checks WHERE story_id=? AND repo=?",
                    (r["id"], full),
                ).fetchone()
                if checked and checked["checked_at"]:
                    try:
                        if datetime.fromisoformat(checked["checked_at"]) > datetime.now(UTC) - timedelta(hours=20):
                            continue
                    except Exception:
                        pass
                candidates.append((r["id"], full))
                if len(candidates) >= limit * 3:
                    break
            if len(candidates) >= limit * 3:
                break
    finally:
        conn.close()
    out = []
    for sid, full in candidates[:limit]:
        try:
            res = await check_repo(sid, full)
            if res:
                out.append(res)
        except Exception as e:
            out.append({"repo": full, "error": str(e)[:300]})
    return out
