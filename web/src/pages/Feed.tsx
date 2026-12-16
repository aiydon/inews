import { useEffect, useMemo, useState } from "react";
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

function initialStatus(): string {
  const value = new URLSearchParams(window.location.search).get("status");
  return value === null ? "verified" : value;
}

function initialScore(name: string): number {
  const n = Number(new URLSearchParams(window.location.search).get(name));
  return Number.isFinite(n) ? Math.min(100, Math.max(0, Math.round(n))) : 0;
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
  const [status, setStatus] = useState(initialStatus);
  const [windowKey, setWindowKey] = useState("week");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState(() => new URLSearchParams(window.location.search).get("q") || "");
  const [keyword, setKeyword] = useState(() => new URLSearchParams(window.location.search).get("keyword") || "");
  const [country, setCountry] = useState(() => new URLSearchParams(window.location.search).get("country") || "");
  const [minImportance, setMinImportance] = useState(() => initialScore("min_importance"));
  const [minConfidence, setMinConfidence] = useState(() => initialScore("min_confidence"));
  const [debounced, setDebounced] = useState("");
  const [sort, setSort] = useState("recent");
  const [page, setPage] = useState(1);

  useEffect(() => {
    setPage(1);
  }, [status, windowKey, category, keyword, country, minImportance, minConfidence, sort]);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const path = useMemo(() => {
    const p = new URLSearchParams();
    if (status) p.set("status", status);
    p.set("window", windowKey);
    if (category) p.set("category", category);
    if (debounced) p.set("q", debounced);
    if (keyword) p.set("keyword", keyword);
    if (country) p.set("country", country);
    if (minImportance > 0) p.set("min_importance", String(minImportance));
    if (minConfidence > 0) p.set("min_confidence", String(minConfidence));
    p.set("sort", sort);
    p.set("limit", String(PAGE_SIZE));
    p.set("offset", String((page - 1) * PAGE_SIZE));
    return `/api/feed?${p.toString()}`;
  }, [status, windowKey, category, debounced, keyword, country, minImportance, minConfidence, sort, page]);

  const { data, error } = useApi<FeedResponse>(path, 30000);
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  useEffect(() => {
    if (data && page > totalPages) setPage(1);
  }, [data, page, totalPages]);

  function goPage(next: number) {
    setPage(Math.min(totalPages, Math.max(1, next)));
    document.getElementById("feed-events")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  const statusLabel = STATUSES.find((item) => item.key === status)?.label;
  const listTitle = status ? statusLabel || "全部内容" : category || "全部内容";
  const categories = useMemo(() => {
    const list = boot?.categories ?? [];
    return list.includes("热榜") ? list : ["热榜", ...list];
  }, [boot?.categories]);

  useEffect(() => {
    const u = new URL(window.location.href);
    if (q.trim()) u.searchParams.set("q", q.trim());
    else u.searchParams.delete("q");
    if (keyword) u.searchParams.set("keyword", keyword);
    else u.searchParams.delete("keyword");
    if (country) u.searchParams.set("country", country);
    else u.searchParams.delete("country");
    if (minImportance > 0) u.searchParams.set("min_importance", String(minImportance));
    else u.searchParams.delete("min_importance");
    if (minConfidence > 0) u.searchParams.set("min_confidence", String(minConfidence));
    else u.searchParams.delete("min_confidence");
    window.history.replaceState({}, "", u);
  }, [q, keyword, country, minImportance, minConfidence]);

  return (
    <div className="feed-page">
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
              aria-selected={status === s.key}
              className={status === s.key ? "tab active" : "tab"}
              onClick={() => setStatus(s.key)}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="filter-right">
          <select value={windowKey} onChange={(e) => setWindowKey(e.target.value)} aria-label="时间范围">
            {WINDOWS.map((w) => (
              <option key={w.key} value={w.key}>{w.label}</option>
            ))}
          </select>
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="分类">
            <option value="">全部分类</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select value={keyword} onChange={(e) => setKeyword(e.target.value)} aria-label="关键词">
            <option value="">全部关键词</option>
            {boot?.keywords.filter((k) => k.enabled).map((k) => (
              <option key={k.id} value={k.term}>{k.term}</option>
            ))}
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="排序">
            <option value="recent">最新出现</option>
            <option value="importance">重要优先</option>
            <option value="verified">可信优先</option>
            <option value="heat">热度</option>
            <option value="disputed">争议优先</option>
          </select>
          <input
            className="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索事件或声明"
            aria-label="搜索"
          />
        </div>
      </div>

      <div className="threshold-bar" aria-label="数值阈值筛选">
        <label className="threshold-control">
          <span>重要度 <b>{minImportance > 0 ? `≥ ${minImportance}` : "不限"}</b></span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={minImportance}
            onChange={(e) => setMinImportance(Number(e.target.value))}
            aria-label="最低重要度"
          />
        </label>
        <label className="threshold-control">
          <span>可信度 <b>{minConfidence > 0 ? `≥ ${minConfidence}` : "不限"}</b></span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={minConfidence}
            onChange={(e) => setMinConfidence(Number(e.target.value))}
            aria-label="最低可信度"
          />
        </label>
      </div>

      {(keyword || country || minImportance > 0 || minConfidence > 0) && (
        <div className="active-filter-row">
          <span>当前筛选</span>
          {keyword && <button onClick={() => setKeyword("")}>关键词 {keyword} 清除</button>}
          {country && <button onClick={() => setCountry("")}>国家 {country} 清除</button>}
          {minImportance > 0 && (
            <button onClick={() => setMinImportance(0)}>重要度 ≥ {minImportance} 清除</button>
          )}
          {minConfidence > 0 && (
            <button onClick={() => setMinConfidence(0)}>可信度 ≥ {minConfidence} 清除</button>
          )}
        </div>
      )}

      <div className="feed-head" id="feed-events">
        <SectionTitle k={`${data?.total ?? 0} 条`}>{listTitle}</SectionTitle>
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
          <button type="button" disabled={page <= 1} onClick={() => goPage(page - 1)}>
            上一页
          </button>
          <span>第 {page} / {totalPages} 页</span>
          <button type="button" disabled={page >= totalPages} onClick={() => goPage(page + 1)}>
            下一页
          </button>
        </nav>
      )}
    </div>
  );
}
