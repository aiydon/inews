from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

import httpx
import numpy as np

from . import config, db, digest, taxonomy


class EmbeddingError(RuntimeError):
    """Embedding service failure (URL is intentionally not exposed)."""


DEFAULT_DOMAIN = "其他"
VECTOR_STATUSES = config.TRUSTED_STATUSES
EMBED_TEXT_LIMIT = config.EMBED_TEXT_LIMIT
CLUSTER_MAX_PER_DOMAIN = config.EMBED_CLUSTER_MAX_PER_DOMAIN
CLUSTER_ITERATIONS = config.EMBED_CLUSTER_ITERATIONS


def configured() -> bool:
    return bool(config.EMBED_BASE_URL)


def _normalize_vector(vector: np.ndarray) -> np.ndarray:
    arr = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12:
        return np.zeros_like(arr, dtype=np.float32)
    return (arr / norm).astype(np.float32)


def _normalize_matrix(matrix: np.ndarray) -> np.ndarray:
    arr = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms <= 1e-12] = 1.0
    return (arr / norms).astype(np.float32)


def _vector_blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def _blob_vector(blob: bytes, dim: int | None = None) -> np.ndarray:
    arr = np.frombuffer(blob, dtype="<f4").astype(np.float32, copy=True)
    if dim and arr.size != dim:
        raise EmbeddingError("stored vector dimension mismatch")
    return arr


