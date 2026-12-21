from __future__ import annotations

import hashlib
import re
import threading
from typing import Any

import numpy as np

from . import config

DOMAIN_ORDER = ("AI", "科技", "财经", "政治", "社会", "文化")
DOMAINS = DOMAIN_ORDER
RESEARCH_DOMAIN = "前沿"
HOT_DOMAIN = "热榜"
SECTION_ORDER = (*DOMAIN_ORDER, RESEARCH_DOMAIN, HOT_DOMAIN)
LEGACY_ROOT_MAP = {
    "数学": "科技",
    "科学": "科技",
    "经济": "财经",
    "军事": "政治",
    "区域": "社会",
}
_DOMAIN_ALIASES = {
    "ai": "AI",
    "人工智能": "AI",
    "数学": "科技",
    "科学": "科技",
    "经济": "财经",
    "军事": "政治",
    "区域": "社会",
    "其他": "社会",
    "研究进展": "前沿",
}
_CANONICAL_BY_KEY = {name.casefold(): name for name in SECTION_ORDER}
CATEGORY_PRIOR = {
    "模型发布": "AI",
    "产品应用": "AI",
    "硬件算力": "AI",
    "开源项目": "AI",
    "公司商业": "财经",
    "财经": "财经",
    "经济": "财经",
    "研究论文": "科技",
    "科技": "科技",
    "科学": "科技",
    "数学": "科技",
    "政治": "政治",
    "政策监管": "政治",
    "军事": "政治",
    "文化": "文化",
}


def canonical_domain(value: Any, fallback: str | None = None) -> str | None:
    """Normalize a topic/domain label to the shared taxonomy.

    Known aliases resolve to canonical names. Unknown values are preserved
    verbatim when no fallback is supplied, and otherwise return ``fallback``.
    """
    raw = str(value if value is not None else "").strip()
    if not raw:
        return fallback
    key = raw.casefold()
    canonical = _CANONICAL_BY_KEY.get(key) or _DOMAIN_ALIASES.get(key)
    if canonical is not None:
        return canonical
    return fallback if fallback is not None else raw


def category_domain(category: str | None, fallback: str = "社会") -> str:
    value = str(category or "").strip()
    prior = CATEGORY_PRIOR.get(value)
    if prior:
        return canonical_domain(prior, fallback) or fallback
    return canonical_domain(value, fallback) or fallback


def section_kind(topic: str | None) -> str:
    canonical = canonical_domain(topic)
    if canonical == RESEARCH_DOMAIN:
        return "research"
    if canonical == HOT_DOMAIN:
        return "hot"
    return "topic"


