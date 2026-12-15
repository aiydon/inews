import { useState } from "react";
import type { DigestData, DigestStory } from "../api";
import { useApi } from "../api";
import { Empty, Link, Loading, StatusBadge } from "../components";

const PERIODS = [
  { key: "daily" as const, label: "每日" },
  { key: "weekly" as const, label: "每周" },
];

function localToday(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function shiftDate(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + days);
  return dt.toISOString().slice(0, 10);
}

function DigestCard({ story }: { story: DigestStory }) {
  return (
    <article className="digest-story">
      <div className="digest-story-top">
        <StatusBadge
          status={story.status as "verified" | "mostly" | "disputed" | "unverified"}
          small
          solo={story.source_count <= 1}
        />
        <span className="digest-meta">
          {story.source_count} 源 · 重要度 {Math.round(story.importance)}
        </span>
      </div>
      {story.external ? (
        <a href={story.url} target="_blank" rel="noreferrer" className="digest-title">
          {story.title}
        </a>
      ) : (
        <Link to={story.url} className="digest-title">
          {story.title}
        </Link>
      )}
      {story.summary && <p className="digest-summary">{story.summary}</p>}
      {story.claims.length > 0 && (
        <ul className="digest-claims">
          {story.claims.slice(0, 2).map((claim, idx) => (
            <li key={idx}>{claim}</li>
          ))}
        </ul>
      )}
      <div className="digest-story-foot">
        <span>{story.source_names.slice(0, 4).join(" · ")}</span>
        {story.external ? (
          <a href={story.url} target="_blank" rel="noreferrer">打开来源</a>
        ) : (
          <Link to={story.url}>查看证据</Link>
        )}
      </div>
    </article>
  );
}

export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">("daily");
  const [date, setDate] = useState(localToday);
  const [topic, setTopic] = useState("AI");
  const { data, error } = useApi<DigestData>(
    `/api/digest?period=${period}&date=${date}`,
    60000,
  );
  const ready = data && data.period === period && data.date === date ? data : null;
  const sections = ready
    ? [...ready.sections].sort((a, b) => Number(b.topic === "AI") - Number(a.topic === "AI"))
    : [];
  const activeTopic = sections.some((s) => s.topic === topic)
    ? topic
    : (sections[0]?.topic ?? "AI");
  const visibleSections = sections.filter((s) => s.topic === activeTopic);

  function changePeriod(next: "daily" | "weekly") {
    setPeriod(next);
    setTopic("AI");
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
              setTopic("AI");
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
            <span>{ready.story_count} 条精选，{ready.eligible_count} 条候选</span>
          </div>
        )}
      </div>

      {sections.length > 0 && (
        <div className="digest-topic-tabs" role="tablist" aria-label="简报分类">
          {sections.map((section) => (
            <button
              key={section.topic}
              type="button"
              className={activeTopic === section.topic ? "on" : ""}
              onClick={() => setTopic(section.topic)}
            >
              {section.topic} <em>{section.stories.length}</em>
            </button>
          ))}
        </div>
      )}

      {error && <div className="banner error">{error}</div>}
      {!ready && !error && <Loading label="生成简报" />}
      {ready && ready.sections.length === 0 && (
        <Empty title="这个时间范围还没有可汇总的事件" sub="换一个日期或周期。" />
      )}

      {ready && visibleSections.length > 0 && (
        <div className="digest-sections">
          {visibleSections.map((section) => (
            <section key={section.topic} className="digest-section">
              <div className="digest-section-head">
                <h2>{section.topic}</h2>
                <span>{section.stories.length} 条</span>
              </div>
              <div className="digest-list">
                {section.stories.map((story) => (
                  <DigestCard key={story.id} story={story} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