class EmbeddingClient:
    """Client for the local private embedding service."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = str(base_url or config.EMBED_BASE_URL or "").rstrip("/")
        if not self.base_url:
            raise EmbeddingError("EMBED_BASE_URL is not configured")
        self.timeout = float(timeout or config.EMBED_TIMEOUT_SEC)
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.timeout, connect=config.EMBED_CONNECT_TIMEOUT_SEC),
            follow_redirects=True,
            trust_env=False,
            transport=transport,
        )
        self._model = ""

    def __enter__(self) -> EmbeddingClient:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _post(self, path: str, **kwargs: Any) -> dict[str, Any]:
        last: Exception | None = None
        for attempt in range(max(1, config.EMBED_RETRIES)):
            try:
                response = self._client.post(path, **kwargs)
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise EmbeddingError("invalid embedding response")
                return data
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last = exc
                if attempt + 1 < max(1, config.EMBED_RETRIES):
                    continue
                break
        raise EmbeddingError(f"embedding request failed: {type(last).__name__ if last else 'unknown'}")

    def status(self) -> dict[str, Any]:
        response = self._client.get("/_private")
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            self._model = str(data.get("model") or "")
            return data
        return {}

    def _upload_text(self, text: str) -> str:
        data = self._post(
            "/_private/upload",
            params={"kind": "text"},
            content=text.encode("utf-8"),
            headers={"Content-Type": "application/octet-stream"},
        )
        upload_id = str(data.get("id") or "")
        if not upload_id:
            raise EmbeddingError("embedding upload returned no id")
        return upload_id

    def embed_texts(
        self,
        texts: Sequence[str],
        *,
        batch_size: int | None = None,
    ) -> tuple[np.ndarray, int, str]:
        values = [str(text or "") for text in texts]
        if not values:
            return np.zeros((0, 0), dtype=np.float32), 0, self._model
        if not self._model:
            try:
                self.status()
            except Exception:
                # Status is optional metadata; embedding still works without model name.
                self._model = ""
        batch = max(1, int(batch_size or config.EMBED_BATCH_SIZE))
        rows: list[np.ndarray] = []
        dim = 0
        for start in range(0, len(values), batch):
            chunk = values[start:start + batch]
            ids = [self._upload_text(text) for text in chunk]
            payload = self._post("/_private/embed", json=ids)
            vectors = payload.get("vectors")
            if not isinstance(vectors, list) or len(vectors) != len(chunk):
                raise EmbeddingError("embedding response length mismatch")
            arr = np.asarray(vectors, dtype=np.float32)
            if arr.ndim != 2 or arr.shape[1] <= 0:
                raise EmbeddingError("invalid embedding vectors")
            dim = int(payload.get("dim") or arr.shape[1])
            if arr.shape[1] != dim:
                dim = arr.shape[1]
            rows.append(_normalize_matrix(arr))
        if not rows:
            return np.zeros((0, dim), dtype=np.float32), dim, self._model
        return np.vstack(rows).astype(np.float32), dim, self._model


def story_domain(story: dict[str, Any], term_domains: dict[str, str]) -> str:
    keywords = db.json_load(story.get("keywords_json"), [])
    if not isinstance(keywords, list):
        keywords = []
    title = str(story.get("title_zh") or story.get("title") or "")
    summary = str(story.get("summary_zh") or story.get("summary") or "")
    return digest._domain_for(
        title, summary, keywords, str(story.get("category") or ""), term_domains
    ) or DEFAULT_DOMAIN


def story_embedding_text(story: dict[str, Any], conn=None) -> str:
    title = str(story.get("title_zh") or story.get("title") or "").strip()
    summary = str(story.get("summary_zh") or story.get("summary") or "").strip()
    keywords = db.json_load(story.get("keywords_json"), [])
    if not isinstance(keywords, list):
        keywords = []
    parts = [title, summary]
    if keywords:
        parts.append("关键词: " + "、".join(str(k) for k in keywords[:8]))
    if conn is not None and story.get("id"):
        rows = conn.execute(
            "SELECT text FROM claims WHERE story_id=? AND status='supported' ORDER BY importance DESC,id LIMIT 3",
            (story["id"],),
        ).fetchall()
        if rows:
            parts.append("支持性声明: " + "；".join(str(r["text"]) for r in rows))
    text = "\n".join(p for p in parts if p)
    return text[:EMBED_TEXT_LIMIT]


def _story_candidates(conn, *, limit: int | None, force: bool) -> list[dict[str, Any]]:
    marks = ",".join("?" for _ in VECTOR_STATUSES)
    rows = conn.execute(
        f"""SELECT s.*
            FROM stories s
            LEFT JOIN story_vectors sv ON sv.story_id=s.id
            WHERE s.status IN ({marks})
              AND (sv.story_id IS NULL OR COALESCE(sv.content_hash,'')!='')
            ORDER BY COALESCE(NULLIF(s.first_published_at,''), s.first_seen) DESC, s.id DESC""",
        tuple(VECTOR_STATUSES),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        story = dict(row)
        text = story_embedding_text(story, conn)
        if not text.strip():
            continue
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = conn.execute(
            "SELECT content_hash FROM story_vectors WHERE story_id=?", (story["id"],)
        ).fetchone()
        if not force and existing and existing["content_hash"] == content_hash:
            continue
        story["_embedding_text"] = text
        story["_content_hash"] = content_hash
        out.append(story)
        if limit and len(out) >= limit:
            break
    return out


def embed_pending(
    conn=None,
    *,
    limit: int | None = None,
    force: bool = False,
    client: EmbeddingClient | None = None,
    rebuild: bool = True,
) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    counts = {"checked": 0, "embedded": 0, "skipped": 0, "failed": 0, "rebuild": {}}
    try:
        candidates = _story_candidates(conn, limit=limit, force=force)
        counts["checked"] = len(candidates)
        if not candidates:
            return counts
        if not client and not configured():
            counts["skipped"] = len(candidates)
            return counts
        own_client = client is None
        active_client = client or EmbeddingClient()
        try:
            texts = [c["_embedding_text"] for c in candidates]
            vectors, dim, model = active_client.embed_texts(texts)
            knowledges = []
            for story in candidates:
                kws = db.json_load(story.get("keywords_json"), [])
                if not isinstance(kws, list):
                    kws = []
                title = str(story.get("title_zh") or story.get("title") or "")
                summary = str(story.get("summary_zh") or story.get("summary") or "")
                knowledges.append({
                    "title": title,
                    "summary": summary,
                    "text": f"{title}\n{summary}",
                    "keywords": kws,
                    "category": str(story.get("category") or ""),
                })
            classes = taxonomy.classify_entries_cached(conn, knowledges, client=active_client)
            now = db.now()
            for story, vector, cls in zip(candidates, vectors, classes, strict=False):
                domain = str(cls.get("domain") or "社会")
                conn.execute(
                    """INSERT INTO story_vectors(
                           story_id,domain,model,dim,vector,orth_vector,content_hash,
                           x,y,cluster_id,cluster_label,updated_at)
                       VALUES(?,?,?,?,?,?,?,0,0,-1,'',?)
                       ON CONFLICT(story_id) DO UPDATE SET
                           domain=excluded.domain,model=excluded.model,dim=excluded.dim,
                           vector=excluded.vector,orth_vector=excluded.orth_vector,
                           content_hash=excluded.content_hash,updated_at=excluded.updated_at""",
                    (
                        story["id"], domain, model, dim, _vector_blob(vector),
                        _vector_blob(vector), story["_content_hash"], now,
                    ),
                )
                counts["embedded"] += 1
            conn.commit()
            if rebuild and counts["embedded"]:
                counts["rebuild"] = rebuild_index(conn)
        finally:
            if own_client:
                active_client.close()
        return counts
    finally:
        if own:
            conn.close()


def _domain_basis(conn) -> tuple[list[str], list[np.ndarray], dict[str, np.ndarray]]:
    rows = conn.execute("SELECT domain,centroid FROM vector_domains ORDER BY domain").fetchall()
    names: list[str] = []
    basis: list[np.ndarray] = []
    for row in rows:
        vector = _normalize_vector(_blob_vector(row["centroid"]))
        if float(np.linalg.norm(vector)) <= 1e-12:
            continue
        residual = vector.copy()
        for existing in basis:
            residual -= float(np.dot(residual, existing)) * existing
        norm = float(np.linalg.norm(residual))
        if norm <= 1e-8:
            continue
        basis.append((residual / norm).astype(np.float32))
        names.append(str(row["domain"]))
    return names, basis, dict(zip(names, basis, strict=False))


def _orthogonalize(vector: np.ndarray, domain: str, basis: list[tuple[str, np.ndarray]]) -> np.ndarray:
    residual = np.asarray(vector, dtype=np.float32).copy()
    for other_domain, unit in basis:
        if other_domain == domain:
            continue
        residual -= float(np.dot(residual, unit)) * unit
    norm = float(np.linalg.norm(residual))
    if norm <= 1e-8:
        return _normalize_vector(vector)
    return (residual / norm).astype(np.float32)


def _domain_basis_pairs(conn) -> list[tuple[str, np.ndarray]]:
    names, basis, _ = _domain_basis(conn)
    return list(zip(names, basis, strict=False))


def _cluster_label(stories: list[dict[str, Any]], domain: str) -> str:
    counts: Counter[str] = Counter()
    generic = {
        "AI", "ai", "人工智能", "大模型", "模型发布", "产品应用", "研究论文", "开源项目",
        "硬件算力", "公司商业", "政策监管", "政治", "经济", "文化", "观点分析", "其他",
        "科技", "财经", "社会", "科学", "数学", "区域", "军事", "热榜",
    }
    for story in stories:
        keywords = db.json_load(story.get("keywords_json"), [])
        if isinstance(keywords, list):
            for kw in keywords:
                term = str(kw).strip()
                if len(term) >= 2 and term not in generic:
                    counts[term] += 1
        if not counts:
            for token in str(story.get("title_zh") or story.get("title") or "").split():
                if len(token) >= 2:
                    counts[token] += 1
    top = [term for term, _ in counts.most_common(2)]
    return f"{domain} · {' / '.join(top)}" if top else domain or DEFAULT_DOMAIN


def _kmeans(points: np.ndarray, k: int) -> np.ndarray:
    n = points.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.int32)
    k = max(1, min(k, n))
    if k == 1:
        return np.zeros(n, dtype=np.int32)
    centers = [points[0].copy()]
    for _ in range(1, k):
        distances = np.min(
            np.stack([np.linalg.norm(points - center, axis=1) for center in centers], axis=0),
            axis=0,
        )
        next_idx = int(np.argmax(distances))
        centers.append(points[next_idx].copy())
    centers_arr = np.stack(centers, axis=0).astype(np.float32)
    labels = np.zeros(n, dtype=np.int32)
    for _ in range(CLUSTER_ITERATIONS):
        distances = np.stack(
            [np.linalg.norm(points - center, axis=1) for center in centers_arr], axis=1
        )
        new_labels = np.argmin(distances, axis=1).astype(np.int32)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for idx in range(k):
            members = points[labels == idx]
            if len(members):
                centers_arr[idx] = members.mean(axis=0)
            else:
                # Keep deterministic non-empty centers on sparse domains.
                centers_arr[idx] = points[idx % n]
    return labels


def _domain_layout_2d(matrix: np.ndarray, domains: list[str]) -> np.ndarray:
    """Separate domains visually while keeping local PCA structure inside each domain."""
    coords = np.zeros((matrix.shape[0], 2), dtype=np.float32)
    unique = sorted(set(domains))
    count = len(unique)
    if count == 0:
        return coords
    anchors: dict[str, tuple[float, float]] = {}
    for index, domain in enumerate(unique):
        angle = (2.0 * math.pi * index / count) - math.pi / 2
        anchors[domain] = (math.cos(angle) * 0.58, math.sin(angle) * 0.58)
    for domain in unique:
        idx = [i for i, value in enumerate(domains) if value == domain]
        local = _pca_2d(matrix[idx])
        if len(idx) > 1:
            local = local - local.mean(axis=0, keepdims=True)
            scale = float(np.max(np.abs(local)))
            if scale > 1e-12:
                local = local / scale * 0.34
        anchor_x, anchor_y = anchors[domain]
        for j, point_idx in enumerate(idx):
            coords[point_idx, 0] = float(np.clip(anchor_x + float(local[j, 0]), -0.96, 0.96))
            coords[point_idx, 1] = float(np.clip(anchor_y + float(local[j, 1]), -0.96, 0.96))
    return coords


def _pca_2d(matrix: np.ndarray) -> np.ndarray:
    n = matrix.shape[0]
    if n == 0:
        return np.zeros((0, 2), dtype=np.float32)
    if n == 1:
        return np.zeros((1, 2), dtype=np.float32)
    centered = matrix - matrix.mean(axis=0, keepdims=True)
    try:
        u, singular, vt = np.linalg.svd(centered, full_matrices=False)
        coords = np.zeros((n, 2), dtype=np.float32)
        if len(singular) >= 1:
            coords[:, 0] = u[:, 0] * singular[0]
        if len(singular) >= 2:
            coords[:, 1] = u[:, 1] * singular[1]
    except np.linalg.LinAlgError:
        coords = np.zeros((n, 2), dtype=np.float32)
    scale = float(np.max(np.abs(coords)))
    if scale > 1e-12:
        coords = coords / scale
    return coords.astype(np.float32)


def rebuild_index(conn=None) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute(
            """SELECT sv.story_id, sv.domain, sv.dim, sv.vector, s.title, s.title_zh,
                      s.summary, s.summary_zh, s.keywords_json, s.category, s.status,
                      s.first_published_at, s.first_seen
               FROM story_vectors sv JOIN stories s ON s.id=sv.story_id
               ORDER BY sv.story_id"""
        ).fetchall()
        if not rows:
            conn.execute("DELETE FROM vector_clusters")
            conn.execute("DELETE FROM vector_domains")
            db.meta_set(conn, "vectors_indexed_at", db.now())
            return {"stories": 0, "domains": 0, "clusters": 0, "dim": 0}
        dim = int(rows[0]["dim"] or 0)
        vectors = []
        for row in rows:
            vec = _blob_vector(row["vector"])
            if not dim:
                dim = int(vec.size)
            vectors.append(_normalize_vector(vec))
        matrix = np.stack(vectors, axis=0).astype(np.float32)
        domains = [str(row["domain"] or DEFAULT_DOMAIN) for row in rows]
        unique_domains = sorted(set(domains))
        centroids: dict[str, np.ndarray] = {}
        for domain in unique_domains:
            idx = [i for i, d in enumerate(domains) if d == domain]
            centroid = _normalize_vector(matrix[idx].mean(axis=0))
            if float(np.linalg.norm(centroid)) > 1e-12:
                centroids[domain] = centroid
        basis: list[tuple[str, np.ndarray]] = []
        for domain in sorted(centroids):
            residual = centroids[domain].copy()
            for _, unit in basis:
                residual -= float(np.dot(residual, unit)) * unit
            norm = float(np.linalg.norm(residual))
            if norm > 1e-8:
                basis.append((domain, (residual / norm).astype(np.float32)))
        orth = np.stack(
            [_orthogonalize(matrix[i], domains[i], basis) for i in range(len(rows))],
            axis=0,
        ).astype(np.float32)
        coords = _domain_layout_2d(orth, domains)
        now = db.now()
        conn.execute("DELETE FROM vector_clusters")
        conn.execute("DELETE FROM vector_domains")
        domain_centroids_to_store: dict[str, tuple[int, np.ndarray]] = {}
        for domain in sorted(set(domains)):
            idx = [i for i, d in enumerate(domains) if d == domain]
            centroid = _normalize_vector(matrix[idx].mean(axis=0))
            domain_centroids_to_store[domain] = (len(idx), centroid)
            conn.execute(
                "INSERT INTO vector_domains(domain,size,centroid,updated_at) VALUES(?,?,?,?)",
                (domain, len(idx), _vector_blob(centroid), now),
            )
        cluster_records: list[dict[str, Any]] = []
        cluster_map: dict[int, tuple[int, str]] = {}
        cluster_sizes: Counter[str] = Counter()
        next_cluster_id = 1
        for domain in sorted(set(domains)):
            idx = [i for i, d in enumerate(domains) if d == domain]
            cluster_sizes[domain] += len(idx)
            k = max(1, min(CLUSTER_MAX_PER_DOMAIN, int(round(math.sqrt(max(1, len(idx)) / 4)))))
            labels = _kmeans(orth[idx], k)
            for local_label in sorted(set(int(x) for x in labels)):
                members = [idx[j] for j in range(len(idx)) if int(labels[j]) == local_label]
                if not members:
                    continue
                label = _cluster_label([dict(rows[j]) for j in members], domain)
                centroid = _normalize_vector(orth[members].mean(axis=0))
                cluster_id = next_cluster_id
                next_cluster_id += 1
                cluster_records.append({
                    "id": cluster_id, "domain": domain, "label": label,
                    "size": len(members), "centroid": centroid,
                })
                for member_idx in members:
                    cluster_map[member_idx] = (cluster_id, label)
        for rec in cluster_records:
            conn.execute(
                """INSERT INTO vector_clusters(id,domain,label,size,centroid,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (rec["id"], rec["domain"], rec["label"], rec["size"],
                 _vector_blob(rec["centroid"]), now),
            )
        update_rows = []
        for i, row in enumerate(rows):
            cid, label = cluster_map.get(i, (-1, ""))
            update_rows.append((
                _vector_blob(orth[i]), float(coords[i, 0]), float(coords[i, 1]),
                cid, label, row["story_id"],
            ))
        conn.executemany(
            """UPDATE story_vectors SET orth_vector=?,x=?,y=?,cluster_id=?,cluster_label=?
               WHERE story_id=?""",
            update_rows,
        )
        db.meta_set(conn, "vectors_indexed_at", now)
        conn.commit()
        return {
            "stories": len(rows),
            "domains": len(domain_centroids_to_store),
            "clusters": len(cluster_records),
            "dim": dim,
        }
    finally:
        if own:
            conn.close()


