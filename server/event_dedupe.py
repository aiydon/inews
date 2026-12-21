from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from . import cluster, dates

# Acronyms that identify a common organization/format rather than a unique
# event. They must never act as standalone cross-title event fingerprints:
# two unrelated NASA/WHO/G20 stories would otherwise collapse together.
GENERIC_ACRONYMS = {
    "AI", "AGI", "LLM", "API", "GPU", "CPU", "CEO", "CFO", "CTO", "IPO",
    "ETF", "US", "UK", "EU", "UN", "G20", "G7", "GDP", "IT", "VR", "AR",
    "XR", "TV", "PC", "APP", "SDK", "ML", "NLP", "CV", "PR", "HR", "Q1",
    "Q2", "Q3", "Q4", "USD", "CNY", "RMB", "URL", "HTML", "CSS", "SQL",
    "NASA", "NATO", "WHO", "CDC", "FDA", "FBI", "CIA", "DOJ", "SEC",
    "FCC", "FTC", "EPA", "DHS", "NSA", "IMF", "WTO", "OPEC", "ECB",
    "BOJ", "PBOC", "AMD", "IBM", "AWS", "MIT", "OECD", "UNESCO", "UNICEF",
    "AIIB", "ADB", "APEC", "ASEAN", "BRICS", "COP", "CES", "MWC", "WWDC",
    "E3", "NBA", "NFL", "FIFA", "UEFA", "IOC", "WEF",
}
ACRONYM_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?:[-.][A-Z0-9]+)*(?![A-Za-z0-9])")
VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*[-.]\d+(?:\.\d+)+(?![A-Za-z0-9])")
# Generic model/version-ish tokens: Brand 3.5, Brand-4.2, K2.6. Month names are
# excluded so "Dec 20" is not treated as a model identity.
MODEL_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:[A-Z][A-Za-z0-9]*\d+(?:\.\d+)*|[A-Z][A-Za-z0-9]*\s+\d+(?:\.\d+)*)"
    r"(?![A-Za-z0-9])"
)
PROPER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][a-z]{2,}(?![A-Za-z0-9])")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
MONTH_WORDS = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}
# Common organizations, brands, newswires, people and capitalized English stop
# words. A capitalized word in a Chinese headline is useful (e.g. a product
# codename such as Rattle), but ordinary proper names must not become unique
# event identifiers by themselves.
COMMON_NAMES = {
    "openai", "anthropic", "google", "alphabet", "deepmind", "microsoft",
    "apple", "meta", "amazon", "aws", "nvidia", "intel", "amd", "tesla",
    "spacex", "nasa", "nato", "who", "cdc", "fbi", "cia", "reuters",
    "bloomberg", "xinhua", "github", "adobe", "bytedance", "tiktok",
    "tencent", "alibaba", "baidu", "huawei", "samsung", "sony",
    "gemini", "claude", "chatgpt", "copilot", "iphone", "ipad", "android",
    "windows", "linux", "python", "rust", "gpt", "llm", "trump", "biden",
    "putin", "xi", "musk", "obama", "harris", "china", "america", "beijing",
    "shanghai", "the", "this", "that", "new", "how", "why", "what", "when",
    "with", "from", "after", "before", "video", "report", "update",
}
# Predicates that describe the event/action itself rather than just a shared
# venue or subject. Used only together with a long common substring and high
# title overlap so paraphrased Chinese duplicates merge while distinct summit
# speeches/meetings or numbered releases stay separate.
CJK_EVENT_PREDICATES = (
    "重要指示", "指示", "约谈", "强制措施", "刑事强制措施", "调查", "追查",
    "通报", "回应", "辟谣", "澄清", "处罚", "判决", "宣判", "审理", "起诉",
    "逮捕", "拘留", "被查", "落马", "双开", "审查调查", "违纪违法",
    "死亡", "去世", "逝世", "遇难", "发生", "爆炸", "起火", "地震",
    "海啸", "台风", "暴雨", "寒潮", "暴雪", "事故", "救援", "发射",
    "升空", "着陆", "试飞", "获批", "批准", "签署", "达成", "协议",
    "合作", "融资", "收购", "并购", "上市", "财报", "营收", "利润",
    "裁员", "召回", "曝光", "当选", "选举", "任命", "辞职", "弹劾",
    "制裁", "加征", "关税", "降息", "加息", "降准", "涨停", "跌停",
    "开源", "上线", "受伤",
)


