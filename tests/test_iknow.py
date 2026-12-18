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
        }
        rec["options"] = kwargs
        FakeClient.uploads.append(rec)
        self.uploads.append(rec)
        return rec

    def jobs(self, ids=None, *, limit=100):
        return [
            {"id": int(i), "path": "", "stage": "done", "progress": 1.0, "error": None}
            for i in (ids or [])
        ]

    def wait_job(self, job_id: int, **_kwargs):
        return {"id": job_id, "stage": "done", "progress": 1.0, "error": None}

    def search(self, query: str, **kwargs: Any):
        return {"query": query, "mode": kwargs.get("mode", "hybrid"), "hits": [], "media": [],
                "total": 0, "limit": kwargs.get("limit", 20), "offset": kwargs.get("offset", 0),
                "has_more": False, "displayable": 0, "truncated": False, "total_is_exact": True}

    def stats(self):
        return {"files": 1, "bytes": 1}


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
        conn.execute(
            """INSERT INTO stories(title,summary,category,status,confidence,heat,source_count,item_count,
                   primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at)
               VALUES('AI model release','summary','模型发布','verified',80,10,1,1,
                      'https://example.com/a',?,?,?,?,?,?)""",
            (json.dumps(["AI"], ensure_ascii=False), "fp1",
             "2026-12-18T01:00:00+00:00", "2026-12-18T01:00:00+00:00",
             "2026-12-18T01:00:00+00:00", "2026-12-18T01:00:00+00:00"),
        )
        sid = int(conn.execute("SELECT id FROM stories ORDER BY id DESC LIMIT 1").fetchone()[0])
        conn.execute(
            """INSERT INTO items(source_key,external_id,url,canonical_url,title,excerpt,content,author,
                   published_at,fetched_at,lang,is_primary,fingerprint,title_norm,story_id,
                   date_status,date_source)
               VALUES('test_source','e1','https://example.com/a','https://example.com/a',
                      'AI model release','AI model release summary','Full article body',
                      'Author','2026-12-18T01:00:00+00:00','2026-12-18T01:00:00+00:00',
                      'en',0,'fp1','ai model release',?,?,?)""",
            (sid, "reliable", "feed_published"),
        )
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


def test_sync_articles_media_stories_and_prune(iknow_db):
    tmp_path, fake = iknow_db
    conn = db.connect()
    try:
        item = dict(conn.execute("SELECT i.*, s.name source_name FROM items i LEFT JOIN sources s ON s.key=i.source_key").fetchone())
        assert iknow_sync.article_path(item) == f"/inews/articles/2026-12-18/test_source/{item['id']}.md"
        first = iknow_sync.sync_articles(conn=conn, workers=1)
        assert first["uploaded"] == 1 and first["failed"] == 0
        assert any(u["path"].startswith("/inews/articles/2026-12-18/test_source/") for u in FakeClient.uploads)
        upload = FakeClient.uploads[0]
        assert upload["options"]["parse"] is True
        assert upload["options"]["overwrite"] is True

        second = iknow_sync.sync_articles(conn=conn, workers=1)
        assert second["skipped"] == 1 and second["uploaded"] == 0

        conn.execute("UPDATE items SET content=? WHERE id=?", ("Full article body revised", item["id"]))
        conn.commit()
        third = iknow_sync.sync_articles(conn=conn, workers=1)
        assert third["uploaded"] == 1
        assert FakeClient.uploads[-1]["path"] == upload["path"]
        assert FakeClient.uploads[-1]["hash"] != upload["hash"]

        # Media upload sets iknow path and removes local file only after verified upload.
        media_file = config.MEDIA / "ab" / "test.jpg"
        media_file.parent.mkdir(parents=True, exist_ok=True)
        media_file.write_bytes(b"fake-image")
        conn.execute(
            """INSERT INTO media(canonical_url,url,kind,mime,bytes,local_path,status,created_at,updated_at)
               VALUES('https://example.com/img.jpg','https://example.com/img.jpg','image','image/jpeg',
                      10,'ab/test.jpg','cached',?,?)""",
            (db.now(), db.now()),
        )
        mid = int(conn.execute("SELECT id FROM media ORDER BY id DESC LIMIT 1").fetchone()[0])
        conn.commit()
        mres = iknow_sync.sync_media(conn=conn, prune_local=True, workers=1)
        assert mres["uploaded"] == 1 and mres["pruned"] == 1
        row = conn.execute("SELECT iknow_path, storage_backend FROM media WHERE id=?", (mid,)).fetchone()
        assert row["iknow_path"] == "/inews/media/ab/test.jpg"
        assert row["storage_backend"] == "iknow"
        assert not media_file.exists()
        assert any(u["path"] == "/inews/media/ab/test.jpg" and u["options"]["parse"] is False for u in FakeClient.uploads)

        sres = iknow_sync.sync_stories(conn=conn, workers=1)
        assert sres["uploaded"] == 1 and sres["failed"] == 0
        assert any("/inews/stories/2026-12-18/" in u["path"] for u in FakeClient.uploads)
        conn.commit()
    finally:
        conn.close()


def test_media_store_bytes_does_not_write_local(iknow_db):
    tmp_path, _fake = iknow_db
    stored = media._store_bytes("https://example.com/item", b"abc123", "png")
    assert stored["storage_backend"] == "iknow"
    assert stored["iknow_path"].startswith("/inews/media/")
    assert not (config.MEDIA / stored["local_path"]).exists()
    upload = FakeClient.uploads[-1]
    assert upload["path"] == stored["iknow_path"]
    assert upload["options"]["parse"] is False
    assert upload["options"]["overwrite"] is True
