import { useState } from "react";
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
import { beijingTodayLabel, timeAgo } from "../ui";

type ExploreTab = "world" | "words" | "trend";

function NewsMeta({
  story,
}: {
  story: NonNullable<Bootstrap["stories"]>[number];
}) {
  return (
    <>
      <StatusBadge status={story.status} small />
      <VerificationKind kind={story.verification_kind} />
      <span>{story.category}</span>
      <span className="meta-sep" aria-hidden="true">·</span>
      <time title="事件最早发布时间">{timeAgo(story.first_published_at || story.first_seen)}</time>
    </>
  );
}

export default function Overview({ boot }: { boot: Bootstrap | null }) {
  const [explore, setExplore] = useState<ExploreTab>("world");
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
  const feature = pool[0];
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
  const featureCover = feature ? storyCoverUrl(feature) : "";
  const totalSources = Number(stats.sources_ok ?? 0) + Number(stats.sources_error ?? 0);

  return (
    <div className="overview-page">
      <header className="page-header overview-header">
        <div className="page-header-main">
          <h1>总览</h1>
          <p className="page-dek">{beijingTodayLabel()}</p>
        </div>
        <p className="overview-brief">
          过去 24 小时收录 <b>{stats.new_24h ?? 0}</b> 个事件，其中{" "}
          <b>{stats.verified_24h ?? 0}</b> 个已核实
          {totalSources > 0 && (
            <span className="brief-sources">
              ，<b>{stats.sources_ok ?? 0}</b> / {totalSources} 个信源最近采集成功
            </span>
          )}
          。
        </p>
      </header>

      {feature && (
        <section className="lead-section" aria-labelledby="lead-heading">
          <div className="section-heading">
            <div className="section-heading-main">
              <span className="eyebrow">编辑关注</span>
              <h2 id="lead-heading">近期焦点</h2>
            </div>
            <Link to="/feed" className="section-more">
              查看全部信息流
            </Link>
          </div>
          <div className="lead-grid">
            <article className="lead-story">
              <div className="lead-story-main">
                <div className="news-meta">
                  <NewsMeta story={feature} />
                </div>
                <Link to={`/story/${feature.id}`} className="lead-title">
                  {storyTitle(feature)}
                </Link>
                {storySummary(feature) && (
                  <p className="lead-summary">{storySummary(feature)}</p>
                )}
                <div className="lead-foot">
                  <span>
                    {feature.source_names.slice(0, 2).join("、")}
                    {feature.source_names.length > 2 || feature.source_count > 2
                      ? ` 等 ${Math.max(feature.source_count, feature.source_names.length)} 个报道渠道`
                      : ""}
                  </span>
                  {(feature.independent_source_count ?? 0) > 0 && (
                    <span>{feature.independent_source_count} 个独立来源</span>
                  )}
                  {feature.claim_count > 0 && (
                    <span>
                      {feature.claim_count} 条声明中有 {feature.supported_count} 条获支持
                    </span>
                  )}
                  <Link to={`/story/${feature.id}`} className="lead-read">
                    阅读与核查
                  </Link>
                </div>
              </div>
              {featureCover && (
                <Link to={`/story/${feature.id}`} className="lead-cover-link" aria-label={storyTitle(feature)}>
                  <StoryCover
                    url={featureCover}
                    alt={`${storyTitle(feature)} 配图`}
                    className="lead-cover"
                    priority
                  />
                </Link>
              )}
            </article>

            {secondary.length > 0 && (
              <div className="secondary-list">
                {secondary.map((s) => (
                  <article className="secondary-story" key={s.id}>
                    <div className="news-meta">
                      <StatusBadge status={s.status} small />
                      <VerificationKind kind={s.verification_kind} />
                      <span>{s.category}</span>
                      <span className="meta-sep" aria-hidden="true">·</span>
                      <time>{timeAgo(s.first_published_at || s.first_seen)}</time>
                    </div>
                    <Link to={`/story/${s.id}`} className="secondary-title">
                      {storyTitle(s)}
                    </Link>
                    <p className="secondary-foot">
                      {s.source_names.slice(0, 2).join("、")}
                      {(s.independent_source_count ?? 0) > 0
                        ? ` · ${s.independent_source_count} 个独立来源`
                        : ""}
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
                <div className="latest-meta">
                  <StatusBadge status={s.status} small />
                  <span>{s.category}</span>
                  <time title="事件最早发布时间">{timeAgo(s.first_published_at || s.first_seen)}</time>
                </div>
                <Link to={`/story/${s.id}`} className="latest-title">
                  {storyTitle(s)}
                </Link>
                <span className="latest-source">
                  {s.source_names[0]}
                  {s.source_names.length > 1 ? ` 等 ${s.source_count || s.source_names.length} 个渠道` : ""}
                </span>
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
              按信源所属地区统计；国家数字表示该地区已配置信源数，连线表示同一事件获得多个国家/地区的信源报道。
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