def status_summary(conn=None) -> dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        total = int(conn.execute("SELECT COUNT(*) FROM story_vectors").fetchone()[0])
        marks = ",".join("?" for _ in VECTOR_STATUSES)
        eligible = int(conn.execute(
            f"SELECT COUNT(*) FROM stories WHERE status IN ({marks})",
            tuple(VECTOR_STATUSES),
        ).fetchone()[0])
        domains = int(conn.execute("SELECT COUNT(*) FROM vector_domains").fetchone()[0])
        clusters = int(conn.execute("SELECT COUNT(*) FROM vector_clusters").fetchone()[0])
        sample = conn.execute(
            "SELECT model,dim FROM story_vectors ORDER BY story_id LIMIT 1"
        ).fetchone()
        return {
            "configured": configured(),
            "indexed": total,
            "eligible": eligible,
            "pending": max(0, eligible - total),
            "domains": domains,
            "clusters": clusters,
            "model": sample["model"] if sample else "",
            "dim": int(sample["dim"] or 0) if sample else 0,
            "last_indexed_at": db.meta_get(conn, "vectors_indexed_at", ""),
        }
    finally:
        if own:
            conn.close()


def _vector_rows(conn) -> tuple[list[dict[str, Any]], np.ndarray, np.ndarray]:
    rows = conn.execute(
        """        SELECT sv.story_id, sv.domain, sv.dim, sv.vector, sv.orth_vector,
                  sv.cluster_id, sv.cluster_label, sv.x, sv.y,
                  s.title, s.title_zh, s.summary, s.summary_zh, s.category, s.status,
                  s.confidence, s.first_published_at, s.first_seen, s.primary_url,
                  s.source_count, s.keywords_json
           FROM story_vectors sv JOIN stories s ON s.id=sv.story_id
           ORDER BY sv.story_id"""
    ).fetchall()
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32), np.zeros((0, 0), dtype=np.float32)
    raw = np.stack([_blob_vector(row["vector"], int(row["dim"])) for row in rows], axis=0)
    orth = np.stack([_blob_vector(row["orth_vector"]) for row in rows], axis=0)
    return [dict(r) for r in rows], raw.astype(np.float32), orth.astype(np.float32)


