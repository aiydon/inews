import React, { useEffect, useMemo, useState } from "react";
import { Source, fmtDate, getJSON, timeAgo } from "../api";
import { Empty, Loading } from "../components";

const KIND_LABEL: Record<string, string> = {
  rss: "RSS",
  html_links: "官方索引",
  markdown_updates: "更新日志",
  hackernews: "Hacker News",
  arxiv: "arXiv",
  github: "GitHub",
  github_releases: "GitHub Releases",
  hf_daily_papers: "HF Daily Papers",
  hf_models: "HF Models",
  gemini_changelog: "Gemini 更新日志",
  zcode_changelog: "ZCode 更新日志",
  siliconflow_updates: "SiliconFlow 更新",
};

const ROLE_LABEL: Record<string, string> = {
  official: "官方",
  official_update: "官方更新",
  independent_media: "独立媒体",
  preprint: "预印本",
  repository: "代码仓库",
  aggregator: "聚合",
  community: "社区",
  hot_signal: "热榜信号",
};

const REG_STATUS_LABEL: Record<string, string> = {
  active: "启用",
  observe: "观察",
  paused: "暂停",
  retired: "退役",
};

const TOPIC_COLOR: Record<string, string> = {
  AI: "#c0431f",
  政治: "#2f5368",
  经济: "#1f6b4a",
  文化: "#9c6a10",
  科技: "#3f6f89",
  科学: "#5f6f34",
  社会: "#8c3b5a",
  区域: "#8a5a2b",
  军事: "#5b4b8a",
  其他: "#6d695b",
};

const TOPIC_ORDER = ["AI", "政治", "经济", "文化", "科技", "科学", "社会", "区域", "军事", "其他"];

const DIMENSIONS: { key: keyof Source; label: string }[] = [
  { key: "health_score", label: "健康" },
  { key: "content_score", label: "内容" },
  { key: "increment_score", label: "增量" },
  { key: "value_score", label: "价值" },
  { key: "cost_score", label: "成本" },
];

type SortKey = "weight" | "quality" | "health" | "items" | "recent" | "name";

const SORT_LABEL: Record<SortKey, string> = {
  weight: "权重从高到低",
  quality: "质量分从高到低",
  health: "健康分从高到低",
  items: "入库条目从多到少",
  recent: "最近成功时间",
  name: "名称",
};

function domainOf(source: Source): string {
  try {
    return new URL(source.home || source.url).hostname.replace(/^www\./, "");
  } catch {
    return source.home || source.url || "暂无";
  }
}

function registryStatusOf(source: Source): string {
  return source.status || (source.enabled ? "active" : "paused");
}

function healthStateOf(source: Source): string {
  if (source.last_status === "ok") return "ok";
  if (source.last_status === "error") return "error";
  if (source.last_status) return source.last_status;
  return "idle";
}

function qualityDims(source: Source): { label: string; value: number }[] {
  const top = DIMENSIONS.flatMap(({ key, label }) => {
    const value = source[key];
    return typeof value === "number" ? [{ label, value }] : [];
  });
  if (top.length > 0 || !source.quality_breakdown) return top;
  return Object.entries(source.quality_breakdown).flatMap(([key, raw]) => {
    if (typeof raw === "number") return [{ label: key, value: raw }];
    if (raw && typeof raw === "object") {
      const obj = raw as Record<string, unknown>;
      const score =
        typeof obj.score === "number"
          ? obj.score
          : typeof obj.value === "number"
            ? obj.value
            : null;
      return score === null ? [] : [{ label: String(obj.label || key), value: score }];
    }
    return [];
  });
}

