from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

ORG_DEFS: list[dict[str, Any]] = [
    {"key": "openai", "label": "OpenAI", "aliases": ["openai", "chatgpt", "codex", "sora", "dall-e", "gpt-4", "gpt-5", "gpt-6"]},
    {"key": "anthropic", "label": "Anthropic", "aliases": ["anthropic", "claude", "claude code"]},
    {"key": "google", "label": "Google", "aliases": ["google", "alphabet", "deepmind", "gemini", "google flow", "google workspace", "lyria", "veo", "gemma", "android", "谷歌"]},
    {"key": "microsoft", "label": "Microsoft", "aliases": ["microsoft", "msr", "copilot", "azure", "windows", "office", "微软"]},
    {"key": "github", "label": "GitHub", "aliases": ["github", "copilot fusion"]},
    {"key": "meta", "label": "Meta", "aliases": ["meta ai", "meta", "llama", "whatsapp", "instagram"]},
    {"key": "apple", "label": "Apple", "aliases": ["apple", "iphone", "ios", "siri", "mac", "苹果"]},
    {"key": "nvidia", "label": "NVIDIA", "aliases": ["nvidia", "英伟达", "cuda"]},
    {"key": "amazon", "label": "Amazon / AWS", "aliases": ["amazon", "aws", "亚马逊", "amazon bedrock", "bedrock", "sagemaker", "agentcore", "aws quick", "amazon quick"]},
    {"key": "adobe", "label": "Adobe", "aliases": ["adobe", "photoshop", "lightroom", "creative cloud", "illustrator", "indesign", "premiere", "after effects", "firefly"]},
    {"key": "bytedance", "label": "ByteDance", "aliases": ["bytedance", "字节跳动", "字节", "doubao", "豆包", "seed3d", "seedance", "seedream", "即梦", "tiktok", "抖音"]},
    {"key": "moonshot", "label": "Moonshot / Kimi", "aliases": ["moonshot", "kimi", "月之暗面", "kimi k"]},
    {"key": "minimax", "label": "MiniMax", "aliases": ["minimax"]},
    {"key": "deepseek", "label": "DeepSeek", "aliases": ["deepseek", "深度求索"]},
    {"key": "alibaba", "label": "Alibaba / Qwen", "aliases": ["alibaba", "阿里", "qwen", "通义", "千问", "阿里云", "aliyun", "百炼", "bailian"]},
    {"key": "zhipu", "label": "Zhipu", "aliases": ["zhipu", "智谱", "glm", "zcode", "bigmodel"]},
    {"key": "siliconflow", "label": "SiliconFlow", "aliases": ["siliconflow", "硅基流动"]},
    {"key": "tencent", "label": "Tencent", "aliases": ["tencent", "腾讯", "混元", "wechat", "微信"]},
    {"key": "baidu", "label": "Baidu", "aliases": ["baidu", "百度", "文心", "ernie"]},
    {"key": "huawei", "label": "Huawei", "aliases": ["huawei", "华为", "昇腾", "ascend", "鸿蒙", "harmonyos"]},
    {"key": "tesla", "label": "Tesla", "aliases": ["tesla", "特斯拉"]},
    {"key": "xai", "label": "xAI", "aliases": ["xai", "grok"]},
    {"key": "mistral", "label": "Mistral", "aliases": ["mistral"]},
    {"key": "cohere", "label": "Cohere", "aliases": ["cohere"]},
    {"key": "perplexity", "label": "Perplexity", "aliases": ["perplexity"]},
    {"key": "cursor", "label": "Cursor", "aliases": ["cursor"]},
    {"key": "runway", "label": "Runway", "aliases": ["runway", "gen-4", "mirelo"]},
    {"key": "faraday_future", "label": "Faraday Future", "aliases": ["法拉第未来", "faraday future", "ffr", "贾跃亭"]},
    {"key": "sustech", "label": "SUSTech", "aliases": ["sustech", "南方科技大学", "南科大"]},
]