def related_stories(
    conn,
    story_id: int,
    *,
    limit: int = 10,
    same_domain: bool = False,
    min_score: float = 0.0,
) -> list[dict[str, Any]]:
    rows, _, orth = _vector_rows(conn)
    if not rows:
        return []
    target_pos = next((i for i, row in enumerate(rows) if int(row["story_id"]) == int(story_id)), None)
    if target_pos is None:
        return []
    target = rows[target_pos]
    target_domain = str(target["domain"] or DEFAULT_DOMAIN)
    target_vec = orth[target_pos]
    scores = orth @ target_vec
    candidates: list[tuple[float, int]] = []
    for i, row in enumerate(rows):
        if i == target_pos or int(row["story_id"]) == int(story_id):
            continue
        same = str(row["domain"] or DEFAULT_DOMAIN) == target_domain
        if same_domain and not same:
            continue
        score = float(scores[i]) * (1.0 if same else config.CROSS_DOMAIN_PENALTY)
        if score < min_score:
            continue
        candidates.append((score, i))
    candidates.sort(key=lambda pair: (-pair[0], int(rows[pair[1]]["story_id"])))
    out: list[dict[str, Any]] = []
    for score, i in candidates[:limit]:
        row = rows[i]
        out.append({
            "id": int(row["story_id"]),
            "title": str(row["title_zh"] or row["title"] or ""),
            "summary": str(row["summary_zh"] or row["summary"] or "")[:220],
            "domain": str(row["domain"] or DEFAULT_DOMAIN),
            "same_domain": str(row["domain"] or DEFAULT_DOMAIN) == target_domain,
            "score": round(score, 4),
            "category": row["category"] or "",
            "status": row["status"] or "",
            "confidence": row["confidence"] or 0,
            "cluster_id": int(row["cluster_id"] or -1),
            "cluster_label": row["cluster_label"] or "",
            "first_published_at": row["first_published_at"] or row["first_seen"] or "",
            "url": f"/story/{row['story_id']}",
        })
    return out


