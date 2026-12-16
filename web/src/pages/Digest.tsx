import { useState } from "react";
import type { DigestData, DigestSection, DigestStory } from "../api";
import { useApi } from "../api";
import { Empty, Link, Loading, StatusBadge } from "../components";
import MediaCarousel, { summarizeMedia } from "../components/MediaCarousel";

const PERIODS = [
  { key: "daily" as const, label: "每日" },
  { key: "weekly" as const, label: "每周" },
];

function localToday(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function initialPeriod(): "daily" | "weekly" {
  return new URLSearchParams(window.location.search).get("period") === "weekly" ? "weekly" : "daily";
}

function initialDate(): string {
  const value = new URLSearchParams(window.location.search).get("date");
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : localToday();
}

function shiftDate(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + days);
  return dt.toISOString().slice(0, 10);
}

function sectionDomain(section: Pick<DigestSection, "domain" | "topic">): string {
  return section.domain || section.topic || "其他";
}

function fmtCount(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString("zh-CN");
}

function groupSections(data: DigestData): DigestSection[] {
  const byDomain = new Map<string, DigestSection>();
  for (const section of data.sections ?? []) {
    const domain = sectionDomain(section);
    const stories = section.stories ?? [];
    const existing = byDomain.get(domain);
    if (existing) {
      existing.stories.push(...stories);
      existing.importance = Math.max(existing.importance ?? 0, section.importance ?? 0);
    } else {
      byDomain.set(domain, {
        ...section,
        domain,
        topic: domain,
        stories: [...stories],
      });
    }
  }
  return [...byDomain.values()].sort(
    (a, b) => Number(sectionDomain(b) === "AI") - Number(sectionDomain(a) === "AI"),
  );
}

function DigestCard({ story }: { story: DigestStory }) {
  const sourceNames = story.source_names ?? [];
  const claims = (story.claims ?? []).filter(Boolean);
  const { items: media, total: mediaCount, videos: videoCount } = summarizeMedia(story.media);
  const sourceCount = story.source_count ?? 0;
  const url = story.url || story.primary_url || "";
  const external = story.external ?? /^https?:\/\//.test(url);
  const title = story.title || "未命名事件";
  const hasMedia = media.length > 0;
  return (
    <article className={`digest-story ${hasMedia ? "has-media" : ""}`}>
      {hasMedia && (
        <div className="digest-story-media">
          <MediaCarousel media={media} compact />
        </div>
      )}
      <div className="digest-story-content">
        <div className="digest-story-top">
          <StatusBadge
            status={story.status || "unverified"}
            small
            solo={sourceCount <= 1}
          />
          <span className="digest-meta">
            {fmtCount(sourceCount)} 源 · 重要度 {Math.round(story.importance ?? 0)}
            {mediaCount > 0 ? ` · ${fmtCount(mediaCount)} 媒体` : ""}
            {videoCount > 0 ? ` · ${fmtCount(videoCount)} 视频` : ""}
          </span>
        </div>
        {!url ? (
          <span className="digest-title">{title}</span>
        ) : external ? (
          <a href={url} target="_blank" rel="noreferrer" className="digest-title">
            {title}
          </a>
        ) : (
          <Link to={url} className="digest-title">
            {title}
          </Link>
        )}
        {story.summary && <p className="digest-summary">{story.summary}</p>}
        {claims.length > 0 && (
          <ul className="digest-claims">
            {claims.slice(0, 2).map((claim, idx) => (
              <li key={idx}>{claim}</li>
            ))}
          </ul>
        )}
        <div className="digest-story-foot">
          <span>{sourceNames.slice(0, 4).join(" · ")}</span>
          {url && (external ? (
            <a href={url} target="_blank" rel="noreferrer">打开来源</a>
          ) : (
            <Link to={url}>查看证据</Link>
          ))}
        </div>
      </div>
    </article>
  );
}

export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">(initialPeriod);
  const [date, setDate] = useState(initialDate);
  const [domain, setDomain] = useState("AI");
  const { data, error } = useApi<DigestData>(
    `/api/digest?period=${period}&date=${date}`,
    60000,
  );
  const ready = data && data.period === period && data.date === date ? data : null;
  const sections = ready ? groupSections(ready) : [];
  const activeDomain = sections.some((s) => sectionDomain(s) === domain)
    ? domain
    : (sections[0] ? sectionDomain(sections[0]) : "AI");
  const visibleSections = sections.filter((s) => sectionDomain(s) === activeDomain);

  function changePeriod(next: "daily" | "weekly") {
    setPeriod(next);
    setDomain("AI");
  }

  return (
    <div className="digest-page">
      <header className="page-head compact single">
        <div>
          <h1>简报</h1>
        </div>
      </header>

      <div className="digest-controls">
        <div className="page-tabs" role="tablist" aria-label="简报刊期">
          {PERIODS.map((p) => (
            <button
              key={p.key}
              role="tab"
              aria-selected={period === p.key}
              className={period === p.key ? "on" : ""}
              onClick={() => changePeriod(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="digest-date-nav">
          <button
            type="button"
            onClick={() => setDate(shiftDate(date, period === "weekly" ? -7 : -1))}
            aria-label="上一期"
          >
            ‹
          </button>
          <input
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              setDomain("AI");
            }}
            aria-label="简报日期"
          />
          <button
            type="button"
            onClick={() => setDate(shiftDate(date, period === "weekly" ? 7 : 1))}
            aria-label="下一期"
          >
            ›
          </button>
          <button type="button" onClick={() => setDate(localToday())}>
            今天
          </button>
        </div>
        {ready && (
          <div className="digest-meta-line">
            <span>{ready.range_label}</span>
            <span>
              {fmtCount(ready.story_count)} 条精选，{fmtCount(ready.eligible_count)} 条候选
            </span>
          </div>
        )}
      </div>

      {sections.length > 0 && (
        <div className="digest-topic-tabs" role="tablist" aria-label="简报领域">
          {sections.map((section) => {
            const label = sectionDomain(section);
            return (
              <button
                key={label}
                type="button"
                role="tab"
                aria-selected={activeDomain === label}
                className={activeDomain === label ? "on" : ""}
                onClick={() => setDomain(label)}
              >
                {label} <em>{fmtCount(section.stories.length)}</em>
              </button>
            );
          })}
        </div>
      )}

      {error && <div className="banner error">{error}</div>}
      {!ready && !error && <Loading label="生成简报" />}
      {ready && sections.length === 0 && (
        <Empty title="这个时间范围还没有可汇总的事件" sub="换一个日期或周期。" />
      )}

      {ready && visibleSections.length > 0 && (
        <div className="digest-sections">
          {visibleSections.map((section) => {
            const label = sectionDomain(section);
            return (
              <section key={label} className="digest-section">
                <div className="digest-section-head">
                  <h2>{label}</h2>
                  <span>{fmtCount(section.stories.length)} 条</span>
                </div>
                <div className="digest-list">
                  {section.stories.map((story) => (
                    <DigestCard key={story.id} story={story} />
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