PRODUCT_DEFS: list[dict[str, Any]] = [
    {"key": "photoshop", "label": "Photoshop", "aliases": ["photoshop"], "owner": "adobe", "supplier": "adobe"},
    {"key": "lightroom", "label": "Lightroom", "aliases": ["lightroom"], "owner": "adobe", "supplier": "adobe"},
    {"key": "copilot_fusion", "label": "Copilot Fusion", "aliases": ["copilot fusion"], "owner": "github", "supplier": "microsoft"},
    {"key": "copilot", "label": "Copilot", "aliases": ["copilot"], "owner": "github", "supplier": "microsoft"},
    {"key": "claude", "label": "Claude", "aliases": ["claude code", "claude"], "owner": "anthropic", "supplier": "anthropic"},
    {"key": "chatgpt", "label": "ChatGPT", "aliases": ["chatgpt", "codex"], "owner": "openai", "supplier": "openai"},
    {"key": "gemini", "label": "Gemini", "aliases": ["gemini"], "owner": "google", "supplier": "google"},
    {"key": "google_flow", "label": "Google Flow", "aliases": ["google flow"], "owner": "google", "supplier": "google"},
    {"key": "google_workspace", "label": "Google Workspace", "aliases": ["google workspace", "google docs", "gmail"], "owner": "google", "supplier": "google"},
    {"key": "bedrock", "label": "Amazon Bedrock", "aliases": ["amazon bedrock", "bedrock", "agentcore", "sagemaker", "aws quick", "amazon quick"], "owner": "amazon", "supplier": "aws"},
    {"key": "deepseek", "label": "DeepSeek", "aliases": ["deepseek", "v4.1", "v3.2"], "owner": "deepseek", "supplier": "deepseek"},
    {"key": "kimi", "label": "Kimi", "aliases": ["kimi", "k3.1", "k2.6", "k2.5"], "owner": "moonshot", "supplier": "moonshot"},
    {"key": "qwen", "label": "Qwen", "aliases": ["qwen", "通义千问"], "owner": "alibaba", "supplier": "alibaba"},
    {"key": "gemini_api", "label": "Gemini API", "aliases": ["gemini api", "google gemini api"], "owner": "google", "supplier": "google"},
    {"key": "seed3d", "label": "Seed3D", "aliases": ["seed3d"], "owner": "bytedance", "supplier": "bytedance"},
    {"key": "zcode", "label": "ZCode", "aliases": ["zcode"], "owner": "zhipu", "supplier": "zhipu"},
    {"key": "sora", "label": "Sora", "aliases": ["sora"], "owner": "openai", "supplier": "openai"},
    {"key": "grok", "label": "Grok", "aliases": ["grok"], "owner": "xai", "supplier": "xai"},
]

VENDOR_PUBLISHERS = {
    "openai", "anthropic", "google", "microsoft", "github", "meta", "apple", "nvidia",
    "aws", "amazon", "adobe", "bytedance", "moonshot", "minimax", "deepseek",
    "alibaba", "zhipu", "siliconflow", "tencent", "baidu", "huawei", "xai",
    "mistral", "cohere", "perplexity", "cursor", "runway", "tesla",
}

TUTORIAL_RE = re.compile(r"教程|指南|入门|如何|案例|实践|解析|how to|tutorial|guide|practice|example", re.I)


@lru_cache(maxsize=2048)
def _alias_pattern(alias: str) -> re.Pattern[str] | None:
    needle = alias.casefold()
    if not needle or not needle.isascii():
        return None
    return re.compile(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])")


@lru_cache(maxsize=4096)
def _match_org(text: str) -> tuple[dict[str, Any] | None, str]:
    hay = (text or "").casefold()
    best: tuple[int, int, dict[str, Any], str] | None = None
    for org in ORG_DEFS:
        for alias in org["aliases"]:
            needle = alias.casefold()
            pat = _alias_pattern(alias)
            if pat is not None:
                m = pat.search(hay)
                pos = m.start() if m else -1
            else:
                pos = hay.find(needle) if needle else -1
            if pos < 0:
                continue
            cand = (pos, -len(alias), org, alias)
            if best is None or cand[:2] < best[:2]:
                best = cand
    if best is None:
        return None, ""
    return best[2], best[3]


@lru_cache(maxsize=4096)
def _match_product(text: str) -> tuple[dict[str, Any] | None, str]:
    hay = (text or "").casefold()
    best: tuple[int, int, dict[str, Any], str] | None = None
    for product in PRODUCT_DEFS:
        for alias in product["aliases"]:
            needle = alias.casefold()
            pat = _alias_pattern(alias)
            if pat is not None:
                m = pat.search(hay)
                pos = m.start() if m else -1
            else:
                pos = hay.find(needle) if needle else -1
            if pos < 0:
                continue
            cand = (pos, -len(alias), product, alias)
            if best is None or cand[:2] < best[:2]:
                best = cand
    if best is None:
        return None, ""
    return best[2], best[3]


