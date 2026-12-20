import { useEffect, useState } from "react";
import {
  Bootstrap,
  storyCoverUrl,
  storySummary,
  storyTitle,
} from "../api";
import {
  Link,
  Loading,
  StatusBadge,
  StoryCover,
  VerificationKind,
  navigate,
} from "../components";
import { ActivitySpark, TopicDonut } from "../components/ActivityCharts";
import WordCloudPanel from "../components/WordCloud";
import WorldStrip from "../components/WorldStrip";
import { beijingTodayLabel, fmtFullDate, formatSourceSummary, timeAgo } from "../ui";

type ExploreTab = "world" | "words" | "trend";
type BroadcastStory = NonNullable<Bootstrap["stories"]>[number];

function StoryMeta({ story, showKind = true }: { story: BroadcastStory; showKind?: boolean }) {
  const date = story.first_published_at || story.first_seen;
  return (
    <div className="news-meta">
      <StatusBadge status={story.status} small />
      {showKind && <VerificationKind kind={story.verification_kind} />}
      <span className="news-category">{story.category}</span>
      <time dateTime={date || undefined} title={`最早发布时间：${fmtFullDate(date)}`}>
        {timeAgo(date)}
      </time>
    </div>
  );
}

export default function Overview({ boot }: { boot: Bootstrap | null }) {
  const [explore, setExplore] = useState<ExploreTab>("world");
  const [coverFailed, setCoverFailed] = useState(false);
  const feature = (() => {
    if (!boot) return undefined;
    const trusted = (boot.stories ?? []).filter(
      (s) => s.status === "verified" || s.status === "mostly",
    );
    return (trusted.length ? trusted : boot.stories ?? [])
      .slice()
      .sort((a, b) => b.importance - a.importance)[0];
  })();
  useEffect(() => {
    setCoverFailed(false);
  }, [feature?.id]);

  if (!boot) {
    return (
      <div className="overview-page">
        <div className="page-header">
          <div className="page-header-main">
            <h1>总览</h1>
            <p className="page-dek">{beijingTodayLabel()}</p>
          </div>
        </div>
        <Loading label="正在读取今日新闻" />
      </div>
    );
  }

  const stats = boot.stats;
  const selected = (boot.stories ?? []).filter(
    (s) => s.status === "verified" || s.status === "mostly",
  );
  const pool = (selected.length ? selected : boot.stories ?? [])
    .slice()
    .sort((a, b) => b.importance - a.importance);
  const secondary = pool.slice(1, 4);
  const reserved = new Set([feature?.id, ...secondary.map((s) => s.id)].filter(Boolean));
  const latest = (boot.stories ?? [])
    .filter((s) => !reserved.has(s.id))
    .slice()
    .sort(
      (a, b) =>
        new Date(b.first_published_at || b.first_seen).getTime() -
        new Date(a.first_published_at || a.first_seen).getTime(),
    )
    .slice(0, 7);
  const featureCover = feature && !coverFailed ? storyCoverUrl(feature) : "";
  const totalSources = Number(stats.sources_ok ?? 0) + Number(stats.sources_error ?? 0);

  return (
    <div className="overview-page">
      <header className="page-header overview-header">
        <div className="page-header-main">
          <h1>总览</h1>
          <p className="page-dek">{beijingTodayLabel()}</p>
        </div>
        <p className="overview-brief">
          <span>过去 24 小时新增 <b>{stats.new_24h ?? 0}</b> 个事件</span>
          <span>同期完成核实 <b>{stats.verified_24h ?? 0}</b> 个事件</span>
          {totalSources > 0 && (
            <span className="brief-sources">
              信源最近采集成功 <b>{stats.sources_ok ?? 0}</b> / {totalSources}
            </span>
          )}
        </p>
      </header>

      {feature && (
        <section className="lead-section" aria-labelledby="lead-heading">
          <div className="section-heading">
            <div className="section-heading-main">
              <h2 id="lead-heading">近期焦点</h2>
            </div>
            <Link to="/feed?sort=importance" className="section-more">
              查看全部信息流
            </Link>
          </div>
          <div className="lead-grid">
            <article className={`lead-story${featureCover ? " has-cover" : ""}`}>
              <div className="lead-story-main">
                <Link to={`/story/${feature.id}`} className="lead-title">
                  {storyTitle(feature)}
                </Link>
                {storySummary(feature) && (
                  <p className="lead-summary">{storySummary(feature)}</p>
                )}
                <div className="lead-foot">
                  <span className="lead-sources">
                    {formatSourceSummary(
                      feature.publisher_names,
                      feature.source_names,
                      feature.source_count,
                    )}
                    {(feature.independent_source_count ?? 0) > 0
                      ? ` · ${feature.independent_source_count} 个独立来源`
                      : ""}
                    {feature.claim_count > 0
                      ? ` · ${feature.claim_count} 条声明中 ${feature.supported_count} 条获支持`
                      : ""}
                  </span>
                  <Link to={`/story/${feature.id}`} className="lead-read">
                    阅读与核查 →
                  </Link>
                </div>
                <div className="lead-meta">
                  <StoryMeta story={feature} />
                </div>
              </div>
              {featureCover && (
                <Link to={`/story/${feature.id}`} className="lead-cover-link" aria-label={storyTitle(feature)}>
                  <StoryCover
                    url={featureCover}
                    alt={`${storyTitle(feature)} 配图`}
                    className="lead-cover"
                    priority
                    onError={() => setCoverFailed(true)}
                  />
                </Link>
              )}
            </article>

            {secondary.length > 0 && (
              <div className="secondary-list">
                {secondary.map((s) => (
                  <article className="secondary-story" key={s.id}>
                    <Link to={`/story/${s.id}`} className="secondary-title">
                      {storyTitle(s)}
                    </Link>
                    <StoryMeta story={s} />
                    <p className="secondary-foot">
                      {formatSourceSummary(s.publisher_names, s.source_names, s.source_count)}
                    </p>
                  </article>
                ))}
              </div>
            )}
          </div>
        </section>
      )}

      {latest.length > 0 && (
        <section className="latest-section" aria-labelledby="latest-heading">
          <div className="section-heading">
            <div className="section-heading-main">
              <h2 id="latest-heading">最新动态</h2>
            </div>
            <Link to="/feed?sort=recent" className="section-more">
              查看全部
            </Link>
          </div>
          <div className="latest-list">
            {latest.map((s) => (
              <article className="latest-row" key={s.id}>
                <Link to={`/story/${s.id}`} className="latest-title">
                  {storyTitle(s)}
                </Link>
                <div className="latest-meta">
                  <StatusBadge status={s.status} small />
                  <span>{s.category}</span>
                  <time title={`最早发布时间：${fmtFullDate(s.first_published_at || s.first_seen)}`}>
                    {timeAgo(s.first_published_at || s.first_seen)}
                  </time>
                  <span className="latest-source">
                    {formatSourceSummary(s.publisher_names, s.source_names, s.source_count)}
                  </span>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      <section className="explore-section" aria-labelledby="explore-heading">
        <div className="section-heading explore-heading">
          <div className="section-heading-main">
            <h2 id="explore-heading">探索</h2>
          </div>
          <div className="segmented" role="tablist" aria-label="探索视图">
            {(
              [
                { key: "world", label: "全球信源" },
                { key: "words", label: "热词" },
                { key: "trend", label: "趋势" },
              ] as { key: ExploreTab; label: string }[]
            ).map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={explore === tab.key}
                className={explore === tab.key ? "is-active" : ""}
                onClick={() => setExplore(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {explore === "world" && (
          <div className="explore-panel">
            <p className="explore-note">
              按信源所属地区统计；国家数字表示该地区已配置信源数，连线表示同一事件获得多个国家或地区的信源报道。
            </p>
            <WorldStrip country="" onCountry={(code) => navigate(code ? `/feed?country=${code}` : "/feed")} />
          </div>
        )}
        {explore === "words" && (
          <div className="explore-panel">
            <WordCloudPanel />
          </div>
        )}
        {explore === "trend" && (
          <div className="explore-panel trend-grid">
            <div className="trend-block">
              <h3>近 7 日事件动态</h3>
              <ActivitySpark data={boot.activity ?? []} />
            </div>
            <div className="trend-block">
              <h3>主题分布</h3>
              <TopicDonut data={boot.topics ?? []} />
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
