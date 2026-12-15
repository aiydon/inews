import { useState } from "react";
import type { DigestData, DigestStory } from "../api";
import { useApi } from "../api";
import { Empty, Link, Loading, StatusBadge } from "../components";

const PERIODS = [
  { key: "daily" as const, label: "每日", hint: "最近 24 小时" },
  { key: "weekly" as const, label: "每周", hint: "最近 7 天" },
];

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
      <Link to={story.url} className="digest-title">
        {story.title}
      </Link>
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
        <Link to={story.url}>查看证据 →</Link>
      </div>
    </article>
  );
}

export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">("daily");
  const [copied, setCopied] = useState(false);
  const { data, error } = useApi<DigestData>(`/api/digest?period=${period}`, 60000);
  const ready = data?.period === period ? data : null;

  async function copyPrompt() {
    if (!ready) return;
    try {
      await navigator.clipboard.writeText(ready.prompt);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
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
              onClick={() => {
                setPeriod(p.key);
                setCopied(false);
              }}
            >
              {p.label}
            </button>
          ))}
        </div>
        {ready && (
          <div className="digest-meta-line">
            <span>{ready.story_count} 条精选 / {ready.eligible_count} 条候选</span>
            <code>GET {ready.api_url}</code>
          </div>
        )}
      </div>

      {error && <div className="banner error">{error}</div>}
      {!ready && !error && <Loading label="生成简报" />}
      {ready && ready.sections.length === 0 && (
        <Empty title="这个时间范围还没有可汇总的事件" sub="换一个周期或等待下一轮核查。" />
      )}

      {ready && ready.sections.length > 0 && (
        <>
          <div className="digest-sections">
            {ready.sections.map((section) => (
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

          <section className="digest-agent">
            <div className="digest-agent-head">
              <div>
                <span className="mono k">Agent 视频脚本</span>
                <h2>提示词与接口</h2>
              </div>
              <div className="digest-agent-actions">
                <a href={ready.prompt_url} target="_blank" rel="noreferrer">
                  打开提示词
                </a>
                <button type="button" onClick={copyPrompt}>
                  {copied ? "已复制" : "复制提示词"}
                </button>
              </div>
            </div>
            <p className="digest-agent-note">
              把这个接口返回的 JSON 和提示词交给 agent，即可生成每日 / 每周新闻视频脚本。
            </p>
            <pre className="digest-prompt">{ready.prompt}</pre>
          </section>
        </>
      )}
    </div>
  );
}
