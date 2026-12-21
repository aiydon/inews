from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any

from . import config, source_registry

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);

CREATE TABLE IF NOT EXISTS keywords (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  term TEXT NOT NULL UNIQUE,
  enabled INTEGER NOT NULL DEFAULT 1,
  note TEXT DEFAULT '',
  parent TEXT DEFAULT '',
  tier TEXT DEFAULT 'derived',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  url TEXT DEFAULT '',
  home TEXT DEFAULT '',
  lang TEXT DEFAULT 'en',
  is_primary INTEGER NOT NULL DEFAULT 0,
  country TEXT DEFAULT '',
  weight REAL NOT NULL DEFAULT 0.5,
  enabled INTEGER NOT NULL DEFAULT 1,
  topic TEXT DEFAULT 'AI',
  max_items INTEGER DEFAULT 0,
  proxy_mode TEXT NOT NULL DEFAULT 'direct',
  publisher TEXT DEFAULT '',
  publisher_key TEXT DEFAULT '',
  channel_role TEXT DEFAULT 'independent_media',
  content_types TEXT DEFAULT 'article',
  evidence_scope TEXT DEFAULT 'independent_media',
  topics TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  review_reason TEXT DEFAULT '',
  reviewed_at TEXT DEFAULT '',
  fetch_interval_min INTEGER NOT NULL DEFAULT 30,
  next_run_at TEXT DEFAULT '',
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  last_success_at TEXT DEFAULT '',
  last_http_status INTEGER NOT NULL DEFAULT 0,
  etag TEXT DEFAULT '',
  last_modified TEXT DEFAULT '',
  avg_latency_ms REAL DEFAULT 0,
  last_items_count INTEGER NOT NULL DEFAULT 0,
  last_run_at TEXT,
  last_status TEXT,
  last_error TEXT,
  item_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS source_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_key TEXT NOT NULL,
  run_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ok',
  http_status INTEGER NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  items INTEGER NOT NULL DEFAULT 0,
  new_items INTEGER NOT NULL DEFAULT 0,
  error_kind TEXT DEFAULT '',
  error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_source_runs_key_ts ON source_runs(source_key, run_at);
CREATE TABLE IF NOT EXISTS snapshot_state (
  id INTEGER PRIMARY KEY CHECK(id=1),
  version INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO snapshot_state(id, version) VALUES(1, 0);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_key TEXT NOT NULL,
  external_id TEXT,
  url TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  title TEXT NOT NULL,
  excerpt TEXT DEFAULT '',
  content TEXT DEFAULT '',
  author TEXT DEFAULT '',
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  lang TEXT DEFAULT 'en',
  is_primary INTEGER NOT NULL DEFAULT 0,
  fingerprint TEXT,
  title_norm TEXT,
  story_id INTEGER,
  relation TEXT DEFAULT 'report',
  raw TEXT DEFAULT '',
  media_checked_at TEXT,
  media_attempts INTEGER NOT NULL DEFAULT 0,
  date_status TEXT DEFAULT '',
  date_source TEXT DEFAULT '',
  source_updated_at TEXT DEFAULT '',
  original_url TEXT DEFAULT '',
  publisher TEXT DEFAULT '',
  publisher_key TEXT DEFAULT '',
  origin_key TEXT DEFAULT '',
  raw_url TEXT DEFAULT '',
  request_url TEXT DEFAULT '',
  item_key TEXT DEFAULT '',
  section_anchor TEXT DEFAULT '',
  date_precision TEXT DEFAULT '',
  published_at_raw TEXT DEFAULT '',
  source_discovered_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_items_canonical_url ON items(canonical_url);
CREATE INDEX IF NOT EXISTS idx_items_story ON items(story_id);
CREATE INDEX IF NOT EXISTS idx_items_pub ON items(published_at);

CREATE TABLE IF NOT EXISTS media (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  canonical_url TEXT NOT NULL UNIQUE,
  url TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'image',
  mime TEXT DEFAULT '',
  width INTEGER,
  height INTEGER,
  duration REAL DEFAULT 0,
  quality_score REAL DEFAULT 0,
  bytes INTEGER DEFAULT 0,
  local_path TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  error TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_vectors (
  story_id INTEGER PRIMARY KEY,
  domain TEXT NOT NULL DEFAULT '其他',
  model TEXT NOT NULL DEFAULT '',
  dim INTEGER NOT NULL DEFAULT 0,
  vector BLOB NOT NULL,
  orth_vector BLOB NOT NULL,
  content_hash TEXT NOT NULL DEFAULT '',
  x REAL NOT NULL DEFAULT 0,
  y REAL NOT NULL DEFAULT 0,
  cluster_id INTEGER NOT NULL DEFAULT -1,
  cluster_label TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_story_vectors_domain ON story_vectors(domain);
CREATE INDEX IF NOT EXISTS idx_story_vectors_cluster ON story_vectors(cluster_id);
CREATE TABLE IF NOT EXISTS vector_domains (
  domain TEXT PRIMARY KEY,
  size INTEGER NOT NULL DEFAULT 0,
  centroid BLOB NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vector_clusters (
  id INTEGER PRIMARY KEY,
  domain TEXT NOT NULL DEFAULT '',
  label TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0,
  centroid BLOB,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_media (
  item_id INTEGER NOT NULL,
  media_id INTEGER NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  alt TEXT DEFAULT '',
  caption TEXT DEFAULT '',
  source_url TEXT DEFAULT '',
  PRIMARY KEY (item_id, media_id)
);
CREATE INDEX IF NOT EXISTS idx_media_status ON media(status);
CREATE INDEX IF NOT EXISTS idx_item_media_item ON item_media(item_id);
CREATE INDEX IF NOT EXISTS idx_item_media_media ON item_media(media_id);

CREATE TABLE IF NOT EXISTS stories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  title_zh TEXT DEFAULT '',
  summary TEXT DEFAULT '',
  summary_zh TEXT DEFAULT '',
  category TEXT DEFAULT '其他',
  status TEXT NOT NULL DEFAULT 'unverified',
  confidence INTEGER NOT NULL DEFAULT 0,
  heat REAL NOT NULL DEFAULT 0,
  source_count INTEGER NOT NULL DEFAULT 0,
  item_count INTEGER NOT NULL DEFAULT 0,
  primary_url TEXT DEFAULT '',
  wash_risk TEXT DEFAULT 'unknown',
  wash_detail TEXT DEFAULT '',
  cost_cny REAL NOT NULL DEFAULT 0,
  keywords_json TEXT DEFAULT '[]',
  fingerprint TEXT,
  first_seen TEXT NOT NULL,
  first_published_at TEXT DEFAULT '',
  updated_at TEXT NOT NULL,
  verified_at TEXT,
  translated_at TEXT,
  independent_source_count INTEGER NOT NULL DEFAULT 0,
  verification_reason TEXT DEFAULT '',
  verification_kind TEXT DEFAULT '',
  merge_checked_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_stories_updated ON stories(updated_at);

CREATE TABLE IF NOT EXISTS claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  text TEXT NOT NULL,
  importance INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'unsupported',
  confidence INTEGER NOT NULL DEFAULT 30,
  support_count INTEGER NOT NULL DEFAULT 0,
  source_count INTEGER NOT NULL DEFAULT 0,
  independent_support_count INTEGER NOT NULL DEFAULT 0,
  support_origins_json TEXT DEFAULT '[]',
  contradiction_count INTEGER NOT NULL DEFAULT 0,
  reason TEXT DEFAULT '',
  note TEXT DEFAULT '',
  checked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_claims_story ON claims(story_id);

CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL,
  item_id INTEGER,
  source_url TEXT DEFAULT '',
  source_name TEXT DEFAULT '',
  quote TEXT DEFAULT '',
  quote_ok INTEGER NOT NULL DEFAULT 0,
  supports INTEGER NOT NULL DEFAULT 1,
  origin_url TEXT DEFAULT '',
  publisher TEXT DEFAULT '',
  publisher_key TEXT DEFAULT '',
  origin_key TEXT DEFAULT '',
  channel_key TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_claim ON evidence(claim_id);

CREATE TABLE IF NOT EXISTS story_merges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  target_story_id INTEGER NOT NULL,
  merged_story_id INTEGER NOT NULL,
  reason TEXT DEFAULT '',
  merged_at TEXT NOT NULL,
  UNIQUE(target_story_id, merged_story_id)
);
CREATE INDEX IF NOT EXISTS idx_story_merges_target ON story_merges(target_story_id);

CREATE TABLE IF NOT EXISTS date_backfill_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  item_id INTEGER NOT NULL,
  field TEXT NOT NULL,
  old_value TEXT DEFAULT '',
  new_value TEXT DEFAULT '',
  reason TEXT DEFAULT '',
  applied_at TEXT NOT NULL,
  rolled_back_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_date_audit_run ON date_backfill_audit(run_id, item_id);

CREATE TABLE IF NOT EXISTS repo_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL,
  repo TEXT NOT NULL,
  url TEXT NOT NULL,
  cache_path TEXT DEFAULT '',
  stars INTEGER,
  forks INTEGER,
  license TEXT,
  language TEXT,
  pushed_at TEXT,
  last_commit TEXT,
  readme_chars INTEGER DEFAULT 0,
  verdict TEXT DEFAULT 'unclear',
  summary TEXT DEFAULT '',
  result_json TEXT DEFAULT '{}',
  cost_cny REAL DEFAULT 0,
  checked_at TEXT NOT NULL,
  UNIQUE(story_id, repo)
);

CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  purpose TEXT NOT NULL,
  engine TEXT NOT NULL DEFAULT 'api',
  model TEXT NOT NULL,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  cost_cny REAL NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  story_id INTEGER,
  meta TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_llm_ts ON llm_calls(ts);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL DEFAULT 'running',
  fetched INTEGER DEFAULT 0,
  new_items INTEGER DEFAULT 0,
  new_stories INTEGER DEFAULT 0,
  verified INTEGER DEFAULT 0,
  repos INTEGER DEFAULT 0,
  cost_cny REAL DEFAULT 0,
  error TEXT DEFAULT '',
  detail_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS hot_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  platform TEXT NOT NULL,
  platform_name TEXT NOT NULL,
  title TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  heat TEXT DEFAULT '',
  source TEXT DEFAULT '',
  rank INTEGER NOT NULL DEFAULT 0,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  times_seen INTEGER NOT NULL DEFAULT 1,
  UNIQUE(platform, title, url)
);
CREATE INDEX IF NOT EXISTS idx_hot_items_platform ON hot_items(platform, rank);
CREATE INDEX IF NOT EXISTS idx_hot_items_last ON hot_items(last_seen);
CREATE TABLE IF NOT EXISTS hot_snapshots (
    platform TEXT NOT NULL,
    platform_name TEXT DEFAULT '',
    title TEXT NOT NULL,
    url TEXT DEFAULT '',
    heat TEXT DEFAULT '',
    source TEXT DEFAULT '',
    rank INTEGER NOT NULL DEFAULT 0,
    snapshot_date TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    PRIMARY KEY(platform, title, url, snapshot_date)
);
CREATE INDEX IF NOT EXISTS idx_hot_snapshots_date ON hot_snapshots(snapshot_date, platform, rank);
CREATE TRIGGER IF NOT EXISTS trg_snapshot_stories_ins AFTER INSERT ON stories BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_stories_upd AFTER UPDATE OF title,title_zh,summary,summary_zh,category,status,confidence,heat,source_count,item_count,primary_url,keywords_json,fingerprint,first_seen,first_published_at,updated_at,verified_at,independent_source_count,verification_reason,verification_kind ON stories BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_stories_del AFTER DELETE ON stories BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_items_ins AFTER INSERT ON items BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_items_upd AFTER UPDATE OF story_id,source_key,title,published_at,fetched_at,date_status,date_source,original_url,publisher_key,origin_key ON items BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_items_del AFTER DELETE ON items BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_claims_ins AFTER INSERT ON claims BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_claims_upd AFTER UPDATE OF status,confidence,support_count,source_count,independent_support_count ON claims BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_claims_del AFTER DELETE ON claims BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_evidence_ins AFTER INSERT ON evidence BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_evidence_del AFTER DELETE ON evidence BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_media_upd AFTER UPDATE OF status,local_path,width,height,url ON media BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_sources_cfg AFTER UPDATE OF weight,is_primary,enabled,topic,name ON sources BEGIN
  UPDATE snapshot_state SET version=version+1 WHERE id=1;
END;
"""

IMPORTANCE_SQL = """ROUND(MIN(100.0, (
  s.confidence * 0.30
  + MIN(s.source_count, 8) * 2.5
  + CASE WHEN EXISTS (
      SELECT 1 FROM items pi JOIN sources ps ON ps.key=pi.source_key
      WHERE pi.story_id=s.id AND ps.is_primary=1
    ) THEN 15 ELSE 0 END
  + MIN(s.item_count, 20) * 0.5
  + CASE s.status
      WHEN 'verified' THEN 15 WHEN 'mostly' THEN 10
      WHEN 'disputed' THEN 2 ELSE 0 END
  + 10.0 * MAX(0.0, MIN(1.0,
      1.0 - (julianday('now') - julianday(COALESCE(NULLIF(s.first_published_at,''), s.first_seen)))
      * 24.0 / 72.0))
) * CASE WHEN s.status='disputed' THEN 0.75 ELSE 1.0 END), 1)"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
        seed(conn)
    finally:
        conn.close()


SEED_KEYWORDS = [
    ("人工智能", "核心主题"),
    ("AI", "顶层主题"),
    ("大模型", "核心主题"),
    ("LLM", "核心主题"),
    ("OpenAI", "关键公司"),
    ("Anthropic", "关键公司"),
    ("DeepSeek", "关键公司"),
    ("Google DeepMind", "关键公司"),
    ("Gemini", "关键产品"),
    ("Claude", "关键产品"),
    ("AGI", "长期议题"),
    ("智能体", "技术方向"),
    ("多模态", "技术方向"),
    ("开源模型", "技术方向"),
    ("算力", "产业"),
    ("英伟达", "产业"),
    ("AI 芯片", "产业"),
    ("具身智能", "前沿"),
    ("AI 监管", "政策"),
    ("推理模型", "技术方向"),
    ("AI 安全", "安全与治理"),
    ("AI 对齐", "安全与治理"),
    ("AI 评测", "评测"),
    ("AI 编程", "应用"),
    ("视频生成", "应用"),
    ("图像生成", "应用"),
    ("世界模型", "前沿"),
    ("数据中心", "基础设施"),
    ("数学", "顶层主题"),
    ("反问题", "基础学科"),
    ("mathematics", "基础学科"),
    ("inverse problem", "基础学科"),
    ("统计学", "基础学科"),
    ("数值计算", "基础学科"),
    ("优化理论", "基础学科"),
    ("偏微分方程", "基础学科"),
    ("概率论", "基础学科"),
    ("图论", "基础学科"),
    ("算子理论", "基础学科"),
    ("统计", "基础学科"),
    ("statistics", "基础学科"),
    ("数学系", "院系"),
    ("南科大数学系", "院系"),
    ("南方科技大学数学系", "院系"),
    ("SUSTech Mathematics", "院系"),
    ("招聘就业", "职业"),
    ("招聘", "职业"),
    ("就业", "职业"),
    ("hiring", "职业"),
    ("jobs", "职业"),
    ("recruiting", "职业"),
    ("政治", "顶层主题"),
    ("政策", "政治"),
    ("国际关系", "政治"),
    ("地缘政治", "政治"),
    ("选举", "政治"),
    ("外交", "政治"),
    ("立法", "政治"),
    ("军事", "顶层主题"),
    ("公共治理", "政治"),
    ("经济", "顶层主题"),
    ("创业投资", "经济"),
    ("消费", "经济"),
    ("供应链", "经济"),
    ("货币政策", "经济"),
    ("房地产", "经济"),
    ("文化", "顶层主题"),
    ("影视", "文化"),
    ("音乐", "文化"),
    ("艺术", "文化"),
    ("游戏", "文化"),
    ("出版", "文化"),
    ("文学", "文化"),
    ("动漫", "文化"),
    ("设计", "文化"),
    ("短视频", "文化"),
    ("博物馆", "文化"),
    ("科技", "顶层主题"),
    ("半导体", "科技"),
    ("消费电子", "科技"),
    ("通信", "科技"),
    ("航天", "科技"),
    ("量子计算", "科技"),
    ("网络安全", "科技"),
    ("云计算", "科技"),
    ("机器人", "科技"),
    ("计算机", "科技"),
    ("科学", "顶层主题"),
    ("物理", "科学"),
    ("化学", "科学"),
    ("生物", "科学"),
    ("医学研究", "科学"),
    ("天文", "科学"),
    ("气候", "科学"),
    ("神经科学", "科学"),
    ("基因编辑", "科学"),
    ("社会", "顶层主题"),
    ("教育", "社会"),
    ("健康", "社会"),
    ("医疗", "社会"),
    ("环境", "社会"),
    ("法律", "社会"),
    ("人口", "社会"),
    ("城市", "社会"),
    ("公共安全", "社会"),
    ("南方科技大学", "高校"),
    ("南科大", "高校"),
    ("SUSTech", "高校"),
    ("区域", "顶层主题"),
    ("山东", "区域"),
    ("济南", "区域"),
    ("北京", "区域"),
    ("上海", "区域"),
    ("广东", "区域"),
    ("广州", "区域"),
    ("深圳", "区域"),
    ("湖北", "区域"),
    ("武汉", "区域"),
    ("吉林", "区域"),
    ("长春", "区域"),
    ("成都", "区域"),
    ("重庆", "区域"),
    ("西安", "区域"),
    ("杭州", "区域"),
    ("南京", "区域"),
    ("苏州", "区域"),
    ("天津", "区域"),
    ("郑州", "区域"),
    ("合肥", "区域"),
    ("长沙", "区域"),
    ("青岛", "区域"),
    ("沈阳", "区域"),
    ("大连", "区域"),
    ("厦门", "区域"),
    ("哈尔滨", "区域"),
    ("昆明", "区域"),
    ("国防", "军事"),
    ("军队", "军事"),
    ("军工", "军事"),
    ("武器装备", "军事"),
    ("国防预算", "军事"),
    ("国际冲突", "军事"),
    ("核武器", "军事"),
    ("军事演习", "军事"),
    ("军售", "军事"),
    ("财经", "顶层主题"),
    ("财经新闻", "财经"),
    ("金融", "财经"),
    ("量化金融", "财经"),
    ("量化投资", "财经"),
    ("量化交易", "财经"),
    ("量化私募", "财经"),
    ("量化研究", "财经"),
    ("量化策略", "财经"),
    ("因子投资", "财经"),
    ("统计套利", "财经"),
    ("高频交易", "财经"),
    ("算法交易", "财经"),
    ("对冲基金", "财经"),
    ("投资组合", "财经"),
    ("风险管理", "财经"),
    ("金融市场", "财经"),
    ("A股", "财经"),
    ("港股", "财经"),
    ("美股", "财经"),
    ("债券", "财经"),
    ("期货", "财经"),
    ("期权", "财经"),
    ("基金", "财经"),
    ("券商", "财经"),
    ("财报", "财经"),
    ("IPO", "财经"),
    ("央行", "财经"),
    ("降息", "财经"),
    ("降准", "财经"),
    ("汇率", "财经"),
    ("黄金", "财经"),
    ("大宗商品", "财经"),
]

ROOT_TERMS = ("AI", "数学", "政治", "经济", "财经", "文化", "科技", "科学", "社会", "区域", "军事")

# root term -> derived children
KEYWORD_PARENTS: dict[str, tuple[str, ...]] = {
    "AI": (
        "人工智能", "大模型", "LLM", "OpenAI", "Anthropic", "DeepSeek", "Google DeepMind",
        "Gemini", "Claude", "AGI", "智能体", "多模态", "开源模型", "算力", "英伟达",
        "AI 芯片", "具身智能", "AI 监管", "推理模型", "AI 安全", "AI 对齐", "AI 评测",
        "AI 编程", "视频生成", "图像生成", "世界模型", "数据中心",
    ),
    "数学": (
        "反问题", "mathematics", "inverse problem", "统计学", "统计", "statistics",
        "数值计算", "优化理论", "偏微分方程", "概率论", "图论", "算子理论",
        "数学系", "南科大数学系", "南方科技大学数学系", "SUSTech Mathematics",
    ),
    "政治": ("政策", "国际关系", "地缘政治", "选举", "外交", "立法", "公共治理"),
    "经济": (
        "招聘就业", "招聘", "就业", "hiring", "jobs", "recruiting",
        "创业投资", "消费", "供应链", "货币政策", "房地产",
    ),
    "财经": (
        "财经新闻", "金融", "量化金融", "量化投资", "量化交易", "量化私募",
        "量化研究", "量化策略", "因子投资", "统计套利", "高频交易", "算法交易", "对冲基金",
        "投资组合", "风险管理", "金融市场", "A股", "港股", "美股",
        "债券", "期货", "期权", "基金", "券商", "财报", "IPO",
        "央行", "降息", "降准", "汇率", "黄金", "大宗商品",
    ),
    "文化": ("影视", "音乐", "艺术", "游戏", "出版", "文学", "动漫", "设计", "短视频", "博物馆"),
    "科技": ("半导体", "消费电子", "通信", "航天", "量子计算", "网络安全", "云计算", "机器人", "计算机"),
    "科学": ("物理", "化学", "生物", "医学研究", "天文", "气候", "神经科学", "基因编辑"),
    "社会": (
        "教育", "健康", "医疗", "环境", "法律", "人口", "城市", "公共安全",
        "南方科技大学", "南科大", "SUSTech",
    ),
    "区域": (
        "山东", "济南", "北京", "上海", "广东", "广州", "深圳",
        "湖北", "武汉", "吉林", "长春", "成都", "重庆", "西安",
        "杭州", "南京", "苏州", "天津", "郑州", "合肥", "长沙",
        "青岛", "沈阳", "大连", "厦门", "哈尔滨", "昆明",
    ),
    "军事": ("国防", "军队", "军工", "武器装备", "国防预算", "国际冲突", "核武器", "军事演习", "军售"),
}

# kind: rss | html_links | markdown_updates | hackernews | arxiv | github
SEED_SOURCES: list[dict[str, Any]] = [
    {
        "key": "qbitai", "name": "量子位", "kind": "rss", "url": "https://www.qbitai.com/feed",
        "home": "https://www.qbitai.com", "lang": "zh", "is_primary": 0, "weight": 0.85,
    },
    {
        "key": "aiera", "name": "新智元", "kind": "rss", "url": "https://aiera.com.cn/feed/",
        "home": "https://aiera.com.cn/", "lang": "zh", "is_primary": 0, "weight": 0.8,
        "topic": "AI", "max_items": 30,
    },
    {
        "key": "kexue", "name": "科学空间 · 苏剑林", "kind": "rss", "url": "https://kexue.fm/feed",
        "home": "https://kexue.fm/", "lang": "zh", "is_primary": 1, "weight": 0.8,
        "topic": "数学", "max_items": 20,
    },
    {
        "key": "aihot", "name": "AIHOT · 精选", "kind": "rss",
        "url": "https://aihot.news/feed.xml",
        "home": "https://aihot.news", "lang": "zh", "is_primary": 0, "weight": 0.52,
        "max_items": 50,
    },
    {
        "key": "aihot_all", "name": "AIHOT · 全部动态", "kind": "aihot_items",
        "url": "https://aihot.news/api/v1/items?mode=all&window=24h&limit=100&by=published",
        "home": "https://aihot.news", "lang": "zh", "is_primary": 0, "weight": 0.46,
        "max_items": 100,
    },
    {
        "key": "aihot_hot", "name": "AIHOT · 热点榜", "kind": "aihot_hot",
        "url": "https://aihot.news/api/v1/hot-topics",
        "home": "https://aihot.news/hot", "lang": "zh", "is_primary": 0, "weight": 0.30,
        "max_items": 10,
    },
    {
        "key": "theverge_ai", "name": "The Verge · AI", "kind": "rss",
        "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        "home": "https://www.theverge.com/ai-artificial-intelligence", "lang": "en", "is_primary": 0, "weight": 0.8,
    },
    {
        "key": "mit_tr", "name": "MIT Technology Review", "kind": "rss",
        "url": "https://www.technologyreview.com/feed/",
        "home": "https://www.technologyreview.com", "lang": "en", "is_primary": 0, "weight": 0.8,
    },
    {
        "key": "ars_ai", "name": "Ars Technica · AI", "kind": "rss", "url": "https://arstechnica.com/ai/feed/",
        "home": "https://arstechnica.com/ai/", "lang": "en", "is_primary": 0, "weight": 0.75,
    },
    {
        "key": "openai", "name": "OpenAI News", "kind": "rss", "url": "https://openai.com/news/rss.xml",
        "home": "https://openai.com/news", "lang": "en", "is_primary": 1, "weight": 1.0,
    },
 {
 "key": "anthropic_news", "name": "Anthropic Newsroom", "kind": "html_links",
 "url": "https://www.anthropic.com/news", "home": "https://www.anthropic.com/news",
 "lang": "en", "is_primary": 1, "weight": 1.0, "topic": "AI", "max_items": 12,
 },
 {
 "key": "runway_dev", "name": "Runway Dev Changelog", "kind": "rss",
 "url": "https://docs.dev.runwayml.com/changelog.xml",
 "home": "https://docs.dev.runwayml.com/changelog/", "lang": "en", "is_primary": 1,
 "weight": 0.8, "topic": "AI", "max_items": 25,
 },
 {
 "key": "cursor_changelog", "name": "Cursor Changelog", "kind": "rss",
 "url": "https://cursor.com/changelog/rss.xml",
        "home": "https://cursor.com/changelog", "lang": "en", "is_primary": 1,
        "weight": 0.55, "topic": "AI", "max_items": 30,
 },
 {
 "key": "seed_blog", "name": "字节跳动 Seed 博客", "kind": "html_links",
 "url": "https://seed.bytedance.com/zh/", "home": "https://seed.bytedance.com/zh/",
 "lang": "zh", "is_primary": 1, "weight": 0.85, "topic": "AI", "max_items": 20,
 },
 {
 "key": "gemini_api_changelog", "name": "Google Gemini API 更新记录", "kind": "gemini_changelog",
 "url": "https://aistudio.google.com/docs/changelog",
 "home": "https://aistudio.google.com/docs/changelog", "lang": "en", "is_primary": 1,
 "weight": 0.85, "topic": "AI", "max_items": 40, "proxy_mode": "proxy",
 },
 {
 "key": "zcode_changelog", "name": "智谱 ZCode 版本记录", "kind": "zcode_changelog",
 "url": "https://zcode.z.ai/en/changelog", "home": "https://zcode.z.ai/en/changelog",
 "lang": "en", "is_primary": 1, "weight": 0.7, "topic": "AI", "max_items": 20,
 },
 {
 "key": "siliconflow_updates", "name": "硅基流动更新公告", "kind": "siliconflow_updates",
 "url": "https://docs.siliconflow.cn/docs/release-notes/overview",
 "home": "https://docs.siliconflow.cn/docs/release-notes/overview", "lang": "zh",
 "is_primary": 1, "weight": 0.75, "topic": "AI", "max_items": 20,
 },
 {
 "key": "ollama_releases", "name": "Ollama Releases", "kind": "github_releases",
 "url": "https://api.github.com/repos/ollama/ollama/releases?per_page=30",
 "home": "https://github.com/ollama/ollama/releases", "lang": "en", "is_primary": 0,
 "weight": 0.55, "topic": "AI", "max_items": 20,
 },
 {
 "key": "transformers_releases", "name": "Transformers Releases", "kind": "github_releases",
 "url": "https://api.github.com/repos/huggingface/transformers/releases?per_page=30",
 "home": "https://github.com/huggingface/transformers/releases", "lang": "en",
 "is_primary": 0, "weight": 0.55, "topic": "AI", "max_items": 20,
 },
    {
        "key": "google_ai", "name": "Google · The Keyword AI", "kind": "rss",
        "url": "https://blog.google/technology/ai/rss/",
        "home": "https://blog.google/technology/ai/", "lang": "en", "is_primary": 1, "weight": 1.0,
    },
    {
        "key": "deepmind", "name": "Google DeepMind", "kind": "rss", "url": "https://deepmind.google/blog/rss.xml",
        "home": "https://deepmind.google/discover/blog/", "lang": "en", "is_primary": 1, "weight": 1.0,
    },
    {
        "key": "ithome", "name": "IT之家", "kind": "rss", "url": "https://www.ithome.com/rss/",
        "home": "https://www.ithome.com", "lang": "zh", "is_primary": 0, "weight": 0.35, "filter": 1,
    },
    {
        "key": "wired_ai", "name": "WIRED · AI", "kind": "rss", "url": "https://www.wired.com/feed/tag/ai/latest/rss",
        "home": "https://www.wired.com/tag/artificial-intelligence/", "lang": "en", "is_primary": 0, "weight": 0.75,
    },
    {
        "key": "cnbc_tech", "name": "CNBC · Tech", "kind": "rss", "url": "https://www.cnbc.com/id/19854910/device/rss/rss.html",
        "home": "https://www.cnbc.com/technology/", "lang": "en", "is_primary": 0, "weight": 0.42, "filter": 1,
    },
    {
        "key": "leiphone", "name": "雷锋网", "kind": "rss", "url": "https://www.leiphone.com/feed",
        "home": "https://www.leiphone.com", "lang": "zh", "is_primary": 0, "weight": 0.38, "filter": 1,
    },
    {
        "key": "infoq", "name": "InfoQ 中文", "kind": "rss", "url": "https://www.infoq.cn/feed",
        "home": "https://www.infoq.cn", "lang": "zh", "is_primary": 0, "weight": 0.62, "filter": 1,
    },
    {
        "key": "hn", "name": "Hacker News", "kind": "hackernews", "url": "",
        "home": "https://news.ycombinator.com", "lang": "en", "is_primary": 0, "weight": 0.50,
    },
    {
        "key": "arxiv", "name": "arXiv cs.AI", "kind": "arxiv", "url": "",
        "home": "https://arxiv.org/list/cs.AI/recent", "lang": "en", "is_primary": 1, "weight": 0.7,
    },
    {
        "key": "github", "name": "GitHub 热门 AI 项目", "kind": "github", "url": "",
        "home": "https://github.com/trending", "lang": "en", "is_primary": 1, "weight": 0.86,
    },
    {
        "key": "techcrunch_ai", "name": "TechCrunch · AI", "kind": "rss",
        "url": "https://techcrunch.com/feed/", "home": "https://techcrunch.com/category/artificial-intelligence/",
        "lang": "en", "is_primary": 0, "weight": 0.62, "filter": 1,
    },
    {
        "key": "ieee_ai", "name": "IEEE Spectrum · AI", "kind": "rss",
        "url": "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss",
        "home": "https://spectrum.ieee.org/artificial-intelligence", "lang": "en", "is_primary": 0,
        "weight": 0.8,
    },
    {
        "key": "sciencedaily_ai", "name": "ScienceDaily · AI", "kind": "rss",
        "url": "https://www.sciencedaily.com/rss/computers_math/artificial_intelligence.xml",
        "home": "https://www.sciencedaily.com/news/computers_math/artificial_intelligence/",
        "lang": "en", "is_primary": 0, "weight": 0.65,
    },
    {
        "key": "decoder", "name": "The Decoder", "kind": "rss", "url": "https://the-decoder.com/feed/",
        "home": "https://the-decoder.com", "lang": "en", "is_primary": 0, "weight": 0.8,
    },
    {
        "key": "fortune", "name": "Fortune", "kind": "rss", "url": "https://fortune.com/feed/",
        "home": "https://fortune.com/", "lang": "en", "is_primary": 0,
        "weight": 0.75, "topic": "财经", "max_items": 10,
    },
    {
        "key": "france24", "name": "France 24", "kind": "rss",
        "url": "https://www.france24.com/en/rss",
        "home": "https://www.france24.com/en/", "lang": "en", "is_primary": 0,
        "weight": 0.55, "topic": "政治", "max_items": 10,
    },
    {
        "key": "zdnet", "name": "ZDNET", "kind": "rss",
        "url": "https://www.zdnet.com/news/rss.xml",
        "home": "https://www.zdnet.com/", "lang": "en", "is_primary": 0,
        "weight": 0.7, "topic": "科技", "max_items": 10,
    },
    {
        "key": "androidauthority", "name": "Android Authority", "kind": "rss",
        "url": "https://www.androidauthority.com/feed/",
        "home": "https://www.androidauthority.com/", "lang": "en", "is_primary": 0,
        "weight": 0.5, "topic": "科技", "max_items": 10,
    },
    {
        "key": "macrumors", "name": "MacRumors", "kind": "rss",
        "url": "https://www.macrumors.com/macrumors.xml",
        "home": "https://www.macrumors.com/", "lang": "en", "is_primary": 0,
        "weight": 0.7, "topic": "科技", "max_items": 10,
    },
    {
        "key": "hollywoodreporter", "name": "The Hollywood Reporter", "kind": "rss",
        "url": "https://www.hollywoodreporter.com/feed/",
        "home": "https://www.hollywoodreporter.com/", "lang": "en", "is_primary": 0,
        "weight": 0.65, "topic": "文化", "max_items": 10,
    },
    {
        "key": "sixthtone", "name": "Sixth Tone", "kind": "rss",
        "url": "https://www.sixthtone.com/rss",
        "home": "https://www.sixthtone.com/", "lang": "en", "is_primary": 0,
        "weight": 0.75, "topic": "社会", "max_items": 10,
    },
    {
        "key": "sifted", "name": "Sifted", "kind": "rss", "url": "https://sifted.eu/feed",
        "home": "https://sifted.eu", "lang": "en", "is_primary": 0, "weight": 0.65, "filter": 1,
    },
    {
        "key": "techeu", "name": "Tech.eu", "kind": "rss", "url": "https://tech.eu/feed/",
        "home": "https://tech.eu", "lang": "en", "is_primary": 0, "weight": 0.6, "filter": 1,
    },
    {
        "key": "techinasia", "name": "Tech in Asia", "kind": "rss", "url": "https://www.techinasia.com/feed",
        "home": "https://www.techinasia.com", "lang": "en", "is_primary": 0, "weight": 0.65, "filter": 1,
    },
    {
        "key": "aimindia", "name": "Analytics India Magazine", "kind": "rss",
        "url": "https://analyticsindiamag.com/feed/", "home": "https://analyticsindiamag.com",
        "lang": "en", "is_primary": 0, "weight": 0.65, "filter": 1,
    },
    {
        "key": "tmtpost", "name": "钛媒体", "kind": "rss", "url": "https://www.tmtpost.com/rss.xml",
        "home": "https://www.tmtpost.com", "lang": "zh", "is_primary": 0, "weight": 0.55, "filter": 1,
    },
    {
        "key": "ifanr", "name": "爱范儿", "kind": "rss", "url": "https://www.ifanr.com/feed",
        "home": "https://www.ifanr.com", "lang": "zh", "is_primary": 0, "weight": 0.5, "filter": 1,
    },
    {
        "key": "nature", "name": "Nature", "kind": "rss", "url": "https://www.nature.com/nature.rss",
        "home": "https://www.nature.com", "lang": "en", "is_primary": 0, "weight": 0.8, "filter": 1,
    },
    {
        "key": "science", "name": "Science", "kind": "rss", "url": "https://www.science.org/rss/news_current.xml",
        "home": "https://www.science.org", "lang": "en", "is_primary": 0, "weight": 0.8, "filter": 1,
    },
    {
        "key": "nvidia_blog", "name": "NVIDIA Blog", "kind": "rss", "url": "https://blogs.nvidia.com/feed/",
        "home": "https://blogs.nvidia.com", "lang": "en", "is_primary": 1, "weight": 0.9,
    },
    {
        "key": "aws_ml", "name": "AWS Machine Learning", "kind": "rss",
        "url": "https://aws.amazon.com/blogs/machine-learning/feed/",
        "home": "https://aws.amazon.com/blogs/machine-learning/", "lang": "en", "is_primary": 1,
        "weight": 0.85,
    },
    {
        "key": "huggingface", "name": "Hugging Face · Blog", "kind": "rss",
        "url": "https://hf-mirror.com/blog/feed.xml", "home": "https://huggingface.co/blog",
        "lang": "en", "is_primary": 1, "weight": 0.92,
    },
    {
        "key": "politico", "name": "Politico 政治", "kind": "rss",
        "url": "https://rss.politico.com/politics-news.xml",
        "home": "https://www.politico.com/politics", "lang": "en", "is_primary": 0,
        "weight": 0.6, "topic": "政治", "max_items": 25,
    },
    {
        "key": "cnbc_economy", "name": "CNBC 经济", "kind": "rss",
        "url": "https://www.cnbc.com/id/20910258/device/rss/rss.html",
        "home": "https://www.cnbc.com/economy/", "lang": "en", "is_primary": 0,
        "weight": 0.6, "topic": "经济", "max_items": 25,
    },
    {
        "key": "kimi_blog", "name": "Kimi · 月之暗面", "kind": "html_links",
        "url": "https://www.kimi.com/blog/", "home": "https://www.kimi.com/blog/",
        "lang": "en", "is_primary": 1, "weight": 1.0, "topic": "AI", "max_items": 8,
    },
    {
        "key": "minimax_blog", "name": "MiniMax · 研究博客", "kind": "html_links",
        "url": "https://www.minimax.io/blog", "home": "https://www.minimax.io/blog",
        "lang": "en", "is_primary": 1, "weight": 1.0, "topic": "AI", "max_items": 10,
    },
    {
        "key": "zhidx", "name": "智东西", "kind": "html_links",
        "url": "https://zhidx.com/", "home": "https://zhidx.com/",
        "lang": "zh", "is_primary": 0, "weight": 0.75, "topic": "AI", "max_items": 12,
    },
    {
        "key": "deepseek_updates", "name": "DeepSeek · Change Log", "kind": "markdown_updates",
        "url": "https://api-docs.deepseek.com/updates.md",
        "home": "https://api-docs.deepseek.com/updates/",
        "lang": "en", "is_primary": 1, "weight": 1.0, "topic": "AI", "max_items": 8,
    },
    {
        "key": "qwen_blog", "name": "Qwen · 研究博客", "kind": "rss",
        "url": "https://qwen.ai/research/rss?language=zh-CN",
        "home": "https://qwen.ai/research", "lang": "zh", "is_primary": 1, "weight": 1.0,
        "topic": "AI", "max_items": 12,
    },
    {
        "key": "msr", "name": "Microsoft Research", "kind": "rss",
        "url": "https://www.microsoft.com/en-us/research/feed/",
        "home": "https://www.microsoft.com/en-us/research/", "lang": "en", "is_primary": 1,
        "weight": 0.85, "topic": "AI", "max_items": 10,
    },
    {
        "key": "apple_ml", "name": "Apple Machine Learning Research", "kind": "rss",
        "url": "https://machinelearning.apple.com/rss.xml",
        "home": "https://machinelearning.apple.com/", "lang": "en", "is_primary": 1,
        "weight": 0.85, "topic": "AI", "max_items": 10,
    },
    {
        "key": "mit_news_ai", "name": "MIT News · AI", "kind": "rss",
        "url": "https://news.mit.edu/rss/topic/artificial-intelligence2",
        "home": "https://news.mit.edu/topic/artificial-intelligence2", "lang": "en",
        "is_primary": 0, "weight": 0.8, "topic": "AI", "max_items": 10,
    },
    {
        "key": "quanta", "name": "Quanta Magazine", "kind": "rss",
        "url": "https://www.quantamagazine.org/feed/",
        "home": "https://www.quantamagazine.org/", "lang": "en", "is_primary": 0,
        "weight": 0.8, "topic": "科学", "max_items": 10,
    },
    {
        "key": "sciencenews", "name": "Science News", "kind": "rss",
        "url": "https://www.sciencenews.org/feed",
        "home": "https://www.sciencenews.org/", "lang": "en", "is_primary": 0,
        "weight": 0.7, "topic": "科学", "max_items": 10,
    },
    {
        "key": "ars_science", "name": "Ars Technica · Science", "kind": "rss",
        "url": "https://arstechnica.com/science/feed/",
        "home": "https://arstechnica.com/science/", "lang": "en", "is_primary": 0,
        "weight": 0.7, "topic": "科学", "max_items": 10,
    },
    {
        "key": "chinanews_china", "name": "中国新闻网 · 国内", "kind": "rss",
        "url": "https://www.chinanews.com.cn/rss/china.xml",
        "home": "https://www.chinanews.com.cn/china/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "社会", "max_items": 12,
    },
    {
        "key": "chinanews_world", "name": "中国新闻网 · 国际", "kind": "rss",
        "url": "https://www.chinanews.com.cn/rss/world.xml",
        "home": "https://www.chinanews.com.cn/world/", "lang": "zh", "is_primary": 0,
        "weight": 0.5, "topic": "政治", "max_items": 12,
    },
    {
        "key": "chinanews_finance", "name": "中国新闻网 · 财经", "kind": "rss",
        "url": "https://www.chinanews.com.cn/rss/finance.xml",
        "home": "https://www.chinanews.com.cn/cj/", "lang": "zh", "is_primary": 0,
        "weight": 0.45, "topic": "财经", "max_items": 12,
    },
    {
        "key": "chinanews_culture", "name": "中国新闻网 · 文化", "kind": "rss",
        "url": "https://www.chinanews.com.cn/rss/culture.xml",
        "home": "https://www.chinanews.com.cn/culture/", "lang": "zh", "is_primary": 0,
        "weight": 0.65, "topic": "文化", "max_items": 12,
    },
    {
        "key": "chinanews_society", "name": "中国新闻网 · 社会", "kind": "rss",
        "url": "https://www.chinanews.com.cn/rss/society.xml",
        "home": "https://www.chinanews.com.cn/society/", "lang": "zh", "is_primary": 0,
        "weight": 0.65, "topic": "社会", "max_items": 12,
    },
    {
        "key": "techmeme", "name": "Techmeme", "kind": "rss",
        "url": "https://www.techmeme.com/feed.xml",
        "home": "https://www.techmeme.com/", "lang": "en", "is_primary": 0,
        "weight": 0.45, "topic": "科技", "max_items": 15,
    },
    {
        "key": "zhihu_rss_hot", "name": "知乎热榜", "kind": "rss",
        "url": "https://rsshub.rssforever.com/zhihu/hot/total",
        "home": "https://www.zhihu.com/hot", "lang": "zh", "is_primary": 0,
        "weight": 0.22, "topic": "其他", "max_items": 20,
    },
    {
        "key": "github_blog", "name": "GitHub Blog", "kind": "rss",
        "url": "https://github.blog/feed/",
        "home": "https://github.blog/", "lang": "en", "is_primary": 1,
        "weight": 0.85, "topic": "科技", "max_items": 10,
    },
    {
        "key": "github_changelog", "name": "GitHub Changelog", "kind": "rss",
        "url": "https://github.blog/changelog/feed/",
        "home": "https://github.blog/changelog/", "lang": "en", "is_primary": 1,
        "weight": 0.85, "topic": "科技", "max_items": 10,
    },
    {
        "key": "arxiv_cs", "name": "arXiv cs · 计算机", "kind": "rss",
        "url": "https://rss.arxiv.org/rss/cs",
        "home": "https://arxiv.org/list/cs/recent", "lang": "en", "is_primary": 1,
        "weight": 0.75, "topic": "科技", "max_items": 20,
    },
    {
        "key": "arxiv_math", "name": "arXiv math · 数学", "kind": "rss",
        "url": "https://rss.arxiv.org/rss/math",
        "home": "https://arxiv.org/list/math/recent", "lang": "en", "is_primary": 1,
        "weight": 0.75, "topic": "数学", "max_items": 20,
    },
    {
        "key": "arxiv_stat", "name": "arXiv stat · 统计", "kind": "rss",
        "url": "https://rss.arxiv.org/rss/stat",
        "home": "https://arxiv.org/list/stat/recent", "lang": "en", "is_primary": 1,
        "weight": 0.75, "topic": "数学", "max_items": 20,
    },
    {
        "key": "gnews_shandong", "name": "地区观察 · 山东/济南", "kind": "rss",
        "url": "https://news.google.com/rss/search?q=%E6%B5%8E%E5%8D%97%20OR%20%E5%B1%B1%E4%B8%9C%20when%3A7d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "home": "https://news.google.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "区域", "max_items": 12, "proxy_mode": "proxy",
    },
    {
        "key": "gnews_beijing", "name": "地区观察 · 北京", "kind": "rss",
        "url": "https://news.google.com/rss/search?q=%E5%8C%97%E4%BA%AC%20when%3A7d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "home": "https://news.google.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "区域", "max_items": 12, "proxy_mode": "proxy",
    },
    {
        "key": "gnews_shanghai", "name": "地区观察 · 上海", "kind": "rss",
        "url": "https://news.google.com/rss/search?q=%E4%B8%8A%E6%B5%B7%20when%3A7d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "home": "https://news.google.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "区域", "max_items": 12, "proxy_mode": "proxy",
    },
    {
        "key": "gnews_south", "name": "地区观察 · 广东/广州/深圳", "kind": "rss",
        "url": "https://news.google.com/rss/search?q=%E5%B9%BF%E4%B8%9C%20OR%20%E5%B9%BF%E5%B7%9E%20OR%20%E6%B7%B1%E5%9C%B3%20when%3A7d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "home": "https://news.google.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "区域", "max_items": 12, "proxy_mode": "proxy",
    },
    {
        "key": "gnews_central", "name": "地区观察 · 湖北/武汉/吉林/长春", "kind": "rss",
        "url": "https://news.google.com/rss/search?q=%E6%B9%96%E5%8C%97%20OR%20%E6%AD%A6%E6%B1%89%20OR%20%E5%90%89%E6%9E%97%20OR%20%E9%95%BF%E6%98%A5%20when%3A7d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        "home": "https://news.google.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "区域", "max_items": 15, "proxy_mode": "proxy",
    },
    {
        "key": "thepaper", "name": "澎湃新闻", "kind": "rss",
        "url": "https://rsshub.ktachibana.party/thepaper/channel/25950",
        "home": "https://www.thepaper.cn/", "lang": "zh", "is_primary": 0,
        "weight": 0.42, "topic": "其他", "max_items": 15,
    },
    {
        "key": "sustech_news", "name": "南方科技大学新闻网", "kind": "html_links",
        "url": "https://newshub.sustech.edu.cn/",
        "home": "https://newshub.sustech.edu.cn/", "lang": "zh", "is_primary": 1,
        "weight": 0.75, "topic": "其他", "max_items": 12,
    },
    {
        "key": "sustech_math", "name": "南方科技大学数学系 · 新闻动态", "kind": "html_links",
        "url": "https://math.sustech.edu.cn/news/",
        "home": "https://math.sustech.edu.cn/", "lang": "zh", "is_primary": 1,
        "weight": 0.8, "topic": "数学", "max_items": 15,
    },
    {
        "key": "kr36", "name": "36氪", "kind": "rss",
        "url": "https://rsshub.ktachibana.party/36kr/newsflashes",
        "home": "https://36kr.com/", "lang": "zh", "is_primary": 0,
        "weight": 0.35, "topic": "其他", "max_items": 20,
    },
    {
        "key": "guancha", "name": "观察者网", "kind": "rss",
        "url": "https://rsshub.rssforever.com/guancha/headline",
        "home": "https://www.guancha.cn/", "lang": "zh", "is_primary": 0,
        "weight": 0.55, "topic": "军事", "max_items": 20,
    },
    {
        "key": "twz", "name": "The War Zone", "kind": "rss",
        "url": "https://www.twz.com/feed",
        "home": "https://www.twz.com/", "lang": "en", "is_primary": 0,
        "weight": 0.65, "topic": "军事", "max_items": 15,
    },
 {
 "key": "defensenews", "name": "Defense News", "kind": "rss",
 "url": "https://www.defensenews.com/arc/outboundfeeds/rss/",
 "home": "https://www.defensenews.com/", "lang": "en", "is_primary": 0,
 "weight": 0.55, "topic": "军事", "max_items": 10,
 },
 {
 "key": "youtube_openai", "name": "OpenAI · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCXZCJLdBC09xxGZ6gcdrc6A",
 "home": "https://www.youtube.com/@OpenAI", "lang": "en", "is_primary": 1,
 "weight": 0.8, "topic": "AI", "max_items": 10, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_deepmind", "name": "Google DeepMind · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCP7jMXSY2xbc3KCAE0MHQ-A",
 "home": "https://www.youtube.com/@GoogleDeepMind", "lang": "en", "is_primary": 1,
 "weight": 0.8, "topic": "AI", "max_items": 10, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_anthropic", "name": "Anthropic · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCrDwWp7EBBv4NwvScIpBDOA",
 "home": "https://www.youtube.com/@anthropic-ai", "lang": "en", "is_primary": 1,
 "weight": 0.8, "topic": "AI", "max_items": 10, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_nvidia", "name": "NVIDIA · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCHuiy8bXnmK5nisYHUd1J5g",
 "home": "https://www.youtube.com/@NVIDIA", "lang": "en", "is_primary": 1,
 "weight": 0.75, "topic": "科技", "max_items": 10, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_msr", "name": "Microsoft Research · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCCb9_Kn8F_Opb3UCGm-lILQ",
 "home": "https://www.youtube.com/@MicrosoftResearch", "lang": "en", "is_primary": 1,
 "weight": 0.75, "topic": "科技", "max_items": 10, "proxy_mode": "proxy",
 },
 {
 "key": "anthropic_research", "name": "Anthropic Research", "kind": "html_links",
 "url": "https://www.anthropic.com/research", "home": "https://www.anthropic.com/research",
 "lang": "en", "is_primary": 1, "weight": 0.90, "topic": "AI", "max_items": 20,
 },
 {
 "key": "mistral_news", "name": "Mistral AI News", "kind": "rss", "url": "https://mistral.ai/rss.xml",
 "home": "https://mistral.ai/news", "lang": "en", "is_primary": 1, "weight": 0.95,
 "topic": "AI", "max_items": 30, "proxy_mode": "proxy",
 },
 {
 "key": "google_research", "name": "Google Research Blog", "kind": "rss",
 "url": "https://research.google/blog/rss/", "home": "https://research.google/blog/rss/",
 "lang": "en", "is_primary": 1, "weight": 0.85, "topic": "AI", "max_items": 20,
 "proxy_mode": "proxy",
 },
 {
 "key": "meta_newsroom_tech", "name": "Meta Newsroom · Technology & Innovation",
 "kind": "rss", "url": "https://about.fb.com/news/category/technology-and-innovation/feed/",
 "home": "https://about.fb.com/news/", "lang": "en", "is_primary": 1, "weight": 0.80,
 "topic": "AI", "max_items": 20, "filter": 1,
 },
 {
 "key": "together_blog", "name": "Together AI Blog", "kind": "rss",
 "url": "https://www.together.ai/blog/rss.xml", "home": "https://www.together.ai/blog",
 "lang": "en", "is_primary": 1, "weight": 0.85, "topic": "AI", "max_items": 30,
 },
 {
 "key": "hf_daily_papers", "name": "Hugging Face Daily Papers", "kind": "hf_daily_papers",
 "url": "https://huggingface.co/api/daily_papers?limit=50", "home": "https://huggingface.co/papers",
 "lang": "en", "is_primary": 0, "weight": 0.85, "topic": "AI", "max_items": 50,
 "proxy_mode": "proxy",
 },
 {
 "key": "hf_models_trending", "name": "Hugging Face Trending Models", "kind": "hf_models",
 "url": "https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=50",
 "home": "https://huggingface.co/models", "lang": "en", "is_primary": 0, "weight": 0.70,
 "topic": "AI", "max_items": 12, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_pytorch", "name": "PyTorch · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCWXI5YeOsh03QvJ59PMaXFw",
 "home": "https://www.youtube.com/@PyTorch", "lang": "en", "is_primary": 1, "weight": 0.80,
 "topic": "AI", "max_items": 15, "proxy_mode": "proxy",
 },
 {
 "key": "youtube_huggingface", "name": "Hugging Face · 视频", "kind": "rss",
 "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCHlNU7kIZhRgSbhHvFoy72w",
 "home": "https://www.youtube.com/@huggingface", "lang": "en", "is_primary": 1, "weight": 0.65,
 "topic": "AI", "max_items": 15, "proxy_mode": "proxy",
 },
 {
 "key": "vllm_blog", "name": "vLLM Blog", "kind": "rss",
 "url": "https://vllm.ai/blog/rss.xml", "home": "https://vllm.ai/blog",
 "lang": "en", "is_primary": 1, "weight": 0.80, "topic": "AI", "max_items": 20,
 },
 {
 "key": "pytorch_blog", "name": "PyTorch Blog", "kind": "rss",
 "url": "https://pytorch.org/blog/feed/", "home": "https://pytorch.org/blog/",
 "lang": "en", "is_primary": 1, "weight": 0.80, "topic": "AI", "max_items": 15,
 },
 {
 "key": "tensorflow_blog", "name": "TensorFlow Blog", "kind": "rss",
 "url": "https://blog.tensorflow.org/feeds/posts/default?alt=rss",
 "home": "https://blog.tensorflow.org/", "lang": "en", "is_primary": 1, "weight": 0.68,
 "topic": "AI", "max_items": 15, "proxy_mode": "proxy",
 },
 {
 "key": "langchain_blog", "name": "LangChain Blog", "kind": "rss",
 "url": "https://www.langchain.com/blog/rss.xml", "home": "https://www.langchain.com/blog",
 "lang": "en", "is_primary": 1, "weight": 0.62, "topic": "AI", "max_items": 15,
 "filter": 1,
 },
 {
 "key": "simonwillison_ai", "name": "Simon Willison · AI", "kind": "rss",
 "url": "https://simonwillison.net/tags/ai.atom", "home": "https://simonwillison.net/tags/ai/",
 "lang": "en", "is_primary": 0, "weight": 0.72, "topic": "AI", "max_items": 15,
 },
 {
 "key": "interconnects", "name": "Interconnects", "kind": "rss",
 "url": "https://www.interconnects.ai/feed", "home": "https://www.interconnects.ai/",
 "lang": "en", "is_primary": 0, "weight": 0.68, "topic": "AI", "max_items": 12,
 },
 {
 "key": "latent_space_rss", "name": "Latent Space", "kind": "rss",
 "url": "https://www.latent.space/feed", "home": "https://www.latent.space/",
 "lang": "en", "is_primary": 0, "weight": 0.75, "topic": "AI", "max_items": 12,
 },
 {
 "key": "gh_vllm", "name": "vLLM Releases", "kind": "github_releases",
 "url": "https://api.github.com/repos/vllm-project/vllm/releases?per_page=30",
 "home": "https://github.com/vllm-project/vllm/releases", "lang": "en", "is_primary": 1,
 "weight": 0.58, "topic": "AI", "max_items": 10,
 },
 {
 "key": "gh_pytorch", "name": "PyTorch Releases", "kind": "github_releases",
 "url": "https://api.github.com/repos/pytorch/pytorch/releases?per_page=30",
 "home": "https://github.com/pytorch/pytorch/releases", "lang": "en", "is_primary": 1,
 "weight": 0.60, "topic": "AI", "max_items": 8,
 },
 {
 "key": "bbc_tech", "name": "BBC News · Technology", "kind": "rss",
 "url": "https://feeds.bbci.co.uk/news/technology/rss.xml",
 "home": "https://www.bbc.com/news/technology", "lang": "en", "is_primary": 0,
 "weight": 0.72, "topic": "科技", "max_items": 25, "proxy_mode": "proxy",
 },
 {
 "key": "register_home", "name": "The Register", "kind": "rss",
 "url": "https://www.theregister.com/headlines.atom", "home": "https://www.theregister.com/",
 "lang": "en", "is_primary": 0, "weight": 0.68, "topic": "AI", "max_items": 40,
 "filter": 1, "proxy_mode": "proxy",
 },
 {
 "key": "heise_ai", "name": "heise online · Künstliche Intelligenz", "kind": "rss",
 "url": "https://www.heise.de/thema/Kuenstliche-Intelligenz.xml",
 "home": "https://www.heise.de/thema/Kuenstliche-Intelligenz", "lang": "de", "is_primary": 0,
 "weight": 0.68, "topic": "AI", "max_items": 60, "proxy_mode": "proxy",
 },
 {
 "key": "itmedia_aiplus", "name": "ITmedia AI＋", "kind": "rss",
 "url": "https://rss.itmedia.co.jp/rss/2.0/aiplus.xml",
 "home": "https://www.itmedia.co.jp/aiplus/", "lang": "ja", "is_primary": 0,
 "weight": 0.72, "topic": "AI", "max_items": 20,
 },
 {
 "key": "etnews_ai", "name": "전자신문 ETNews · AI", "kind": "rss",
 "url": "https://rss.etnews.com/04046.xml", "home": "https://www.etnews.com/",
 "lang": "ko", "is_primary": 0, "weight": 0.68, "topic": "AI", "max_items": 30,
 },
 {
 "key": "economictimes_tech", "name": "The Economic Times · Tech", "kind": "rss",
 "url": "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",
 "home": "https://economictimes.indiatimes.com/tech", "lang": "en", "is_primary": 0,
 "weight": 0.68, "topic": "AI", "max_items": 40, "filter": 1, "proxy_mode": "proxy",
 },
 {
    "key": "sciam", "name": "Scientific American", "kind": "rss",
    "url": "https://www.scientificamerican.com/platform/syndication/rss/",
    "home": "https://www.scientificamerican.com/", "lang": "en", "is_primary": 0,
    "weight": 0.72, "topic": "科学", "max_items": 50,
 },
 {
    "key": "stats_cn", "name": "国家统计局 · 最新发布", "kind": "rss",
    "url": "https://www.stats.gov.cn/sj/zxfb/rss.xml",
    "home": "https://www.stats.gov.cn/sj/zxfb/", "lang": "zh", "is_primary": 1,
    "weight": 0.92, "topic": "财经", "subtopics": ["社会", "经济"], "max_items": 80,
    "proxy_mode": "direct",
 },
 {
    "key": "nasa", "name": "NASA News", "kind": "rss",
    "url": "https://www.nasa.gov/feed/", "home": "https://www.nasa.gov/news/",
    "lang": "en", "is_primary": 1, "weight": 0.90, "topic": "科学",
    "subtopics": ["科技"], "max_items": 30, "proxy_mode": "direct",
 },
 {
    "key": "bair", "name": "BAIR · Berkeley AI Research", "kind": "rss",
    "url": "https://bair.berkeley.edu/blog/feed.xml",
    "home": "https://bair.berkeley.edu/blog/", "lang": "en", "is_primary": 1,
    "weight": 0.86, "topic": "AI", "max_items": 20, "evidence_scope": "research_blog",
    "proxy_mode": "direct",
 },
 {
    "key": "ai_snake_oil", "name": "AI Snake Oil", "kind": "rss",
    "url": "https://www.aisnakeoil.com/feed", "home": "https://www.aisnakeoil.com/",
    "lang": "en", "is_primary": 0, "weight": 0.80, "topic": "AI", "max_items": 20,
    "proxy_mode": "direct",
 },
 {
    "key": "openai_codex", "name": "OpenAI Codex Releases", "kind": "github_releases",
    "url": "https://api.github.com/repos/openai/codex/releases?per_page=20",
    "home": "https://github.com/openai/codex/releases", "lang": "en", "is_primary": 0,
    "weight": 0.78, "topic": "AI", "max_items": 10, "proxy_mode": "direct",
 },
 {
    "key": "elevenlabs", "name": "ElevenLabs Blog", "kind": "rss",
    "url": "https://elevenlabs.io/blog/rss.xml", "home": "https://elevenlabs.io/blog",
    "lang": "en", "is_primary": 1, "weight": 0.76, "topic": "AI", "max_items": 20,
    "proxy_mode": "direct",
  },
  {
    "key": "bilibili_chanpinjun", "name": "产品君 · 哔哩哔哩", "kind": "bilibili_user",
    "url": "https://api.bilibili.com/x/space/wbi/arc/search?mid=1845434732&ps=30&pn=1&order=pubdate",
    "home": "https://space.bilibili.com/1845434732", "lang": "zh", "is_primary": 0,
    "weight": 0.65, "topic": "AI", "max_items": 30, "proxy_mode": "direct",
    "channel_role": "community", "evidence_scope": "discovery_only",
    "review_reason": "用户指定中文 AI 周报视频信源;作为发现与线索来源,不单独作为独立核实证据",
    "reviewed_at": "2026-12-21",
  },
]

# Country centroid markers are maintained in server/geo.py.
SOURCE_COUNTRY = {
    "qbitai": "CN",
    "aiera": "CN",
    "kexue": "CN", "aihot": "CN", "aihot_all": "CN", "aihot_hot": "CN", "ithome": "CN", "leiphone": "CN", "infoq": "CN", "tmtpost": "CN",
    "ifanr": "CN",
    "theverge_ai": "US", "mit_tr": "US", "ars_ai": "US", "openai": "US", "google_ai": "US",
    "anthropic_news": "US", "runway_dev": "US", "cursor_changelog": "US",
 "seed_blog": "CN", "gemini_api_changelog": "US", "zcode_changelog": "CN",
 "siliconflow_updates": "CN", "ollama_releases": "US", "transformers_releases": "US",
    "wired_ai": "US", "cnbc_tech": "US", "hn": "US", "arxiv": "US", "github": "US",
    "techcrunch_ai": "US", "ieee_ai": "US", "sciencedaily_ai": "US",
    "huggingface": "US",
    "science": "US", "nvidia_blog": "US", "aws_ml": "US",
    "deepmind": "GB", "nature": "GB", "sifted": "GB",
    "decoder": "DE", "techeu": "BE", "techinasia": "SG", "aimindia": "IN",
    "politico": "US", "cnbc_economy": "US",
    "kimi_blog": "CN", "minimax_blog": "CN", "zhidx": "CN",
    "deepseek_updates": "CN", "qwen_blog": "CN",
    "chinanews_china": "CN", "chinanews_world": "CN", "chinanews_finance": "CN",
    "chinanews_culture": "CN", "chinanews_society": "CN",
    "msr": "US", "apple_ml": "US", "mit_news_ai": "US",
    "quanta": "US", "sciencenews": "US", "ars_science": "US", "techmeme": "US",
    "zhihu_rss_hot": "CN", "github_blog": "US", "github_changelog": "US",
    "arxiv_cs": "US", "arxiv_math": "US", "arxiv_stat": "US",
    "gnews_shandong": "CN", "gnews_beijing": "CN", "gnews_shanghai": "CN",
    "gnews_south": "CN", "gnews_central": "CN", "thepaper": "CN", "kr36": "CN", "guancha": "CN",
    "sustech_news": "CN", "sustech_math": "CN",
    "twz": "US", "defensenews": "US",
    "fortune": "US", "france24": "FR", "zdnet": "US", "androidauthority": "US",
    "macrumors": "US", "hollywoodreporter": "US", "sixthtone": "CN",
 "youtube_openai": "US", "youtube_deepmind": "US", "youtube_anthropic": "US",
 "youtube_nvidia": "US", "youtube_msr": "US",
    "anthropic_research": "US", "mistral_news": "FR", "google_research": "US",
    "meta_newsroom_tech": "US", "together_blog": "US",
    "hf_daily_papers": "US", "hf_models_trending": "US",
    "youtube_pytorch": "US", "youtube_huggingface": "US",
    "vllm_blog": "US", "pytorch_blog": "US", "tensorflow_blog": "US",
    "langchain_blog": "US", "simonwillison_ai": "GB", "interconnects": "US",
    "latent_space_rss": "US", "gh_vllm": "US", "gh_pytorch": "US",
    "bbc_tech": "GB", "register_home": "GB", "heise_ai": "DE",
    "itmedia_aiplus": "JP", "etnews_ai": "KR", "economictimes_tech": "IN",
    "sciam": "US", "stats_cn": "CN", "nasa": "US", "bair": "US",
    "ai_snake_oil": "US", "openai_codex": "US", "elevenlabs": "US",
 "bilibili_chanpinjun": "CN",
}


RETIRED_SOURCE_KEYS = (
    "phys_ai", "npr_business", "npr_culture", "npr_politics", "variety", "youtube_meta_ai",
)


def _purge_retired_sources(conn: sqlite3.Connection) -> None:
    """Remove retired sources and repair stories that referenced them."""
    marks = ",".join("?" for _ in RETIRED_SOURCE_KEYS)
    removed = conn.execute(
        f"SELECT id, story_id FROM items WHERE source_key IN ({marks})", RETIRED_SOURCE_KEYS
    ).fetchall()
    conn.execute(f"DELETE FROM sources WHERE key IN ({marks})", RETIRED_SOURCE_KEYS)
    if not removed:
        return
    item_ids = [int(r["id"]) for r in removed]
    story_ids = sorted({int(r["story_id"]) for r in removed if r["story_id"] is not None})
    imarks = ",".join("?" for _ in item_ids)
    conn.execute(f"DELETE FROM item_media WHERE item_id IN ({imarks})", item_ids)
    conn.execute(f"DELETE FROM evidence WHERE item_id IN ({imarks})", item_ids)
    conn.execute(f"DELETE FROM items WHERE id IN ({imarks})", item_ids)
    stamp = now()
    for sid in story_ids:
        remaining = conn.execute(
            """SELECT title, excerpt, url FROM items WHERE story_id=?
               ORDER BY is_primary DESC, published_at DESC, id LIMIT 1""",
            (sid,),
        ).fetchone()
        if remaining is None:
            claim_ids = [int(r["id"]) for r in conn.execute(
                "SELECT id FROM claims WHERE story_id=?", (sid,)
            )]
            if claim_ids:
                cmarks = ",".join("?" for _ in claim_ids)
                conn.execute(f"DELETE FROM evidence WHERE claim_id IN ({cmarks})", claim_ids)
            conn.execute("DELETE FROM claims WHERE story_id=?", (sid,))
            conn.execute("DELETE FROM repo_checks WHERE story_id=?", (sid,))
            conn.execute("DELETE FROM stories WHERE id=?", (sid,))
            continue
        conn.execute(
            "DELETE FROM evidence WHERE claim_id IN (SELECT id FROM claims WHERE story_id=?)",
            (sid,),
        )
        conn.execute("DELETE FROM claims WHERE story_id=?", (sid,))
        conn.execute("DELETE FROM repo_checks WHERE story_id=?", (sid,))
        conn.execute(
            """UPDATE stories SET title=?, summary=?, title_zh='', summary_zh='',
               translated_at=NULL, status='unverified', confidence=20, verified_at=NULL,
               primary_url=?, source_count=(SELECT COUNT(DISTINCT source_key) FROM items WHERE story_id=?),
               item_count=(SELECT COUNT(*) FROM items WHERE story_id=?),
               first_published_at=COALESCE(
                 (SELECT MIN(COALESCE(NULLIF(published_at,''), stories.first_seen))
                  FROM items WHERE story_id=stories.id), first_seen),
               updated_at=? WHERE id=?""",
            (remaining["title"], remaining["excerpt"] or "", remaining["url"],
             sid, sid, stamp, sid),
        )
    orphan = conn.execute(
        "SELECT id, local_path FROM media WHERE id NOT IN (SELECT media_id FROM item_media)"
    ).fetchall()
    for m in orphan:
        rel = str(m["local_path"] or "")
        if rel:
            try:
                (config.MEDIA / rel).unlink(missing_ok=True)
            except OSError:
                pass
        conn.execute("DELETE FROM media WHERE id=?", (m["id"],))


def _retag_story_keywords(conn: sqlite3.Connection) -> None:
    """Backfill newly added keywords onto existing stories once per keyword set change."""
    rows = conn.execute(
        "SELECT term FROM keywords WHERE enabled=1 ORDER BY id"
    ).fetchall()
    terms = [str(r["term"]).strip() for r in rows if str(r["term"]).strip()]
    signature = hashlib.sha1("\n".join(terms).encode()).hexdigest()
    if meta_get(conn, "keyword_tag_sig", "") == signature:
        return
    added_total = 0
    for story in conn.execute(
        "SELECT id,title,summary,keywords_json FROM stories"
    ).fetchall():
        tags = json_load(story["keywords_json"], [])
        if not isinstance(tags, list):
            tags = []
        clean = [str(t)[:40] for t in tags if isinstance(t, str) and t.strip()]
        known = {t.casefold() for t in clean}
        text = f"{story['title'] or ''} {story['summary'] or ''}"
        low = text.lower()
        added = 0
        for term in terms:
            if len(clean) >= 12:
                break
            key = term.casefold()
            if len(term) < 2 or key in known:
                continue
            if term.isascii():
                hit = re.search(
                    rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", text, re.I
                ) is not None
            else:
                hit = key in low
            if hit:
                clean.append(term)
                known.add(key)
                added += 1
        if added:
            conn.execute(
                "UPDATE stories SET keywords_json=? WHERE id=?",
                (json.dumps(clean, ensure_ascii=False), story["id"]),
            )
            added_total += added
    meta_set(conn, "keyword_tag_sig", signature)
    if added_total:
        conn.commit()


def seed(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    if "country" not in cols:
        conn.execute("ALTER TABLE sources ADD COLUMN country TEXT DEFAULT ''")
    if "topic" not in cols:
        conn.execute("ALTER TABLE sources ADD COLUMN topic TEXT DEFAULT 'AI'")
    if "max_items" not in cols:
        conn.execute("ALTER TABLE sources ADD COLUMN max_items INTEGER DEFAULT 0")
    if "proxy_mode" not in cols:
        conn.execute(
            "ALTER TABLE sources ADD COLUMN proxy_mode TEXT NOT NULL DEFAULT 'direct'"
        )
    for col, ddl in (
        ("publisher", "TEXT DEFAULT ''"),
        ("publisher_key", "TEXT DEFAULT ''"),
        ("channel_role", "TEXT DEFAULT 'independent_media'"),
        ("content_types", "TEXT DEFAULT 'article'"),
        ("evidence_scope", "TEXT DEFAULT 'independent_media'"),
        ("topics", "TEXT DEFAULT ''"),
        ("status", "TEXT NOT NULL DEFAULT 'active'"),
        ("review_reason", "TEXT DEFAULT ''"),
        ("reviewed_at", "TEXT DEFAULT ''"),
        ("fetch_interval_min", "INTEGER NOT NULL DEFAULT 30"),
        ("next_run_at", "TEXT DEFAULT ''"),
        ("consecutive_failures", "INTEGER NOT NULL DEFAULT 0"),
        ("last_success_at", "TEXT DEFAULT ''"),
        ("last_http_status", "INTEGER NOT NULL DEFAULT 0"),
        ("etag", "TEXT DEFAULT ''"),
        ("last_modified", "TEXT DEFAULT ''"),
        ("avg_latency_ms", "REAL DEFAULT 0"),
        ("last_items_count", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if col not in cols:
            conn.execute(f"ALTER TABLE sources ADD COLUMN {col} {ddl}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_source_pub ON items(source_key, published_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_stories_status_time ON stories(status, first_published_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_claims_story ON claims(story_id)"
    )
    icols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    if "media_checked_at" not in icols:
        conn.execute("ALTER TABLE items ADD COLUMN media_checked_at TEXT")
    if "media_attempts" not in icols:
        conn.execute("ALTER TABLE items ADD COLUMN media_attempts INTEGER NOT NULL DEFAULT 0")
    if "date_status" not in icols:
        conn.execute("ALTER TABLE items ADD COLUMN date_status TEXT DEFAULT ''")
    if "date_source" not in icols:
        conn.execute("ALTER TABLE items ADD COLUMN date_source TEXT DEFAULT ''")
    if "source_updated_at" not in icols:
        conn.execute("ALTER TABLE items ADD COLUMN source_updated_at TEXT DEFAULT ''")
    for col, ddl in (
        ("original_url", "TEXT DEFAULT ''"),
        ("publisher", "TEXT DEFAULT ''"),
        ("publisher_key", "TEXT DEFAULT ''"),
        ("origin_key", "TEXT DEFAULT ''"),
        ("raw_url", "TEXT DEFAULT ''"),
        ("request_url", "TEXT DEFAULT ''"),
        ("item_key", "TEXT DEFAULT ''"),
        ("section_anchor", "TEXT DEFAULT ''"),
        ("date_precision", "TEXT DEFAULT ''"),
        ("published_at_raw", "TEXT DEFAULT ''"),
        ("source_discovered_at", "TEXT DEFAULT ''"),
    ):
        if col not in icols:
            conn.execute(f"ALTER TABLE items ADD COLUMN {col} {ddl}")
    # Existing databases had a global unique index on canonical_url; changelog
    # entries legitimately share one page URL with different stable identities.
    conn.execute("DROP INDEX IF EXISTS idx_items_url")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_canonical_url ON items(canonical_url)")
    conn.execute(
        """UPDATE items SET item_key = source_key || ':url:' || canonical_url
           WHERE COALESCE(item_key,'')='' AND COALESCE(canonical_url,'')!=''"""
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_items_item_key ON items(item_key) WHERE item_key != ''"
    )
    mcols = {r[1] for r in conn.execute("PRAGMA table_info(media)")}
    if "duration" not in mcols:
        conn.execute("ALTER TABLE media ADD COLUMN duration REAL DEFAULT 0")
    if "quality_score" not in mcols:
        conn.execute("ALTER TABLE media ADD COLUMN quality_score REAL DEFAULT 0")
    kcols = {r[1] for r in conn.execute("PRAGMA table_info(keywords)")}
    if "parent" not in kcols:
        conn.execute("ALTER TABLE keywords ADD COLUMN parent TEXT DEFAULT ''")
    if "tier" not in kcols:
        conn.execute("ALTER TABLE keywords ADD COLUMN tier TEXT DEFAULT 'derived'")
    scols = {r[1] for r in conn.execute("PRAGMA table_info(stories)")}
    if "first_published_at" not in scols:
        conn.execute("ALTER TABLE stories ADD COLUMN first_published_at TEXT DEFAULT ''")
    if "title_zh" not in scols:
        conn.execute("ALTER TABLE stories ADD COLUMN title_zh TEXT DEFAULT ''")
    if "summary_zh" not in scols:
        conn.execute("ALTER TABLE stories ADD COLUMN summary_zh TEXT DEFAULT ''")
    if "translated_at" not in scols:
        conn.execute("ALTER TABLE stories ADD COLUMN translated_at TEXT")
    for col, ddl in (
        ("independent_source_count", "INTEGER NOT NULL DEFAULT 0"),
        ("verification_reason", "TEXT DEFAULT ''"),
        ("verification_kind", "TEXT DEFAULT ''"),
        ("merge_checked_at", "TEXT DEFAULT ''"),
    ):
        if col not in scols:
            conn.execute(f"ALTER TABLE stories ADD COLUMN {col} {ddl}")
    ccols = {r[1] for r in conn.execute("PRAGMA table_info(claims)")}
    for col, ddl in (
        ("independent_support_count", "INTEGER NOT NULL DEFAULT 0"),
        ("support_origins_json", "TEXT DEFAULT '[]'"),
        ("contradiction_count", "INTEGER NOT NULL DEFAULT 0"),
        ("reason", "TEXT DEFAULT ''"),
    ):
        if col not in ccols:
            conn.execute(f"ALTER TABLE claims ADD COLUMN {col} {ddl}")
    ecols = {r[1] for r in conn.execute("PRAGMA table_info(evidence)")}
    for col, ddl in (
        ("origin_url", "TEXT DEFAULT ''"),
        ("publisher", "TEXT DEFAULT ''"),
        ("publisher_key", "TEXT DEFAULT ''"),
        ("origin_key", "TEXT DEFAULT ''"),
        ("channel_key", "TEXT DEFAULT ''"),
    ):
        if col not in ecols:
            conn.execute(f"ALTER TABLE evidence ADD COLUMN {col} {ddl}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_stories_first_published ON stories(first_published_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_stories_translated ON stories(translated_at)"
    )
    conn.execute(
        """UPDATE stories SET first_published_at=COALESCE(
             (SELECT MIN(CASE
                WHEN COALESCE(i.published_at,'')='' THEN NULL
                WHEN COALESCE(i.date_status,'') IN ('missing','updated_only','fallback') THEN NULL
                WHEN COALESCE(i.date_status,'')=''
                     AND julianday(i.published_at) IS NOT NULL
                     AND julianday(i.fetched_at) IS NOT NULL
                     AND julianday(i.published_at)=julianday(i.fetched_at) THEN NULL
                WHEN julianday(i.published_at) IS NULL THEN NULL
                ELSE strftime('%Y-%m-%dT%H:%M:%S+00:00', i.published_at) END)
              FROM items i WHERE i.story_id=stories.id), '')
           WHERE COALESCE(first_published_at,'')=''"""
    )
    conn.execute(
        "UPDATE stories SET summary='' WHERE lower(trim(summary)) IN ('null','none','undefined')"
    )
    conn.execute(
        "UPDATE stories SET summary_zh='' WHERE lower(trim(summary_zh)) IN ('null','none','undefined')"
    )
    conn.execute(
        "UPDATE items SET excerpt='' WHERE lower(trim(excerpt)) IN ('null','none','undefined')"
    )
    ts = now()
    conn.executemany(
        "INSERT OR IGNORE INTO keywords(term, note, created_at) VALUES (?,?,?)",
        [(t, n, ts) for t, n in SEED_KEYWORDS],
    )
    conn.execute("DELETE FROM keywords WHERE term IN ('李景治','Li Jingzhi')")
    conn.execute(
        f"UPDATE keywords SET note='顶层主题', parent='', tier='root' WHERE term IN ({','.join('?' * len(ROOT_TERMS))})",
        ROOT_TERMS,
    )
    for root, children in KEYWORD_PARENTS.items():
        conn.executemany(
            "UPDATE keywords SET parent=?, tier='derived' WHERE term=?",
            [(root, child) for child in children],
        )
    conn.execute("UPDATE keywords SET tier='derived' WHERE COALESCE(tier,'')=''")
    conn.executemany("DELETE FROM sources WHERE key=?", [
        ("xinhua_politics",), ("xinhua_economy",), ("xinhua_culture",),
        ("xinhua_tech",), ("zhipu_research",),
    ])
    if meta_get(conn, "retired_sources_purged_2026_12_20", "") != "1":
        _purge_retired_sources(conn)
        meta_set(conn, "retired_sources_purged_2026_12_20", "1")
    registry_changed = meta_get(conn, "source_registry_version", "") != source_registry.REGISTRY_VERSION
    specs = source_registry.registry_specs(SEED_SOURCES, SOURCE_COUNTRY)
    existing_keys = {r[0] for r in conn.execute("SELECT key FROM sources")}
    for s in specs:
        topic = s.get("topic", "AI")
        max_items = int(s.get("max_items", 0) or 0)
        proxy_mode = source_registry.normalize_proxy_mode(s.get("proxy_mode")) if hasattr(source_registry, "normalize_proxy_mode") else str(s.get("proxy_mode", "direct") or "direct").strip().lower()
        if proxy_mode not in ("direct", "proxy", "auto"):
            proxy_mode = "direct"
        if s["key"] not in existing_keys:
            conn.execute(
                """INSERT INTO sources
                   (key,name,kind,url,home,lang,is_primary,country,weight,enabled,topic,max_items,proxy_mode,
                    publisher,publisher_key,channel_role,content_types,evidence_scope,topics,status,
                    review_reason,reviewed_at,fetch_interval_min)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (s["key"], s["name"], s["kind"], s["url"], s["home"], s["lang"], s["is_primary"],
                 s["country"], s["weight"], s.get("enabled", 1), topic, max_items, proxy_mode,
                 s.get("publisher", ""), s.get("publisher_key", ""), s.get("channel_role", ""),
                 s.get("content_types", ""), s.get("evidence_scope", ""), s.get("topics", topic),
                 s.get("status", "active"), s.get("review_reason", ""), s.get("reviewed_at", ""),
                 int(s.get("fetch_interval_min") or 30)),
            )
            continue
        if registry_changed:
            # One-time metadata/config migration. Subsequent startups preserve
            # manual weight, status and proxy adjustments.
            conn.execute(
                """UPDATE sources SET name=?,kind=?,url=?,home=?,lang=?,is_primary=?,country=?,weight=?,
                   topic=?,max_items=?,proxy_mode=?,publisher=?,publisher_key=?,channel_role=?,
                   content_types=?,evidence_scope=?,topics=?,status=?,review_reason=?,reviewed_at=?,
                   fetch_interval_min=? WHERE key=?""",
                (s["name"], s["kind"], s["url"], s["home"], s["lang"], s["is_primary"],
                 s["country"], s["weight"], topic, max_items, proxy_mode,
                 s.get("publisher", ""), s.get("publisher_key", ""), s.get("channel_role", ""),
                 s.get("content_types", ""), s.get("evidence_scope", ""), s.get("topics", topic),
                 s.get("status", "active"), s.get("review_reason", ""), s.get("reviewed_at", ""),
                 int(s.get("fetch_interval_min") or 30), s["key"]),
            )
        else:
            conn.execute(
                """UPDATE sources SET publisher=COALESCE(NULLIF(publisher,''),?),
                   publisher_key=COALESCE(NULLIF(publisher_key,''),?),
                   channel_role=COALESCE(NULLIF(channel_role,''),?),
                   content_types=COALESCE(NULLIF(content_types,''),?),
                   evidence_scope=COALESCE(NULLIF(evidence_scope,''),?),
                   topics=COALESCE(NULLIF(topics,''),?) WHERE key=?""",
                (s.get("publisher", ""), s.get("publisher_key", ""), s.get("channel_role", ""),
                 s.get("content_types", ""), s.get("evidence_scope", ""), s.get("topics", topic),
                 s["key"]),
            )
    if registry_changed:
        meta_set(conn, "source_registry_version", source_registry.REGISTRY_VERSION)
    conn.execute(
        "UPDATE media SET status='pending', error='' WHERE status IN ('embed','remote')"
    )
    _retag_story_keywords(conn)
    conn.commit()


def meta_get(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value)
    )
    conn.commit()


def snapshot_version(conn: sqlite3.Connection) -> str:
    """Monotonic data version maintained by SQLite triggers in one snapshot."""
    row = conn.execute("SELECT version FROM snapshot_state WHERE id=1").fetchone()
    if row is not None:
        return f"v{int(row[0])}"
    return "v0"


def bump_snapshot(conn: sqlite3.Connection) -> None:
    """Explicit bump for schema/seed/manual migrations."""
    conn.execute("UPDATE snapshot_state SET version=version+1 WHERE id=1")


def total_cost(conn: sqlite3.Connection) -> float:
    row = conn.execute("SELECT COALESCE(SUM(cost_cny),0) c FROM llm_calls").fetchone()
    return float(row["c"])


def json_load(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default
