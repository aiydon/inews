import { useEffect, useMemo, useState } from "react";
import { Source, fmtDate, getJSON } from "../api";
import { Empty, ErrorState, Loading, PageHeader } from "../components";
import { ROLE_LABEL, evidenceScopeLabel, fmtFullDate, timeAgo } from "../ui";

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
  aihot_items: "AIHOT 动态",
  aihot_hot: "AIHOT 热榜",
};

const REG_STATUS_LABEL: Record<string, string> = {
  active: "启用",
  observe: "观察",
  paused: "暂停",
  retired: "退役",
};

const TOPIC_ORDER = ["AI", "科技", "财经", "政治", "社会", "文化"];

const DIMENSIONS: { key: keyof Source; label: string }[] = [
  { key: "health_score", label: "采集健康" },
  { key: "content_score", label: "内容质量" },
  { key: "increment_score", label: "信息增量" },
  { key: "value_score", label: "领域价值" },
  { key: "cost_score", label: "资源效率" },
];


const CONTENT_TYPE_LABEL: Record<string, string> = {
  article: "文章",
  video: "视频",
  paper: "论文",
  repo: "代码仓库",
  model: "模型",
  release_note: "更新日志",
};

function contentTypesLabel(raw: string | string[] | undefined, kind: string): string {
  const list = (Array.isArray(raw) ? raw : String(raw || "").split(","))
    .map((x) => String(x).trim())
    .filter(Boolean);
  if (!list.length) return KIND_LABEL[kind] || kind;
  return list.map((x) => CONTENT_TYPE_LABEL[x] || x).join("、");
}

function readableReviewReason(source: Source): string {
  const raw = source.review_reason || "";
  if (!raw) return "";
  if (raw.includes("registry ")) {
    const role = ROLE_LABEL[source.channel_role || ""] || source.channel_role || "独立媒体";
    const scope = evidenceScopeLabel(source.evidence_scope);
    return `注册表默认配置：来源类型「${role}」，证据范围「${scope}」`;
  }
  return raw;
}

type SortKey = "weight" | "quality" | "health" | "items" | "recent" | "name";

const SORT_LABEL: Record<SortKey, string> = {
  weight: "权重从高到低",
  quality: "质量分从高到低",
  health: "健康分从高到低",
  items: "入库条目从多到少",
  recent: "最近成功时间",
  name: "名称",
};

function topicOf(source: Source): string {
  return source.topic || "社会";
}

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
  return "idle";
}

function collectionLabel(source: Source): string {
  const reg = registryStatusOf(source);
  if (reg === "paused") return "已暂停";
  if (reg === "retired") return "已退役";
  if (healthStateOf(source) === "error") return "采集失败";
  if (reg === "observe" && (source.items_30d ?? 0) === 0) return "观察中 · 暂无新内容";
  if (reg === "observe") return "观察中 · 最近成功";
  if (healthStateOf(source) === "ok" && (source.items_30d ?? 0) === 0) return "最近成功 · 暂无新内容";
  if (healthStateOf(source) === "ok") return "最近采集成功";
  return "尚未运行";
}

