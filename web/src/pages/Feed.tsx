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
  useApi,
} from "../api";
import {
  Empty,
  ErrorState,
  Link,
  Loading,
  PageHeader,
  StoryCard,
} from "../components";
import { fmtFullDate, fmtTimeOnly, timeAgo } from "../ui";

const PAGE_SIZE = 20;
const RETURN_KEY = "inews-feed-return";
const RETURN_TTL = 30 * 60 * 1000;

const WINDOWS = [
  { key: "today", label: "近 24 小时" },
  { key: "3d", label: "近 3 天" },
  { key: "week", label: "近 7 天" },
  { key: "all", label: "全部时间" },
];

const STATUSES = [
  { key: "all", label: "全部" },
  { key: "verified", label: "已核实" },
  { key: "mostly", label: "基本可信" },
  { key: "disputed", label: "存在冲突" },
  { key: "unverified", label: "证据不足" },
];

const SORTS = [
  { key: "recent", label: "最新收录" },
  { key: "importance", label: "重要优先" },
  { key: "verified", label: "可信优先" },
  { key: "heat", label: "热度优先" },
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
        : rawStatus === ""
          ? "all"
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

function regionName(code: string): string {
  if (!code) return "";
  try {
    return new Intl.DisplayNames(["zh-CN"], { type: "region" }).of(code) || code;
  } catch {
    return code;
  }
}

function buildUrl(filters: FeedFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.status !== DEFAULT_FILTERS.status) params.set("status", filters.status);
  if (filters.window !== DEFAULT_FILTERS.window) params.set("window", filters.window);
  if (filters.category) params.set("category", filters.category);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (filters.keyword) params.set("keyword", filters.keyword);
  if (filters.country) params.set("country", filters.country);
  if (filters.minImportance > 0) params.set("min_importance", String(filters.minImportance));
  if (filters.minConfidence > 0) params.set("min_confidence", String(filters.minConfidence));
  if (filters.sort !== DEFAULT_FILTERS.sort) params.set("sort", filters.sort);
  if (filters.page > 1) params.set("page", String(filters.page));
  return params;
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
    <article className="news-item hot-item">
      <div className="news-item-main">
        <a className="news-title" href={entry.url} target="_blank" rel="noreferrer">
          {entry.title}
        </a>
        {entry.summary && <p className="news-summary">{entry.summary}</p>}
        <div className="news-foot">
          <span className="news-sources">{entry.source_names.join("、") || item.platform_name}</span>
          {item.rank > 0 && <span>第 {item.rank} 位</span>}
          {heat && <span>热度 {heat}</span>}
          <span className="news-aux">外部链接</span>
          <span className="news-foot-aux">
            <span className="status-badge status-hot status-badge-sm">热榜</span>
            <span className="news-category">{item.platform_name}</span>
            <time title={`最近上榜时间：${fmtFullDate(entry.published_at)}`}>
              {timeAgo(entry.published_at)}上榜
            </time>
            {item.times_seen > 1 && <span className="news-aux">连续上榜 {item.times_seen} 次</span>}
          </span>
        </div>
      </div>
    </article>
  );
}

