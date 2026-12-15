import { useState } from "react";
import {
  Bootstrap,
  HotLists,
  HotTopic,
  Story as StoryT,
  nextRunText,
  num,
  storySummary,
  storyTitle,
  timeAgo,
  useApi,
} from "../api";
import { Empty, Link, Loading, StatusBadge, navigate } from "../components";
import { ActivitySpark, TopicDonut } from "../components/ActivityCharts";
import WorldStrip from "../components/WorldStrip";

type Tab = "world" | "verified" | "projects" | "pulse" | "hot";

const TABS: { key: Tab; label: string }[] = [
  { key: "world", label: "全球" },
  { key: "verified", label: "已核实" },
  { key: "hot", label: "热点榜" },
  { key: "projects", label: "开源项目" },
  { key: "pulse", label: "趋势" },
];

function OverviewRow({ story }: { story: StoryT }) {
  return (
    <Link to={`/story/${story.id}`} className="overview-row">
      <StatusBadge status={story.status} small solo={story.source_count <= 1} />
      <div className="overview-row-main">
        <b>{storyTitle(story)}</b>
        <p>{storySummary(story)}</p>
        <span>
          {story.source_count} 个来源 · {timeAgo(story.first_published_at || story.first_seen)}
          · 可信度 {story.confidence}
          {story.keywords.slice(0, 3).map((k) => ` · ${k}`)}
        </span>
      </div>
      <div className="overview-row-score">
        <b>{Math.round(story.importance)}</b>
        <span>重要度</span>
      </div>
    </Link>
  );
}

