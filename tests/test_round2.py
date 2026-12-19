from __future__ import annotations

import asyncio
import hashlib
import json

import pytest

from server import (
    candidates,
    cluster,
    config,
    dates,
    db,
    digest,
    ingest,
    llm,
    ranking,
    source_audit,
    translate,
    verify,
)


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "round2.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init_db()
    yield path


def _fp(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def add_source(conn, key, name=None, *, primary=0, weight=0.5, url="", home=""):
    conn.execute(
        """INSERT OR IGNORE INTO sources(key,name,kind,url,home,lang,is_primary,weight,topic)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (key, name or key, "rss", url or f"https://{key}.example/rss", home or f"https://{key}.example/",
         "en", primary, weight, "AI"),
    )


def add_item(conn, story_id, source_key, url, *, title="AI item", published_at="2026-12-16T04:00:00+00:00",
             fetched_at=None, date_status="reliable", date_source="feed_published",
             source_updated_at="", raw="", content="", excerpt="", external_id="", is_primary=0,
             publisher="", publisher_key="", original_url="", raw_url="", request_url="", item_key="",
             section_anchor="", date_precision="", published_at_raw=""):
    add_source(conn, source_key, primary=is_primary)
    conn.execute(
        """INSERT OR IGNORE INTO sources(key,name,kind,url,home,lang,is_primary,weight,topic)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (source_key, source_key, "rss", url, url, "en", is_primary, 0.5, "AI"),
    )
    fetched_at = fetched_at or published_at or db.now()
    cur = conn.execute(
        """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
           published_at,fetched_at,lang,is_primary,fingerprint,title_norm,raw,story_id,
           date_status,date_source,source_updated_at,original_url,publisher,publisher_key,origin_key,
           raw_url,request_url,item_key,section_anchor,date_precision,published_at_raw)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source_key, external_id or _fp(url), url, ingest.canonical_url(url), title,
         excerpt, content, "", published_at, fetched_at, "en", is_primary, _fp(title),
         ingest.norm_title(title), raw, story_id, date_status, date_source, source_updated_at,
         original_url, publisher, publisher_key, "", raw_url or url, request_url or url, item_key,
         section_anchor, date_precision, published_at_raw),
    )
    return int(cur.lastrowid or 0)


def add_story(conn, title, *, status="verified", category="模型发布", confidence=70,
              published_at="2026-12-16T04:00:00+00:00", fetched_at="2026-12-16T05:00:00+00:00",
              source_key="source_a", source_name=None, keywords=None, summary="AI summary",
              first_seen=None, item_kwargs=None):
    first_seen = first_seen or fetched_at
    default_url = f"https://example.com/story-{_fp(title)}"
    cur = conn.execute(
        """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
           primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (title, summary, category, status, confidence, 10.0, 1, 1, default_url,
         json.dumps(keywords or ["AI"], ensure_ascii=False), _fp(title), first_seen,
         published_at, first_seen, first_seen if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    item_id = add_item(
        conn, sid, source_key, default_url, title=title,
        published_at=published_at, fetched_at=fetched_at, **(item_kwargs or {}),
    )
    return sid, item_id


def add_claim(conn, story_id, text="Claim A", *, evidence_rows=None, importance=3):
    cur = conn.execute(
        """INSERT INTO claims(story_id,text,importance,status,confidence,support_count,source_count,checked_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (story_id, text, importance, "supported", 80, 0, 0, db.now()),
    )
    cid = int(cur.lastrowid or 0)
    for item_id, supports, quote_ok, quote in (evidence_rows or []):
        conn.execute(
            """INSERT INTO evidence(claim_id,item_id,source_url,source_name,quote,quote_ok,supports,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (cid, item_id, "https://example.com/ev", "source", quote or text, int(quote_ok), int(supports), db.now()),
        )
    return cid


def test_evidence_independence_and_non_supporting(fresh_db):
    conn = db.connect()
    try:
        # Story 1: AIHOT aggregator and direct IT Home point at the same original.
        sid, _ = add_story(conn, "AI story same origin", source_key="aihot_all", keywords=["AI"])
        i_agg = add_item(conn, sid, "aihot_all", "https://aihot.news/items/1", title="AI story same origin",
                         raw=json.dumps({"links": {"original": "https://www.ithome.com/1/042/118.htm"},
                                         "source": {"name": "IT之家"}}, ensure_ascii=False))
        i_direct = add_item(conn, sid, "ithome", "https://www.ithome.com/1/042/118.htm/",
                            title="AI story same origin")
        conn.execute("UPDATE stories SET source_count=2,item_count=2 WHERE id=?", (sid,))
        cid = add_claim(conn, sid, "A same-origin fact", evidence_rows=[
            (i_agg, True, True, "A same-origin fact"), (i_direct, True, True, "A same-origin fact")])
        verdict = verify.evaluate_story(conn, sid)
        assert verdict["independent_sources"] == 1
        assert verdict["status"] != "verified"
        claim = verify._assess_claim_evidence(conn, cid)
        assert claim["status"] == "partly"
        assert claim["independent_support_count"] == 1

        # Story 2: two genuinely independent publishers/sources.
        sid2, _ = add_story(conn, "AI story independent", source_key="ithome", keywords=["AI"])
        i1 = add_item(conn, sid2, "ithome", "https://www.ithome.com/2/1.htm", title="AI story independent")
        i2 = add_item(conn, sid2, "decoder", "https://the-decoder.com/2/1/", title="AI story independent")
        conn.execute("UPDATE stories SET source_count=2,item_count=2 WHERE id=?", (sid2,))
        add_claim(conn, sid2, "Independent fact", evidence_rows=[
            (i1, True, True, "Independent fact"), (i2, True, True, "Independent fact")])
        v2 = verify.evaluate_story(conn, sid2)
        assert v2["independent_sources"] == 2
        assert v2["status"] == "verified"
        assert v2["verification_kind"] == "independent_verification"

        # Story 3: same company across two channels is still one publisher.
        sid3, _ = add_story(conn, "AI company cross channel", source_key="chinanews_china", keywords=["AI"])
        g1 = add_item(conn, sid3, "chinanews_china", "https://www.chinanews.com.cn/a", title="AI company cross channel")
        g2 = add_item(conn, sid3, "chinanews_world", "https://www.chinanews.com.cn/b", title="AI company cross channel")
        conn.execute("UPDATE stories SET source_count=2,item_count=2 WHERE id=?", (sid3,))
        add_claim(conn, sid3, "Cross-channel fact", evidence_rows=[
            (g1, True, True, "Cross-channel fact"), (g2, True, True, "Cross-channel fact")])
        v3 = verify.evaluate_story(conn, sid3)
        assert v3["independent_sources"] == 1
        assert v3["status"] != "verified"

        # Non-supporting or ungrounded quotes must not count toward support.
        sid4, _ = add_story(conn, "AI story non supporting", source_key="ithome", keywords=["AI"])
        n1 = add_item(conn, sid4, "ithome", "https://www.ithome.com/3/1.htm", title="AI story non supporting")
        n2 = add_item(conn, sid4, "decoder", "https://the-decoder.com/3/1/", title="AI story non supporting")
        conn.execute("UPDATE stories SET source_count=2,item_count=2 WHERE id=?", (sid4,))
        c4 = add_claim(conn, sid4, "Fact with rebuttal", evidence_rows=[
            (n1, True, True, "Fact with rebuttal"), (n2, False, True, "Not supporting"), (n2, True, False, "Bad quote")])
        v4 = verify.evaluate_story(conn, sid4)
        assert v4["independent_sources"] == 1
        assert v4["status"] != "verified"
        assert verify._assess_claim_evidence(conn, c4)["status"] == "partly"
    finally:
        conn.close()


def test_cross_status_same_title_preserves_members(fresh_db):
    conn = db.connect()
    try:
        a, ia = add_story(conn, "Acme releases AI Model X", status="verified", confidence=61,
                          source_key="ithome", keywords=["Acme", "AI"])
        b, ib = add_story(conn, "Acme releases AI Model X", status="disputed", confidence=97,
                          source_key="decoder", keywords=["Acme", "AI"])
        conn.commit()
    finally:
        conn.close()
    verified = candidates.build_candidates(date="2026-12-16", topic="AI", status="verified,mostly", limit=50)
    assert verified["total"] == 1
    v = verified["items"][0]
    assert v["id"] == a
    assert v["confidence"] == 61
    assert set(v["item_ids"]) == {ia}
    assert set(v["conflict_ids"]) == {b}
    assert b not in v["related_ids"]
    assert v["all_member_ids"] == sorted([a, b])
    assert verified["stats"]["status_counts_pool"]["verified"] == 1
    assert verified["stats"]["status_counts_pool"]["disputed"] == 1
    disputed = candidates.build_candidates(date="2026-12-16", topic="AI", status="disputed", limit=50)
    assert disputed["total"] == 1
    d = disputed["items"][0]
    assert d["id"] == b
    assert d["confidence"] == 97
    assert set(d["conflict_ids"]) == {a}
    all_rows = candidates.build_candidates(date="2026-12-16", topic="AI", status="all", limit=50)
    assert all_rows["total"] == 2
    assert {x["id"] for x in all_rows["items"]} == {a, b}


def test_changelog_identity_revisions_and_section_extraction(fresh_db):
    conn = db.connect()
    try:
        src = {"key": "runway_dev", "name": "Runway", "kind": "rss",
               "url": "https://docs.dev.runwayml.com/changelog.xml",
               "home": "https://docs.dev.runwayml.com/changelog/", "lang": "en",
               "is_primary": 1, "max_items": 500}
        xml = b"""<rss><channel>
        <item><guid>https://docs.dev.runwayml.com/changelog/#v1</guid>
        <link>https://docs.dev.runwayml.com/changelog/#v1</link><title>Feature One</title>
        <pubDate>Tue, 15 Dec 2026 00:00:00 GMT</pubDate><description>one body</description></item>
        <item><guid>https://docs.dev.runwayml.com/changelog/#v2</guid>
        <link>https://docs.dev.runwayml.com/changelog/#v2</link><title>Feature Two</title>
        <pubDate>Tue, 15 Dec 2026 00:00:00 GMT</pubDate><description>two body</description></item>
        </channel></rss>"""
        rows = ingest._feed_entries(xml, src)
        assert len(rows) == 2
        for row in rows:
            ingest.store_item(conn, source=src, **{k: v for k, v in row.items() if k != "media"}, media=[])
        got = [dict(r) for r in conn.execute("SELECT * FROM items ORDER BY id")]
        assert len(got) == 2
        assert got[0]["canonical_url"] == got[1]["canonical_url"]
        assert got[0]["item_key"] != got[1]["item_key"]
        assert got[0]["url"].endswith("#v1") and got[1]["url"].endswith("#v2")
        assert got[0]["request_url"] == "https://docs.dev.runwayml.com/changelog/"
        # same GUID body revision updates original record
        row = dict(rows[0])
        row["content"] = "one body revised"
        row["excerpt"] = "one body revised"
        ingest.store_item(conn, source=src, **{k: v for k, v in row.items() if k != "media"}, media=[])
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2
        assert conn.execute("SELECT content FROM items WHERE id=?", (got[0]["id"],)).fetchone()[0] == "one body revised"
        # replay is idempotent; tracking params on the same anchor do not create a new row
        for r in rows:
            ingest.store_item(conn, source=src, **{k: v for k, v in r.items() if k != "media"}, media=[])
        r_track = dict(rows[1])
        r_track["url"] = "https://docs.dev.runwayml.com/changelog/?utm_source=test#v2"
        r_track["raw_url"] = r_track["url"]
        r_track["external_id"] = r_track["url"]
        ingest.store_item(conn, source=src, **{k: v for k, v in r_track.items() if k != "media"}, media=[])
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2
        # cross-source repost is stored separately
        src2 = {**src, "key": "other_changelog", "name": "Other", "url": "https://other.example/feed.xml"}
        ingest.store_item(conn, source=src2, url="https://docs.dev.runwayml.com/changelog/#v1",
                          title="Feature One", published_at="2026-12-15T00:00:00+00:00",
                          external_id="guid-one", content="repost")
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 3
        html_text = """<html><body>
        <h2 id="v1">Version One</h2><p>only v1 content</p><img src="https://docs.dev.runwayml.com/v1.png">
        <h2 id="v2">Version Two</h2><p>only v2 content</p><img src="https://docs.dev.runwayml.com/v2.png">
        </body></html>"""
        text, fragment = ingest.extract_section(html_text, anchor="v1")
        assert "only v1 content" in text and "only v2 content" not in text
        assert "v1.png" in fragment and "v2.png" not in fragment
    finally:
        conn.close()


class FakeResponse:
    def __init__(self, payload, status=200, text_body=None):
        self._payload, self.status_code = payload, status
        self.text = text_body if text_body is not None else json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeClient:
    def __init__(self, response):
        self.response = response

    async def get(self, *args, **kwargs):
        return self.response


def test_date_parity_precision_and_aihot_update_fields(fresh_db):
    conn = db.connect()
    try:
        rows = [
            {"published_at": "2026-12-16T00:01:00+00:00", "fetched_at": "2026-12-16T08:01:00+08:00",
             "source_updated_at": "", "date_status": "", "date_source": ""},
            {"published_at": "2026-12-16T00:01:00+00:00", "fetched_at": "2026-12-16T00:19:00+00:00",
             "source_updated_at": "2026-12-16T00:10:00+00:00", "date_status": "", "date_source": ""},
        ]
        for row in rows:
            info = dates.infer_item_date(row)
            sql = conn.execute(
                f"SELECT {dates.reliable_date_sql('i')} FROM (SELECT ? published_at, ? fetched_at, ? source_updated_at, '' date_status, '' date_source) i",
                (row["published_at"], row["fetched_at"], row["source_updated_at"]),
            ).fetchone()[0]
            assert bool(info["effective_published_at"]) == bool(sql)
            if sql:
                assert info["effective_published_at"] == sql
        assert dates.infer_item_date(rows[0])["date_status"] == dates.FALLBACK
        assert dates.infer_item_date(rows[1])["date_status"] == dates.RELIABLE
        assert dates.date_precision("2026-12-15") == "date"
        assert dates.date_precision("December 15, 2026") == "date"
        assert dates.date_precision("2026-12-15T10:30:00+00:00") == "datetime"

        # _feed_entries must keep updated separate and preserve date precision.
        xml = b"""<rss><channel><item><guid>x1</guid><link>https://example.com/a</link>
        <title>AI update</title><updated>Tue, 15 Dec 2026 00:00:00 GMT</updated></item></channel></rss>"""
        rows2 = ingest._feed_entries(xml, {"key": "ithome", "name": "IT", "url": "https://example.com", "lang": "zh", "is_primary": 1, "max_items": 10})
        assert rows2 and rows2[0]["published_at"] == ""
        assert rows2[0]["date_status"] == dates.UPDATED_ONLY
        assert rows2[0]["source_updated_at"]

        # AIHOT discoveredAt/latestAt never become published_at.
        import asyncio
        data = {"items": [{"id": "a1", "title": "AI discovered only", "links": {"aihot": "https://aihot.news/items/a1", "original": "https://example.org/o"},
                           "discoveredAt": "2026-12-15T10:00:00Z", "latestAt": "2026-12-15T11:00:00Z",
                           "source": {"name": "Example"}}]}
        out = asyncio.run(ingest.fetch_aihot_items(FakeClient(FakeResponse(data)), {"url": "https://api.example", "max_items": 10}))
        assert out[0]["published_at"] == ""
        assert out[0]["date_status"] == dates.MISSING
        assert out[0]["source_discovered_at"]
        assert out[0]["original_url"] == "https://example.org/o"

        # reliable publish + later update both retained
        src = {"key": "ithome", "name": "IT", "lang": "zh", "is_primary": 0}
        iid = ingest.store_item(conn, source=src, url="https://example.com/rel", title="AI reliable",
                                published_at="2026-12-15T00:00:00Z", source_updated_at="2026-12-16T00:00:00Z")
        rec = conn.execute("SELECT published_at,source_updated_at,date_status,date_precision FROM items WHERE id=?", (iid,)).fetchone()
        assert rec["published_at"] and rec["source_updated_at"]
        assert rec["date_status"] == dates.RELIABLE
    finally:
        conn.close()


def test_subject_metrics_relevance_duplicates_and_light_view(fresh_db):
    conn = db.connect()
    try:
        # 2751-like: Claude is only a comparison keyword, title subject is GitHub/Microsoft.
        sid, _ = add_story(conn, "GitHub 与微软估算 Copilot Fusion 每次尝试能耗低 41%",
                           source_key="github_blog", keywords=["GitHub", "微软", "Copilot Fusion", "Claude"],
                           category="产品应用", summary="GitHub 与微软估算 Copilot Fusion 能耗,并提到 Claude 作为对比")
        add_item(conn, sid, "github_blog", "https://github.blog/fusion", title="GitHub 与微软估算 Copilot Fusion 每次尝试能耗低 41%")
        sid2, _ = add_story(conn, "AWS 博客以 Deep Insight 为例讲解生产环境 harness 工程",
                            source_key="aws_ml", keywords=["AWS", "Deep Insight", "harness"], category="产品应用")
        add_item(conn, sid2, "aws_ml", "https://aws.amazon.com/deep-insight", title="AWS 博客以 Deep Insight 为例讲解生产环境 harness 工程")
        # Adobe same announcement, three different titles/sources.
        adobe_ids = []
        for i, title in enumerate([
            "Adobe 推出可关闭全部生成式 AI 功能的设置",
            "Adobe 新增设置可一键关闭生成式 AI 功能",
            "Adobe 在 Photoshop 和 Lightroom 中提供关闭生成式 AI 功能的设置",
        ]):
            s, _ = add_story(conn, title, source_key="aihot_all" if i == 0 else "ithome",
                             keywords=["Adobe", "Photoshop", "Lightroom", "生成式AI", "AI"],
                             category="产品应用", confidence=60 + i,
                             published_at=f"2026-12-16T14:{i:02d}:00+00:00")
            adobe_ids.append(s)
            add_item(
                conn, s, "aihot_all" if i == 0 else "ithome",
                f"https://example.com/adobe-{i}",
                raw=json.dumps({"links": {"original": f"https://www.adobe.com/news/{i}"},
                                "source": {"name": "Adobe"}}) if i == 0 else "",
                title=title,
            )
        # Relevance controls: 1831-like incidental AI vs 2640-like core.
        edge, _ = add_story(conn, "日本1176家企业票选年度汉字", category="文化",
                            keywords=["年度汉字", "日本企业", "AI"], summary="企业疲于应对AI技术进步等变化", source_key="ithome")
        core, _ = add_story(conn, "谷歌报告称AI全球采用不均且年轻人领先", category="经济",
                            keywords=["谷歌", "AI采用率", "Gemini"], summary="AI 使用率调查", source_key="ithome")
        # No media story is still included.
        nomedia, _ = add_story(conn, "AI 无媒体有效新闻", category="产品应用", keywords=["AI"],
                               summary="一条没有配图的 AI 新闻", source_key="ithome")
        conn.commit()
    finally:
        conn.close()

    core_res = candidates.build_candidates(date="2026-12-16", topic="AI", sort="importance", limit=100, relevance="core")
    by_id = {x["id"]: x for x in core_res["items"]}
    assert sid in by_id and by_id[sid]["subject_org_label"] == "GitHub"
    assert by_id[sid]["product_key"] != ""
    assert sid2 in by_id and by_id[sid2]["publisher_key"] == "aws"
    # Adobe three titles are grouped reversibly, preserving all member IDs.
    adobe = [by_id.get(i) for i in adobe_ids if by_id.get(i)]
    assert len(adobe) == 1
    assert set(adobe[0]["related_ids"]) == set(adobe_ids) - {adobe[0]["id"]}
    assert set(adobe[0]["member_ids"]) == set(adobe_ids)
    # Weak relevance is excluded from default core but available via relevance=edge/all.
    assert edge not in by_id
    assert core in by_id and by_id[core]["relevance"] == "core"
    assert nomedia in {x["id"] for x in core_res["items"]}
    edge_res = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="edge", limit=100)
    assert edge in {x["id"] for x in edge_res["items"]}
    all_res = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", limit=100)
    assert edge in {x["id"] for x in all_res["items"]}
    # Lightweight list mode has no claims/source_items.
    light = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", limit=5, view="list")
    assert light["view"] == "list"
    assert light["items"] and "claims" not in light["items"][0]
    assert "media_count" in light["items"][0] and "primary_url" in light["items"][0]
    # Snapshot version is stable on repeated reads (new connection) and changes on write.
    v1 = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", limit=1)["snapshot_version"]
    v2 = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", limit=1)["snapshot_version"]
    assert v1 == v2
    conn = db.connect()
    try:
        add_story(conn, "AI snapshot mutation", source_key="ithome")
        conn.commit()
    finally:
        conn.close()
    v3 = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", limit=1)["snapshot_version"]
    assert v3 != v1


def test_publisher_supplier_metrics_and_claim_gap_states(fresh_db):
    conn = db.connect()
    try:
        # Six AWS-blog events with distinct subjects but same publisher/supplier.
        titles = [
            "AWS 博客以 Deep Insight 为例讲解生产环境 harness 工程",
            "亚马逊 AgentCore 构建人在回路多智能体工作流",
            "Churchill Downs 为肯塔基德比峰值规模准备 Paddock PRO",
            "AgentCore 策略编写支持 Guardrails 新效果",
            "亚马逊 SageMaker AI 推出生成式 AI 在线模型监控",
            "AWS 介绍 Quick 聊天代理的跨系统执行能力",
        ]
        for i, title in enumerate(titles):
            sid, _ = add_story(conn, title, source_key="aws_ml", category="产品应用",
                               keywords=["AWS", "Amazon Bedrock", "AI"], confidence=80 - i,
                               summary=title)
            add_item(conn, sid, "aws_ml", f"https://aws.amazon.com/{i}", title=title)
            add_claim(conn, sid, f"AWS fact {i}", evidence_rows=[])
        conn.commit()
        rep = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", sort="importance", limit=12)
        st = rep["stats"]
        assert st["top12_max_publisher_share"] >= 0.5
        assert st["top12_max_supplier_share"] >= 0.5
        assert st["top12_unique_publishers"] >= 1
        assert st["top12_topic_distribution"]
        # Gap states: unverified no claims vs GitHub self-report vs no qualifying evidence.
        empty_story, _ = add_story(conn, "AI unverified no claims", status="unverified", source_key="ithome",
                                   keywords=["AI"], category="产品应用")
        gh_story, gh_item = add_story(conn, "GitHub repo self report", source_key="github", keywords=["AI"],
                                      category="开源项目")
        gap_story, gap_item = add_story(
            conn, "AI no qualifying evidence", source_key="ithome", keywords=["AI"],
            category="产品应用", item_kwargs={"content": "article body " * 40, "excerpt": "article body " * 10},
        )
        add_claim(conn, gap_story, "Unsupported high claim", evidence_rows=[(gap_item, False, True, "no")], importance=5)
        conn.commit()
    finally:
        conn.close()
    res = candidates.build_candidates(date="2026-12-16", topic="AI", relevance="all", status="all", limit=100)
    rows = {x["id"]: x for x in res["items"]}
    assert rows[empty_story]["claim_state"]["code"] == "not_checked"
    assert rows[gh_story]["claim_state"]["code"] == "repository_self_report"
    assert rows[gap_story]["claim_state"]["code"] == "no_qualifying_evidence"
    # high-score unusable claim must not hide a later usable claim; claims list only has support_count>0
    assert rows[gap_story]["claims"] == []


def test_choose_stories_skips_same_origin_duplicate(fresh_db):
    conn = db.connect()
    try:
        sid_same, _ = add_story(conn, "AI same origin queue", status="unverified", source_key="aihot_all",
                                keywords=["AI"], fetched_at=db.now(), first_seen=db.now())
        add_item(conn, sid_same, "aihot_all", "https://aihot.news/items/q1",
                 title="AI same origin queue", fetched_at=db.now(),
                 raw=json.dumps({"links": {"original": "https://www.ithome.com/q1"}}))
        add_item(conn, sid_same, "ithome", "https://www.ithome.com/q1", title="AI same origin queue", fetched_at=db.now())
        conn.execute("UPDATE stories SET source_count=2,item_count=2,updated_at=?,heat=100 WHERE id=?", (db.now(), sid_same))
        sid_ind, _ = add_story(conn, "AI independent queue", status="unverified", source_key="ithome",
                               keywords=["AI"], fetched_at=db.now(), first_seen=db.now())
        add_item(conn, sid_ind, "ithome", "https://www.ithome.com/q2", title="AI independent queue", fetched_at=db.now())
        add_item(conn, sid_ind, "decoder", "https://the-decoder.com/q2", title="AI independent queue", fetched_at=db.now())
        conn.execute("UPDATE stories SET source_count=2,item_count=2,updated_at=?,heat=10 WHERE id=?", (db.now(), sid_ind))
        conn.commit()
    finally:
        conn.close()
    picked = {r["id"] for r in verify.choose_stories(20)}
    assert sid_same not in picked
    assert sid_ind in picked


def test_contradictory_independent_evidence_and_raw_provenance(fresh_db):
    conn = db.connect()
    try:
        sid, _ = add_story(conn, "AI disputed evidence", source_key="ithome", keywords=["AI"])
        a = add_item(conn, sid, "ithome", "https://www.ithome.com/d1", title="AI disputed evidence")
        b = add_item(conn, sid, "decoder", "https://the-decoder.com/d1/", title="AI disputed evidence")
        c = add_item(conn, sid, "reuters", "https://www.reuters.com/d1", title="AI disputed evidence")
        add_claim(conn, sid, "Disputed fact", evidence_rows=[
            (a, True, True, "supports"), (b, False, True, "rebut 1"), (c, False, True, "rebut 2")])
        verdict = verify.evaluate_story(conn, sid)
        assert verdict["status"] == "disputed"
        assert verdict["verification_kind"] == "conflict"
        # provenance is extracted before raw truncation, even if links appear after 6000 chars
        src = {"key": "aihot_all", "name": "AIHOT", "lang": "zh", "is_primary": 0}
        raw = json.dumps({"links": {"original": "https://www.example.org/original"},
                          "source": {"name": "Example Publisher"}, "pad": "x" * 7000}, ensure_ascii=False)
        iid = ingest.store_item(conn, source=src, url="https://aihot.news/items/big", title="AI big raw",
                                published_at="2026-12-16T01:00:00Z", raw=raw)
        row = conn.execute("SELECT original_url,publisher_key,origin_key,LENGTH(raw) l FROM items WHERE id=?", (iid,)).fetchone()
        assert row["original_url"] == "https://www.example.org/original"
        assert row["publisher_key"] == "example"
        assert row["origin_key"]
        assert row["l"] <= 6000
    finally:
        conn.close()


def test_ai_core_relevance_rules():
    moto = digest.assess_relevance(
        "泄露渲染图显示 Moto G Power 2027 延续织物质感后盖",
        "摩托罗拉 Moto G Power 2027 渲染图, 5000 万像素主摄, 天玑 7300e 芯片",
        ["摩托罗拉", "Moto G Power 2027", "智能手机"],
        "产品应用",
        {},
        "AI",
        source_keys=["androidauthority", "ithome"],
    )
    nvidia_politics = digest.assess_relevance(
        "美商务部长 Lutnick 出席参议院听证会为黄仁勋辩护",
        "美国商务部长在参议院银行委员会作证, 谈及英伟达股价与出口管制",
        ["英伟达", "黄仁勋", "出口管制"],
        "公司商业",
        {},
        "AI",
        source_keys=["techcrunch_ai", "techmeme", "aihot_all"],
    )
    assert moto["relevance"] != "core"
    assert nvidia_politics["relevance"] != "core"
    assert digest.assess_relevance(
        "谷歌报告称AI全球采用不均且年轻人领先", "AI 使用率调查", ["AI采用率"], "经济", {}, "AI"
    )["relevance"] == "core"
    assert digest.assess_relevance(
        "Google Flow 推出可规划剪辑60秒多镜头视频的智能体", "", ["Google Flow"], "产品应用", {}, "AI"
    )["relevance"] == "core"
    assert digest.assess_relevance(
        "Granite Switch 4.1.2 发布，用于增强前沿模型", "官方博客模型更新",
        ["Granite Switch"], "其他", {}, "AI", source_keys=["huggingface"],
    )["relevance"] == "core"
    assert digest.assess_relevance(
        "Enterprise teams now support up to 15,000 members", "",
        ["github"], "科技", {}, "AI", source_keys=["github_changelog"],
    )["relevance"] != "core"
    assert digest.assess_relevance(
        "GitHub Copilot is now generally available in Xcode", "",
        ["GitHub Copilot"], "科技", {}, "AI", source_keys=["github_changelog"],
    )["relevance"] == "core"


def test_digest_excludes_non_core_ai_and_keeps_github_hf(fresh_db):
    conn = db.connect()
    try:
        moto, _ = add_story(
            conn,
            "泄露渲染图显示 Moto G Power 2027 延续织物质感后盖",
            category="产品应用", status="verified", confidence=70,
            published_at="2026-12-18T04:00:00+00:00",
            source_key="androidauthority", keywords=["摩托罗拉", "Moto G Power 2027", "智能手机"],
            summary="摩托罗拉新机渲染图、主摄和处理器信息",
        )
        lutnick, _ = add_story(
            conn,
            "美商务部长Lutnick出席参议院听证会为黄仁勋辩护",
            category="公司商业", status="verified", confidence=70,
            published_at="2026-12-18T04:00:00+00:00",
            source_key="techcrunch_ai", keywords=["英伟达", "黄仁勋", "出口管制"],
            summary="美国商务部长在参议院就英伟达芯片出口管制作证",
        )
        core, _ = add_story(
            conn,
            "OpenAI 发布新的智能体工作流产品",
            category="产品应用", status="verified", confidence=70,
            published_at="2026-12-18T04:00:00+00:00",
            source_key="openai", keywords=["OpenAI", "智能体"],
            summary="OpenAI 发布新的 AI 智能体工作流产品",
        )
        github, _ = add_story(
            conn,
            "GitHub Copilot 新增云端智能体工作流",
            category="产品应用", status="verified", confidence=30,
            published_at="2026-12-18T05:00:00+00:00",
            source_key="github_blog", keywords=["GitHub Copilot", "智能体"],
            summary="GitHub Copilot 新增云端智能体工作流",
        )
        hf, _ = add_story(
            conn,
            "Granite Switch 4.1.2 发布",
            category="其他", status="verified", confidence=30,
            published_at="2026-12-18T05:00:00+00:00",
            source_key="huggingface", keywords=["Granite Switch"],
            summary="Hugging Face 官方博客发布模型更新",
        )
        for i in range(15):
            add_story(
                conn,
                f"AWS SageMaker AI 发布企业智能体能力 {i}",
                category="产品应用", status="verified", confidence=95,
                published_at="2026-12-18T03:00:00+00:00",
                source_key="aws_ml", keywords=["AWS", "SageMaker", "AI"],
                summary="AWS Machine Learning 官方博客发布智能体功能",
            )
        conn.commit()
    finally:
        conn.close()
    result = digest.build_digest("daily", "2026-12-18")
    ai = next((s for s in result["sections"] if s["topic"] == "AI"), {"stories": []})
    ids = {int(s["id"]) for s in ai["stories"]}
    assert moto not in ids
    assert lutnick not in ids
    assert core in ids
    assert github in ids
    assert hf in ids
    sources = [" ".join(s.get("source_names", [])) for s in ai["stories"]]
    assert any("GitHub" in x for x in sources)
    assert any("Hugging Face" in x for x in sources)


def test_source_audit_is_read_only(fresh_db):
    conn = db.connect()
    try:
        add_story(conn, "AI 核心模型发布", source_key="huggingface", category="模型发布", keywords=["AI"])
        add_story(
            conn, "Moto G Power 2027 手机渲染图", source_key="android_general",
            category="产品应用", keywords=["手机"], summary="普通手机硬件泄露",
        )
        conn.commit()
    finally:
        conn.close()
    report = source_audit.audit_sources(days=14)
    assert report["read_only"] is True
    rows = {r["key"]: r for r in report["sources"]}
    assert rows["huggingface"]["suggested_action"] == "official_keep"
    assert rows["android_general"]["ai_core_rate"] < 0.65
    assert rows["android_general"]["suggested_action"] in {
        "downgrade", "other_topic_keep", "insufficient_ai_sample",
    }


def test_political_context_ai_mention_is_edge_unless_official_ai_source():
    rel = digest.assess_relevance(
        "习近平在二十国集团峰会阐述人工智能三个始终有利于主张",
        "", [], "政策监管", {}, "AI",
        source_keys=["chinanews_china", "thepaper"],
    )
    assert rel["relevance"] == "edge"
    assert "political_context" in rel["reasons"]
    official = digest.assess_relevance(
        "OpenAI 发布全球选举后报告",
        "", [], "政策监管", {}, "AI",
        source_keys=["openai"],
    )
    assert official["relevance"] == "core"


def test_rank_items_keeps_github_hf_visible_after_repeated_feed():
    items = [
        {
            "id": i,
            "source_keys": ["aws_ml"],
            "primary_source_key": "aws_ml",
            "importance": 60.0,
        }
        for i in range(1, 31)
    ]
    items.append({
        "id": 999,
        "source_keys": ["huggingface"],
        "primary_source_key": "huggingface",
        "importance": 55.0,
    })
    ranked = ranking.rank_items(
        items,
        id_of=lambda x: int(x["id"]),
        importance_of=lambda x: float(x["importance"]),
        source_weight_of=lambda x: 0.92 if x["id"] == 999 else 0.8,
        github_hf_bonus_topic="AI",
    )
    ids = [int(x["id"]) for x, _ in ranked]
    assert ids.index(999) < 10


def test_llm_merge_cache_and_translation_scope(fresh_db, monkeypatch):
    conn = db.connect()
    try:
        now = db.now()
        first, _ = add_story(
            conn, "Alpha artificial intelligence launch", status="unverified",
            source_key="source_a", fetched_at=now, published_at=now,
        )
        second, _ = add_story(
            conn, "Beta artificial intelligence launch", status="unverified",
            source_key="source_b", fetched_at=now, published_at=now,
        )
        untrusted, _ = add_story(
            conn, "Untrusted English AI story", status="unverified",
            source_key="source_a", fetched_at=now, published_at=now,
            summary="An English summary that is not translated yet.",
        )
        trusted, _ = add_story(
            conn, "Trusted English AI story", status="verified",
            source_key="source_b", fetched_at=now, published_at=now,
            summary="An English summary that should be translated.",
        )
        conn.commit()
    finally:
        conn.close()

    calls: list[str] = []

    async def fake_chat_json(system, user, purpose, **kwargs):
        calls.append(purpose)
        if purpose == "cluster_merge":
            return {"groups": []}
        return {"same": []}

    monkeypatch.setattr(llm, "chat_json", fake_chat_json)
    first_result = asyncio.run(cluster.merge_with_llm())
    assert first_result["merged"] == 0
    first_calls = len(calls)
    assert first_calls >= 1
    second_result = asyncio.run(cluster.merge_with_llm())
    assert second_result["merged"] == 0
    assert len(calls) == first_calls  # cached merge check: no second LLM call

    todo, _, _ = translate._pending(10)
    todo_ids = {r["id"] for r in todo}
    assert trusted in todo_ids
    assert untrusted not in todo_ids
    assert first not in todo_ids and second not in todo_ids


def test_llm_daily_and_cycle_budget_guards(fresh_db, monkeypatch):
    monkeypatch.setattr(config, "BUDGET_STOP_CNY", 100.0)
    monkeypatch.setattr(config, "BUDGET_DAILY_CNY", 0.01)
    monkeypatch.setattr(config, "BUDGET_CYCLE_CNY", 0.5)
    llm._log_call("test", "api", "m", {"cost": {"total": 0.02}}, 0, None)
    with pytest.raises(llm.BudgetExceeded):
        llm._guard()
    monkeypatch.setattr(config, "BUDGET_DAILY_CNY", 0.0)
    monkeypatch.setattr(config, "BUDGET_CYCLE_CNY", 0.01)
    llm.start_cycle(0.0)
    try:
        with pytest.raises(llm.BudgetExceeded):
            llm._guard()
    finally:
        llm.end_cycle()
