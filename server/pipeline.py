from __future__ import annotations

import asyncio
import json
import time
import traceback

from . import (
    cluster,
    config,
    db,
    hotlist,
    ingest,
    llm,
    media,
    repo_verify,
    translate,
    vectors,
    verify,
)


async def _verify_many(stories: list[dict]) -> tuple[int, list[dict]]:
    sem = asyncio.Semaphore(2)
    done: list[dict] = []

    async def one(story: dict) -> None:
        async with sem:
            try:
                r = await verify.verify_story(story)
                done.append(r)
            except llm.BudgetExceeded:
                raise
            except Exception as e:
                done.append({"ok": False, "story_id": story["id"], "error": str(e)[:300]})

    try:
        await asyncio.gather(*(one(s) for s in stories))
    except llm.BudgetExceeded:
        pass
    return sum(1 for d in done if d.get("ok")), done


def _apply_repo_verdicts(results: list[dict]) -> None:
    conn = db.connect()
    try:
        for r in results:
            if r.get("error") or not r.get("repo"):
                continue
            row = conn.execute(
                "SELECT * FROM repo_checks WHERE repo=? ORDER BY checked_at DESC LIMIT 1", (r["repo"],)
            ).fetchone()
            if not row:
                continue
            story = conn.execute("SELECT * FROM stories WHERE id=?", (row["story_id"],)).fetchone()
            if not story:
                continue
            if row["verdict"] == "refuted":
                conn.execute(
                    "UPDATE stories SET status='disputed',confidence=MIN(confidence,45) WHERE id=?",
                    (story["id"],),
                )
            elif row["verdict"] == "supported":
                new_status = "mostly" if story["status"] == "unverified" else story["status"]
                conn.execute(
                    "UPDATE stories SET status=?,confidence=MIN(96,MAX(50,confidence+8)) WHERE id=?",
                    (new_status, story["id"]),
                )
        conn.commit()
    finally:
        conn.close()


async def run_cycle() -> dict:
    db.init_db()
    conn = db.connect()
    run_id = 0
    try:
        conn.execute(
            """UPDATE runs SET status='error', finished_at=?,
               error=CASE WHEN COALESCE(error,'')='' THEN 'interrupted' ELSE error END
               WHERE status='running'""",
            (db.now(),),
        )
        run_id = int(conn.execute(
            "INSERT INTO runs(started_at,status) VALUES(?, 'running')", (db.now(),)
        ).lastrowid)
        conn.commit()
        cost_before = db.total_cost(conn)
    finally:
        conn.close()
    llm.start_cycle(cost_before)

    stats: dict = {"timings_ms": {}}
    lap_clock = [time.monotonic()]

    def lap(name: str) -> None:
        now_m = time.monotonic()
        stats["timings_ms"][name] = round((now_m - lap_clock[0]) * 1000, 1)
        lap_clock[0] = now_m

    verified_n = 0
    repo_n = 0
    error = ""
    status = "ok"
    try:
        ingest_stats = await ingest.ingest_all()
        stats["ingest"] = ingest_stats
        lap("ingest")
        try:
            stats["hotlists"] = await hotlist.refresh()
        except Exception as e:
            stats["hotlists"] = {"error": str(e)[:200]}
        lap("hotlists")
        cluster_stats = await asyncio.to_thread(cluster.run_clustering)
        stats["cluster"] = cluster_stats
        lap("cluster")
        try:
            need_media = await asyncio.to_thread(
                media.select_need_enrich, config.MAX_MEDIA_ENRICH_PER_CYCLE
            )
            if need_media:
                lookup = db.connect()
                try:
                    for it in need_media:
                        it["proxy_mode"] = ingest.proxy_mode_for_item(lookup, it)
                finally:
                    lookup.close()
                sem = asyncio.Semaphore(4)
                async def enrich_one(item: dict) -> None:
                    async with sem:
                        try:
                            await ingest.enrich_content(item, force=True)
                        except Exception:
                            pass
                await asyncio.gather(*(enrich_one(it) for it in need_media))
            cache_stats = await media.cache_pending(config.MAX_MEDIA_DOWNLOAD_PER_CYCLE)
            stats["media"] = {"enriched": len(need_media), **cache_stats}
        except Exception as e:
            stats["media"] = {"error": str(e)[:200]}
        lap("media")
        stats["story_merge"] = await asyncio.to_thread(cluster.merge_similar_stories)
        try:
            stats["merge"] = await cluster.merge_with_llm()
        except llm.BudgetExceeded:
            stats["merge"] = {"skipped": "budget"}
        except Exception as e:
            stats["merge"] = {"error": str(e)[:200]}
        lap("merge")
        await asyncio.to_thread(cluster.run_clustering)
        stats["promote"] = await asyncio.to_thread(verify.promote_verdicts)

        stories = await asyncio.to_thread(verify.choose_stories, config.MAX_VERIFY_PER_CYCLE)
        stats["verify_candidates"] = len(stories)
        verified_n, vres = await _verify_many(stories)
        stats["verify"] = vres
        lap("verify")

        conn = db.connect()
        try:
            spent = db.total_cost(conn)
        finally:
            conn.close()
        if spent < config.BUDGET_STOP_CNY:
            repos = await repo_verify.run_repo_checks(config.MAX_REPOS_PER_CYCLE)
            repo_n = sum(1 for r in repos if r.get("repo") and not r.get("error"))
            stats["repos"] = repos
            _apply_repo_verdicts(repos)
        else:
            status = "budget_stop"
            stats["repos"] = []

        # Recompute heat after new items.
        await asyncio.to_thread(cluster.run_clustering)
        try:
            stats["translate"] = await translate.translate_pending()
        except llm.BudgetExceeded:
            stats["translate"] = {"skipped": "budget"}
        except Exception as e:
            stats["translate"] = {"error": str(e)[:200]}
        lap("translate")
        if vectors.configured():
            try:
                stats["vectors"] = await asyncio.to_thread(
                    vectors.embed_pending, limit=config.EMBED_PER_CYCLE
                )
            except Exception as e:
                stats["vectors"] = {"error": str(e)[:240]}
        lap("vectors")
    except llm.BudgetExceeded as e:
        status = "budget_stop"
        error = str(e)
    except Exception as e:
        status = "error"
        error = f"{e}"
        stats["traceback"] = traceback.format_exc()[-4000:]
    finally:
        conn = db.connect()
        try:
            cost_after = db.total_cost(conn)
            conn.execute(
                """UPDATE runs SET finished_at=?,status=?,fetched=?,new_items=?,new_stories=?,
                   verified=?,repos=?,cost_cny=?,error=?,detail_json=? WHERE id=?""",
                (db.now(), status, stats.get("ingest", {}).get("fetched", 0),
                 stats.get("ingest", {}).get("new_items", 0),
                 stats.get("cluster", {}).get("new_stories", 0), verified_n, repo_n,
                 round(max(0, cost_after - cost_before), 6), error[:1000],
                 json.dumps(stats, ensure_ascii=False)[:30000], run_id),
            )
            db.meta_set(conn, "last_run_at", db.now())
            db.meta_set(conn, "last_status", status)
            db.meta_set(conn, "last_cost", f"{cost_after - cost_before:.5f}")
            conn.commit()
        finally:
            conn.close()
        llm.end_cycle()
    return {"run_id": run_id, "status": status, "verified": verified_n, "repos": repo_n,
            "stats": stats, "error": error}


async def main() -> None:
    r = await run_cycle()
    print(json.dumps({k: v for k, v in r.items() if k != "stats"}, ensure_ascii=False))
    print(json.dumps(r["stats"].get("ingest", {}).get("sources", {}), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
