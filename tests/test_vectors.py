from __future__ import annotations

import json

import httpx
import numpy as np
import pytest

from server import config, db, vectors


class FakeEmbeddingTransport:
    def __init__(self) -> None:
        self.counter = 0
        self.uploads: dict[str, str] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET" and request.url.path == "/_private":
            return httpx.Response(200, json={"ok": True, "model": "fake-embed", "device": "cpu"})
        if request.url.path == "/_private/upload":
            self.counter += 1
            upload_id = f"up_{self.counter}"
            self.uploads[upload_id] = request.content.decode("utf-8")
            return httpx.Response(200, json={"id": upload_id, "kind": "text"})
        if request.url.path == "/_private/embed":
            ids = json.loads(request.content.decode("utf-8"))
            vectors_out = [_fake_vector(self.uploads[str(x)]) for x in ids]
            return httpx.Response(200, json={"vectors": vectors_out, "dim": 4, "device": "cpu"})
        return httpx.Response(404, json={"detail": "not found"})


def _fake_vector(text: str) -> list[float]:
    low = text.lower()
    if any(term in low for term in ("ai", "模型", "大模型", "人工智能", "智能体")):
        return [0.95, 0.1, 0.0, 0.05]
    if any(term in low for term in ("政治", "政府", "国会", "选举")):
        return [0.05, 0.95, 0.1, 0.0]
    if any(term in low for term in ("财经", "金融", "财报", "市场")):
        return [0.0, 0.05, 0.95, 0.1]
    return [0.05, 0.0, 0.1, 0.95]


def _add_story(
    conn,
    title: str,
    category: str,
    *,
    summary: str = "",
    status: str = "verified",
    keywords: list[str] | None = None,
) -> int:
    cur = conn.execute(
        """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
               primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at)
           VALUES(?,?,?,?,80,10,1,1,?,?,?,?,?,?)""",
        (
            title, summary or f"{title} summary", category, status,
            f"https://example.com/{abs(hash(title))}",
            json.dumps(keywords or [], ensure_ascii=False),
            f"fp-{title}", "2026-12-18T01:00:00+00:00", "2026-12-18T01:00:00+00:00",
            "2026-12-18T01:00:00+00:00",
        ),
    )
    return int(cur.lastrowid or 0)


@pytest.fixture()
def vector_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "vectors-test.db")
    db.init_db()
    return tmp_path / "vectors-test.db"


def test_embedding_client_uploads_raw_text_and_embeds_ids(monkeypatch):
    monkeypatch.setattr(config, "EMBED_BASE_URL", "http://embed.test")
    transport = FakeEmbeddingTransport()
    with vectors.EmbeddingClient("http://embed.test", transport=httpx.MockTransport(transport)) as client:
        matrix, dim, model = client.embed_texts(["AI 模型发布", "政府政策"], batch_size=2)
    assert matrix.shape == (2, 4)
    assert dim == 4
    assert model == "fake-embed"
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0, atol=1e-5)
    assert "AI 模型发布".encode() in [r.content for r in transport.requests if r.url.path == "/_private/upload"]
    embed_requests = [r for r in transport.requests if r.url.path == "/_private/embed"]
    assert len(embed_requests) == 1
    assert json.loads(embed_requests[0].content.decode()) == ["up_1", "up_2"]
    assert "authorization" not in embed_requests[0].headers


def test_embed_pending_domain_orthogonalization_clusters_map_and_related(vector_db, monkeypatch):
    monkeypatch.setattr(config, "EMBED_BASE_URL", "http://embed.test")
    monkeypatch.setattr(config, "CROSS_DOMAIN_PENALTY", 0.25)
    conn = db.connect()
    try:
        ai1 = _add_story(conn, "OpenAI 发布新模型", "模型发布", summary="AI 大模型 推理", keywords=["AI", "大模型"])
        ai2 = _add_story(conn, "Anthropic 更新智能体", "产品应用", summary="AI 智能体", keywords=["AI", "智能体"])
        pol = _add_story(conn, "国会选举政府政策", "政治", summary="政治 政府 国会 选举", keywords=["政治"])
        fin = _add_story(conn, "金融财报市场观察", "财经", summary="财经 金融 市场", keywords=["财经"])
        _add_story(conn, "年度汉字文化活动", "文化", summary="文化活动", keywords=["文化"])
        conn.commit()
        transport = FakeEmbeddingTransport()
        client = vectors.EmbeddingClient("http://embed.test", transport=httpx.MockTransport(transport))
        first = vectors.embed_pending(conn, client=client)
        assert first["embedded"] == 5
        assert first["rebuild"]["stories"] == 5
        second = vectors.embed_pending(conn, client=client)
        assert second["embedded"] == 0
        status = vectors.status_summary(conn)
        assert status["indexed"] == 5
        assert status["domains"] >= 4
        assert status["clusters"] >= 4

        rows = conn.execute(
            "SELECT story_id,domain,orth_vector,x,y,cluster_id,cluster_label FROM story_vectors"
        ).fetchall()
        by_id = {int(r["story_id"]): r for r in rows}
        assert by_id[ai1]["domain"] == "AI"
        assert by_id[pol]["domain"] == "政治"
        assert by_id[fin]["domain"] == "财经"
        assert by_id[pol]["x"] == pytest.approx(float(by_id[pol]["x"]))
        # Cross-domain orthogonalization removes other-domain centroid projections.
        def vec(sid: int) -> np.ndarray:
            return np.frombuffer(by_id[sid]["orth_vector"], dtype="<f4").astype(np.float32)
        assert abs(float(np.dot(vec(ai1), vec(pol)))) < 0.05
        assert abs(float(np.dot(vec(ai1), vec(fin)))) < 0.05

        related = vectors.related_stories(conn, ai1, limit=3, same_domain=True)
        assert related and related[0]["id"] == ai2
        assert related[0]["same_domain"] is True
        cross = vectors.related_stories(conn, ai1, limit=3, same_domain=False)
        assert any(not x["same_domain"] for x in cross)

        search = vectors.semantic_search(conn, "AI 模型智能体", limit=3, client=client)
        assert search["query_domain"] == "AI"
        assert search["hits"][0]["id"] in {ai1, ai2}
        assert all(h["domain"] == "AI" for h in search["hits"][:2])

        data = vectors.map_data(conn, limit=20)
        assert data["total"] == 5
        assert len(data["points"]) == 5
        assert len(data["domains"]) >= 4
        assert all(-1.0 <= p["x"] <= 1.0 and -1.0 <= p["y"] <= 1.0 for p in data["points"])
        assert all(p["cluster_id"] >= 1 for p in data["points"])
        # Only verified/mostly stories are eligible; unverified is ignored.
        _add_story(conn, "未核实 AI 传闻", "模型发布", status="unverified")
        conn.commit()
        assert vectors.status_summary(conn)["eligible"] == 5
    finally:
        conn.close()
