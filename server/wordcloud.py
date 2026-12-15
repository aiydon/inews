from __future__ import annotations

import re
import threading
import time
import warnings
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

warnings.filterwarnings("ignore", category=SyntaxWarning)
import jieba  # noqa: E402

from . import db  # noqa: E402

STOPWORDS_PATH = Path(__file__).resolve().parent / "resources" / "stopwords.txt"
EXTRA_STOPWORDS = {
    "摘要", "类型", "公告", "独家", "时间", "支持", "相关", "推出", "发布", "工作",
    "信息", "服务", "公司", "用户", "平台", "方面", "目前", "近日", "今日", "今天",
    "昨日", "昨天", "今年", "去年", "明年", "记者", "报道", "消息", "新闻", "官方",
    "表示", "宣布", "介绍", "显示", "认为", "指出", "亿美元", "万元", "亿元", "美元",
    "人民币", "同比", "环比", "百分点",
    "日电", "中新网", "中新社", "新华社", "本报讯", "通讯员", "责任编辑", "免责声明",
    "版权", "转载", "扫码", "客户端", "公众号", "视频号", "相关阅读", "原标题", "来源",
    "编辑", "活动", "项目", "建设", "发展", "专家", "团体", "代表", "企业",
    "问题", "情况", "进行", "举行", "开展", "推进", "加强", "提升", "实现", "完成",
    "持续", "不断", "积极", "进一步", "有关", "期间", "以及", "同时", "此外", "其中",
    "通过", "关于", "对于", "点击", "原文", "查看", "阅读", "详情", "更多", "下载",
    "图片", "视频", "关注", "分享", "扫描", "二维码", "链接", "网页",
    "正式", "有限公司", "股份有限公司", "股份", "示范",
}
EN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+_-]{1,30}")
CN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
TRIM = " \t\r\n.,!?;:()[]{}<>\"'“”‘’《》【】"
HIDE_PURE_GITHUB = """ NOT (s.source_count=1 AND EXISTS (
SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key='github')
AND NOT EXISTS (SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key!='github')) """
HIDE_PURE_ARXIV = """ NOT (s.source_count=1 AND EXISTS (
SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key LIKE 'arxiv%')
AND NOT EXISTS (SELECT 1 FROM items i WHERE i.story_id=s.id AND i.source_key NOT LIKE 'arxiv%')) """

_CACHE: dict[int, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL = 45.0
_JIEBA_LOCK = threading.Lock()
_JIEBA_READY = False
_JIEBA_WORDS: set[str] = set()


@lru_cache(maxsize=1)
def _stopwords() -> set[str]:
    words = set(EXTRA_STOPWORDS)
    try:
        for line in STOPWORDS_PATH.read_text(encoding="utf-8").splitlines():
            word = line.strip().casefold()
            if word:
                words.add(word)
    except OSError:
        pass
    return words


def _prepare_jieba() -> None:
    global _JIEBA_READY
    with _JIEBA_LOCK:
        if not _JIEBA_READY:
            jieba.initialize()
            _JIEBA_READY = True
        conn = db.connect()
        try:
            terms = [
                str(r["term"]) for r in conn.execute("SELECT term FROM keywords WHERE enabled=1")
            ]
        finally:
            conn.close()
        for term in terms:
            term = term.strip()
            if term and term not in _JIEBA_WORDS:
                jieba.add_word(term, freq=20000)
                _JIEBA_WORDS.add(term)


def _cut(text: str) -> list[str]:
    with _JIEBA_LOCK:
        return jieba.lcut(text, HMM=False)


def _clean_token(token: str) -> str:
    token = token.strip(TRIM)
    if len(token) < 2:
        return ""
    if token.isdigit() or re.fullmatch(r"[\d.%+-]+", token):
        return ""
    if not re.search(r"[A-Za-z\u4e00-\u9fff]", token):
        return ""
    return token


def build_wordcloud(hours: int = 24, limit: int = 60) -> dict[str, Any]:
    hours = max(1, min(int(hours), 24 * 7))
    limit = max(10, min(int(limit), 120))
    now_ts = time.monotonic()
    cached = _CACHE.get(hours)
    if cached and now_ts - cached[0] < _CACHE_TTL:
        return cached[1]

    _prepare_jieba()
    cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        where = f"""WHERE COALESCE(NULLIF(s.first_published_at,''), s.first_seen)>=?
            AND {HIDE_PURE_GITHUB} AND {HIDE_PURE_ARXIV}"""
        total = conn.execute(f"SELECT COUNT(*) FROM stories s {where}", (cutoff,)).fetchone()[0]
        rows = conn.execute(
            f"""SELECT s.title, s.title_zh, s.summary, s.summary_zh, s.keywords_json
            FROM stories s
            {where}
            ORDER BY COALESCE(NULLIF(s.first_published_at,''), s.first_seen) DESC
            LIMIT 2500""",
            (cutoff,),
        ).fetchall()
    finally:
        conn.close()

    stop = _stopwords()
    roots = {t.casefold() for t in db.ROOT_TERMS}
    scores: dict[str, int] = {}
    hits: dict[str, int] = {}
    display: dict[str, str] = {}

    def add(token: str, weight: int) -> None:
        token = _clean_token(token)
        if not token:
            return
        key = token.casefold()
        if key in stop or key in roots:
            return
        scores[key] = scores.get(key, 0) + weight
        hits[key] = hits.get(key, 0) + 1
        display.setdefault(key, token)

    for row in rows:
        title = str(row["title_zh"] or row["title"] or "").strip()
        summary = str(row["summary_zh"] or row["summary"] or "").strip()[:320]
        for text, weight in ((title, 3), (summary, 1)):
            if not text:
                continue
            for token in EN_RE.findall(text):
                add(token, weight)
            for segment in CN_RE.findall(text):
                for token in _cut(segment):
                    add(token, weight)
        tags = db.json_load(row["keywords_json"], [])
        if isinstance(tags, list):
            for tag in tags[:10]:
                if isinstance(tag, str):
                    add(tag, 2)

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    terms = [
        {
            "term": display.get(key, key),
            "weight": score,
            "count": hits.get(key, 0),
        }
        for key, score in ranked
    ]
    result = {
        "hours": hours,
        "story_count": total,
        "terms": terms,
        "generated_at": db.now(),
    }
    _CACHE[hours] = (now_ts, result)
    return result
