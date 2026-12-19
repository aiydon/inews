"""Shared diversity-aware ranking for digest and candidate feeds."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from typing import Any

DEFAULT_SOURCE_WEIGHT = 0.5
GITHUB_HF_SOURCES = frozenset({"github", "github_blog", "github_changelog", "huggingface"})

# Digest ranking weights. Logarithmic source-history penalties keep repeated
# official feeds (GitHub/Hugging Face) from being buried after a handful of
# entries while still preventing a source from monopolizing the front rows.
DIGEST_ANCHOR_PENALTY = 4.0
DIGEST_SOURCE_KEY_PENALTY = 1.2
DIGEST_SOURCE_WEIGHT_GAIN = 10.0
DIGEST_GITHUB_HF_FIRST_BONUS = 12.0
DIGEST_GITHUB_HF_NEXT_BONUS = 5.0

# Candidate diverse-ranking weights.
CANDIDATE_ORG_PENALTY = 8.0
CANDIDATE_PUBLISHER_PENALTY = 5.0
CANDIDATE_PRODUCT_PENALTY = 5.0
CANDIDATE_SUPPLIER_PENALTY = 4.0
CANDIDATE_TUTORIAL_PENALTY = 4.0
CANDIDATE_TUTORIAL_STREAK_PENALTY = 6.0
CANDIDATE_SOURCE_WEIGHT_GAIN = 4.0


def source_anchor(item: dict[str, Any]) -> str:
    anchor = str(item.get("primary_source_key") or "")
    if anchor:
        return anchor
    keys = item.get("source_keys") or []
    return str(keys[0]) if keys else ""


def source_keys(item: dict[str, Any]) -> list[str]:
    values = item.get("source_keys") or []
    return [str(v) for v in values if v]


def rank_items(
    items: list[dict[str, Any]],
    *,
    id_of: Callable[[dict[str, Any]], int],
    importance_of: Callable[[dict[str, Any]], float],
    source_weight_of: Callable[[dict[str, Any]], float],
    include_full_penalties: bool = False,
    github_hf_bonus_topic: str | None = None,
) -> list[tuple[dict[str, Any], float]]:
    """Greedy diversity ordering over the complete item set.

    The returned order is deterministic for a fixed snapshot and independent of
    page size because every caller sorts the complete filtered set before
    slicing. Items are never dropped; repeated organizations/products receive a
    soft score penalty and can still backfill when few candidates exist.
    """
    remaining = sorted(
        items,
        key=lambda item: (-float(importance_of(item)), int(id_of(item))),
    )
    result: list[tuple[dict[str, Any], float]] = []
    anchor_counts: Counter[str] = Counter()
    all_counts: Counter[str] = Counter()
    org_counts: Counter[str] = Counter()
    publisher_counts: Counter[str] = Counter()
    product_counts: Counter[str] = Counter()
    supplier_counts: Counter[str] = Counter()
    github_hf_picked = 0
    last_tutorial = False

    while remaining:
        best_idx = 0
        best_key: tuple[float, int] | None = None
        best_score = 0.0
        for idx, item in enumerate(remaining):
            importance = float(importance_of(item))
            weight = float(source_weight_of(item))
            keys_unique = set(source_keys(item))
            if include_full_penalties:
                score = (
                    importance
                    - CANDIDATE_ORG_PENALTY
                    * org_counts[str(item.get("subject_org_key") or item.get("org_key") or "")]
                    - CANDIDATE_PUBLISHER_PENALTY * publisher_counts[str(item.get("publisher_key") or "")]
                    - CANDIDATE_PRODUCT_PENALTY * product_counts[str(item.get("product_key") or "")]
                    - CANDIDATE_SUPPLIER_PENALTY * supplier_counts[str(item.get("supplier_key") or "")]
                    - (CANDIDATE_TUTORIAL_PENALTY if item.get("tutorial") else 0.0)
                    - (
                        CANDIDATE_TUTORIAL_STREAK_PENALTY
                        if item.get("tutorial") and last_tutorial
                        else 0.0
                    )
                    + CANDIDATE_SOURCE_WEIGHT_GAIN * weight
                )
            else:
                anchor = source_anchor(item)
                score = (
                    importance
                    - DIGEST_ANCHOR_PENALTY * math.log1p(anchor_counts[anchor])
                    - DIGEST_SOURCE_KEY_PENALTY
                    * sum(math.log1p(all_counts[k]) for k in keys_unique)
                    + DIGEST_SOURCE_WEIGHT_GAIN * weight
                )
            if github_hf_bonus_topic and github_hf_bonus_topic == "AI" and keys_unique & GITHUB_HF_SOURCES:
                score += (
                    DIGEST_GITHUB_HF_FIRST_BONUS
                    if github_hf_picked == 0
                    else DIGEST_GITHUB_HF_NEXT_BONUS
                )
            key = (-score, int(id_of(item)))
            if best_key is None or key < best_key:
                best_key, best_score, best_idx = key, score, idx
        chosen = remaining.pop(best_idx)
        result.append((chosen, best_score))
        if include_full_penalties:
            org_counts[str(chosen.get("subject_org_key") or chosen.get("org_key") or "")] += 1
            publisher_counts[str(chosen.get("publisher_key") or "")] += 1
            product_counts[str(chosen.get("product_key") or "")] += 1
            supplier_counts[str(chosen.get("supplier_key") or "")] += 1
            last_tutorial = bool(chosen.get("tutorial"))
        else:
            anchor = source_anchor(chosen)
            anchor_counts[anchor] += 1
            for key in set(source_keys(chosen)):
                all_counts[key] += 1
        if set(source_keys(chosen)) & GITHUB_HF_SOURCES:
            github_hf_picked += 1
    return result