def _org_label(key: str) -> str:
    for org in ORG_DEFS:
        if org["key"] == key:
            return str(org["label"])
    return key


def _common_name(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    m = re.match(r"^([A-Z][A-Za-z0-9.&+-]*(?:\s+[A-Z][A-Za-z0-9.&+-]*){0,3})", raw)
    if m:
        name = m.group(1).strip()
        if name.casefold() not in {"the", "this", "how", "why", "new", "from", "ai"}:
            return name
    m2 = re.match(r"^([\u4e00-\u9fff]{2,8})(?:高管|公司|集团|银行|科技|汽车|宣布|发布|推出|为|将|与|和|：|:)", raw)
    if m2:
        return m2.group(1)
    return ""


def classify_subject(
    title: str,
    keywords: list[str],
    source_keys: list[str],
    source_names: list[str],
    publisher_keys: list[str] | None = None,
    summary: str = "",
) -> dict[str, Any]:
    publisher_keys = publisher_keys or []
    title = title or ""
    keyword_text = " ".join(str(k) for k in keywords[:12])
    org, org_alias = _match_org(title)
    if org is None:
        org, org_alias = _match_org(keyword_text)
    product, product_alias = _match_product(title)
    if product is None:
        product, product_alias = _match_product(keyword_text)
    supplier_key = ""
    supplier_label = ""
    if product and product.get("supplier"):
        supplier_key = str(product["supplier"])
        supplier_label = _org_label(supplier_key) if supplier_key != "aws" else "AWS"
    elif org:
        publisher_key = publisher_keys[0] if publisher_keys else ""
        if publisher_key in VENDOR_PUBLISHERS:
            supplier_key = publisher_key
            supplier_label = _org_label(supplier_key)
        elif org["key"] in VENDOR_PUBLISHERS:
            supplier_key = str(org["key"])
            supplier_label = str(org["label"])
    if not supplier_key and publisher_keys and publisher_keys[0] in VENDOR_PUBLISHERS:
        supplier_key = publisher_keys[0]
        supplier_label = _org_label(supplier_key)
    if product and publisher_keys and publisher_keys[0] in {"aws", "amazon"}:
        supplier_key, supplier_label = "aws", "AWS"
    customer_key = ""
    customer_label = ""
    if supplier_key and org and org["key"] not in {supplier_key, "amazon"}:
        customer_key = str(org["key"])
        customer_label = str(org["label"])
    if org is None:
        # Customer name before supplier/product mentions is the subject of customer stories.
        candidate = _common_name(title)
        first_kw = next((str(k).strip() for k in keywords if str(k).strip()), "")
        if candidate:
            customer_label = candidate
            customer_key = f"customer:{candidate.casefold()}"
            org = {"key": customer_key, "label": candidate}
        elif first_kw:
            org = {"key": f"kw:{first_kw.casefold()}", "label": first_kw}
        elif source_keys:
            org = {"key": f"source:{source_keys[0]}", "label": source_names[0] if source_names else source_keys[0]}
        else:
            org = {"key": "unknown", "label": "未知"}
    if not supplier_key and org["key"] in VENDOR_PUBLISHERS:
        supplier_key = str(org["key"])
        supplier_label = str(org["label"])
    if not customer_key and product and org["key"] not in {supplier_key, "amazon"}:
        customer_key, customer_label = str(org["key"]), str(org["label"])
    tutorial = bool(TUTORIAL_RE.search(f"{title} {summary}"))
    return {
        "subject_org_key": f"org:{org['key']}" if not str(org["key"]).startswith(("kw:", "source:", "customer:")) else str(org["key"]),
        "subject_org_label": str(org["label"]),
        "product_key": f"product:{product['key']}" if product else "",
        "product_label": str(product["label"]) if product else "",
        "supplier_key": f"supplier:{supplier_key}" if supplier_key else "",
        "supplier_label": supplier_label,
        "customer_key": customer_key,
        "customer_label": customer_label,
        "publisher_key": publisher_keys[0] if publisher_keys else "",
        "publisher_label": _org_label(publisher_keys[0]) if publisher_keys else "",
        "tutorial": tutorial,
        "subject_alias": org_alias,
        "product_alias": product_alias,
    }
