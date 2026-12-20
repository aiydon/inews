import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
} from "react";
import {
  Bootstrap,
  FeedEntry,
  FeedResponse,
  num,
  timeAgo,
  useApi,
} from "../api";
import { Empty, Loading, SectionTitle, StoryCard } from "../components";

const PAGE_SIZE = 20;
const RETURN_KEY = "inews-feed-return";
const RETURN_TTL = 30 * 60 * 1000;

const WINDOWS = [
  { key: "today", label: "24 小时" },
  { key: "3d", label: "3 天" },
  { key: "week", label: "7 天" },
  { key: "all", label: "全部" },
];

const STATUSES = [
  { key: "", label: "全部" },
  { key: "verified", label: "已核实" },
  { key: "mostly", label: "基本可信" },
  { key: "disputed", label: "存在冲突" },
  { key: "unverified", label: "待核实" },
];

const SORTS = [
  { key: "recent", label: "最新出现" },
  { key: "importance", label: "重要优先" },
  { key: "verified", label: "可信优先" },
  { key: "heat", label: "热度" },
  { key: "disputed", label: "争议优先" },
];

const DEFAULT_FILTERS: FeedFilters = {
  status: "verified",
  window: "week",
  category: "",
  q: "",
  keyword: "",
  country: "",
  minImportance: 0,
  minConfidence: 0,
  sort: "recent",
  page: 1,
};

type FeedFilters = {
  status: string;
  window: string;
  category: string;
  q: string;
  keyword: string;
  country: string;
  minImportance: number;
  minConfidence: number;
  sort: string;
  page: number;
};

type SavedPosition = {
  y: number;
  href: string;
  at: number;
};

function parseScore(value: string | null): number {
  if (!value) return 0;
  const n = Number(value);
  return Number.isFinite(n) ? Math.min(100, Math.max(0, Math.round(n))) : 0;
}

function readFiltersFromUrl(): FeedFilters {
  const params = new URLSearchParams(window.location.search);
  const rawStatus = params.get("status");
  const rawWindow = params.get("window");
  const rawSort = params.get("sort");
  const rawPage = Number(params.get("page"));
  const filters: FeedFilters = {
    status:
      rawStatus === null
        ? DEFAULT_FILTERS.status
        : STATUSES.some((s) => s.key === rawStatus)
          ? rawStatus
          : DEFAULT_FILTERS.status,
    window: WINDOWS.some((w) => w.key === rawWindow)
      ? (rawWindow as string)
      : DEFAULT_FILTERS.window,
    category: params.get("category") || "",
    q: params.get("q") || "",
    keyword: params.get("keyword") || "",
    country: params.get("country") || "",
    minImportance: parseScore(params.get("min_importance")),
    minConfidence: parseScore(params.get("min_confidence")),
    sort: SORTS.some((s) => s.key === rawSort) ? (rawSort as string) : DEFAULT_FILTERS.sort,
    page: Number.isFinite(rawPage) && rawPage >= 1 ? Math.floor(rawPage) : 1,
  };
  if (filters.category === "热榜") {
    filters.status = "";
    filters.country = "";
    filters.minImportance = 0;
    filters.minConfidence = 0;
  }
  return filters;
}