function collectionTone(source: Source): string {
  const reg = registryStatusOf(source);
  if (reg === "paused" || reg === "retired") return "neutral";
  if (healthStateOf(source) === "error") return "error";
  if (healthStateOf(source) === "ok") return "ok";
  return "neutral";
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
  const [moreOpen, setMoreOpen] = useState(false);

  function load() {
    setErr("");
    getJSON<Source[]>("/api/sources")
      .then(setItems)
      .catch((e) => setErr(String(e)));
  }

  useEffect(() => {
    load();
  }, []);

  const topics = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of items ?? []) {
      const t = topicOf(s);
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
    for (const s of items ?? []) counts.set(s.kind, (counts.get(s.kind) ?? 0) + 1);
    return Array.from(counts.entries())
      .map(([code, count]) => ({ code, count }))
      .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
  }, [items]);

  const advancedCount =
    (country !== "全部" ? 1 : 0) +
    (lang !== "全部" ? 1 : 0) +
    (kind !== "全部" ? 1 : 0) +
    (health !== "全部" ? 1 : 0) +
    (regStatus !== "全部" ? 1 : 0);

  const hasFilters = Boolean(query.trim()) || topic !== "全部" || advancedCount > 0 || sort !== "weight";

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
      if (topic !== "全部" && topicOf(s) !== topic) return false;
      if (country !== "全部" && (s.country || "") !== country) return false;
      if (lang !== "全部" && (s.lang || "") !== lang) return false;
      if (kind !== "全部" && s.kind !== kind) return false;
      if (health !== "全部" && healthStateOf(s) !== health) return false;
      if (regStatus !== "全部" && registryStatusOf(s) !== regStatus) return false;
      if (q) {
        const hay = [
          s.name, s.key, s.publisher, s.publisher_key, s.topic, s.topics,
          s.country, s.country_name, s.lang, s.kind, s.channel_role,
          s.url, s.home, s.review_reason, s.last_error,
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
  const countriesCount = new Set((items ?? []).map((s) => s.country).filter(Boolean)).size;

  return (
    <div className="page sources-page">
      <PageHeader
        title="信源"
        dek={
          items
            ? `${items.length} 个信源，${okCount} 个最近采集成功，覆盖 ${countriesCount} 个信源所在地区。`
            : "采集渠道、出版机构、证据资格与质量维度。"
        }
      />

      {err && <ErrorState title="暂时无法读取信源" message="请稍后重试。" onRetry={load} />}
      {!items && !err && <Loading label="正在读取信源" />}

      {items && (
        <>
          <section className="source-filters" aria-label="信源筛选与搜索">
            <div className="source-toolbar-top">
              <label className="source-search">
                <span className="sr-only">搜索信源</span>
                <input
                  className="search"
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索名称、出版机构或域名"
                  aria-label="搜索信源"
                />
              </label>
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                aria-label="信源排序"
              >
                {(Object.keys(SORT_LABEL) as SortKey[]).map((key) => (
                  <option key={key} value={key}>{SORT_LABEL[key]}</option>
                ))}
              </select>
              <button
                type="button"
                className={`filter-more${moreOpen ? " is-open" : ""}`}
                onClick={() => setMoreOpen((v) => !v)}
                aria-expanded={moreOpen}
              >
                {moreOpen ? "收起筛选" : "筛选"}{advancedCount > 0 ? ` ${advancedCount}` : ""}
              </button>
              {hasFilters && (
                <button type="button" className="btn-quiet" onClick={clearFilters}>
                  清除筛选
                </button>
              )}
            </div>
            <div className="topic-tabs source-topic-tabs" role="tablist" aria-label="按领域筛选信源">
              <button
                type="button"
                role="tab"
                aria-selected={topic === "全部"}
                className={topic === "全部" ? "is-active" : ""}
                onClick={() => setTopic("全部")}
              >
                全部 <span>{items.length}</span>
              </button>
              {topics.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={topic === t.key}
                  className={topic === t.key ? "is-active" : ""}
                  onClick={() => setTopic(t.key)}
                >
                  {t.key} <span>{t.count}</span>
                </button>
              ))}
            </div>
            <p className="source-result-line" aria-live="polite">
              显示 {filtered.length} / {items.length} 个信源
            </p>
          </section>

          {moreOpen && (
            <div className="source-advanced">
              <label>
                <span>所在地区</span>
                <select value={country} onChange={(e) => setCountry(e.target.value)}>
                  <option value="全部">全部地区</option>
                  {countries.map((c) => (
                    <option key={c.code} value={c.code}>{c.label}（{c.count}）</option>
                  ))}
                </select>
              </label>
              <label>
                <span>语言</span>
                <select value={lang} onChange={(e) => setLang(e.target.value)}>
                  <option value="全部">全部语言</option>
                  {langs.map((l) => (
                    <option key={l.code} value={l.code}>{l.code.toUpperCase()}（{l.count}）</option>
                  ))}
                </select>
              </label>
              <label>
                <span>类型</span>
                <select value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="全部">全部类型</option>
                  {kinds.map((k) => (
                    <option key={k.code} value={k.code}>{KIND_LABEL[k.code] || k.code}（{k.count}）</option>
                  ))}
                </select>
              </label>
              <label>
                <span>采集健康</span>
                <select value={health} onChange={(e) => setHealth(e.target.value)}>
                  <option value="全部">全部状态</option>
                  <option value="ok">最近采集成功</option>
                  <option value="error">采集异常</option>
                  <option value="idle">尚未运行</option>
                </select>
              </label>
              <label>
                <span>注册状态</span>
                <select value={regStatus} onChange={(e) => setRegStatus(e.target.value)}>
                  <option value="全部">全部状态</option>
                  {Object.entries(REG_STATUS_LABEL).map(([key, label]) => (
                    <option key={key} value={key}>{label}</option>
                  ))}
                </select>
              </label>
            </div>
          )}

          {filtered.length === 0 ? (
            <Empty
              title="没有匹配的信源"
              sub="调整搜索或筛选条件后重试。"
              action={
                hasFilters ? (
                  <button type="button" className="btn-quiet" onClick={clearFilters}>
                    清除全部筛选
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="source-table">
              <div className="source-table-head" aria-hidden="true">
                <span>信源</span>
                <span>领域 · 类型</span>
                <span>地区</span>
                <span>采集状态</span>
                <span>近期内容</span>
                <span>质量</span>
              </div>
              {filtered.map((s) => {
                const reg = registryStatusOf(s);
                const tone = collectionTone(s);
                const dims = qualityDims(s);
                const lastSuccess = s.last_success_at || s.last_run_at || "";
                const latest = s.latest_published || "";
                return (
                  <details key={s.key} className={`source-row${s.enabled ? "" : " is-off"}`}>
                    <summary>
                      <span className="source-main-cell">
                        <span className="source-name">{s.name}</span>
                        <span className="source-sub">
                          {s.publisher && s.publisher.trim() !== s.name.trim()
                            ? s.publisher.trim()
                            : domainOf(s)}
                          {!!s.is_primary && " · 一手来源"}
                        </span>
                        <span className="source-sub-mobile">
                          {(s.items_30d ?? 0)} 条 / 30 天 · {lastSuccess ? timeAgo(lastSuccess) : latest ? timeAgo(latest) : "尚未采集"}
                        </span>
                      </span>
                      <span className="source-topic-cell" data-label="领域与类型">
                        <b>{topicOf(s)}</b>
                        <span>{ROLE_LABEL[s.channel_role || ""] || KIND_LABEL[s.kind] || s.kind}</span>
                      </span>
                      <span className="source-region-cell" data-label="所在地区">
                        <b>{s.country_name || s.country || "未知"}</b>
                        <span>{(s.lang || "").toUpperCase() || "—"}</span>
                      </span>
                      <span className="source-state-cell" data-label="采集状态">
                        <span className={`state-dot state-${tone}`} aria-hidden="true" />
                        <span>{collectionLabel(s)}</span>
                      </span>
                      <span className="source-recent-cell" data-label="近期内容">
                        <b>{s.items_30d ?? 0} 条 / 30 天</b>
                        <span title={lastSuccess ? fmtFullDate(lastSuccess) : undefined}>
                          {lastSuccess ? timeAgo(lastSuccess) : latest ? timeAgo(latest) : "尚未采集"}
                        </span>
                      </span>
                      <span className="source-quality-cell" data-label="综合质量">
                        <b>{s.quality_score != null ? Math.round(s.quality_score) : "—"}</b>
                        <span>{s.quality_grade ? `${s.quality_grade} · ${s.quality_label || "观察"}` : "样本不足"}</span>
                      </span>
                    </summary>
                    <div className="source-detail">
                      <div className="source-detail-grid">
                        <div>
                          <span className="detail-label">
                            {s.publisher && s.publisher !== s.name ? "出版机构" : "出版机构标识"}
                          </span>
                          <p>
                            {s.publisher && s.publisher !== s.name
                              ? `${s.publisher}${s.publisher_key && s.publisher_key !== s.publisher ? `（${s.publisher_key}）` : ""}`
                              : s.publisher_key || "未单独标注"}
                          </p>
                        </div>
                        <div>
                          <span className="detail-label">主页 / 入口</span>
                          <p>
                            <a href={s.home || s.url} target="_blank" rel="noreferrer">
                              {domainOf(s)} ↗
                            </a>
                          </p>
                        </div>
                        <div>
                          <span className="detail-label">编辑权重 / 注册状态</span>
                          <p>{Number(s.weight ?? 0).toFixed(2)} · {REG_STATUS_LABEL[reg] || reg} · 采集间隔 {s.fetch_interval_min ?? "—"} 分钟</p>
                        </div>
                        <div>
                          <span className="detail-label">内容类型 / 证据范围</span>
                          <p>{contentTypesLabel(s.content_types, s.kind)} · {evidenceScopeLabel(s.evidence_scope)}</p>
                        </div>
                      </div>

                      {dims.length > 0 && (
                        <div className="source-dims" aria-label="信源质量维度">
                          {dims.map((d) => {
                            const score = Math.max(0, Math.min(100, d.value));
                            return (
                              <div key={d.label} className="source-dim">
                                <span>{d.label}</span>
                                <div className="dim-bar"><i style={{ width: `${score}%` }} /></div>
                                <b>{Math.round(d.value)}</b>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      <div className="source-detail-meta">
                        <span>累计入库 {s.item_count} 条</span>
                        <span>近 30 日 {s.items_30d ?? 0} 条</span>
                        <span>媒体 {s.media_usable ?? 0} / {s.media_total ?? 0} 可用</span>
                        <span>视频 {s.media_videos ?? 0}</span>
                        {s.avg_latency_ms ? <span>平均延迟 {Math.round(s.avg_latency_ms)} ms</span> : null}
                        {s.last_http_status ? <span>HTTP {s.last_http_status}</span> : null}
                        {s.consecutive_failures ? <span className="is-warn">连续失败 {s.consecutive_failures} 次</span> : null}
                        {s.next_run_at ? <span>下次采集 {fmtDate(s.next_run_at)}</span> : null}
                      </div>

                      {s.review_reason && (
                        <p className="source-review">
                          调整依据：{readableReviewReason(s)}
                          {s.reviewed_at ? ` · 复核于 ${fmtDate(s.reviewed_at)}` : ""}
                        </p>
                      )}
                      {s.last_error && (
                        <p className="source-error">最近错误：{s.last_error}</p>
                      )}
                    </div>
                  </details>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
