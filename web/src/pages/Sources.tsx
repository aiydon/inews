import React, { useEffect, useState } from "react";
import { Source, getJSON, timeAgo } from "../api";
import { Loading, SectionTitle } from "../components";

const KIND_LABEL: Record<string, string> = {
  rss: "RSS",
  html_links: "官方索引",
  markdown_updates: "更新日志",
  hackernews: "Hacker News",
  arxiv: "arXiv",
  github: "GitHub",
  zhihu_hot: "知乎热榜",
  zhihu_search: "知乎搜索",
};

export default function Sources() {
  const [items, setItems] = useState<Source[] | null>(null);
  const [err, setErr] = useState("");

  async function load() {
    setItems(await getJSON<Source[]>("/api/sources"));
  }

  useEffect(() => {
    load().catch((e) => setErr(String(e)));
  }, []);

  return (
    <div className="page sources-page">
      <div className="page-head compact">
        <div>
          <div className="hero-kicker">SOURCES</div>
          <h1>信源</h1>
        </div>
        <p className="page-dek">
          官方博客、GitHub、arXiv 为一手信源；媒体与社区只作交叉佐证。
        </p>
      </div>

      {err && <div className="banner error">{err}</div>}
      {!items && !err && <Loading label="读取信源" />}

      <section className="panel">
        <SectionTitle k="HEALTH">信源健康度</SectionTitle>
        <div className="source-table">
          {items?.map((s) => (
            <div key={s.key} className={`source-row ${s.enabled ? "" : "off"}`}>
              <div className="source-row-main">
                <div className="source-name-line">
                  <b>{s.name}</b>
                  {!!s.is_primary && <span className="primary-tag">一手</span>}
                  <span className="kind-tag">{KIND_LABEL[s.kind] || s.kind}</span>
                </div>
                <div className="source-row-sub">
                  {s.home ? (
                    <a href={s.home} target="_blank" rel="noreferrer">
                      {s.home.replace(/^https?:\/\//, "")} ↗
                    </a>
                  ) : (
                    "—"
                  )}
                  <span>权重 {s.weight.toFixed(2)}</span>
                  <span>{s.country_name || s.country || "—"}</span>
                  <span>{s.lang.toUpperCase()}</span>
                </div>
                {s.last_error && <div className="source-error">{s.last_error}</div>}
              </div>
              <div className="source-row-stat">
                <span className={`health ${s.last_status === "ok" ? "ok" : s.last_status === "error" ? "err" : ""}`} />
                <span>{s.last_status || "未运行"}</span>
              </div>
              <div className="source-row-stat">
                <b>{s.item_count}</b>
                <span>条入库</span>
              </div>
              <div className="source-row-stat">
                <b>{timeAgo(s.last_run_at)}</b>
                <span>最近采集</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      <p className="pipeline-line">采集 → 聚类 → 抽取声明 → 引文比对 → 仓库核查</p>
    </div>
  );
}
