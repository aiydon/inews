import {
  Bootstrap,
  nextRunText,
  storyCoverUrl,
  storySummary,
  storyTitle,
  timeAgo,
} from "../api";
import { Link, Loading, StatusBadge, StoryCover, navigate } from "../components";
import { ActivitySpark, TopicDonut } from "../components/ActivityCharts";
import WordCloudPanel from "../components/WordCloud";
import WorldStrip from "../components/WorldStrip";

export default function Overview({ boot }: { boot: Bootstrap | null }) {
  const next = nextRunText(boot?.last_run ?? null);
  const stats = boot?.stats;
  const ranked = (boot?.stories ?? []).filter(
    (s) => s.status === "verified" || s.status === "mostly",
  );
  const signalPool = (ranked.length ? ranked : (boot?.stories ?? []))
    .slice()
    .sort((a, b) => b.importance - a.importance);
  const feature = signalPool[0];
  const secondary = signalPool.slice(1, 3);
  const featureCover = feature ? storyCoverUrl(feature) : "";
  const featureMedia = feature?.media_count ?? 0;
  const featureVideo = feature?.video_count ?? 0;
  const featureImage = Math.max(0, featureMedia - featureVideo);

  return (
    <div className="overview-page">
      <header className="overview-head compact">
        <div>
          <h1>总览</h1>
        </div>
        <div className="next-run">
          <span className="mono k">下一轮</span>
          <b>{next.time}</b>
          <em>{next.hint}</em>
        </div>
      </header>

      <div className="overview-stats">
        <div>
          <b>{stats?.verified_24h ?? "暂无"}</b>
          <span>24h 已核实</span>
        </div>
        <div>
          <b>{stats?.new_24h ?? "暂无"}</b>
          <span>24h 新事件</span>
        </div>
        <div>
          <b>{stats?.claims_supported ?? "暂无"}</b>
          <span>声明有据</span>
        </div>
        <div>
          <b>{stats?.sources_ok ?? "暂无"}</b>
          <span>信源在线</span>
        </div>
      </div>

      {feature && (
        <div className="overview-signal">
          <Link
            to={`/story/${feature.id}`}
            className={`signal-feature${featureCover ? " has-cover" : ""}`}
          >
            <div className="signal-feature-main">
              <div className="signal-feature-top">
                <span className="signal-kicker">
                  <i className={`signal-dot status-${feature.status}`} />
                  今日焦点
                </span>
                <StatusBadge status={feature.status} small solo={feature.source_count <= 1} />
                <span className="signal-cat">{feature.category}</span>
                <span className="signal-time">{timeAgo(feature.first_published_at || feature.first_seen)}</span>
              </div>
              <h2>{storyTitle(feature)}</h2>
              <p>{storySummary(feature)}</p>
              <div className="signal-feature-meta">
                <span className="signal-meta-item signal-score">
                  <b>{Math.round(feature.importance)}</b>
                  <span>重要度</span>
                </span>
                <span className="signal-meta-item">{feature.source_count} 源</span>
                <span className="signal-meta-item">
                  {feature.supported_count}/{feature.claim_count} 声明有据
                </span>
                {featureImage > 0 && (
                  <span className="signal-meta-item">图 {featureImage}</span>
                )}
                {featureVideo > 0 && (
                  <span className="signal-meta-item">视频 {featureVideo}</span>
                )}
                <span className="signal-read">阅读证据</span>
              </div>
            </div>
            {featureCover && (
              <StoryCover
                url={featureCover}
                alt={`${storyTitle(feature)} 封面图`}
                className="signal-feature-cover"
                priority
              />
            )}
          </Link>
          <div className="signal-stack">
            {secondary.map((s, idx) => {
              const cover = storyCoverUrl(s);
              return (
                <Link
                  key={s.id}
                  to={`/story/${s.id}`}
                  className={`signal-mini${cover ? " has-cover" : ""}`}
                >
                  <span className="signal-rank">0{idx + 2}</span>
                  <div className="signal-mini-main">
                    <span className="signal-mini-meta">
                      {s.category} · 重要度 {Math.round(s.importance)} · {timeAgo(s.first_published_at || s.first_seen)}
                    </span>
                    <b>{storyTitle(s)}</b>
                  </div>
                  {cover && (
                    <StoryCover
                      url={cover}
                      alt={`${storyTitle(s)} 封面图`}
                      className="signal-mini-cover"
                      priority
                    />
                  )}
                </Link>
              );
            })}
          </div>
        </div>
      )}

      <WorldStrip country="" onCountry={(code) => navigate(code ? `/feed?country=${code}` : "/feed")} />

      <WordCloudPanel />

      {!boot && <Loading label="读取趋势数据" />}
      {boot && (
        <section className="overview-charts">
          <div className="chart-card">
            <div className="chart-card-head">
              <span className="mono k">近 7 日</span>
              <h2>事件动态</h2>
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
        </section>
      )}
    </div>
  );
}
