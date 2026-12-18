from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB_PATH = DATA / "factlayer.db"
CACHE = DATA / "cache"
REPOS = DATA / "repos"
MEDIA = DATA / "media"
LOGS = DATA / "logs"
RUN_DIR = DATA / "run"
WEB_DIST = ROOT / "web" / "dist"

for d in (DATA, CACHE, REPOS, MEDIA, LOGS, RUN_DIR):
    d.mkdir(parents=True, exist_ok=True)


def _load_env() -> None:
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-flash")
BUDGET_STOP_CNY = float(os.getenv("BUDGET_STOP_CNY", "85"))
CYCLE_INTERVAL_MIN = int(os.getenv("CYCLE_INTERVAL_MIN", "30"))
MAX_VERIFY_PER_CYCLE = int(os.getenv("MAX_VERIFY_PER_CYCLE", "12"))
MAX_REPOS_PER_CYCLE = int(os.getenv("MAX_REPOS_PER_CYCLE", "3"))
MAX_TRANSLATE_PER_CYCLE = int(os.getenv("MAX_TRANSLATE_PER_CYCLE", "80"))
MAX_MEDIA_ENRICH_PER_CYCLE = int(os.getenv("MAX_MEDIA_ENRICH_PER_CYCLE", "12"))
MAX_MEDIA_DOWNLOAD_PER_CYCLE = int(os.getenv("MAX_MEDIA_DOWNLOAD_PER_CYCLE", "60"))
MAX_MEDIA_PER_ITEM = int(os.getenv("MAX_MEDIA_PER_ITEM", "8"))
MEDIA_MAX_IMAGE_BYTES = int(os.getenv("MEDIA_MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))
MEDIA_MAX_VIDEO_BYTES = int(os.getenv("MEDIA_MAX_VIDEO_BYTES", str(25 * 1024 * 1024)))
YTDLP_MAX_FILESIZE_MB = int(os.getenv("YTDLP_MAX_FILESIZE_MB", "80"))
YTDLP_TIMEOUT_SEC = int(os.getenv("YTDLP_TIMEOUT_SEC", "60"))
YTDLP_PER_CALL = int(os.getenv("YTDLP_PER_CALL", "4"))
YTDLP_COOKIES_FILE = os.getenv("YTDLP_COOKIES_FILE", "")
YTDLP_COOKIES_FROM_BROWSER = os.getenv("YTDLP_COOKIES_FROM_BROWSER", "")
IKNOW_BASE_URL = os.getenv("IKNOW_BASE_URL", "").rstrip("/")
IKNOW_API_KEY = os.getenv("IKNOW_API_KEY", "")
IKNOW_PREFIX = (os.getenv("IKNOW_PREFIX", "/inews").rstrip("/") or "/inews")
IKNOW_CLIENT = os.getenv("IKNOW_CLIENT", "inews")
IKNOW_ENABLED = bool(IKNOW_BASE_URL and IKNOW_API_KEY)
IKNOW_SYNC_PER_CYCLE = int(os.getenv("IKNOW_SYNC_PER_CYCLE", "200"))
PORT = int(os.getenv("PORT", "8791"))

# CNY per 1M tokens, from the model catalog (deepseek-flash).
PRICE_INPUT = 0.3
PRICE_OUTPUT = 1.2
PRICE_CACHE_READ = 0.006

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def cost_cny(inp: int, out: int, cache_read: int = 0) -> float:
    return inp / 1e6 * PRICE_INPUT + out / 1e6 * PRICE_OUTPUT + cache_read / 1e6 * PRICE_CACHE_READ
