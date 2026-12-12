import React, { useEffect, useState } from "react";
import { Source, getJSON, sendJSON, timeAgo } from "../api";
import { Loading, SectionTitle } from "../components";

const KIND_LABEL: Record<string, string> = {
  rss: "RSS",
  hackernews: "Hacker News API",
  arxiv: "arXiv API",
  github: "GitHub API",
  zhihu_hot: "知乎热榜 · 浏览器",
  zhihu_search: "知乎搜索 · 浏览器",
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

  async function toggle(s: Source) {
    await sendJSON(`/api/sources/${s.key}`, "PATCH", { enabled: !s.enabled });
    await load();
  }

  return (
    <div className="page sources-page">
      <div className="page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            SOURCES
          </div>
          <h1>
            来源是一条证据链，
            <br />
            不是一句“据报道”。
          </h1>
        </div>
        <p className="page-dek">
          官方博客、GitHub、arXiv 标记为一手信源；媒体与社区作为交叉佐证。知乎通过本机
          Chrome 的已登录会话读取，仅在后台循环时打开固定标签页。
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
              <button className={`switch ${s.enabled ? "on" : ""}`} onClick={() => toggle(s)} aria-label="启停">
                <span />
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="panel method-panel">
        <SectionTitle k="PIPELINE">采集与核查流水线</SectionTitle>
        <div className="pipeline">
          <div>
            <span>01</span>
            <b>并发采集</b>
            <p>RSS / HN / arXiv / GitHub / 知乎等全部启用源并发，带超时与失败隔离。</p>
          </div>
          <div>
            <span>02</span>
            <b>事件聚类</b>
            <p>中文二元组 + 英文词 + 数字的加权 Jaccard，把同一事件的多篇稿子归并。</p>
          </div>
          <div>
            <span>03</span>
            <b>抽取声明</b>
            <p>模型只负责提出可核查声明与候选原文引文，先不做真伪判断。</p>
          </div>
          <div>
            <span>04</span>
            <b>引文落地</b>
            <p>代码逐字比对原文；命中才计入支持。独立来源数与一手性决定最终判定。</p>
          </div>
          <div>
            <span>05</span>
            <b>仓库深查</b>
            <p>含 GitHub 链接的事件被浅克隆到 data/repos，pi agent 只读检查实际代码。</p>
          </div>
        </div>
      </section>
    </div>
  );
}
