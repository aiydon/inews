from __future__ import annotations

import hashlib
import json
from typing import Any

import httpx
import pytest

from server import config, db, iknow, iknow_sync, media


class FakeClient:
    uploads: list[dict[str, Any]] = []

    def __init__(self) -> None:
        self.uploads = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def upload_bytes(self, path: str, data: bytes, **kwargs: Any) -> dict[str, Any]:
        rec = {
            "path": path,
            "size": len(data),
            "file_id": len(FakeClient.uploads) + 1,
            "hash": hashlib.sha256(data).hexdigest(),
            "job_id": len(FakeClient.uploads) + 1,
            "created": True,
            "deduped": False,
            "replayed": False,
            "available": True,
            "moved_to": None,
            "processing": "done" if kwargs.get("parse") else "skipped",
            "text_ok": bool(kwargs.get("parse")),
            "needs_ocr": False,
            "partial": False,
            "errors": {},
            "options": kwargs,
        }
        FakeClient.uploads.append(rec)
        self.uploads.append(rec)
        return rec

    def jobs(self, ids=None, *, limit=100):
        return [
            {"id": int(i), "path": "", "stage": "done", "progress": 1.0, "error": None}
            for i in (ids or [])
        ]

    def stats(self):
        return {"files": 1, "bytes": 1}


def _add_story(conn, title: str, status: str, day: str = "2026-12-18T01:00:00+00:00") -> int:
    cur = conn.execute(
        """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
               primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at)
           VALUES(?,?,?,?,80,10,1,1,?,?,?,?,?,?,?)""",
        (title, "summary", "模型发布", status, "https://example.com/" + str(abs(hash(title))),
         json.dumps(["AI"], ensure_ascii=False), "fp-" + title, day, day, day,
         day if status in {"verified", "mostly"} else None),
    )
    sid = int(cur.lastrowid or 0)
    conn.execute(
        """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
               published_at,fetched_at,lang,is_primary,fingerprint,title_norm,story_id,
               date_status,date_source)
           VALUES('test_source',?,?,?,?,?,?,?,?,?, 'en',0,?,?,?,?,?)""",
        (f"e{sid}", f"https://example.com/{sid}", f"https://example.com/{sid}", title,
         "AI model release summary", "Full article body", "Author", day, day,
         "fp-" + title, title.lower(), sid, "reliable", "feed_published"),
    )
    return sid


@pytest.fixture()
def iknow_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "iknow-test.db")
    monkeypatch.setattr(config, "MEDIA", tmp_path / "media")
    monkeypatch.setattr(config, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "IKNOW_BASE_URL", "http://iknow.local")
    monkeypatch.setattr(config, "IKNOW_API_KEY", "test-key")
    monkeypatch.setattr(config, "IKNOW_PREFIX", "/inews")
    monkeypatch.setattr(config, "IKNOW_CLIENT", "test")
    config.MEDIA.mkdir(parents=True, exist_ok=True)
    FakeClient.uploads = []
    fake = FakeClient()
    monkeypatch.setattr(iknow, "client", lambda: fake)
    db.init_db()
    conn = db.connect()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO sources(key,name,kind,url,home,lang,is_primary,weight,topic)
               VALUES('test_source','Test Source','rss','https://example.com/rss','https://example.com',
                      'en',0,0.6,'AI')"""
        )
        _add_story(conn, "AI model release", "verified")
        _add_story(conn, "AI model update", "mostly")
        _add_story(conn, "AI rumour", "unverified")
        conn.commit()
    finally:
        conn.close()
    return tmp_path, fake


def test_iknow_client_upload_retry_and_nonretryable(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503, json={"detail": "busy", "error_kind": "unavailable",
                                             "retryable": True, "request_id": "r1"})
        return httpx.Response(200, json={"path": request.url.params.get("path"), "file_id": 1,
                                         "hash": "h", "job_id": 1, "processing": "done",
                                         "text_ok": True, "available": True})

    client = iknow.IknowClient(
        "http://iknow.test", "key", client_name="test",
        transport=httpx.MockTransport(handler),
    )
    result = client.upload_bytes("/inews/test/a.md", b"hello", parse=True, submission="sub_123456")
    assert result["path"] == "/inews/test/a.md"
    assert len(calls) == 2
    assert calls[1].headers["authorization"] == "Bearer key"
    assert calls[1].headers["x-iknow-client"] == "test"
    assert calls[1].url.params["submission"] == "sub_123456"
    assert calls[1].url.params["parse"] == "true"

    def conflict(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "exists", "error_kind": "conflict",
                                         "retryable": False, "request_id": "r2"})

    bad = iknow.IknowClient("http://iknow.test", "key", transport=httpx.MockTransport(conflict))
    with pytest.raises(iknow.IknowError) as exc:
        bad.upload_bytes("/inews/test/a.md", b"x", overwrite=False)
    assert exc.value.status_code == 409
    assert exc.value.retryable is False


def test_sync_knowledge_only_uploads_verified_stories_and_digests(iknow_db):
    _tmp_path, _fake = iknow_db
    conn = db.connect()
    try:
        first = iknow_sync.sync_knowledge(conn=conn, workers=1, digest_days=3)
        assert first["stories"]["stories"] == 2  # verified + mostly, not unverified
        assert first["stories"]["checked"] == 1  # compact: one daily document
        assert first["stories"]["uploaded"] == 1
        assert first["digests"]["uploaded"] >= 1
        paths = [u["path"] for u in FakeClient.uploads]
        assert all(p.startswith("/inews/knowledge/") for p in paths)
        assert "/inews/knowledge/stories/2026-12-18.md" in paths
        assert any(p.startswith("/inews/knowledge/digests/") for p in paths)
        assert not any("/inews/media/" in p or "/inews/articles/" in p for p in paths)

        second = iknow_sync.sync_knowledge(conn=conn, workers=1, digest_days=3)
        assert second["stories"]["skipped"] == 1 and second["stories"]["uploaded"] == 0
        assert second["digests"]["uploaded"] == 0

        conn.execute("UPDATE stories SET summary='summary revised' WHERE id=(SELECT id FROM stories WHERE status='verified' LIMIT 1)")
        conn.commit()
        third = iknow_sync.sync_stories(conn=conn, workers=1)
        assert third["uploaded"] == 1
        assert FakeClient.uploads[-1]["path"] == "/inews/knowledge/stories/2026-12-18.md"

        status = iknow_sync.status_summary(conn)
        assert status["enabled"] is True
        assert status["knowledge_stories"] == 2
        assert status["knowledge_days"] == 1
        assert status["local_media_cached"] == 0
    finally:
        conn.close()


def test_media_stays_local_and_never_uploads(iknow_db):
    _tmp_path, _fake = iknow_db
    before = len(FakeClient.uploads)
    stored = media._store_bytes("https://example.com/item", b"abc123", "png")
    path = config.MEDIA / stored["local_path"]
    assert path.read_bytes() == b"abc123"
    assert len(FakeClient.uploads) == before
    assert "iknow_path" not in stored
