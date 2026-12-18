from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import httpx

from . import config

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = 60.0


class IknowError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 0, error_kind: str = "",
                 retryable: bool = False, request_id: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_kind = error_kind
        self.retryable = retryable
        self.request_id = request_id


def enabled() -> bool:
    return bool(config.IKNOW_BASE_URL and config.IKNOW_API_KEY)


def submission_id(kind: str, key: str, content_hash: str) -> str:
    raw = f"inews:{config.IKNOW_PREFIX}:{kind}:{key}:{content_hash}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"inews-{kind}-{digest}"


def content_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class IknowClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        client_name: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or config.IKNOW_BASE_URL).rstrip("/")
        self.api_key = api_key or config.IKNOW_API_KEY
        if not self.base_url or not self.api_key:
            raise IknowError("iknow is not configured (IKNOW_BASE_URL / IKNOW_API_KEY)")
        self.client_name = client_name or config.IKNOW_CLIENT
        self.timeout = timeout
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout, connect=10.0),
            follow_redirects=True,
            transport=transport,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "x-iknow-client": self.client_name,
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> IknowClient:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def _error_from(self, response: httpx.Response) -> IknowError:
        body: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                body = parsed
        except Exception:
            body = {}
        detail = str(body.get("detail") or response.text[:300] or f"HTTP {response.status_code}")
        return IknowError(
            detail,
            status_code=response.status_code,
            error_kind=str(body.get("error_kind") or ""),
            retryable=bool(body.get("retryable")) or response.status_code in RETRYABLE_STATUS,
            request_id=str(body.get("request_id") or response.headers.get("x-request-id") or ""),
        )

    def _request(self, method: str, path: str, *, retries: int = 3, **kwargs: Any) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                response = self._client.request(method, path, **kwargs)
            except httpx.TransportError as exc:
                last_error = IknowError(f"iknow transport error: {type(exc).__name__}: {exc}", retryable=True)
            else:
                if response.status_code < 400:
                    return response
                error = self._error_from(response)
                if not error.retryable or attempt == retries - 1:
                    raise error
                last_error = error
            if attempt < retries - 1:
                time.sleep(0.25 * (2 ** attempt))
        if isinstance(last_error, IknowError):
            raise last_error
        raise IknowError(f"iknow request failed: {last_error}")

    def whoami(self) -> dict[str, Any]:
        return self._request("GET", "/whoami").json()

    def stats(self) -> dict[str, Any]:
        return self._request("GET", "/stats").json()

    def upload_bytes(
        self,
        path: str,
        data: bytes,
        *,
        parse: bool = True,
        submission: str | None = None,
        overwrite: bool = False,
        wait: bool = False,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        if not path.startswith("/"):
            path = "/" + path
        digest = content_sha256(data)
        sub = submission or submission_id("file", path, digest)
        params: dict[str, str] = {
            "path": path,
            "parse": "true" if parse else "false",
            "submission": sub,
        }
        if overwrite:
            params["overwrite"] = "true"
        if wait:
            params["wait"] = "true"
        response = self._request(
            "POST", "/files", params=params, content=data,
            headers={"Content-Type": content_type, "Content-Length": str(len(data))},
            retries=4,
        )
        return response.json()

    def upload_file(
        self,
        path: str,
        local_path: str | Path,
        *,
        parse: bool = True,
        submission: str | None = None,
        overwrite: bool = False,
        wait: bool = False,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        p = Path(local_path)
        data = p.read_bytes()
        if not submission:
            submission = submission_id("file", path, content_sha256(data))
        return self.upload_bytes(
            path, data, parse=parse, submission=submission,
            overwrite=overwrite, wait=wait, content_type=content_type,
        )

    def jobs(self, ids: Iterable[int] | None = None, *, limit: int = 100) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": max(1, min(500, int(limit)))}
        if ids is not None:
            vals = [int(x) for x in ids]
            if vals:
                params["ids"] = ",".join(str(x) for x in vals[:500])
        response = self._request("GET", "/jobs", params=params)
        data = response.json()
        return data if isinstance(data, list) else []

    def retry_job(self, job_id: int) -> dict[str, Any]:
        return self._request("POST", f"/jobs/{int(job_id)}/retry").json()

    def wait_job(self, job_id: int, *, timeout: float = 120.0, poll: float = 0.5,
                 retry_failed: bool = True) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        retried = False
        while True:
            jobs = self.jobs([job_id], limit=1)
            job = jobs[0] if jobs else None
            if job and job.get("stage") in {"done", "failed"}:
                if job.get("stage") == "failed" and retry_failed and not retried:
                    retried = True
                    try:
                        self.retry_job(job_id)
                    except IknowError:
                        pass
                    time.sleep(0.3)
                    continue
                return job
            if time.monotonic() >= deadline:
                return job or {"id": job_id, "stage": "timeout"}
            time.sleep(poll)

    def search(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        prefix: str | None = None,
        limit: int = 20,
        offset: int = 0,
        modality: str = "all",
        glob: str | None = None,
        name: str | None = None,
        min_score: float | None = None,
        drop_below: bool = False,
        paths: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "query": query,
            "mode": mode,
            "limit": max(1, min(100, int(limit))),
            "offset": max(0, int(offset)),
            "modality": modality,
            "drop_below": drop_below,
        }
        if prefix:
            body["prefix"] = prefix
        if glob:
            body["glob"] = glob
        if name:
            body["name"] = name
        if min_score is not None:
            body["min_score"] = float(min_score)
        if paths is not None:
            body["paths"] = paths
        response = self._request("POST", "/search", json=body)
        return response.json()

    def read_text(self, path: str, *, mode: str = "text", offset: int = 0,
                  limit: int = 4000) -> dict[str, Any]:
        response = self._request(
            "GET", "/file/read",
            params={"path": path, "mode": mode, "offset": int(offset), "limit": int(limit)},
        )
        return response.json()

    def read_all(self, path: str, *, mode: str = "text", max_chars: int = 200_000) -> str:
        parts: list[str] = []
        offset = 0
        total = 0
        while total < max_chars:
            data = self.read_text(path, mode=mode, offset=offset, limit=min(20000, max_chars - total))
            text = str(data.get("text") or "")
            if text:
                parts.append(text)
                total += len(text)
            next_offset = data.get("next_offset")
            if next_offset is None:
                break
            offset = int(next_offset)
        return "".join(parts)

    def meta(self, path: str) -> dict[str, Any]:
        return self._request("GET", "/file/meta", params={"path": path}).json()

    def file_bytes(self, path: str, *, range_header: str | None = None) -> tuple[int, dict[str, str], bytes]:
        headers: dict[str, str] = {}
        if range_header:
            headers["Range"] = range_header
        response = self._client.get("/file", params={"path": path, "mode": "file"}, headers=headers)
        if response.status_code >= 400 and response.status_code not in {416}:
            raise self._error_from(response)
        out_headers = {
            "content-type": response.headers.get("content-type") or "application/octet-stream",
            "accept-ranges": response.headers.get("accept-ranges") or "bytes",
        }
        for key in ("content-range", "etag", "last-modified"):
            if response.headers.get(key):
                out_headers[key] = str(response.headers.get(key))
        return response.status_code, out_headers, response.content

    def delete(self, path: str, *, confirm: bool = True) -> dict[str, Any]:
        response = self._request("DELETE", "/files", params={"path": path, "confirm": "true" if confirm else "false"})
        return response.json() if response.content else {}

    def browse(self, prefix: str = "/", *, page: int = 1, limit: int = 500) -> dict[str, Any]:
        return self._request(
            "GET", "/browse", params={"prefix": prefix, "page": int(page), "limit": int(limit)}
        ).json()

    def manifest(self, prefix: str = "/", *, limit: int = 500) -> dict[str, Any]:
        return self._request(
            "GET", "/manifest", params={"prefix": prefix, "limit": int(limit)}
        ).json()


def client() -> IknowClient:
    return IknowClient()


def json_dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)
