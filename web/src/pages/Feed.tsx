import React, { useEffect, useMemo, useState } from "react";
import { Bootstrap, Story as StoryT, nextRunText, useApi } from "../api";
import { Empty, Loading, SectionTitle, StoryCard } from "../components";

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

export default function Feed({ boot }: { boot: Bootstrap | null }) {
  const [status, setStatus] = useState("");
  const [windowKey, setWindowKey] = useState("week");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState(() => new URLSearchParams(window.location.search).get("q") || "");
  const [keyword, setKeyword] = useState(() => new URLSearchParams(window.location.search).get("keyword") || "");
  const [country, setCountry] = useState(() => new URLSearchParams(window.location.search).get("country") || "");
  const [debounced, setDebounced] = useState("");
  const [sort, setSort] = useState("verified");

  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const path = useMemo(() => {
    const p = new URLSearchParams();
    if (status) p.set("status", status);
    if (windowKey !== "all") p.set("window", windowKey);
    if (category) p.set("category", category);
    if (debounced) p.set("q", debounced);
    if (keyword) p.set("keyword", keyword);
    if (country) p.set("country", country);
    p.set("sort", sort);
    p.set("limit", "40");
    return `/api/stories?${p.toString()}`;
  }, [status, windowKey, category, debounced, keyword, country, sort]);

  const { data, error } = useApi<{ stories: StoryT[]; total: number }>(path, 30000);
  const next = nextRunText(boot?.last_run ?? null);

  useEffect(() => {
    const u = new URL(window.location.href);
    if (q.trim()) u.searchParams.set("q", q.trim());
    else u.searchParams.delete("q");
    if (keyword) u.searchParams.set("keyword", keyword);
    else u.searchParams.delete("keyword");
    if (country) u.searchParams.set("country", country);
    else u.searchParams.delete("country");
    window.history.replaceState({}, "", u);
  }, [q, keyword, country]);

  return (
    <div className="feed-page">
      <header className="feed-page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            LIVE FEED
            <span className="hero-tag">信息流</span>
          </div>
          <h1>信息流</h1>
        </div>
        <div className="feed-head-note">
          <span className="next-inline">下一轮 <b>{next.time}</b> · {next.hint}</span>
          <span>按事件聚合 · 每 30 分钟更新</span>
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
          {country && (
            <button className="tab country-tab active" onClick={() => setCountry("")} title="清除国家筛选">
              国家 {country} ×
            </button>
          )}
        </div>
        <div className="filter-right">
          <select value={windowKey} onChange={(e) => setWindowKey(e.target.value)} aria-label="时间范围">
            {WINDOWS.map((w) => (
              <option key={w.key} value={w.key}>{w.label}</option>
            ))}
          </select>
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="分类">
            <option value="">全部分类</option>
            {boot?.categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="排序">
            <option value="verified">可信优先</option>
            <option value="recent">最新</option>
            <option value="heat">热度</option>
            <option value="disputed">争议优先</option>
          </select>
          <input
            className="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索事件 / 声明"
            aria-label="搜索"
          />
        </div>
      </div>

      <div className="kw-filter">
        <span className="mono">FILTER</span>
        {keyword && !(boot?.keywords || []).slice(0, 10).some((k) => k.term === keyword) && (
          <button className="on" onClick={() => setKeyword("")}>{keyword}</button>
        )}
        {boot?.keywords.filter((k) => k.enabled).slice(0, 10).map((k) => (
          <button
            key={k.id}
            className={keyword === k.term ? "on" : ""}
            onClick={() => setKeyword(keyword === k.term ? "" : k.term)}
          >
            {k.term}
          </button>
        ))}
        {keyword && <button className="clear" onClick={() => setKeyword("")}>清除</button>}
      </div>

      <div className="feed-head" id="feed-events">
        <SectionTitle k={`${data?.total ?? 0} EVENTS`}>经整理的事件</SectionTitle>
        <div className="feed-note">
          {country ? `只看 ${country} 信源 · 点击国家标签取消` : "按事件聚合，而不是按文章罗列"}
        </div>
      </div>

      {error && <div className="banner error">{error}</div>}
      {!data && !error && <Loading label="正在读取事件" />}
      {data && data.stories.length === 0 && (
        <Empty title="还没有符合条件的事件" sub="后台循环会自动采集；关键词筛选只影响当前视图。" />
      )}
      <div className="story-list">
        {data?.stories.map((s, i) => <StoryCard key={s.id} story={s} index={i} />)}
      </div>
    </div>
  );
}
