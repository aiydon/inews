from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

CONTRACT_VERSION = "2026-12-20.1"


class ErrorInfo(BaseModel):
    code: str
    message: str
    field: str | None = None
    retryable: bool = False
    request_id: str = Field(default="")


class ErrorResponse(BaseModel):
    detail: str
    error: ErrorInfo


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    ok: bool
    time: str
    worker_live: bool
    contract_version: str = CONTRACT_VERSION
    budget: dict[str, Any] = Field(default_factory=dict)
    vectors: dict[str, Any] = Field(default_factory=dict)


class AgentMetaResponse(BaseModel):
    base_url: str
    contract_version: str
    docs_url: str
    openapi_url: str
    prompt_url: str
    examples: list[dict[str, str]] = Field(default_factory=list)


class CandidateResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    date: str
    timezone: str
    snapshot_version: str
    total: int
    count: int
    has_more: bool
    items: list[dict[str, Any]] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)


class FeedResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    items: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0
    story_total: int = 0
    hot_total: int = 0


class StoryBatchResponse(BaseModel):
    stories: list[dict[str, Any]] = Field(default_factory=list)
    missing: list[int] = Field(default_factory=list)
    snapshot_version: str = ""


class DigestResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    period: str
    date: str
    story_count: int
    eligible_count: int
    sections: list[dict[str, Any]] = Field(default_factory=list)
    keywords: list[dict[str, Any]] = Field(default_factory=list)


class StoryDetailResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int
    title: str
    status: str
    claims: list[dict[str, Any]] = Field(default_factory=list)
    items: list[dict[str, Any]] = Field(default_factory=list)
    source_items: list[dict[str, Any]] = Field(default_factory=list)
    media: list[dict[str, Any]] = Field(default_factory=list)


class CostResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    budget: dict[str, Any] = Field(default_factory=dict)
    today_cost: float = 0.0
    cycle_avg_cost: float = 0.0
    cost_per_verified: float = 0.0
    budget_status: str = "ok"


class VectorMapResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    points: list[dict[str, Any]] = Field(default_factory=list)
    clusters: list[dict[str, Any]] = Field(default_factory=list)
    domains: list[Any] = Field(default_factory=list)


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    query: str = ""
    terms: list[str] = Field(default_factory=list)
    stories: list[dict[str, Any]] = Field(default_factory=list)
    story_count: int = 0
    items: list[dict[str, Any]] = Field(default_factory=list)
    item_count: int = 0
    claims: list[dict[str, Any]] = Field(default_factory=list)
    claim_count: int = 0
    sources: list[dict[str, Any]] = Field(default_factory=list)
    source_count: int = 0
    took_ms: float = 0.0
    snapshot_version: str = ""