# Concise orthogonal taxonomy prototypes. Each domain has several examples so
# embeddings describe the subject of the story rather than a single brand term.
PROTOTYPES: dict[str, tuple[str, ...]] = {
    "AI": (
        "人工智能大模型发布与更新，OpenAI、Anthropic、Google DeepMind、Meta、DeepSeek 等公司推出语言模型、多模态模型、推理模型和智能体产品。",
        "机器学习研究、神经网络训练、Nvidia 等 AI 芯片与算力基础设施、GitHub 开源 AI 项目、Hugging Face 模型与论文、AI 医疗健康应用和行业落地。",
        "ChatGPT、Claude、Gemini、Copilot、Codex 等 AI 助手的功能变化、价格、安全政策与 AI 公司动态。",
    ),
    "科技": (
        "半导体芯片制造、光刻机、晶圆代工、处理器、量子计算、量子通信、消费电子与硬件产品发布。",
        "通信网络、6G、卫星互联网、航天航空试验、风洞、飞行器、空间站、大科学装置、新能源汽车、智能汽车与先进制造。",
        "网络安全漏洞、云计算基础设施、计算机工程、材料科学、物理化学与工程技术突破。",
    ),
    "财经": (
        "股票市场、A股、美股、港股行情，宏观经济、GDP、通胀、利率、汇率与央行货币政策。",
        "公司财报、营收利润、融资并购、IPO、估值、基金券商、银行保险、大宗商品与投资交易。",
    ),
    "政治": (
        "政府政策、法律法规、监管规定、国务院会议、人大政协、司法与公共治理。",
        "国际关系、外交访问、峰会会谈、制裁关税、选举、军事国防、地缘冲突与领导人活动。",
    ),
    "社会": (
        "教育考试、考研高考、招生政策、学校教师、学生就业、校园管理与留学。",
        "医疗健康、医院医保、公共卫生、灾害事故、救援、气象环境、人口、城市治理、交通与警方通报。",
        "社会民生、就业招聘、劳动权益、住房、养老、消费者权益与公益慈善。",
    ),
    "文化": (
        "电影电视剧、音乐、综艺、演出、文学出版、动漫游戏、艺术展览、博物馆与文化遗产。",
        "流行文化、明星娱乐、体育赛事、网络文化与大众传媒。",
    ),
}
# Weighted lexical evidence. The list is a taxonomy vocabulary (configuration),
# not an article-specific correction: generic words carry low weight and
# subject-defining words carry higher weight.
DOMAIN_TERMS: dict[str, tuple[tuple[str, float], ...]] = {
    "AI": (
        ("人工智能", 2.0), ("大模型", 1.5), ("多模态", 1.5), ("智能体", 1.5),
        ("大语言模型", 1.5), ("具身智能", 1.5), ("生成式", 1.5), ("机器学习", 1.5),
        ("深度学习", 1.5), ("神经网络", 1.5), ("模型发布", 1.5), ("开源模型", 1.5),
        ("推理模型", 1.5), ("openai", 1.5), ("anthropic", 1.5), ("deepseek", 1.5),
        ("gemini", 1.5), ("claude", 1.5), ("deepmind", 1.5), ("chatgpt", 1.5),
        ("copilot", 1.5), ("codex", 1.5), ("llm", 1.0), ("gpt", 1.0), ("ai", 0.5),
        ("hugging face", 1.5), ("huggingface", 1.5), ("模型更新", 1.5), ("模型", 0.6),
        ("nvidia", 1.5), ("英伟达", 1.8), ("gpu", 1.0), ("算力", 1.2),
        ("ai医疗", 2.0), ("ai健康", 2.2), ("智慧医疗", 1.5), ("智能医疗", 1.5),
        ("医疗ai", 1.6), ("医疗大模型", 2.0), ("ai制药", 1.5), ("ai辅助", 1.2),
    ),
    "科技": (
        ("半导体", 2.0), ("芯片", 1.5), ("光刻", 2.0), ("晶圆", 2.0),
        ("处理器", 1.5), ("量子计算", 2.0), ("量子", 1.2),
        ("通信网络", 1.8), ("通信技术", 1.8), ("卫星通信", 1.8), ("6g", 1.5),
        ("卫星", 1.2), ("航天", 1.5), ("火箭", 1.5), ("飞船", 1.5),
        ("空间站", 1.5), ("机器人", 1.0), ("网络安全", 1.2), ("云计算", 1.2),
        ("超级计算", 1.2), ("加速器", 1.2), ("物理", 1.0), ("化学", 1.0),
        ("材料", 1.0), ("天文", 1.0), ("系外行星", 1.5), ("m5", 1.0),
        ("macbook", 1.0), ("iphone", 1.0), ("苹果发布", 1.2), ("大科学装置", 1.2),
        ("显示面板", 2.0), ("显示", 1.2), ("面板", 1.0), ("显示屏", 1.8),
        ("amoled", 2.0), ("oled", 1.8),
        ("nasa", 1.5), ("航空航天", 1.8), ("航空", 1.4), ("风洞", 2.0),
        ("倾转机翼", 2.0), ("机翼", 1.2), ("试验台", 1.2), ("飞行器", 1.5),
        ("航天器", 1.8), ("太空", 1.2), ("无人机", 1.5), ("通信", 1.0),
        ("科研", 0.8), ("新能源汽车", 2.0), ("汽车", 1.0), ("新车上市", 1.8),
        ("新车", 1.2), ("车型", 1.0), ("车企", 1.4), ("召回", 1.5),
        ("汽车质量", 1.8), ("制动踏板", 1.8), ("制动", 1.0), ("智能驾驶", 1.8),
        ("自动驾驶", 1.8), ("增程", 1.2), ("纯电", 1.2), ("续航", 1.0),
        ("电池", 0.6), ("苹果", 1.2), ("apple", 1.0),
    ),
    "财经": (
        ("财经", 1.5), ("金融", 1.2), ("量化投资", 1.5), ("量化交易", 1.5),
        ("因子投资", 1.5), ("对冲基金", 1.2), ("投资组合", 1.0), ("a股", 2.0),
        ("港股", 2.0), ("美股", 2.0), ("债券", 1.2), ("期货", 1.2), ("基金", 1.0),
        ("券商", 1.0), ("财报", 2.0), ("营收", 1.8), ("净利润", 1.8), ("利润", 1.0),
        ("ipo", 1.5), ("央行", 1.5), ("降息", 1.5), ("降准", 1.5), ("汇率", 1.2),
        ("融资", 1.0), ("并购", 1.2), ("估值", 1.0), ("股价", 1.5), ("市值", 1.2),
        ("证券", 1.2), ("银行", 1.0), ("保险", 1.0), ("经济", 0.6),
        ("房价", 1.8), ("楼市", 1.8), ("房地产", 1.6), ("地产", 1.2), ("房贷", 1.2), ("消费", 0.8),
        ("出口", 1.5), ("外贸", 1.5), ("进出口", 1.5), ("海关", 1.2), ("海运", 1.5),
        ("航运", 1.4), ("物流", 1.2), ("集装箱", 1.2), ("专列", 1.0),
        ("多式联运", 1.2), ("供应链", 1.4), ("货运", 1.2), ("贸易", 1.2),
        ("订单", 1.0), ("销量", 1.2), ("售价", 0.5), ("交付", 0.6),
    ),
    "政治": (
        ("政策", 1.0), ("监管", 0.8), ("政府", 1.2), ("国务院", 1.5), ("人大", 1.2),
        ("政协", 1.2), ("外交", 1.5), ("选举", 1.8), ("议会", 1.2), ("国防", 1.5),
        ("军队", 1.5), ("军事", 1.5), ("地缘", 1.5), ("国际关系", 1.5),
        ("领导人", 1.2), ("习近平", 1.5), ("特朗普", 1.5), ("白宫", 1.5),
        ("制裁", 1.2), ("关税", 1.2), ("冲突", 0.4), ("战争", 1.0), ("执法", 1.2),
        ("军事冲突", 1.8), ("武装冲突", 1.8), ("地缘冲突", 1.8), ("全球冲突", 1.5),
        ("地区冲突", 1.5), ("军事演习", 1.8), ("军演", 1.5), ("军工", 1.2),
        ("导弹", 1.2), ("航母", 1.2), ("战机", 1.2), ("武器", 0.8),
        ("联合巡逻", 1.2), ("宪法", 1.2), ("总理", 1.2),
        ("被查", 2.2), ("落马", 2.2), ("双开", 2.2), ("违纪违法", 2.2),
        ("违纪", 1.8), ("腐败", 2.0), ("反腐", 2.2), ("受贿", 2.0),
        ("行贿", 1.8), ("纪检", 2.0), ("纪委", 2.0), ("审查调查", 2.2),
        ("监察", 1.6), ("留置", 1.6), ("问责", 1.2), ("追责", 1.0),
        ("巡视", 1.5),
    ),
    "社会": (
        ("地震", 1.5), ("救灾", 1.5), ("事故", 1.2), ("学校", 1.2), ("教育", 1.5),
        ("教育部", 1.8), ("医疗", 1.2), ("健康", 0.8), ("医院", 1.2), ("环境", 0.8),
        ("法律", 0.8), ("人口", 1.0), ("城市", 0.6), ("安全", 0.4), ("交通", 1.0),
        ("警方", 1.0), ("法院", 0.8), ("民生", 1.2), ("考研", 2.2), ("高考", 2.2),
        ("考试", 1.5), ("试题", 1.8), ("难度", 0.8), ("招生", 1.8), ("研究生", 1.2),
        ("高校", 1.5), ("学生", 1.2), ("校园", 1.2), ("留学", 1.2), ("就业", 1.2),
        ("招聘", 1.2), ("医保", 1.2), ("救援", 1.2), ("气象", 1.2), ("台风", 1.5),
        ("人才", 0.8), ("毕业", 1.2), ("食品安全", 2.0), ("消费者", 1.0),
        ("食品", 0.8), ("公共安全", 1.2), ("个人信息", 1.2),
        ("骑手", 2.0), ("外卖", 2.0), ("外卖骑手", 2.4), ("寒潮", 1.8),
        ("暴雪", 1.8), ("冰雪", 1.5), ("降雪", 1.5), ("天气", 1.2),
        ("劳动权益", 2.0), ("平台规则", 1.2), ("配送", 1.0), ("送单", 1.2),
        ("反诈", 2.2), ("网络博彩", 2.2), ("博彩", 1.5), ("高风险app", 2.0),
        ("诈骗", 1.5), ("诱导下载", 1.2), ("铁路", 0.4), ("火车票", 2.0),
        ("12306", 2.0), ("积分", 1.0), ("旅客", 1.2), ("出行", 0.8),
        ("辟谣", 2.0), ("谣言", 1.8), ("网络谣言", 2.2), ("人口统计", 1.8),
        ("人口普查", 1.8), ("自媒体", 1.2), ("年龄焦虑", 1.5), ("焦虑", 0.6),
        ("死亡", 0.8), ("离世", 0.8), ("遇难", 1.0), ("伤亡", 1.0),
    ),
    "文化": (
        ("影视", 1.5), ("电影", 1.8), ("电视剧", 1.8), ("音乐", 1.5), ("艺术", 1.2),
        ("游戏", 0.4), ("出版", 1.0), ("文学", 1.5), ("动漫", 1.5),
        ("短视频", 1.0), ("博物馆", 1.2), ("综艺", 1.5), ("演出", 1.2),
        ("戏曲", 1.5), ("非遗", 1.2), ("明星", 1.2), ("娱乐", 1.2),
        ("体育", 1.8), ("足球", 1.8), ("篮球", 1.8), ("排球", 1.8), ("网球", 1.6),
        ("斯诺克", 1.8), ("比赛", 1.0), ("赛事", 1.2), ("夺冠", 1.8), ("冠军", 1.5),
        ("球队", 1.5), ("球员", 1.2), ("主教练", 1.5), ("联赛", 1.5), ("奥运", 1.5),
        ("亚运", 1.5), ("世界杯", 1.5), ("决赛", 1.2), ("篮协", 1.5), ("足协", 1.5),
        ("春节", 2.0), ("除夕", 2.0), ("立春", 2.0), ("节气", 1.8),
        ("传统节日", 2.0), ("农历", 1.5), ("民俗", 1.5), ("春晚", 2.0),
        ("元宵", 1.8), ("端午", 1.8), ("中秋", 1.8), ("清明", 1.4),
        ("过年", 1.4), ("节日", 1.2),
    ),
}
_ASCII_TERMS: dict[str, re.Pattern[str]] = {}
for _domain, _terms in DOMAIN_TERMS.items():
    for _term, _weight in _terms:
        if _term.isascii():
            _ASCII_TERMS[_term] = re.compile(
                r"(?<![a-z0-9])" + re.escape(_term) + r"(?![a-z0-9])", re.I
            )