def semantic_search(
    conn,
    query: str,
    *,
    limit: int = 10,
    domain: str | None = None,
    min_score: float = 0.0,
    client: EmbeddingClient | None = None,
) -> dict[str, Any]:
    text = str(query or "").strip()
    if not text:
        return {"query": "", "query_domain": "", "hits": [], "total": 0, "limit": limit}
    rows, raw, orth = _vector_rows(conn)
    if not rows:
        return {"query": text, "query_domain": "", "hits": [], "total": 0, "limit": limit}
    own_client = client is None
    active = client or EmbeddingClient()
    try:
        vector, _, _ = active.embed_texts([text], batch_size=1)
        q = _normalize_vector(vector[0])
    finally:
        if own_client:
            active.close()
    term_domains = digest._keyword_domains(
        conn.execute("SELECT term,parent FROM keywords").fetchall()
    )
    q_domain = digest._domain_for(text, "", [], "", term_domains) or ""
    if q_domain:
        basis = _domain_basis_pairs(conn)
        q = _orthogonalize(q, q_domain, basis)
    scores = orth @ q
    results: list[tuple[float, int]] = []
    for i, row in enumerate(rows):
        row_domain = str(row["domain"] or DEFAULT_DOMAIN)
        if domain and row_domain != domain:
            continue
        same = not q_domain or row_domain == q_domain
        score = float(scores[i]) * (1.0 if same else config.CROSS_DOMAIN_PENALTY)
        if score < min_score:
            continue
        results.append((score, i))
    results.sort(key=lambda pair: (-pair[0], int(rows[pair[1]]["story_id"])))
    hits = []
    for score, i in results[:limit]:
        row = rows[i]
        hits.append({
            "id": int(row["story_id"]),
            "title": str(row["title_zh"] or row["title"] or ""),
            "summary": str(row["summary_zh"] or row["summary"] or "")[:220],
            "domain": str(row["domain"] or DEFAULT_DOMAIN),
            "same_domain": (not q_domain) or str(row["domain"] or DEFAULT_DOMAIN) == q_domain,
            "score": round(score, 4),
            "category": row["category"] or "",
            "status": row["status"] or "",
            "cluster_id": int(row["cluster_id"] or -1),
            "cluster_label": row["cluster_label"] or "",
            "first_published_at": row["first_published_at"] or row["first_seen"] or "",
            "url": f"/story/{row['story_id']}",
        })
    return {
        "query": text,
        "query_domain": q_domain,
        "hits": hits,
        "total": len(results),
        "limit": limit,
    }