@lru_cache(maxsize=8192)
def _proper_terms(text: str) -> set[str]:
    title = str(text or "")
    if not CJK_RE.search(title):
        return set()
    out: set[str] = set()
    for match in PROPER_TOKEN_RE.findall(title):
        token = match.casefold()
        if token in MONTH_WORDS or token in COMMON_NAMES:
            continue
        if token in GENERIC_ACRONYMS:
            continue
        out.add(token)
    return out


@lru_cache(maxsize=8192)
def rare_terms(text: str) -> set[str]:
    """Terms distinctive enough to identify an event across short rephrasings."""
    title = str(text or "")
    out: set[str] = set()
    for match in ACRONYM_RE.findall(title):
        if match.upper() not in GENERIC_ACRONYMS:
            out.add(match.casefold())
    for match in VERSION_RE.findall(title):
        out.add(match.casefold())
    for match in MODEL_TOKEN_RE.findall(title):
        token = re.sub(r"\s+", " ", match).casefold()
        first = re.match(r"[a-z]+", token)
        if first and first.group(0) in MONTH_WORDS:
            continue
        if token.upper() in GENERIC_ACRONYMS or token in {"ai", "llm"}:
            continue
        out.add(token)
    out |= _proper_terms(title)
    return out


@lru_cache(maxsize=8192)
def _normalize_title(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text or "").casefold())


@lru_cache(maxsize=8192)
def _number_signature(text: str) -> tuple[str, ...]:
    return tuple(
        re.findall(r"(?<![A-Za-z0-9])\d+(?:\.\d+)*(?![A-Za-z0-9])", str(text or ""))
    )


@lru_cache(maxsize=4096)
def _longest_common_substring(a: str, b: str) -> str:
    if not a or not b:
        return ""
    prev = [0] * (len(b) + 1)
    best = 0
    end = 0
    for i, ca in enumerate(a, 1):
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                value = prev[j - 1] + 1
                cur[j] = value
                if value > best:
                    best, end = value, i
        prev = cur
    return a[end - best:end] if best else ""


def _time_ok(a: str, b: str, max_hours: float = 72.0) -> bool:
    da = dates.canonical_iso(a)
    db = dates.canonical_iso(b)
    if not da or not db:
        return True
    try:
        ta = datetime.fromisoformat(da).astimezone(UTC)
        tb = datetime.fromisoformat(db).astimezone(UTC)
    except ValueError:
        return True
    return abs((ta - tb).total_seconds()) <= max_hours * 3600


def _meaningful_subject(value: str) -> bool:
    text = str(value or "").strip()
    return bool(text and text not in {"org:unknown", "unknown"} and not text.startswith("source:"))


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(str(text or "")))


def _shared_numbers(a: tuple[str, ...], b: tuple[str, ...]) -> set[str]:
    return set(a) & set(b)


def _shared_content_count(tokens_a: Any, tokens_b: Any) -> int:
    return sum(
        1 for token in tokens_a
        if token in tokens_b and not str(token)[:1].isdigit()
    )


def _chinese_same_event(
    title_a: str,
    title_b: str,
    tokens_a: Any,
    tokens_b: Any,
    similarity: float,
    numbers_a: tuple[str, ...],
    numbers_b: tuple[str, ...],
    *,
    same_subject: bool = False,
) -> bool:
    na, nb = _normalize_title(title_a), _normalize_title(title_b)
    if not (CJK_RE.search(na) and CJK_RE.search(nb)):
        return False
    if not tokens_a or not tokens_b:
        return False
    containment = cluster.containment(tokens_a, tokens_b)
    lcs = _longest_common_substring(na, nb)
    shared_number = bool(_shared_numbers(numbers_a, numbers_b))
    # High-overlap Chinese paraphrases. Require a shared number or subject so
    # two generic headlines with different entities (e.g. different warning
    # levels or different meetings) do not collapse on wording alone.
    if similarity >= 0.55 and containment >= 0.75 and len(lcs) >= 4:
        if shared_number or same_subject:
            return True
    if len(lcs) < 4 or not any(p in lcs for p in CJK_EVENT_PREDICATES):
        return False
    if similarity >= 0.30 and containment >= 0.50:
        return True
    if shared_number and similarity >= 0.20 and containment >= 0.50:
        return True
    return False