_PROTO_LOCK = threading.Lock()
_PROTO_CACHE: dict[str, tuple[np.ndarray, tuple[str, ...]]] = {}
CACHE_VERSION = "taxonomy-v4"
KEYWORD_CONTRIBUTION_CAP = 2.0
EMBED_TOP_MIN = 0.35
EMBED_MARGIN_MIN = 0.06
LEXICAL_MIN_TOP = 0.8
LEXICAL_MIN_MARGIN = 0.4
PRODUCT_APP_CATEGORY_PRIOR = 0.25
GENERIC_ROOT_KEYWORD_VALUES = {"区域"}
GENERIC_KEYWORD_VALUES = {"区域", "设计", "游戏"}
DEBUNK_RE = re.compile(r"辟谣|谣言|不实|虚假|幻觉|误传|澄清|打假|伪造|伪科普", re.I)


def _normal(text: str) -> str:
    return (text or "").casefold()


def _term_weight(term: str, text_title: str, text_body: str) -> float:
    if term.isascii():
        pat = _ASCII_TERMS[term]
        if pat.search(text_title):
            return 2.0
        if pat.search(text_body):
            return 1.0
        return 0.0
    if term in text_title:
        return 2.0
    if term in text_body:
        return 1.0
    return 0.0


ROOT_DOMAIN = {
    "AI": "AI", "人工智能": "AI", "ai": "AI",
    "科技": "科技", "科学": "科技", "数学": "科技",
    "财经": "财经", "经济": "财经",
    "政治": "政治", "军事": "政治",
    "社会": "社会", "区域": "社会", "其他": "社会",
    "文化": "文化",
}