function readSavedPosition(): SavedPosition | null {
  const isValid = (value: Partial<SavedPosition> | null | undefined): value is SavedPosition =>
    Boolean(
      value &&
        typeof value.y === "number" &&
        Number.isFinite(value.y) &&
        typeof value.href === "string" &&
        (typeof value.at !== "number" || Date.now() - value.at <= RETURN_TTL),
    );
  try {
    const state = window.history.state as { feedScroll?: Partial<SavedPosition> } | null;
    if (isValid(state?.feedScroll)) return state.feedScroll;
    const raw = window.sessionStorage.getItem(RETURN_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SavedPosition>;
    return isValid(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

function clearSavedPosition() {
  try {
    window.sessionStorage.removeItem(RETURN_KEY);
  } catch {
    // ignore storage access failures
  }
  try {
    const state = window.history.state as Record<string, unknown> | null;
    if (state && typeof state === "object" && "feedScroll" in state) {
      const next = { ...state };
      delete next.feedScroll;
      window.history.replaceState(next, "", window.location.href);
    }
  } catch {
    // ignore history access failures
  }
}

function rememberFeedPosition() {
  const saved: SavedPosition = {
    y: Math.max(0, window.scrollY),
    href: `${window.location.pathname}${window.location.search}`,
    at: Date.now(),
  };
  try {
    window.sessionStorage.setItem(RETURN_KEY, JSON.stringify(saved));
    window.history.replaceState(
      { ...(window.history.state || {}), feedScroll: saved },
      "",
      window.location.href,
    );
  } catch {
    // ignore storage/history access failures
  }
}

function HotFeedRow({ entry }: { entry: Extract<FeedEntry, { kind: "hot" }> }) {
  const item = entry.hot;
  const heatNumber = Number(item.heat);
  const heat = item.heat
    ? Number.isFinite(heatNumber)
      ? num(heatNumber)
      : item.heat
    : "";
  return (
    <article className="story-card feed-hot-card">
      <div className="card-body">
        <div className="card-top">
          <span className="stamp status-hot stamp-sm">
            <span className="dot" />
            热榜
          </span>
          <span className="cat">{item.platform_name}</span>
          <span className="sep">/</span>
          <span className="time">{timeAgo(entry.published_at)}</span>
          {item.times_seen > 1 && <span className="cat">持续 {item.times_seen} 次</span>}
        </div>
        <a className="card-title" href={entry.url} target="_blank" rel="noreferrer">
          {entry.title}
        </a>
        {entry.summary && <p className="card-summary">{entry.summary}</p>}
        <div className="card-meta">
          <span className="sources">{entry.source_names.join(" · ")}</span>
          {item.rank > 0 && <span className="meta-item">第 {item.rank} 位</span>}
          {heat && (
            <span className="meta-item">
              热度 <b>{heat}</b>
            </span>
          )}
          <span className="meta-item">外部链接</span>
        </div>
      </div>
    </article>
  );
}

export default function Feed({ boot }: { boot: Bootstrap | null }) {
  const [filters, setFilters] = useState<FeedFilters>(readFiltersFromUrl);
  const [debouncedQ, setDebouncedQ] = useState(() => filters.q.trim());
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const savedPositionRef = useRef<SavedPosition | null>(readSavedPosition());
  const restoredRef = useRef(false);

  function updateFilters(patch: Partial<FeedFilters>) {
    setFilters((prev) => {
      const next: FeedFilters = {
        ...prev,
        ...patch,
        page: "page" in patch ? patch.page || 1 : 1,
      };
      if (patch.category === "热榜") {
        next.status = "";
        next.country = "";
        next.minImportance = 0;
        next.minConfidence = 0;
      } else if (
        prev.category === "热榜" &&
        (("status" in patch && next.status !== "") ||
          ("country" in patch && next.country !== "") ||
          ("minImportance" in patch && next.minImportance > 0) ||
          ("minConfidence" in patch && next.minConfidence > 0))
      ) {
        next.category = "";
      }
      return next;
    });
  }

  useEffect(() => {
    const nextQ = filters.q.trim();
    if (nextQ === debouncedQ) return;
    const timer = window.setTimeout(() => setDebouncedQ(nextQ), 300);
    return () => window.clearTimeout(timer);
  }, [filters.q, debouncedQ]);

  useEffect(() => {
    const params = new URLSearchParams();
    params.set("status", filters.status);
    params.set("window", filters.window);
    params.set("category", filters.category);
    params.set("q", filters.q.trim());
    params.set("keyword", filters.keyword);
    params.set("country", filters.country);
    params.set("min_importance", String(filters.minImportance));
    params.set("min_confidence", String(filters.minConfidence));
    params.set("sort", filters.sort);
    params.set("page", String(filters.page));
    const nextUrl = `${window.location.pathname}?${params.toString()}${window.location.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [filters]);

  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname !== "/feed") return;
      const next = readFiltersFromUrl();
      setFilters(next);
      setDebouncedQ(next.q.trim());
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    const previous = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    return () => {
      window.history.scrollRestoration = previous;
    };
  }, []);

  const apiPath = useMemo(() => {
    const params = new URLSearchParams();
    if (filters.status) params.set("status", filters.status);
    params.set("window", filters.window);
    if (filters.category) params.set("category", filters.category);
    if (debouncedQ) params.set("q", debouncedQ);
    if (filters.keyword) params.set("keyword", filters.keyword);
    if (filters.country) params.set("country", filters.country);
    if (filters.minImportance > 0) params.set("min_importance", String(filters.minImportance));
    if (filters.minConfidence > 0) params.set("min_confidence", String(filters.minConfidence));
    params.set("sort", filters.sort);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String((filters.page - 1) * PAGE_SIZE));
    return `/api/feed?${params.toString()}`;
  }, [
    filters.status,
    filters.window,
    filters.category,
    debouncedQ,
    filters.keyword,
    filters.country,
    filters.minImportance,
    filters.minConfidence,
    filters.sort,
    filters.page,
  ]);

  const { data, error, reload } = useApi<FeedResponse>(apiPath, 30000);
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  useEffect(() => {
    if (data) setUpdatedAt(Date.now());
  }, [data]);

  useEffect(() => {
    if (data && filters.page > totalPages) updateFilters({ page: 1 });
  }, [data, filters.page, totalPages]);

  useEffect(() => {
    if (!data || restoredRef.current) return;
    const saved = savedPositionRef.current;
    if (!saved) return;
    const currentHref = `${window.location.pathname}${window.location.search}`;
    if (saved.href !== currentHref) {
      savedPositionRef.current = null;
      clearSavedPosition();
      return;
    }
    restoredRef.current = true;
    let secondFrame = 0;
    const firstFrame = window.requestAnimationFrame(() => {
      secondFrame = window.requestAnimationFrame(() => {
        window.scrollTo({ top: saved.y, behavior: "instant" as ScrollBehavior });
        savedPositionRef.current = null;
        clearSavedPosition();
      });
    });
    return () => {
      window.cancelAnimationFrame(firstFrame);
      if (secondFrame) window.cancelAnimationFrame(secondFrame);
    };
  }, [data]);

  function handleStoryClickCapture(e: ReactMouseEvent<HTMLDivElement>) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const target = e.target instanceof Element ? e.target : null;
    if (!target?.closest('a[href^="/story/"]')) return;
    rememberFeedPosition();
  }

  function goPage(next: number) {
    updateFilters({ page: Math.min(totalPages, Math.max(1, next)) });
    document.getElementById("feed-events")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function clearQuery() {
    updateFilters({ q: "" });
    setDebouncedQ("");
  }

  function clearAllFilters() {
    setFilters({ ...DEFAULT_FILTERS });
    setDebouncedQ("");
  }

  const statusLabel = STATUSES.find((item) => item.key === filters.status)?.label;
  const windowLabel = WINDOWS.find((item) => item.key === filters.window)?.label;
  const sortLabel = SORTS.find((item) => item.key === filters.sort)?.label;
  const listTitle = filters.status ? statusLabel || "全部内容" : filters.category || "全部内容";
  const categories = useMemo(() => {
    const list = boot?.categories ?? [];
    return list.includes("热榜") ? list : ["热榜", ...list];
  }, [boot?.categories]);
  const hasActiveFilters =
    filters.status !== DEFAULT_FILTERS.status ||
    filters.window !== DEFAULT_FILTERS.window ||
    Boolean(filters.category) ||
    Boolean(filters.q.trim()) ||
    Boolean(filters.keyword) ||
    Boolean(filters.country) ||
    filters.minImportance > 0 ||
    filters.minConfidence > 0 ||
    filters.sort !== DEFAULT_FILTERS.sort;

  return (
    <div className="feed-page" onClickCapture={handleStoryClickCapture}>
      <header className="feed-page-head compact single">
        <div>
          <h1>信息流</h1>
        </div>
      </header>

      <div className="filterbar">
        <div className="tabs" role="tablist" aria-label="核实状态">
          {STATUSES.map((s) => (
            <button
              key={s.key}
              role="tab"
              aria-selected={filters.status === s.key}
              className={filters.status === s.key ? "tab active" : "tab"}
              onClick={() => updateFilters({ status: s.key })}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="filter-right">
          <select
            value={filters.window}
            onChange={(e) => updateFilters({ window: e.target.value })}
            aria-label="时间范围"
          >
            {WINDOWS.map((w) => (
              <option key={w.key} value={w.key}>{w.label}</option>
            ))}
          </select>
          <select
            value={filters.category}
            onChange={(e) => updateFilters({ category: e.target.value })}
            aria-label="分类"
          >
            <option value="">全部分类</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select
            value={filters.keyword}
            onChange={(e) => updateFilters({ keyword: e.target.value })}
            aria-label="关键词"
          >
            <option value="">全部关键词</option>
            {boot?.keywords.filter((k) => k.enabled).map((k) => (
              <option key={k.id} value={k.term}>{k.term}</option>
            ))}
          </select>
          <select
            value={filters.sort}
            onChange={(e) => updateFilters({ sort: e.target.value })}
            aria-label="排序"
          >
            {SORTS.map((s) => (
              <option key={s.key} value={s.key}>{s.label}</option>
            ))}
          </select>
          <input
            className="search"
            value={filters.q}
            onChange={(e) => {
              const nextQ = e.target.value;
              updateFilters({ q: nextQ });
              if (!nextQ.trim()) setDebouncedQ("");
            }}
            placeholder="搜索事件或声明"
            aria-label="搜索"
          />
        </div>
      </div>

      <div className="threshold-bar" aria-label="数值阈值筛选">
        <label className="threshold-control">
          <span>重要度 <b>{filters.minImportance > 0 ? `≥ ${filters.minImportance}` : "不限"}</b></span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={filters.minImportance}
            onChange={(e) => updateFilters({ minImportance: Number(e.target.value) })}
            aria-label="最低重要度"
          />
        </label>
        <label className="threshold-control">
          <span>可信度 <b>{filters.minConfidence > 0 ? `≥ ${filters.minConfidence}` : "不限"}</b></span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={filters.minConfidence}
            onChange={(e) => updateFilters({ minConfidence: Number(e.target.value) })}
            aria-label="最低可信度"
          />
        </label>
      </div>

      {hasActiveFilters && (
        <div className="active-filter-row">
          <span>当前筛选</span>
          {filters.status !== DEFAULT_FILTERS.status && (
            <button onClick={() => updateFilters({ status: DEFAULT_FILTERS.status })}>
              状态 {statusLabel || "全部"} 清除
            </button>
          )}
          {filters.window !== DEFAULT_FILTERS.window && (
            <button onClick={() => updateFilters({ window: DEFAULT_FILTERS.window })}>
              时间 {windowLabel} 清除
            </button>
          )}
          {filters.category && (
            <button onClick={() => updateFilters({ category: "" })}>
              分类 {filters.category} 清除
            </button>
          )}
          {filters.q.trim() && (
            <button onClick={clearQuery}>搜索 {filters.q.trim()} 清除</button>
          )}
          {filters.keyword && (
            <button onClick={() => updateFilters({ keyword: "" })}>
              关键词 {filters.keyword} 清除
            </button>
          )}
          {filters.country && (
            <button onClick={() => updateFilters({ country: "" })}>
              国家 {filters.country} 清除
            </button>
          )}
          {filters.minImportance > 0 && (
            <button onClick={() => updateFilters({ minImportance: 0 })}>
              重要度 ≥ {filters.minImportance} 清除
            </button>
          )}
          {filters.minConfidence > 0 && (
            <button onClick={() => updateFilters({ minConfidence: 0 })}>
              可信度 ≥ {filters.minConfidence} 清除
            </button>
          )}
          {filters.sort !== DEFAULT_FILTERS.sort && (
            <button onClick={() => updateFilters({ sort: DEFAULT_FILTERS.sort })}>
              排序 {sortLabel} 清除
            </button>
          )}
          <button type="button" className="active-filter-clear" onClick={clearAllFilters}>
            清除全部筛选
          </button>
        </div>
      )}

      <div className="feed-head" id="feed-events">
        <SectionTitle k={`${data?.total ?? 0} 条`}>{listTitle}</SectionTitle>
        <div className="feed-head-actions">
          {updatedAt && (
            <span className="mono dim">
              更新于 {new Date(updatedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <button type="button" className="btn-ghost feed-refresh" onClick={() => reload()}>
            刷新
          </button>
        </div>
      </div>

      {error && <div className="banner error">{error}</div>}
      {!data && !error && <Loading label="正在读取信息流" />}
      {data && data.items.length === 0 && (
        <Empty title="还没有符合条件的内容" sub="后台循环会自动采集；筛选只影响当前视图。" />
      )}
      <div className="story-list">
        {data?.items.map((entry) =>
          entry.kind === "story" ? (
            <StoryCard
              key={`story-${entry.story.id}`}
              story={{
                ...entry.story,
                media_count: entry.story.media_count ?? entry.media_count,
                video_count: entry.story.video_count ?? entry.video_count,
                cover_url: entry.story.cover_url || entry.cover_url,
                cover_kind: entry.story.cover_kind || entry.cover_kind,
              }}
            />
          ) : (
            <HotFeedRow key={`hot-${entry.hot.id}`} entry={entry} />
          ),
        )}
      </div>
      {data && data.total > PAGE_SIZE && (
        <nav className="pagination" aria-label="分页">
          <button type="button" disabled={filters.page <= 1} onClick={() => goPage(filters.page - 1)}>
            上一页
          </button>
          <span>第 {filters.page} / {totalPages} 页</span>
          <button type="button" disabled={filters.page >= totalPages} onClick={() => goPage(filters.page + 1)}>
            下一页
          </button>
        </nav>
      )}
    </div>
  );
}