export default function Sources() {
  const [items, setItems] = useState<Source[] | null>(null);
  const [err, setErr] = useState("");
  const [topic, setTopic] = useState("全部");
  const [query, setQuery] = useState("");
  const [country, setCountry] = useState("全部");
  const [lang, setLang] = useState("全部");
  const [kind, setKind] = useState("全部");
  const [health, setHealth] = useState("全部");
  const [regStatus, setRegStatus] = useState("全部");
  const [sort, setSort] = useState<SortKey>("weight");

  useEffect(() => {
    getJSON<Source[]>("/api/sources").then(setItems).catch((e) => setErr(String(e)));
  }, []);

  const topics = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of items ?? []) {
      const t = s.topic || "其他";
      counts.set(t, (counts.get(t) ?? 0) + 1);
    }
    const keys = Array.from(counts.keys()).sort((a, b) => {
      const ai = TOPIC_ORDER.indexOf(a);
      const bi = TOPIC_ORDER.indexOf(b);
      return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
    });
    return keys.map((k) => ({ key: k, count: counts.get(k) ?? 0 }));
  }, [items]);

  const countries = useMemo(() => {
    const map = new Map<string, { label: string; count: number }>();
    for (const s of items ?? []) {
      const code = s.country || "";
      if (!code) continue;
      const existing = map.get(code);
      map.set(code, {
        label: existing?.label || s.country_name || code,
        count: (existing?.count ?? 0) + 1,
      });
    }
    return Array.from(map.entries())
      .map(([code, info]) => ({ code, ...info }))
      .sort((a, b) => a.label.localeCompare(b.label, "zh-CN"));
  }, [items]);

  const langs = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of items ?? []) {
      if (!s.lang) continue;
      counts.set(s.lang, (counts.get(s.lang) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([code, count]) => ({ code, count }))
      .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
  }, [items]);

  const kinds = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of items ?? []) {
      counts.set(s.kind, (counts.get(s.kind) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([code, count]) => ({ code, count }))
      .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
  }, [items]);

  const hasFilters =
    Boolean(query.trim()) ||
    topic !== "全部" ||
    country !== "全部" ||
    lang !== "全部" ||
    kind !== "全部" ||
    health !== "全部" ||
    regStatus !== "全部" ||
    sort !== "weight";

  function clearFilters() {
    setQuery("");
    setTopic("全部");
    setCountry("全部");
    setLang("全部");
    setKind("全部");
    setHealth("全部");
    setRegStatus("全部");
    setSort("weight");
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = (items ?? []).filter((s) => {
      if (topic !== "全部" && (s.topic || "其他") !== topic) return false;
      if (country !== "全部" && (s.country || "") !== country) return false;
      if (lang !== "全部" && (s.lang || "") !== lang) return false;
      if (kind !== "全部" && s.kind !== kind) return false;
      if (health !== "全部" && healthStateOf(s) !== health) return false;
      if (regStatus !== "全部" && registryStatusOf(s) !== regStatus) return false;
      if (q) {
        const hay = [
          s.name,
          s.key,
          s.publisher,
          s.publisher_key,
          s.topic,
          s.topics,
          s.country,
          s.country_name,
          s.lang,
          s.kind,
          s.channel_role,
          s.url,
          s.home,
          s.review_reason,
          s.last_error,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const byName = (a: Source, b: Source) => a.name.localeCompare(b.name, "zh-CN");
    return list.sort((a, b) => {
      switch (sort) {
        case "weight":
          return (b.weight ?? 0) - (a.weight ?? 0) || byName(a, b);
        case "quality":
          return (b.quality_score ?? -1) - (a.quality_score ?? -1) || byName(a, b);
        case "health":
          return (b.health_score ?? -1) - (a.health_score ?? -1) || byName(a, b);
        case "items":
          return (b.item_count ?? 0) - (a.item_count ?? 0) || byName(a, b);
        case "recent": {
          const ta = a.last_success_at || a.last_run_at || a.latest_published || "";
          const tb = b.last_success_at || b.last_run_at || b.latest_published || "";
          return tb.localeCompare(ta) || byName(a, b);
        }
        default:
          return byName(a, b);
      }
    });
  }, [items, topic, query, country, lang, kind, health, regStatus, sort]);

  const okCount = (items ?? []).filter((s) => s.last_status === "ok").length;
  const primaryCount = (items ?? []).filter((s) => s.is_primary).length;
  const countriesCount = new Set((items ?? []).map((s) => s.country).filter(Boolean)).size;
  const totalItems = (items ?? []).reduce((n, s) => n + s.item_count, 0);

  return (
    <div className="page sources-page">
      <div className="page-head compact single">
        <div>
          <h1>信源</h1>
          <p className="page-dek">采集健康、质量维度、出版机构与权重统一管理。</p>
        </div>
      </div>

      {err && <div className="banner error">{err}</div>}
      {!items && !err && <Loading label="读取信源" />}

      {items && (
        <>
          <div className="source-summary" aria-label="信源概览">
            <div>
              <b>{items.length}</b>
              <span>全部信源</span>
            </div>
            <div>
              <b>{okCount}</b>
              <span>采集正常</span>
            </div>
            <div>
              <b>{primaryCount}</b>
              <span>一手信源</span>
            </div>
            <div>
              <b>{countriesCount}</b>
              <span>覆盖国家</span>
            </div>
            <div className="source-summary-wide">
              <b>{totalItems.toLocaleString("zh-CN")}</b>
              <span>累计入库条目</span>
            </div>
          </div>

          <div className="source-topic-row" role="tablist" aria-label="按主题筛选信源">
            <button
              role="tab"
              aria-selected={topic === "全部"}
              className={topic === "全部" ? "on" : ""}
              onClick={() => setTopic("全部")}
            >
              全部 <em>{items.length}</em>
            </button>
            {topics.map((t) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={topic === t.key}
                className={topic === t.key ? "on" : ""}
                onClick={() => setTopic(t.key)}
              >
                <i style={{ background: TOPIC_COLOR[t.key] || TOPIC_COLOR["其他"] }} />
                {t.key} <em>{t.count}</em>
              </button>
            ))}
          </div>

          <div className="source-controls" aria-label="筛选与排序信源">
            <input
              className="search"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索名称、出版机构、主题、域名或错误"
              aria-label="搜索信源"
            />
            <label>
              <span>国家</span>
              <select value={country} onChange={(e) => setCountry(e.target.value)}>
                <option value="全部">全部国家</option>
                {countries.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.label} ({c.count})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>语言</span>
              <select value={lang} onChange={(e) => setLang(e.target.value)}>
                <option value="全部">全部语言</option>
                {langs.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.code.toUpperCase()} ({l.count})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>类型</span>
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="全部">全部类型</option>
                {kinds.map((k) => (
                  <option key={k.code} value={k.code}>
                    {KIND_LABEL[k.code] || k.code} ({k.count})
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>健康</span>
              <select value={health} onChange={(e) => setHealth(e.target.value)}>
                <option value="全部">全部健康状态</option>
                <option value="ok">采集正常</option>
                <option value="error">采集异常</option>
                <option value="idle">未运行</option>
              </select>
            </label>
            <label>
              <span>状态</span>
              <select value={regStatus} onChange={(e) => setRegStatus(e.target.value)}>
                <option value="全部">全部注册状态</option>
                {Object.entries(REG_STATUS_LABEL).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>排序</span>
              <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                {(Object.keys(SORT_LABEL) as SortKey[]).map((key) => (
                  <option key={key} value={key}>
                    {SORT_LABEL[key]}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="btn-ghost" onClick={clearFilters} disabled={!hasFilters}>
              清除筛选
            </button>
          </div>

          <div className="source-result-line">
            <span>
              显示 {filtered.length} / {items.length} 个信源
            </span>
            {hasFilters && <span className="dim">已应用筛选</span>}
          </div>

          {filtered.length === 0 ? (
            <Empty title="没有匹配的信源" sub="调整筛选条件或清除全部筛选。" />
          ) : (
            <div className="source-grid">
              {filtered.map((s) => {
                const color = TOPIC_COLOR[s.topic || "其他"] || TOPIC_COLOR["其他"];
                const regStatusValue = registryStatusOf(s);
                const healthState = healthStateOf(s);
                const dims = qualityDims(s);
                const lastSuccess = s.last_success_at || "";
                return (
                  <article
                    key={s.key}
                    className={`source-card ${s.enabled ? "" : "off"} ${
                      s.last_status === "error" ? "is-error" : ""
                    }`}
                    style={{ "--source-color": color } as React.CSSProperties}
                  >
                    <div className="source-card-top">
                      <span
                        className={`source-state ${
                          healthState === "ok" ? "ok" : healthState === "error" ? "err" : ""
                        }`}
                      >
                        <i />
                        {healthState === "ok" ? "在线" : healthState === "error" ? "异常" : "未运行"}
                      </span>
                      <span className={`reg-status reg-${regStatusValue}`}>
                        {REG_STATUS_LABEL[regStatusValue] || regStatusValue}
                      </span>
                      <span className="source-topic">{s.topic || "其他"}</span>
                      <span
                        className={`quality-badge grade-${s.quality_grade || "C"}`}
                        title={`综合质量 ${s.quality_score ?? "-"} · 近 30 日 ${s.items_30d ?? 0} 条 · ${s.active_days_30d ?? 0} 天有更新 · 媒体 ${s.media_usable ?? 0}/${s.media_total ?? 0} 可用 · 视频 ${s.media_videos ?? 0}`}
                      >
                        {s.quality_grade || "C"} · {s.quality_label || "观察"}
                      </span>
                      <span className="source-lang">
                        {s.country_name || s.country || "未知"} · {(s.lang || "").toUpperCase()}
                      </span>
                    </div>
                    <h2>{s.name}</h2>
                    <div className="source-card-tags">
                      {!!s.is_primary && <span className="primary-tag">一手</span>}
                      {s.channel_role && (
                        <span className={`role-tag role-${s.channel_role}`}>
                          {ROLE_LABEL[s.channel_role] || s.channel_role}
                        </span>
                      )}
                      {s.evidence_scope && s.evidence_scope !== "independent_media" && (
                        <span className="scope-tag" title="证据资格">
                          {ROLE_LABEL[s.evidence_scope] || s.evidence_scope}
                        </span>
                      )}
                      <span className="kind-tag">{KIND_LABEL[s.kind] || s.kind}</span>
                    </div>
                    {s.publisher && (
                      <div className="source-publisher-line">
                        出版机构 <b>{s.publisher}</b>
                        {s.publisher_key && s.publisher_key !== s.publisher && (
                          <span className="dim"> · {s.publisher_key}</span>
                        )}
                      </div>
                    )}
                    <div className="source-card-meta">
                      <a className="source-card-link" href={s.home || s.url} target="_blank" rel="noreferrer">
                        {domainOf(s)}
                      </a>
                      <span className="source-weight" title="当前编辑排序权重">
                        权重 {Number(s.weight ?? 0).toFixed(2)}
                      </span>
                    </div>
                    {dims.length > 0 && (
                      <div className="source-dims" aria-label="信源质量维度">
                        {dims.map((d) => {
                          const score = Math.max(0, Math.min(100, d.value));
                          return (
                            <div key={d.label} className="source-dim" title={`${d.label} ${d.value}`}>
                              <span>{d.label}</span>
                              <div className="source-dim-bar">
                                <i style={{ width: `${score}%` }} />
                              </div>
                              <b>{Math.round(d.value)}</b>
                            </div>
                          );
                        })}
                      </div>
                    )}
                    <div className="source-media-line">
                      <span>媒体 {s.media_usable ?? 0}</span>
                      <span>视频 {s.media_videos ?? 0}</span>
                      <span>拒绝 {s.media_rejected ?? 0}</span>
                      <span>媒体评分 {s.media_score ?? 0}</span>
                    </div>
                    <div className="source-card-stats">
                      <div>
                        <b>{s.item_count}</b>
                        <span>条入库</span>
                      </div>
                      <div>
                        <b>{s.items_30d ?? 0}</b>
                        <span>30 日更新</span>
                      </div>
                      <div title={lastSuccess ? `最近成功 ${fmtDate(lastSuccess)}` : undefined}>
                        <b>{timeAgo(lastSuccess || s.last_run_at)}</b>
                        <span>{lastSuccess ? "最近成功" : "最近采集"}</span>
                      </div>
                    </div>
                    {(s.fetch_interval_min ||
                      s.next_run_at ||
                      s.avg_latency_ms ||
                      s.last_http_status ||
                      s.consecutive_failures) && (
                      <div className="source-health-line">
                        {!!s.fetch_interval_min && <span>间隔 {s.fetch_interval_min} 分钟</span>}
                        {!!s.avg_latency_ms && <span>延迟 {Math.round(s.avg_latency_ms)}ms</span>}
                        {!!s.last_http_status && <span>HTTP {s.last_http_status}</span>}
                        {!!s.consecutive_failures && (
                          <span className="warn">连续失败 {s.consecutive_failures}</span>
                        )}
                        {s.next_run_at && <span>下次 {fmtDate(s.next_run_at)}</span>}
                      </div>
                    )}
                    {s.review_reason && (
                      <div className="source-review">
                        调整原因：{s.review_reason}
                        {s.reviewed_at && <span> · 复核 {fmtDate(s.reviewed_at)}</span>}
                      </div>
                    )}
                    {s.last_error && <div className="source-error">{s.last_error}</div>}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