def rule_scores(
    title: str,
    summary: str = "",
    keywords: list[Any] | None = None,
    category: str = "",
    term_domains: dict[str, str] | None = None,
) -> dict[str, float]:
    title_text = _normal(title)
    body_text = _normal(summary or "")
    keyword_list = [
        str(k) for k in (keywords or [])
        if isinstance(k, str) and str(k).strip()
    ]
    keyword_text = " ".join(_normal(k) for k in keyword_list)
    scores = {d: 0.0 for d in DOMAINS}
    keyword_scores = {d: 0.0 for d in DOMAINS}
    for domain, terms in DOMAIN_TERMS.items():
        total = 0.0
        kw_total = 0.0
        for term, weight in terms:
            hit = _term_weight(term, title_text, body_text)
            if hit:
                total += weight * hit
            if keyword_text and _term_weight(term, keyword_text, "") > 0:
                kw_total += weight * 0.55
        scores[domain] = total
        keyword_scores[domain] = kw_total
    # An explicit generic AI watchlist tag keeps a non-AI headline as an AI
    # edge candidate (relevance decides core/edge) without letting it become a
    # core AI story on its own.
    if any(k.strip().casefold() == "ai" for k in keyword_list):
        keyword_scores["AI"] += 1.5
    if term_domains:
        for k in keyword_list:
            term_domain = str(term_domains.get(k, "") or "")
            # Generic area root tags (especially 区域 city parents) are not
            # topical evidence.
            if k in GENERIC_KEYWORD_VALUES or term_domain in GENERIC_ROOT_KEYWORD_VALUES:
                continue
            domain = ROOT_DOMAIN.get(term_domain)
            if domain:
                keyword_scores[domain] += 1.5
    for d in DOMAINS:
        scores[d] += min(keyword_scores[d], KEYWORD_CONTRIBUTION_CAP)
    if DEBUNK_RE.search(" ".join([title_text, body_text, keyword_text])) and scores["AI"] > 0:
        scores["AI"] *= 0.45
    category_value = str(category or "").strip()
    prior = CATEGORY_PRIOR.get(category_value)
    if prior in scores:
        scores[prior] += (
            PRODUCT_APP_CATEGORY_PRIOR if category_value == "产品应用" else 1.2
        )
    return scores