def _event_match(
    title_a: str,
    title_b: str,
    tokens_a: Any,
    tokens_b: Any,
    rare_a: set[str],
    rare_b: set[str],
    numbers_a: tuple[str, ...],
    numbers_b: tuple[str, ...],
    *,
    allow_hot: bool = False,
    subject_a: str = "",
    subject_b: str = "",
    product_a: str = "",
    product_b: str = "",
) -> bool:
    norm_a, norm_b = _normalize_title(title_a), _normalize_title(title_b)
    if norm_a and norm_a == norm_b:
        return True
    shared_rare = rare_a & rare_b
    if numbers_a and numbers_b and numbers_a != numbers_b:
        numeric_rare = {
            term for term in shared_rare
            if any(ch.isdigit() for ch in term)
        }
        if not numeric_rare:
            return False
    similarity = cluster.jaccard(tokens_a, tokens_b)
    same_subject = _meaningful_subject(subject_a) and _meaningful_subject(subject_b) and subject_a == subject_b
    same_product = bool(product_a and product_b and product_a == product_b)
    if shared_rare and (allow_hot or same_subject or similarity >= 0.18):
        return True
    shared_proper = _proper_terms(title_a) & _proper_terms(title_b)
    if shared_proper and _has_cjk(title_a) and _has_cjk(title_b) and similarity >= 0.10:
        return True
    if same_subject and same_product and similarity >= 0.32:
        return True
    if _chinese_same_event(
        title_a, title_b, tokens_a, tokens_b, similarity,
        numbers_a, numbers_b, same_subject=same_subject,
    ):
        return True
    if allow_hot:
        if similarity >= 0.55:
            return True
        shared_num = bool(_shared_numbers(numbers_a, numbers_b))
        if shared_num:
            containment = cluster.containment(tokens_a, tokens_b)
            if _has_cjk(title_a) and _has_cjk(title_b):
                if (
                    similarity >= 0.35
                    and containment >= 0.50
                    and _shared_content_count(tokens_a, tokens_b) >= 4
                ):
                    return True
            elif similarity >= 0.30 and containment >= 0.50:
                return True
    return False


def same_event(
    title_a: str,
    domain_a: str,
    time_a: str,
    title_b: str,
    domain_b: str,
    time_b: str,
    *,
    allow_hot: bool = False,
    subject_a: str = "",
    subject_b: str = "",
    product_a: str = "",
    product_b: str = "",
) -> bool:
    if (domain_a or "").strip() != (domain_b or "").strip():
        return False
    if not _time_ok(time_a, time_b):
        return False
    tokens_a = cluster.tokens(str(title_a or ""))
    tokens_b = cluster.tokens(str(title_b or ""))
    return _event_match(
        str(title_a or ""), str(title_b or ""),
        tokens_a, tokens_b,
        rare_terms(str(title_a or "")), rare_terms(str(title_b or "")),
        _number_signature(str(title_a or "")), _number_signature(str(title_b or "")),
        allow_hot=allow_hot,
        subject_a=subject_a, subject_b=subject_b,
        product_a=product_a, product_b=product_b,
    )