export default function Feed({ boot }: { boot: Bootstrap | null }) {
  const [filters, setFilters] = useState<FeedFilters>(readFiltersFromUrl);
  const [debouncedQ, setDebouncedQ] = useState(() => filters.q.trim());
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState(
    () =>
      Boolean(
        new URLSearchParams(window.location.search).get("keyword") ||
          new URLSearchParams(window.location.search).get("country") ||
          parseScore(new URLSearchParams(window.location.search).get("min_importance")) > 0 ||
          parseScore(new URLSearchParams(window.location.search).get("min_confidence")) > 0,
      ),
  );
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
        next.status = "all";
        next.country = "";
        next.minImportance = 0;
        next.minConfidence = 0;
      } else if (
        prev.category === "热榜" &&
        (("status" in patch && next.status !== "all") ||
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
    const timer = window.setTimeout(() => setDebouncedQ(nextQ), 280);
    return () => window.clearTimeout(timer);
  }, [filters.q, debouncedQ]);

  useEffect(() => {
    const params = buildUrl(filters);
    const query = params.toString();
    const nextUrl = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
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

  const categories = useMemo(() => {
    const list = boot?.categories ?? [];
    return list.includes("热榜") ? list : ["热榜", ...list];
  }, [boot?.categories]);

  const countries = useMemo(() => {
    const counts = new Map<string, number>();
    for (const source of boot?.sources ?? []) {
      if (!source.country) continue;
      counts.set(source.country, (counts.get(source.country) ?? 0) + 1);
    }
    return [...counts.entries()]
      .map(([code, count]) => ({ code, name: regionName(code), count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh-CN"));
  }, [boot?.sources]);

  const advancedCount =
    (filters.keyword ? 1 : 0) +
    (filters.country ? 1 : 0) +
    (filters.minImportance > 0 ? 1 : 0) +
    (filters.minConfidence > 0 ? 1 : 0);

  const hasActiveFilters =
    filters.status !== DEFAULT_FILTERS.status ||
    filters.window !== DEFAULT_FILTERS.window ||
    Boolean(filters.category) ||
    Boolean(filters.q.trim()) ||
    advancedCount > 0 ||
    filters.sort !== DEFAULT_FILTERS.sort;

  const statusName = STATUSES.find((s) => s.key === filters.status)?.label || "全部";
  const windowName = WINDOWS.find((w) => w.key === filters.window)?.label || filters.window;
  const sortName = SORTS.find((s) => s.key === filters.sort)?.label || filters.sort;

  return (
    <div className="feed-page" onClickCapture={handleStoryClickCapture}>
      <PageHeader
        title="信息流"
        dek="聚合多源报道，按核实状态、时间、分类和信源筛选。"
      />

      <section className="feed-toolbar-panel" aria-label="信息流筛选与操作" id="feed-events">
        <div className="feed-toolbar-top">
          <label className="feed-search">
            <span className="sr-only">搜索标题或摘要</span>
            <input
              className="search"
              type="search"
              value={filters.q}
              onChange={(e) => {
                const nextQ = e.target.value;
                updateFilters({ q: nextQ });
                if (!nextQ.trim()) setDebouncedQ("");
              }}
              placeholder="搜索标题或摘要"
              aria-label="搜索标题或摘要"
            />
          </label>
          <select
            className="desktop-filter"
            value={filters.window}
            onChange={(e) => updateFilters({ window: e.target.value })}
            aria-label="时间范围"
          >
            {WINDOWS.map((w) => (
              <option key={w.key} value={w.key}>{w.label}</option>
            ))}
          </select>
          <select
            className="desktop-filter"
            value={filters.category}
            onChange={(e) => updateFilters({ category: e.target.value })}
            aria-label="分类"
          >
            <option value="">全部分类</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select
            className="desktop-filter"
            value={filters.sort}
            onChange={(e) => updateFilters({ sort: e.target.value })}
            aria-label="排序方式"
          >
            {SORTS.map((s) => (
              <option key={s.key} value={s.key}>{s.label}</option>
            ))}
          </select>
          <button
            type="button"
            className={`filter-more${advancedOpen ? " is-open" : ""}`}
            onClick={() => setAdvancedOpen((v) => !v)}
            aria-expanded={advancedOpen}
            aria-controls="advanced-filters"
          >
            {advancedOpen ? "收起筛选" : "筛选"}{advancedCount > 0 ? ` ${advancedCount}` : ""}
          </button>
        </div>

        <div className="feed-status-row">
          <div className="status-tabs" role="tablist" aria-label="核实状态">
            {STATUSES.map((st) => (
              <button
                key={st.key}
                type="button"
                role="tab"
                aria-selected={filters.status === st.key}
                className={filters.status === st.key ? "is-active" : ""}
                onClick={() => updateFilters({ status: st.key })}
              >
                {st.label}
              </button>
            ))}
          </div>
          <div className="feed-summary">
            <span><b>{data?.total ?? 0}</b> 条结果</span>
            {updatedAt && (
              <span className="updated-at">{fmtTimeOnly(new Date(updatedAt).toISOString())} 更新</span>
            )}
            <button type="button" className="btn-quiet" onClick={() => reload()}>
              刷新
            </button>
          </div>
        </div>

        {advancedOpen && (
          <div className="advanced-filters" id="advanced-filters">
            <label className="mobile-filter-field">
              <span>时间范围</span>
              <select
                value={filters.window}
                onChange={(e) => updateFilters({ window: e.target.value })}
                aria-label="时间范围（移动筛选）"
              >
                {WINDOWS.map((w) => (
                  <option key={w.key} value={w.key}>{w.label}</option>
                ))}
              </select>
            </label>
            <label className="mobile-filter-field">
              <span>分类</span>
              <select
                value={filters.category}
                onChange={(e) => updateFilters({ category: e.target.value })}
                aria-label="分类（移动筛选）"
              >
                <option value="">全部分类</option>
                {categories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <label className="mobile-filter-field">
              <span>排序</span>
              <select
                value={filters.sort}
                onChange={(e) => updateFilters({ sort: e.target.value })}
                aria-label="排序方式（移动筛选）"
              >
                {SORTS.map((s) => (
                  <option key={s.key} value={s.key}>{s.label}</option>
                ))}
              </select>
            </label>
            <label>
              <span>关键词</span>
              <select
                value={filters.keyword}
                onChange={(e) => updateFilters({ keyword: e.target.value })}
              >
                <option value="">全部关键词</option>
                {boot?.keywords.filter((k) => k.enabled).map((k) => (
                  <option key={k.id} value={k.term}>{k.term}</option>
                ))}
              </select>
            </label>
            <label>
              <span>信源所在地区</span>
              <select
                value={filters.country}
                onChange={(e) => updateFilters({ country: e.target.value })}
              >
                <option value="">全部地区</option>
                {countries.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name}（{c.count} 个信源）
                  </option>
                ))}
              </select>
            </label>
            <label className="range-field">
              <span>最低重要度 <b>{filters.minImportance > 0 ? `≥ ${filters.minImportance}` : "不限"}</b></span>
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
            <label className="range-field">
              <span>最低可信度 <b>{filters.minConfidence > 0 ? `≥ ${filters.minConfidence}` : "不限"}</b></span>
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
            <div className="advanced-actions">
              {hasActiveFilters && (
                <button type="button" className="btn-quiet" onClick={clearAllFilters}>
                  清除全部筛选
                </button>
              )}
            </div>
          </div>
        )}

        {hasActiveFilters && (
          <div className="active-filters">
            {filters.status !== DEFAULT_FILTERS.status && (
              <button type="button" onClick={() => updateFilters({ status: DEFAULT_FILTERS.status })}>
                状态：{statusName} ×
              </button>
            )}
            {filters.window !== DEFAULT_FILTERS.window && (
              <button type="button" onClick={() => updateFilters({ window: DEFAULT_FILTERS.window })}>
                时间：{windowName} ×
              </button>
            )}
            {filters.category && (
              <button type="button" onClick={() => updateFilters({ category: "" })}>
                分类：{filters.category} ×
              </button>
            )}
            {filters.q.trim() && (
              <button type="button" onClick={clearQuery}>
                搜索：{filters.q.trim()} ×
              </button>
            )}
            {filters.keyword && (
              <button type="button" onClick={() => updateFilters({ keyword: "" })}>
                关键词：{filters.keyword} ×
              </button>
            )}
            {filters.country && (
              <button type="button" onClick={() => updateFilters({ country: "" })}>
                地区：{regionName(filters.country)} ×
              </button>
            )}
            {filters.minImportance > 0 && (
              <button type="button" onClick={() => updateFilters({ minImportance: 0 })}>
                重要度 ≥ {filters.minImportance} ×
              </button>
            )}
            {filters.minConfidence > 0 && (
              <button type="button" onClick={() => updateFilters({ minConfidence: 0 })}>
                可信度 ≥ {filters.minConfidence} ×
              </button>
            )}
            {filters.sort !== DEFAULT_FILTERS.sort && (
              <button type="button" onClick={() => updateFilters({ sort: DEFAULT_FILTERS.sort })}>
                排序：{sortName} ×
              </button>
            )}
            <button type="button" className="clear-filters" onClick={clearAllFilters}>
              清除全部
            </button>
          </div>
        )}
      </section>

      {error && <ErrorState title="暂时无法读取信息流" message="请检查网络连接后重试。" onRetry={reload} />}
      {!data && !error && <Loading label="正在读取信息流" />}
      {data && data.items.length === 0 && (
        <Empty
          title="没有符合条件的新闻"
          sub="尝试扩大时间范围或清除当前筛选。"
          action={
            hasActiveFilters ? (
              <button type="button" className="btn-quiet" onClick={clearAllFilters}>
                清除全部筛选
              </button>
            ) : undefined
          }
        />
      )}
      <div className="news-list">
        {data?.items.map((entry, index) =>
          entry.kind === "story" ? (
            <StoryCard
              key={`story-${entry.story.id}`}
              priority={index < 4}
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
          <span>
            第 {filters.page} / {totalPages} 页
          </span>
          <button type="button" disabled={filters.page >= totalPages} onClick={() => goPage(filters.page + 1)}>
            下一页
          </button>
        </nav>
      )}
      {data && data.items.length === 0 && hasActiveFilters && (
        <p className="sr-only" aria-live="polite">没有符合条件的新闻</p>
      )}
      <span className="sr-only">
        <Link to="/feed">信息流首页</Link>
      </span>
    </div>
  );
}