def fallback_domain(
    title: str,
    summary: str = "",
    keywords: list[Any] | None = None,
    category: str = "",
    term_domains: dict[str, str] | None = None,
) -> str:
    scores = rule_scores(title, summary, keywords, category, term_domains)
    best = max(scores, key=lambda d: (scores[d], -DOMAINS.index(d)))
    if scores[best] <= 0:
        return "社会"
    return best


def _embed_client(client: Any = None):
    if client is not None:
        return client, False
    from . import vectors

    return vectors.EmbeddingClient(timeout=min(2.5, float(config.EMBED_TIMEOUT_SEC))), True


def _prototype_matrix(client: Any = None) -> tuple[dict[str, np.ndarray], Any, bool]:
    active, own = _embed_client(client)
    flat: list[str] = []
    owners: list[str] = []
    for domain in DOMAINS:
        for text in PROTOTYPES[domain]:
            flat.append(text)
            owners.append(domain)
    vectors_matrix, _dim, _model = active.embed_texts(flat)
    matrix = np.asarray(vectors_matrix, dtype=np.float32)
    result: dict[str, np.ndarray] = {}
    for domain in DOMAINS:
        idx = [i for i, owner in enumerate(owners) if owner == domain]
        if not idx:
            continue
        vec = matrix[idx].mean(axis=0)
        norm = float(np.linalg.norm(vec))
        if norm > 1e-12:
            result[domain] = (vec / norm).astype(np.float32)
    return result, active, own


