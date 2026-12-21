from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from server import config, db, digest, source_registry, taxonomy
from server.app import app


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "taxonomy.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    return path


def _add_story(conn, title: str, *, summary: str = "", category: str = "其他",
               status: str = "mostly", published: str = "2026-12-20T04:00:00+00:00",
               keyword: str = "ithome") -> int:
    cur = conn.execute(
        """INSERT INTO stories(title,title_zh,summary,summary_zh,category,status,confidence,heat,
           source_count,item_count,primary_url,keywords_json,fingerprint,first_seen,
           first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, title, summary or title, summary or title, category, status, 70, 10, 1, 1,
         "https://example.com/story", json.dumps(["AI"]), hashlib.sha1(title.encode()).hexdigest()[:16],
         published, published, published, published if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    conn.execute(
        """INSERT OR IGNORE INTO sources
           (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (keyword, keyword, "rss", f"https://{keyword}.example/rss", "", "zh", 0, "CN", 0.5, 1, "AI", 20, "direct"),
    )
    conn.execute(
        """INSERT INTO items(source_key,url,canonical_url,title,excerpt,content,author,published_at,
           fetched_at,lang,is_primary,story_id,date_status,date_source,original_url)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (keyword, f"https://{keyword}.example/{sid}", f"https://{keyword}.example/{sid}",
         title, title, title, keyword, published, published, "zh", 1, sid, "reliable", "test",
         f"https://{keyword}.example/{sid}"),
    )
    return sid


def test_taxonomy_fallback_and_cache(fresh_db, monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)
    cases = [
        ("2027考研今日开考 教育部严防AI大模型作弊", "", "社会"),
        ("如何评价 2027 考研计算机 408 的试题难度？真的像大家说的史上最难吗？", "", "社会"),
        ("Meta 发布开放权重模型 Muse Glimmer 1.5，300 亿参数", "模型发布", "AI"),
        ("中国建成世界最大规模强流质子超导直线加速器", "", "科技"),
        ("A股18日收盘涨跌不一 沪指涨0.10%深成指跌0.84%", "", "财经"),
        ("美国总统选举辩论聚焦关税与移民政策", "", "政治"),
        ("如何评价电影《阿凡达3》的剧情和特效？", "", "文化"),
    ]
    conn = db.connect()
    try:
        entries = [
            {"title": title, "summary": summary, "text": f"{title}\n{summary}", "category": cat,
             "keywords": []}
            for title, summary, cat in cases
        ]
        first = taxonomy.classify_entries_cached(conn, entries)
        assert [x["domain"] for x in first] == [c[2] for c in cases]
        assert conn.execute("SELECT COUNT(*) FROM topic_cache").fetchone()[0] == len(entries)
        # Second call must be served entirely from the persistent cache.
        monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: pytest.fail("cache miss"))
        second = taxonomy.classify_entries_cached(conn, entries)
        assert [x["domain"] for x in second] == [c[2] for c in cases]
    finally:
        conn.close()


def test_taxonomy_combines_embedding_signal(fresh_db, monkeypatch):
    def fake_sims(entries, client=None):
        return [{"AI": 0.82, "科技": 0.70, "财经": 0.69, "政治": 0.68, "社会": 0.67, "文化": 0.66}
                for _ in entries]
    monkeypatch.setattr(taxonomy, "_embed_similarities", fake_sims)
    conn = db.connect()
    try:
        results = taxonomy.classify_entries_cached(
            conn,
            [{"title": "模糊标题", "summary": "", "text": "模糊标题", "category": "", "keywords": []}],
        )
        assert results[0]["domain"] == "AI"
        assert results[0]["method"] == "embedding+lexical"
    finally:
        conn.close()


def test_digest_kaoyan_story_goes_to_society_and_research_keeps_all_statuses(fresh_db, monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)
    conn = db.connect()
    try:
        kaoyan = _add_story(
            conn, "如何评价 2027 考研计算机 408 的试题难度？真的像大家说的史上最难吗？",
            category="其他", status="verified", published="2026-12-20T04:00:00+00:00",
        )
        research = _add_story(
            conn, "GitHub · demo/research-project", category="开源项目", status="mostly",
            published="2026-12-20T05:00:00+00:00", keyword="github",
        )
        conn.commit()
    finally:
        conn.close()
    data = digest.build_digest("daily", "2026-12-20")
    by_domain = {s["domain"]: {x["id"] for x in s["stories"]} for s in data["sections"]}
    assert kaoyan in by_domain.get("社会", set())
    assert kaoyan not in by_domain.get("科技", set())
    assert research in by_domain.get("研究进展", set())
    research_section = next(s for s in data["sections"] if s["domain"] == "研究进展")
    research_row = next(x for x in research_section["stories"] if x["id"] == research)
    assert research_section["kind"] == "research"
    assert "project" in research_row["research_types"]
    assert research_row["tracked_at"].startswith("2026-12-20T05:00")
    assert source_registry.research_types_for_source({"kind": "rss", "channel_role": "preprint", "content_types": "article"}) == ("paper",)
    # Tracked date is fixed to first ingestion: the same item never repeats in a later brief.
    later = digest.build_digest("daily", "2026-12-21")
    later_ids = {x["id"] for s in later["sections"] for x in s["stories"]}
    assert research not in later_ids
    earlier = digest.build_digest("daily", "2026-12-19")
    earlier_ids = {x["id"] for s in earlier["sections"] for x in s["stories"]}
    assert research not in earlier_ids


def test_agent_meta_examples_use_current_data(fresh_db):
    conn = db.connect()
    try:
        sid = _add_story(conn, "动态示例事件", status="verified", published=db.now())
        conn.commit()
    finally:
        conn.close()
    with TestClient(app) as client:
        meta = client.get("/api/agent/meta").json()
    joined = "\n".join(x["request"] for x in meta["examples"])
    yesterday = (datetime.now(UTC) + timedelta(hours=8) - timedelta(days=1)).date().isoformat()
    assert f"/api/stories/{sid}" in joined
    assert f"date={yesterday}" in joined
    assert "/api/stories/40" not in joined


def test_taxonomy_residual_cases_route_to_expected_domains(fresh_db, monkeypatch):
    monkeypatch.setattr(taxonomy, "_embed_similarities", lambda *a, **k: None)
    cases = [
        ("NASA发布TWTR1倾转机翼试验台性能数据", "", "研究论文", [], {"科技"}),
        ("三部门联合调查组通报尊界V800制动踏板支架断裂原因",
         "工信部、中央网信办、市场监管总局通报尊界V800汽车制动踏板总成支架断裂问题",
         "其他", [], {"科技", "财经"}),
        ("江淮汽车因制动踏板设计问题召回25321辆尊界", "召回尊界S800、尊界V800和尊界V680三款车型",
         "其他", [], {"科技", "财经"}),
        ("问界新M7正式上市，售价28.98万元起", "提供增程与纯电双动力",
         "其他", [], {"科技", "财经"}),
        ("首列锂电池通用集装箱专列从宁德经厦门海运发往德国", "", "公司商业", [], {"财经"}),
        ("Nvidia与以色列Sheba医疗中心合作建设AI健康中心", "", "公司商业", [], {"AI"}),
        ("专家称80后死亡超千万等说法源于AI推算幻觉", "", "其他", ["AI"], {"社会"}),
        ("冰雪天多地骑手仍上路送单，缺勤者被限制加入小队", "", "其他", [], {"社会"}),
        ("武汉电务段启动315组道岔智能融雪装置应对雨雪冰冻",
         "中新网报道，武汉15日迎来今冬首场大范围雨雪冰冻天气，中国铁路武汉局集团有限公司"
         "武汉电务段全域启动315组道岔智能融雪装置。武汉当日出现大到暴雪，局地积雪达10厘米以上，"
         "全市幼儿园、中小学16日继续停课。",
         "产品应用", ["武汉暴雪", "铁路运输", "道岔融雪", "科技"], {"社会"}),
        ("信息通信行业反诈中心曝光一批网络博彩类高风险App",
         "以“导师带赚”“高赔率投注”“彩票跟单”为幌子诱导用户下载网络博彩类高风险App，"
         "已安装相关App并遭受财产损失应及时向公安机关报案。",
         "政策监管", ["反诈", "高风险App", "网络博彩", "诱导下载"], {"社会"}),
    ]
    conn = db.connect()
    try:
        entries = [
            {"title": title, "summary": summary, "text": f"{title}\n{summary}",
             "category": category, "keywords": keywords}
            for title, summary, category, keywords, _ in cases
        ]
        results = taxonomy.classify_entries_cached(conn, entries)
        for (title, _, _, _, expected), result in zip(cases, results, strict=True):
            assert result["domain"] in expected, (title, result["domain"], expected)
    finally:
        conn.close()


def test_digest_does_not_drop_apple_ceo_story_with_only_generic_ai_tag(fresh_db, monkeypatch):
    def fake_classify(conn, rows, *, client=None):
        return [{"domain": "AI", "confidence": 0.9, "method": "embedding+lexical"} for _ in rows]

    monkeypatch.setattr(taxonomy, "classify_story_rows", fake_classify)
    conn = db.connect()
    try:
        sid = _add_story(
            conn,
            "苹果新任CEO特努斯称不会急于大刀阔斧调整战略",
            summary="苹果新任 CEO 特努斯接任后首次到访伦敦，并表示不会立即对战略进行大刀阔斧的调整。",
            category="公司商业",
            status="verified",
            published="2026-12-18T04:00:00+00:00",
        )
        conn.commit()
    finally:
        conn.close()

    data = digest.build_digest("daily", "2026-12-18")
    found = [
        (section["domain"], story)
        for section in data["sections"]
        for story in section["stories"]
        if story["id"] == sid
    ]
    assert len(found) == 1
    domain, story = found[0]
    assert story["domain"] != "AI"
    assert domain != "AI"
    assert domain in {"科技", "财经"}
    assert domain == "财经"


@pytest.mark.parametrize("bad_date", ["2026-02-31", "2026-13-01", "not-a-date"])
def test_api_digest_invalid_date_returns_422_field_date(fresh_db, bad_date):
    with TestClient(app) as client:
        response = client.get("/api/digest", params={"period": "daily", "date": bad_date})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_parameter"
    assert body["error"]["field"] == "date"
