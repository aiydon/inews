import React, { useEffect, useMemo, useState } from "react";
import { Source, getJSON, timeAgo } from "../api";
import { Loading } from "../components";

const KIND_LABEL: Record<string, string> = {
  rss: "RSS",
  html_links: "官方索引",
  markdown_updates: "更新日志",
  hackernews: "Hacker News",
  arxiv: "arXiv",
  github: "GitHub",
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

function domainOf(source: Source): string {
  try {
    return new URL(source.home || source.url).hostname.replace(/^www\./, "");
  } catch {
    return source.home || source.url || "暂无";
  }
}

export default function Sources() {
  const [items, setItems] = useState<Source[] | null>(null);
  const [err, setErr] = useState("");
  const [topic, setTopic] = useState("全部");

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

  const filtered = useMemo(
    () => (items ?? []).filter((s) => topic === "全部" || (s.topic || "其他") === topic),
    [items, topic],
  );

  const okCount = (items ?? []).filter((s) => s.last_status === "ok").length;
  const primaryCount = (items ?? []).filter((s) => s.is_primary).length;
  const countries = new Set((items ?? []).map((s) => s.country).filter(Boolean)).size;
  const totalItems = (items ?? []).reduce((n, s) => n + s.item_count, 0);

  return (
    <div className="page sources-page">
      <div className="page-head compact single">
        <div>
          <h1>信源</h1>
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
              <span>正常运行</span>
            </div>
            <div>
              <b>{primaryCount}</b>
              <span>一手信源</span>
            </div>
            <div>
              <b>{countries}</b>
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

          <div className="source-grid">
            {filtered.map((s) => {
              const color = TOPIC_COLOR[s.topic || "其他"] || TOPIC_COLOR["其他"];
              return (
                <article
                  key={s.key}
                  className={`source-card ${s.enabled ? "" : "off"} ${
                    s.last_status === "error" ? "is-error" : ""
                  }`}
                  style={{ "--source-color": color } as React.CSSProperties}
                >
                  <div className="source-card-top">
                    <span className={`source-state ${s.last_status === "ok" ? "ok" : s.last_status === "error" ? "err" : ""}`}>
                      <i />
                      {s.last_status === "ok" ? "在线" : s.last_status === "error" ? "异常" : "未运行"}
                    </span>
                    <span className="source-topic">{s.topic || "其他"}</span>
                    <span
                      className={`quality-badge grade-${s.quality_grade || "C"}`}
                      title={`质量分 ${s.quality_score ?? "-"} · 近 30 日 ${s.items_30d ?? 0} 条 · ${s.active_days_30d ?? 0} 天有更新 · 媒体 ${s.media_usable ?? 0}/${s.media_total ?? 0} 可用 · 视频 ${s.media_videos ?? 0}`}
                    >
                      {s.quality_grade || "C"} · {s.quality_label || "观察"}
                    </span>
                    <span className="source-lang">
                      {s.country_name || s.country || "未知"} · {s.lang.toUpperCase()}
                    </span>
                  </div>
                  <h2>{s.name}</h2>
                  <div className="source-card-tags">
                    {!!s.is_primary && <span className="primary-tag">一手</span>}
                    <span className="kind-tag">{KIND_LABEL[s.kind] || s.kind}</span>
                  </div>
                  <a className="source-card-link" href={s.home || s.url} target="_blank" rel="noreferrer">
                    {domainOf(s)}
                  </a>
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
                    <div>
                      <b>{timeAgo(s.last_run_at)}</b>
                      <span>最近采集</span>
                    </div>
                  </div>
                  {s.last_error && <div className="source-error">{s.last_error}</div>}
                </article>
              );
            })}
          </div>

        </>
      )}
    </div>
  );
}