def _prototype_matrix_cached(client: Any = None) -> tuple[dict[str, np.ndarray], Any, bool]:
    if client is not None:
        return _prototype_matrix(client)
    key = getattr(config, "EMBED_BASE_URL", "")
    with _PROTO_LOCK:
        cached = _PROTO_CACHE.get(key)
    if cached is not None:
        return dict(zip(DOMAINS, cached[0], strict=False)), None, False
    proto, active, own = _prototype_matrix(None)
    if own and active is not None:
        active.close()
    matrix = np.stack([proto[d] for d in DOMAINS if d in proto], axis=0)
    with _PROTO_LOCK:
        _PROTO_CACHE[key] = (matrix, tuple(d for d in DOMAINS if d in proto))
    return proto, None, False


def _embed_similarities(entries: list[dict[str, Any]], client: Any = None) -> list[dict[str, float]] | None:
    if not entries:
        return []
    if not config.EMBED_BASE_URL and client is None:
        return None
    active = None
    own = False
    try:
        proto, active, own = _prototype_matrix_cached(client)
        if active is None:
            active, own = _embed_client(client)
        texts = [str(e.get("text") or "") for e in entries]
        matrix, _dim, _model = active.embed_texts(texts)
        matrix = np.asarray(matrix, dtype=np.float32)
        names = [d for d in DOMAINS if d in proto]
        if not names:
            return None
        proto_matrix = np.stack([proto[d] for d in names], axis=0)
        sims = matrix @ proto_matrix.T
        out: list[dict[str, float]] = []
        for row in sims:
            out.append({name: float(row[i]) for i, name in enumerate(names)})
        return out
    except Exception:
        return None
    finally:
        if own and active is not None:
            try:
                active.close()
            except Exception:
                pass


def classify_entries(entries: list[dict[str, Any]], client: Any = None) -> list[dict[str, Any]]:
    if not entries:
        return []
    sims = _embed_similarities(entries, client=client)
    out: list[dict[str, Any]] = []
    for i, entry in enumerate(entries):
        rules = rule_scores(
            str(entry.get("title") or ""),
            str(entry.get("summary") or ""),
            entry.get("keywords") or [],
            str(entry.get("category") or ""),
        )
        rule_order = sorted(DOMAINS, key=lambda d: (-rules[d], DOMAINS.index(d)))
        r_top, r_second = rule_order[0], rule_order[1]
        r_top_score = float(rules[r_top])
        r_margin = r_top_score - float(rules[r_second])
        max_r = max(rules.values())
        lexical_confident = r_top_score >= LEXICAL_MIN_TOP and r_margin >= LEXICAL_MIN_MARGIN
        method = "lexical"
        if sims is not None:
            emb = sims[i] if i < len(sims) and sims[i] else {}
            emb_confident = False
            if emb:
                emb_order = sorted(DOMAINS, key=lambda d: (-float(emb.get(d, 0.0)), DOMAINS.index(d)))
                e_top, e_second = emb_order[0], emb_order[1]
                e_top_score = float(emb.get(e_top, 0.0))
                e_margin = e_top_score - float(emb.get(e_second, 0.0))
                emb_confident = e_top_score >= EMBED_TOP_MIN and e_margin >= EMBED_MARGIN_MIN
            if emb_confident:
                max_e = max(float(v) for v in emb.values()) or 1.0
                # A short or noisy embedding row should not override a clear
                # lexical diagnosis; weight lexical evidence by its strength.
                lex_ratio = min(1.0, r_top_score / 6.0) if r_top_score > 0 else 0.0
                lex_margin_ratio = min(1.0, r_margin / max(r_top_score, 1e-6)) if r_top_score > 0 else 0.0
                lex_strength = max(lex_ratio, lex_margin_ratio)
                lex_weight = 0.08 + (0.42 * lex_strength if lexical_confident else 0.0)
                scores = {
                    d: float(emb.get(d, 0.0))
                    + 0.12 * (float(emb.get(d, 0.0)) - max_e)
                    + lex_weight * ((rules[d] / max_r) if max_r > 0 else 0.0)
                    for d in DOMAINS
                }
                method = "embedding+lexical"
            elif lexical_confident or r_top_score > 0:
                scores = rules
                method = "lexical"
            else:
                scores = rules
                method = "abstain"
        else:
            scores = rules
        if method == "abstain" and max(scores.values()) <= 0:
            out.append({"domain": "社会", "confidence": 0.0, "method": method})
            continue
        ordered = sorted(DOMAINS, key=lambda d: (-scores[d], DOMAINS.index(d)))
        top = ordered[0]
        second = ordered[1] if len(ordered) > 1 else top
        confidence = round(max(0.0, min(1.0, scores[top] - scores[second])), 4)
        if method == "abstain":
            confidence = min(confidence, 0.05)
        out.append({"domain": top, "confidence": confidence, "method": method})
    return out


