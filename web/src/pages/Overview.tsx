import React, { useState } from "react";
import { Bootstrap, Story as StoryT, nextRunText, timeAgo, useApi } from "../api";
import { Empty, Link, Loading, StatusBadge, navigate } from "../components";
import WorldStrip from "../components/WorldStrip";

type Tab = "world" | "verified" | "projects";

const TABS: { key: Tab; label: string; note: string }[] = [
  { key: "world", label: "全球", note: "信源分布与多国报道" },
  { key: "verified", label: "已核实", note: "有落地证据的事件" },
  { key: "projects", label: "项目", note: "GitHub 仓库雷达" },
];

function OverviewRow({ story }: { story: StoryT }) {
  return (
    <Link to={`/story/${story.id}`} className="overview-row">
      <StatusBadge status={story.status} small />
      <div className="overview-row-main">
        <b>{story.title}</b>
        <p>{story.summary}</p>
        <span>
          {story.source_count} 个来源 · {timeAgo(story.updated_at)}
          {story.keywords.slice(0, 3).map((k) => ` · ${k}`)}
        </span>
      </div>
      <div className="overview-row-score">
        <b>{story.confidence}</b>
        <span>可信度</span>
      </div>
    </Link>
  );
}

export default function Overview({ boot }: { boot: Bootstrap | null }) {
  const [tab, setTab] = useState<Tab>("world");
  const projects = useApi<{ stories: StoryT[] }>("/api/projects", 60000);
  const next = nextRunText(boot?.last_run ?? null);
  const verified = boot?.stories.filter((s) => s.status === "verified" || s.status === "mostly").slice(0, 8) || [];
  const stats = boot?.stats;

  return (
    <div className="overview-page">
      <header className="overview-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            DAILY BRIEF
            <span className="hero-tag">总览</span>
          </div>
          <h1>今天，哪些消息经得起检查？</h1>
          <p className="overview-dek">
            多源同题聚合，逐条声明回到原文核对。先看证据，再决定要不要读这条新闻。
          </p>
        </div>
        <div className="next-run">
          <span className="mono k">NEXT LOOP</span>
          <b>{next.time}</b>
          <em>{next.hint}</em>
        </div>
      </header>

      <div className="overview-stats">
        <div>
          <b>{stats?.verified_24h ?? "—"}</b>
          <span>24h 内已核实</span>
        </div>
        <div>
          <b>{stats?.new_24h ?? "—"}</b>
          <span>24h 新事件</span>
        </div>
        <div>
          <b>{stats?.claims_supported ?? "—"}</b>
          <span>条声明有据</span>
        </div>
        <div>
          <b>{stats?.sources_ok ?? "—"}</b>
          <span>信源正常</span>
        </div>
      </div>

      <div className="page-tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={tab === t.key ? "on" : ""}
            onClick={() => setTab(t.key)}
          >
            <b>{t.label}</b>
            <span>{t.note}</span>
          </button>
        ))}
      </div>

      {tab === "world" && (
        <WorldStrip country="" onCountry={(code) => navigate(code ? `/feed?country=${code}` : "/feed")} />
      )}

      {tab === "verified" && (
        <section className="overview-panel">
          <div className="panel-head">
            <span className="mono k">VERIFIED</span>
            <h2>有证据的事件</h2>
            <span>按可信度与热度排序</span>
          </div>
          {!boot && <Loading label="读取已核实事件" />}
          {boot && verified.length === 0 && <Empty title="还没有可展示的事件" sub="下一轮核查完成后会出现在这里。" />}
          <div className="overview-list">
            {verified.map((s) => <OverviewRow key={s.id} story={s} />)}
          </div>
        </section>
      )}

      {tab === "projects" && (
        <section className="overview-panel">
          <div className="panel-head">
            <span className="mono k">PROJECT RADAR</span>
            <h2>GitHub 项目</h2>
            <span>已下载缓存，由只读 agent 核查</span>
          </div>
          {!projects.data && <Loading label="读取仓库雷达" />}
          {projects.data?.stories.length === 0 && <Empty title="暂无仓库事件" sub="包含 GitHub 链接的事件会进入这里。" />}
          <div className="overview-list">
            {projects.data?.stories.map((s) => <OverviewRow key={s.id} story={s} />)}
          </div>
        </section>
      )}
    </div>
  );
}