export default function Overview({ boot }: { boot: Bootstrap | null }) {
  const [tab, setTab] = useState<Tab>("world");
  const [hotSource, setHotSource] = useState("aihot");
  const projects = useApi<{ stories: StoryT[] }>("/api/projects", 60000);
  const hot = useApi<{ topics: HotTopic[]; fetched_at: string | null }>("/api/hot-topics", 60000);
  const hotLists = useApi<HotLists>("/api/hotlists", 60000);
  const activeHotPlatform = hotLists.data?.platforms.find((p) => p.key === hotSource) ?? null;
  const next = nextRunText(boot?.last_run ?? null);
  const verified = boot?.stories.filter((s) => s.status === "verified" || s.status === "mostly").slice(0, 6) || [];
  const stats = boot?.stats;
  const ranked = (boot?.stories ?? []).filter(
    (s) => s.status === "verified" || s.status === "mostly",
  );
  const signalPool = (ranked.length ? ranked : (boot?.stories ?? []))
    .slice()
    .sort((a, b) => b.importance - a.importance);
  const feature = signalPool[0];
  const secondary = signalPool.slice(1, 3);

  return (
    <div className="overview-page">
      <header className="overview-head compact">
        <div>
          <div className="hero-kicker">今日简报</div>
          <h1>先看证据，再看新闻。</h1>
          <p className="overview-intro">聚合多源报道，逐条核对原文证据，保留中英文原文对照。</p>
          <div className="overview-focus" aria-label="重点关注">
            <span className="focus-label">关注</span>
            <Link to="/feed?keyword=南科大">南科大</Link>
            <Link to="/feed?keyword=数学系">数学系</Link>
            <Link to="/feed?keyword=数学">数学</Link>
            <Link to="/feed?keyword=AI">AI</Link>
          </div>
        </div>
        <div className="next-run">
          <span className="mono k">下一轮</span>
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

      {feature && (
        <div className="overview-signal">
          <Link to={`/story/${feature.id}`} className="signal-feature">
            <div className="signal-feature-top">
              <span className="signal-kicker">
                <i className={`signal-dot status-${feature.status}`} />
                今日焦点
              </span>
              <span className="signal-cat">{feature.category}</span>
              <span className="signal-time">{timeAgo(feature.first_published_at || feature.first_seen)}</span>
            </div>
            <h2>{storyTitle(feature)}</h2>
            <p>{storySummary(feature)}</p>
            <div className="signal-feature-meta">
              <StatusBadge status={feature.status} small solo={feature.source_count <= 1} />
              <span className="signal-score">
                <b>{Math.round(feature.importance)}</b>
                重要度
              </span>
              <span>{feature.source_count} 源</span>
              <span>{feature.supported_count}/{feature.claim_count} 声明有据</span>
              <span className="signal-read">阅读证据 →</span>
            </div>
          </Link>
          <div className="signal-stack">
            {secondary.map((s, idx) => (
              <Link key={s.id} to={`/story/${s.id}`} className="signal-mini">
                <span className="signal-rank">0{idx + 2}</span>
                <div className="signal-mini-main">
                  <span className="signal-mini-meta">
                    {s.category} · 重要度 {Math.round(s.importance)} · {timeAgo(s.first_published_at || s.first_seen)}
                  </span>
                  <b>{storyTitle(s)}</b>
                </div>
                <span className="signal-arrow">↗</span>
              </Link>
            ))}
          </div>
        </div>
      )}

      <div className="page-tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={tab === t.key ? "on" : ""}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "world" && (
        <WorldStrip country="" onCountry={(code) => navigate(code ? `/feed?country=${code}` : "/feed")} />
      )}

      {tab === "hot" && (
        <section className="overview-panel hot-panel">
          <div className="panel-head">
            <span className="mono k">实时热榜</span>
            <h2>热点榜</h2>
            <span>
              {timeAgo(hotSource === "aihot" ? hot.data?.fetched_at : hotLists.data?.fetched_at)}更新
            </span>
          </div>
          <div className="hot-platform-tabs" role="tablist" aria-label="热榜来源">
            <button
              role="tab"
              aria-selected={hotSource === "aihot"}
              className={hotSource === "aihot" ? "on" : ""}
              onClick={() => setHotSource("aihot")}
            >
              AIHOT
            </button>
            {(hotLists.data?.platforms ?? []).map((p) => (
              <button
                key={p.key}
                role="tab"
                aria-selected={hotSource === p.key}
                className={hotSource === p.key ? "on" : ""}
                onClick={() => setHotSource(p.key)}
              >
                {p.name}
              </button>
            ))}
          </div>
          {hotSource === "aihot" ? (
            <>
              {!hot.data && <Loading label="读取 AIHOT 热点榜" />}
              {hot.data && hot.data.topics.length === 0 && (
                <Empty title="暂无热点" sub="等待下一轮同步 AIHOT 热点榜。" />
              )}
              {hot.data && hot.data.topics.length > 0 && (
                <div className="hot-list">
                  {hot.data.topics.map((t) => {
                    const body = (
                      <>
                        <span className="hot-rank">{String(t.rank).padStart(2, "0")}</span>
                        <div className="hot-main">
                          <b>{t.title}</b>
                          <span className="hot-meta">
                            {t.source} · {t.source_count} 个信源 · {t.signal_count} 条信号 · {t.participant_count} 人参与 · {timeAgo(t.latest_at)}
                          </span>
                          <div className="hot-sources">
                            {t.source_names.slice(0, 4).map((name) => (
                              <em key={name}>{name}</em>
                            ))}
                            {t.source_names.length > 4 && <em>+{t.source_names.length - 4}</em>}
                          </div>
                        </div>
                        <span className="hot-arrow">↗</span>
                      </>
                    );
                    return t.local_story_id ? (
                      <Link key={`${t.rank}-${t.id}`} to={`/story/${t.local_story_id}`} className="hot-row">
                        {body}
                      </Link>
                    ) : (
                      <a
                        key={`${t.rank}-${t.id}`}
                        href={t.story_url || t.aihot_url}
                        target="_blank"
                        rel="noreferrer"
                        className="hot-row"
                      >
                        {body}
                      </a>
                    );
                  })}
                </div>
              )}
            </>
          ) : (
            <>
              {!hotLists.data && <Loading label="读取全网热榜" />}
              {activeHotPlatform?.error && (
                <Empty title="该热榜暂时不可用" sub={activeHotPlatform.error} />
              )}
              {activeHotPlatform && !activeHotPlatform.error && activeHotPlatform.items.length === 0 && (
                <Empty title="暂无条目" sub="等待下一轮热榜刷新。" />
              )}
              {activeHotPlatform && activeHotPlatform.items.length > 0 && (
                <div className="hot-list">
                  {activeHotPlatform.items.map((item) => {
                    const heatNumber = Number(item.heat);
                    const heat = item.heat
                      ? Number.isFinite(heatNumber)
                        ? num(heatNumber)
                        : item.heat
                      : "";
                    return (
                      <a
                        key={`${item.rank}-${item.title}`}
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        className="hot-row hot-row-platform"
                      >
                        <span className="hot-rank">{String(item.rank).padStart(2, "0")}</span>
                        <div className="hot-main">
                          <b>{item.title}</b>
                          <span className="hot-meta">
                            {item.source ? `${item.source} · ` : ""}
                            {heat ? `热度 ${heat}` : "实时热榜"}
                          </span>
                        </div>
                        <span className="hot-arrow">↗</span>
                      </a>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </section>
      )}

      {tab === "pulse" && (
        <section className="overview-charts">
          {!boot && <Loading label="读取趋势数据" />}
          {boot && (
            <>
              <div className="chart-card">
                <div className="chart-card-head">
                  <span className="mono k">近 7 日</span>
                  <h2>采集与核实</h2>
                </div>
                <ActivitySpark data={boot.activity ?? []} />
              </div>
              <div className="chart-card">
                <div className="chart-card-head">
                  <span className="mono k">分类</span>
                  <h2>主题分布</h2>
                </div>
                <TopicDonut data={boot.topics ?? []} />
              </div>
            </>
          )}
        </section>
      )}

      {tab === "verified" && (
        <section className="overview-panel">
          <div className="panel-head">
              <span className="mono k">已核实</span>
              <h2>有证据的事件</h2>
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
              <span className="mono k">开源项目</span>
              <h2>GitHub 项目</h2>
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