def entry_payload(entry: dict[str, Any]) -> str:
    keywords = entry.get("keywords") or []
    if not isinstance(keywords, list):
        keywords = []
    return "\n".join([
        str(entry.get("title") or "").strip(),
        str(entry.get("summary") or "").strip(),
        str(entry.get("category") or "").strip(),
        "、".join(str(k) for k in keywords),
    ])


def cache_key(entry: dict[str, Any]) -> str:
    payload = entry_payload(entry)
    return CACHE_VERSION + ":" + hashlib.sha1(payload.encode("utf-8")).hexdigest()


def classify_entries_cached(
    conn,
    entries: list[dict[str, Any]],
    *,
    client: Any = None,
) -> list[dict[str, Any]]:
    if not entries:
        return []
    keys = [cache_key(e) for e in entries]
    cached: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(keys))
    for start in range(0, len(unique), 300):
        chunk = unique[start:start + 300]
        marks = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT cache_key,domain,method,confidence FROM topic_cache WHERE cache_key IN ({marks})",
            tuple(chunk),
        ):
            cached[str(row["cache_key"])] = {
                "domain": str(row["domain"]),
                "method": str(row["method"] or "cache"),
                "confidence": float(row["confidence"] or 0),
            }
    missing_keys: list[str] = []
    missing_entries: list[dict[str, Any]] = []
    for key, entry in zip(keys, entries, strict=False):
        if key not in cached and key not in missing_keys:
            missing_keys.append(key)
            missing_entries.append(entry)
    if missing_entries:
        fresh = classify_entries(missing_entries, client=client)
        now = entry_now()
        for key, result in zip(missing_keys, fresh, strict=False):
            cached[key] = result
            conn.execute(
                """INSERT OR REPLACE INTO topic_cache(cache_key,domain,method,confidence,updated_at)
                   VALUES(?,?,?,?,?)""",
                (key, result["domain"], result["method"], result["confidence"], now),
            )
        conn.commit()
    return [cached[key] for key in keys]


def entry_now() -> str:
    from . import db

    return db.now()


def classify_story_rows(conn, rows: list[Any], *, client: Any = None) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        keywords = d.get("keywords")
        if keywords is None:
            try:
                from . import db

                keywords = db.json_load(d.get("keywords_json"), [])
            except Exception:
                keywords = []
        if not isinstance(keywords, list):
            keywords = []
        title = str(d.get("title_zh") or d.get("title") or "")
        summary = str(d.get("summary_zh") or d.get("summary") or "")
        entries.append({
            "title": title,
            "summary": summary,
            "text": f"{title}\n{summary}",
            "keywords": keywords,
            "category": str(d.get("category") or ""),
        })
    return classify_entries_cached(conn, entries, client=client)