def map_data(conn, *, limit: int = 800, domain: str | None = None) -> dict[str, Any]:
    rows, _, _ = _vector_rows(conn)
    total = len(rows)
    if domain:
        rows = [row for row in rows if str(row["domain"] or DEFAULT_DOMAIN) == domain]
    rows = rows[: max(1, int(limit))]
    points = []
    for row in rows:
        points.append({
            "id": int(row["story_id"]),
            "title": str(row["title_zh"] or row["title"] or ""),
            "summary": str(row["summary_zh"] or row["summary"] or "")[:160],
            "domain": str(row["domain"] or DEFAULT_DOMAIN),
            "category": row["category"] or "",
            "status": row["status"] or "",
            "cluster_id": int(row["cluster_id"] or -1),
            "cluster_label": row["cluster_label"] or "",
            "x": round(float(row["x"] if "x" in row else 0.0), 4),
            "y": round(float(row["y"] if "y" in row else 0.0), 4),
            "url": f"/story/{row['story_id']}",
        })
    # x/y are stored in story_vectors and selected by _vector_rows; keep explicit query
    # for compatibility with older rows that only have orth vectors.
    cluster_rows = conn.execute(
        "SELECT id,domain,label,size FROM vector_clusters ORDER BY size DESC,id"
    ).fetchall()
    domain_rows = conn.execute(
        "SELECT domain,size FROM vector_domains ORDER BY size DESC,domain"
    ).fetchall()
    return {
        "total": total,
        "limit": limit,
        "domain": domain or "",
        "points": points,
        "clusters": [dict(r) for r in cluster_rows],
        "domains": [dict(r) for r in domain_rows],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local story vectors and domain clustering")
    sub = parser.add_subparsers(dest="command")
    p_embed = sub.add_parser("embed")
    p_embed.add_argument("--limit", type=int, default=None)
    p_embed.add_argument("--force", action="store_true")
    p_embed.add_argument("--rebuild", action="store_true")
    sub.add_parser("rebuild")
    sub.add_parser("status")
    p_related = sub.add_parser("related")
    p_related.add_argument("story_id", type=int)
    p_related.add_argument("--limit", type=int, default=10)
    p_related.add_argument("--same-domain", action="store_true")
    p_search = sub.add_parser("search")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument("--domain")
    args = parser.parse_args(argv)
    db.init_db()
    conn = db.connect()
    try:
        if args.command == "embed":
            result = embed_pending(conn, limit=args.limit, force=args.force, rebuild=args.rebuild)
        elif args.command == "rebuild":
            result = rebuild_index(conn)
        elif args.command == "status":
            result = status_summary(conn)
        elif args.command == "related":
            result = {"related": related_stories(
                conn, args.story_id, limit=args.limit, same_domain=args.same_domain
            )}
        elif args.command == "search":
            result = semantic_search(conn, args.query, limit=args.limit, domain=args.domain)
        else:
            result = status_summary(conn)
    finally:
        conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
