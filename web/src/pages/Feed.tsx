import React, { useEffect, useMemo, useState } from "react";
import { Bootstrap, Story as StoryT, money, timeAgo, useApi } from "../api";
import { Empty, Link, Loading, SectionTitle, StoryCard } from "../components";
import WorldStrip from "../components/WorldStrip";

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
  const community = useApi<{ stories: StoryT[] }>("/api/community", 60000);
  const projects = useApi<{ stories: StoryT[] }>("/api/projects", 60000);

  const stats = boot?.stats;
  const today = new Date();
  const dateLabel = today.toLocaleDateString("zh-CN", {
    year: "numeric",
    month: "long",
    day: "numeric",
    weekday: "long",
  });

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
      <section className="hero">
        <div className="hero-main">
          <div className="hero-kicker">
            <span className="rule" />
            {dateLabel}
            <span className="hero-tag">事实简报</span>
          </div>
          <h1>
            先看证据，
            <br />
            <em>再看新闻。</em>
          </h1>
          <p className="hero-dek">
            聚合关注领域的多源报道，把同一事件的不同版本对齐；逐条抽取可核查声明，
            用原文引用落地的证据判定真伪，并标出洗稿、转载与来源冲突。
          </p>
          <div className="hero-stats">
            <div>
              <b>{stats?.verified_24h ?? "—"}</b>
              <span>24h 内已核实</span>
            </div>
            <div>
              <b>{stats?.stories ?? "—"}</b>
              <span>事件总数</span>
            </div>
            <div>
              <b>{stats?.claims_supported ?? "—"}</b>
              <span>条声明有据</span>
            </div>
            <div>
              <b>{stats?.washed ?? "—"}</b>
              <span>组高风险洗稿</span>
            </div>
          </div>
        </div>
        <aside className="hero-aside">
          <div className="pulse-card">
            <div className="pulse-title">
              <span className={`live ${boot?.worker_live ? "on" : "off"}`}>
                <i />
                {boot?.worker_live ? "采集循环运行中" : "后台未运行"}
              </span>
              <span className="mono dim">LOOP #{boot?.last_run?.id ?? "—"}</span>
            </div>
            <div className="pulse-grid">
              <div>
                <span>最近一轮</span>
                <b>{boot?.last_run ? timeAgo(boot.last_run.started_at) : "尚未运行"}</b>
              </div>
              <div>
                <span>抓取 / 新增</span>
                <b>
                  {boot?.last_run?.fetched ?? 0} / {boot?.last_run?.new_items ?? 0}
                </b>
              </div>
              <div>
                <span>核查事件</span>
                <b>{boot?.last_run?.verified ?? 0}</b>
              </div>
              <div>
                <span>本轮花费</span>
                <b>{money(boot?.last_run?.cost_cny ?? 0)}</b>
              </div>
            </div>
            <div className="pulse-foot">
              <span>
                {boot?.last_run?.status === "ok" ? "✓ 正常" : boot?.last_run?.status || "待启动"}
                {boot?.last_run?.error ? ` · ${boot.last_run.error.slice(0, 60)}` : ""}
              </span>
            </div>
          </div>
          <div className="budget-card">
            <div className="budget-row">
              <span>LLM 花费</span>
              <b>{money(boot?.budget.spent ?? 0)}</b>
            </div>
            <div className="budget-foot">
              <span className="mono">{boot?.budget.calls ?? 0} 次调用</span>
              <Link to="/cost">成本明细 →</Link>
            </div>
          </div>
        </aside>
      </section>

      <WorldStrip
        country={country}
        onCountry={(code) => {
          setCountry(code);
          if (code) window.setTimeout(() => document.getElementById("feed-events")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
        }}
      />

      <div className="feed-layout">
        <section className="feed-main">
          <div className="filterbar">
            <div className="tabs">
              {STATUSES.map((s) => (
                <button
                  key={s.key}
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
                  <option key={w.key} value={w.key}>
                    {w.label}
                  </option>
                ))}
              </select>
              <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="分类">
                <option value="">全部分类</option>
                {boot?.categories.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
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
              {country ? `只看 ${country} 信源 · 点击上方标记取消` : "按事件聚合，而非按文章罗列 · 每 30 分钟更新"}
            </div>
          </div>

          {error && <div className="banner error">{error}</div>}
          {!data && !error && <Loading label="正在读取事件" />}
          {data && data.stories.length === 0 && (
            <Empty
              title="还没有符合条件的事件"
              sub="后台循环会自动采集；关键词筛选只影响当前视图。"
            />
          )}
          <div className="story-list">
            {data?.stories.map((s, i) => (
              <StoryCard key={s.id} story={s} index={i} />
            ))}
          </div>
        </section>

        <aside className="feed-side">
          <div className="side-block">
            <div className="side-head">
              <span className="mono k">SOURCE HEALTH</span>
              <Link to="/sources" className="more">
                全部
              </Link>
            </div>
            <ul className="source-mini">
              {boot?.sources.slice(0, 7).map((s) => (
                <li key={s.key}>
                  <span className={`health ${s.last_status === "ok" ? "ok" : s.last_status === "error" ? "err" : ""}`} />
                  <span className="src-name">{s.name}</span>
                  <span className="src-count">{s.item_count}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="side-block">
            <div className="side-head">
              <span className="mono k">KEYWORDS</span>
              <Link to="/keywords" className="more">
                管理
              </Link>
            </div>
            <div className="kw-cloud">
              {boot?.keywords.filter((k) => k.enabled).slice(0, 12).map((k) => (
                <button
                  key={k.id}
                  className={`kw ${k.hits ? "has" : ""}`}
                  onClick={() => setQ(k.term)}
                  title={k.note}
                >
                  {k.term}
                </button>
              ))}
            </div>
          </div>

          {!!projects.data?.stories.length && (
            <div className="side-block">
              <div className="side-head">
                <span className="mono k">PROJECT RADAR</span>
                <span className="more">开源项目</span>
              </div>
              <ul className="community-list">
                {projects.data.stories.slice(0, 4).map((s) => (
                  <li key={s.id}>
                    <Link to={`/story/${s.id}`}>{s.title.replace(/^GitHub · /, "")}</Link>
                    <span>{s.repo_count ? "仓库已核" : "待核查"} · {timeAgo(s.updated_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {!!community.data?.stories.length && (
            <div className="side-block">
              <div className="side-head">
                <span className="mono k">ZHIHU SIGNAL</span>
                <span className="more">社区讨论</span>
              </div>
              <ul className="community-list">
                {community.data.stories.slice(0, 4).map((s) => (
                  <li key={s.id}>
                    <Link to={`/story/${s.id}`}>{s.title}</Link>
                    <span>{timeAgo(s.updated_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="side-block manifesto">
            <div className="side-head">
              <span className="mono k">METHOD</span>
            </div>
            <ol>
              <li>同一事件跨源聚类，标出转载与洗稿重合度。</li>
              <li>LLM 只抽取声明与候选引文，不直接下结论。</li>
              <li>代码逐字校验引文是否真的出现在原文中。</li>
              <li>按「独立来源数 + 一手来源」规则给出判定。</li>
              <li>GitHub 项目下载进缓存，由 pi agent 只读核查。</li>
            </ol>
            <Link to="/cost" className="manifesto-link">
              查看每次模型调用的账本 →
            </Link>
          </div>
        </aside>
      </div>
    </div>
  );
}