def dedupe_digest_items(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate stories and hot-list echoes in one topic."""
    rank = {"verified": 0, "mostly": 1, "disputed": 2, "unverified": 3, "hot": 9}

    def numeric_id(value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def priority(item: dict[str, Any]) -> tuple[Any, ...]:
        return (
            rank.get(str(item.get("status") or ""), 8),
            0 if not item.get("external") else 1,
            -int(item.get("source_count") or 0),
            -float(item.get("importance") or 0),
            numeric_id(item.get("id")),
        )

    items = list(items)
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    features: list[dict[str, Any]] = []
    rare_index: dict[tuple[str, str], list[int]] = {}
    subject_index: dict[tuple[str, str], list[int]] = {}
    title_index: dict[tuple[str, str], list[int]] = {}
    token_buckets: dict[tuple[str, str], list[int]] = {}
    for idx, item in enumerate(items):
        title = str(item.get("title") or "")
        domain = str(item.get("topic") or "")
        stamp = dates.canonical_iso(str(item.get("published_at") or ""))
        dt = None
        if stamp:
            try:
                dt = datetime.fromisoformat(stamp).astimezone(UTC)
            except ValueError:
                dt = None
        rare = rare_terms(title)
        tokens = cluster.tokens(title) if title else {}
        subject = str(item.get("subject_org_key") or "")
        product = str(item.get("product_key") or "")
        hot = bool(item.get("external") or str(item.get("status") or "") == "hot")
        features.append({
            "title": title, "domain": domain, "stamp": stamp, "dt": dt,
            "norm": _normalize_title(title), "rare": rare,
            "numbers": _number_signature(title), "tokens": tokens,
            "subject": subject, "product": product,
            "hot": hot, "external": bool(item.get("external")),
        })
        if features[-1]["norm"]:
            title_index.setdefault((domain, features[-1]["norm"]), []).append(idx)
        for term in rare:
            rare_index.setdefault((domain, term), []).append(idx)
        if _meaningful_subject(subject):
            subject_index.setdefault((domain, subject), []).append(idx)
        if _has_cjk(title):
            for token in set(tokens):
                if token[:1].isdigit():
                    continue
                key = (domain, token)
                token_buckets.setdefault(key, []).append(idx)

    # Only index reasonably discriminative Chinese tokens, avoiding O(n^2)
    # comparisons when many headlines share generic words (e.g. "报告").
    token_index: dict[tuple[str, str], list[int]] = {}
    max_freq = max(12, len(items) // 5)
    for key, bucket in token_buckets.items():
        if 2 <= len(bucket) <= max_freq:
            token_index[key] = bucket

    def comparable(i: int, j: int) -> bool:
        fa, fb = features[i], features[j]
        if fa["domain"] != fb["domain"]:
            return False
        if fa["dt"] and fb["dt"] and abs((fa["dt"] - fb["dt"]).total_seconds()) > 72 * 3600:
            return False
        return _event_match(
            fa["title"], fb["title"],
            fa["tokens"], fb["tokens"],
            fa["rare"], fb["rare"],
            fa["numbers"], fb["numbers"],
            allow_hot=bool(fa["hot"] or fb["hot"]),
            subject_a=fa["subject"], subject_b=fb["subject"],
            product_a=fa["product"], product_b=fb["product"],
        )

    seen_pairs: set[tuple[int, int]] = set()
    for bucket in [
        *title_index.values(), *rare_index.values(), *subject_index.values(),
        *token_index.values(),
    ]:
        if len(bucket) < 2:
            continue
        for pos, i in enumerate(bucket):
            for j in bucket[pos + 1:]:
                pair = (i, j) if i < j else (j, i)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                if find(pair[0]) != find(pair[1]) and comparable(pair[0], pair[1]):
                    union(pair[0], pair[1])
    groups: dict[int, list[int]] = {}
    for idx in range(len(items)):
        groups.setdefault(find(idx), []).append(idx)
    kept: list[dict[str, Any]] = []
    emitted: set[int] = set()
    for idx, _item in enumerate(items):
        root = find(idx)
        if root in emitted:
            continue
        emitted.add(root)
        members = [items[i] for i in groups[root]]
        primary = min(members, key=priority)
        related = list(primary.get("related_ids") or [])
        primary_id = primary.get("id")
        for other in members:
            other_id = other.get("id")
            if other is not primary and other_id not in (None, "", 0) and other_id != primary_id:
                related.append(other_id)
        if related:
            primary["related_ids"] = sorted(set(related), key=str)
        kept.append(primary)
    return kept
