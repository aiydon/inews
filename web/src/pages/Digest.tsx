import { memo, useEffect, useMemo, useState } from "react";
import type { DigestData, DigestSection, DigestStory } from "../api";
import { useApi } from "../api";
import { Empty, Link, Loading, STATUS_LABEL, StatusBadge } from "../components";
import MediaCarousel, { summarizeMedia } from "../components/MediaCarousel";

const PERIODS = [
  { key: "daily" as const, label: "每日" },
  { key: "weekly" as const, label: "每周" },
];

type ReadingMode = "full" | "compact";

function localToday(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function validDate(value: string | null): string | null {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

function initialPeriod(): "daily" | "weekly" {
  return new URLSearchParams(window.location.search).get("period") === "weekly" ? "weekly" : "daily";
}

function initialDate(): string {
  return validDate(new URLSearchParams(window.location.search).get("date")) || localToday();
}

function initialDomain(): string {
  return new URLSearchParams(window.location.search).get("domain") || "AI";
}

function initialMode(): ReadingMode {
  return new URLSearchParams(window.location.search).get("view") === "compact" ? "compact" : "full";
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

function fmtMetric(value: number | null | undefined, digits = 1): string | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return value.toFixed(digits);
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

function absoluteUrl(url: string): string {
  if (!url) return "";
  if (/^https?:\/\//i.test(url)) return url;
  if (url.startsWith("/")) return `${window.location.origin}${url}`;
  return url;
}

function buildDigestMarkdown(
  data: DigestData,
  sections: DigestSection[],
  shareUrl: string,
): string {
  const lines: string[] = [];
  const periodLabel = data.period === "weekly" ? "每周" : "每日";
  lines.push(`# inews 简报 · ${data.range_label || data.label || data.date}`);
  lines.push("");
  lines.push(`- 周期：${periodLabel}（${data.date}）`);
  lines.push(`- 时间范围：${data.start_date || data.start} 至 ${data.end_date || data.end}`);
  lines.push(
    `- 规模：${data.story_count} 条精选，${data.eligible_count} 条候选，${sections.length} 个领域`,
  );
  lines.push(`- 链接：${shareUrl}`);
  for (const section of sections) {
    lines.push("", `## ${sectionDomain(section)}（${section.stories.length} 条）`);
    section.stories.forEach((story, index) => {
      const title = story.title || "未命名事件";
      const link = absoluteUrl(story.url || story.primary_url || "");
      lines.push("", `### ${index + 1}. ${title}`);
      const meta = [
        `状态：${STATUS_LABEL[story.status] || story.status || "未核实"}`,
        `重要度：${Math.round(story.importance ?? 0)}`,
      ];
      const rankScore = fmtMetric(story.rank_score, 1);
      const sourceWeight = fmtMetric(story.primary_source_weight, 2);
      if (rankScore !== null) meta.push(`排序分：${rankScore}`);
      if (sourceWeight !== null) meta.push(`来源权重：${sourceWeight}`);
      if (typeof story.confidence === "number" && Number.isFinite(story.confidence)) {
        meta.push(`可信度：${Math.round(story.confidence)}`);
      }
      meta.push(`来源：${fmtCount(story.source_count)}`);
      lines.push(`- ${meta.join(" · ")}`);
      if (story.source_names?.length) lines.push(`- 信源：${story.source_names.join("、")}`);
      if (story.summary) lines.push("", story.summary);
      const claims = (story.claims ?? []).filter(Boolean);
      if (claims.length > 0) {
        lines.push("", "**核心依据**");
        claims.forEach((claim) => lines.push(`- ${claim}`));
      }
      if (link) lines.push("", `[查看详情](${link})`);
    });
  }
  return lines.join("\n");
}

async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the legacy copy path
  }
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

const DigestCard = memo(function DigestCard({
  story,
  rank,
  compact,
}: {
  story: DigestStory;
  rank: number;
  compact: boolean;
}) {
  const mediaSummary = useMemo(() => summarizeMedia(story.media), [story.media]);
  const { items: media, total: mediaCount, videos: videoCount } = mediaSummary;
  const sourceNames = story.source_names ?? [];
  const claims = (story.claims ?? []).filter(Boolean);
  const sourceCount = story.source_count ?? 0;
  const url = story.url || story.primary_url || "";
  const external = story.external ?? /^https?:\/\//.test(url);
  const title = story.title || "未命名事件";
  const showMedia = !compact && media.length > 0;
  const rankScore = fmtMetric(story.rank_score, 1);
  const sourceWeight = fmtMetric(story.primary_source_weight, 2);
  const showConfidence =
    story.status !== "hot" &&
    typeof story.confidence === "number" &&
    Number.isFinite(story.confidence);
  const visibleClaims = compact ? [] : claims.slice(0, 6);
  return (
    <article
      className={`digest-story${showMedia ? " has-media" : ""}${compact ? " is-compact" : ""}`}
    >
      {showMedia && (
        <div className="digest-story-media">
          <MediaCarousel media={media} />
        </div>
      )}
      <div className="digest-story-content">
        <div className="digest-story-top">
          <span className="digest-rank">#{rank}</span>
          <StatusBadge
            status={story.status || "unverified"}
            small
            solo={sourceCount <= 1}
          />
          <span className="digest-meta">
            {fmtCount(sourceCount)} 源 · 重要度 <b>{Math.round(story.importance ?? 0)}</b>
            {rankScore !== null && (
              <> · 排序分 <b>{rankScore}</b></>
            )}
            {sourceWeight !== null && (
              <> · 来源权重 <b>{sourceWeight}</b></>
            )}
            {showConfidence && (
              <> · 可信度 <b>{Math.round(story.confidence)}</b></>
            )}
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
        {visibleClaims.length > 0 && (
          <ul className="digest-claims">
            {visibleClaims.map((claim, idx) => (
              <li key={idx}>{claim}</li>
            ))}
            {claims.length > visibleClaims.length && (
              <li>另有 {claims.length - visibleClaims.length} 条依据</li>
            )}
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
});

export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">(initialPeriod);
  const [date, setDate] = useState(initialDate);
  const [domain, setDomain] = useState(initialDomain);
  const [mode, setMode] = useState<ReadingMode>(initialMode);
  const [copyMsg, setCopyMsg] = useState("");
  const { data, error } = useApi<DigestData>(
    `/api/digest?period=${period}&date=${date}`,
    60000,
  );
  const ready = data && data.period === period && data.date === date ? data : null;
  const sections = useMemo(() => (ready ? groupSections(ready) : []), [ready]);
  const activeDomain = useMemo(() => {
    if (sections.some((section) => sectionDomain(section) === domain)) return domain;
    return sections[0] ? sectionDomain(sections[0]) : domain || "AI";
  }, [sections, domain]);
  const visibleSections = useMemo(
    () => sections.filter((section) => sectionDomain(section) === activeDomain),
    [sections, activeDomain],
  );
  const compact = mode === "compact";
  const step = period === "weekly" ? 7 : 1;
  const shareLink = useMemo(() => {
    const params = new URLSearchParams();
    params.set("period", period);
    params.set("date", date);
    if (activeDomain) params.set("domain", activeDomain);
    return `${window.location.origin}${window.location.pathname}?${params.toString()}`;
  }, [period, date, activeDomain]);

  useEffect(() => {
    const params = new URLSearchParams();
    params.set("period", period);
    params.set("date", date);
    if (domain) params.set("domain", domain);
    if (compact) params.set("view", "compact");
    const nextUrl = `${window.location.pathname}?${params.toString()}${window.location.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [period, date, domain, compact]);

  useEffect(() => {
    if (!copyMsg) return;
    const timer = window.setTimeout(() => setCopyMsg(""), 2200);
    return () => window.clearTimeout(timer);
  }, [copyMsg]);

  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname !== "/digest") return;
      const params = new URLSearchParams(window.location.search);
      setPeriod(params.get("period") === "weekly" ? "weekly" : "daily");
      setDate(validDate(params.get("date")) || localToday());
      setDomain(params.get("domain") || "AI");
      setMode(params.get("view") === "compact" ? "compact" : "full");
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  async function copyMarkdown() {
    if (!ready) return;
    const markdown = buildDigestMarkdown(ready, sections, shareLink);
    const ok = await copyToClipboard(markdown);
    setCopyMsg(ok ? "已复制 Markdown" : "复制失败");
  }

  async function copyLink() {
    if (!ready) return;
    const ok = await copyToClipboard(shareLink);
    setCopyMsg(ok ? "已复制链接" : "复制失败");
  }

  async function shareDigest() {
    if (!ready) return;
    const title = `inews 简报 · ${ready.range_label || ready.date}`;
    const nav = navigator as Navigator & {
      share?: (payload: { title: string; text: string; url: string }) => Promise<void>;
    };
    if (typeof nav.share === "function") {
      try {
        await nav.share({ title, text: ready.label || ready.range_label, url: shareLink });
        return;
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") return;
      }
    }
    const ok = await copyToClipboard(shareLink);
    setCopyMsg(ok ? "已复制链接" : "分享失败");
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
              onClick={() => setPeriod(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="digest-date-nav">
          <button
            type="button"
            onClick={() => setDate(shiftDate(date, -step))}
            aria-label="上一期"
          >
            ‹ 上一期
          </button>
          <input
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value || date)}
            aria-label="简报日期"
          />
          <button
            type="button"
            onClick={() => setDate(shiftDate(date, step))}
            aria-label="下一期"
          >
            下一期 ›
          </button>
          <button type="button" onClick={() => setDate(localToday())}>
            今天
          </button>
        </div>
        {ready && (
          <div className="digest-meta-line">
            <span>{ready.range_label}</span>
            <span>
              {fmtCount(ready.story_count)} 条精选 · {fmtCount(ready.eligible_count)} 条候选 ·{" "}
              {sections.length} 个领域
            </span>
          </div>
        )}
      </div>

      <div className="digest-toolbar">
        <div className="digest-view-toggle" role="group" aria-label="阅读模式">
          <button
            type="button"
            className={mode === "full" ? "on" : ""}
            aria-pressed={mode === "full"}
            onClick={() => setMode("full")}
          >
            完整
          </button>
          <button
            type="button"
            className={mode === "compact" ? "on" : ""}
            aria-pressed={mode === "compact"}
            onClick={() => setMode("compact")}
          >
            紧凑
          </button>
        </div>
        <div className="digest-share-actions">
          <button type="button" className="btn-ghost" onClick={shareDigest} disabled={!ready}>
            分享
          </button>
          <button type="button" className="btn-ghost" onClick={copyMarkdown} disabled={!ready}>
            复制 Markdown
          </button>
          <button type="button" className="btn-ghost" onClick={copyLink} disabled={!ready}>
            复制链接
          </button>
          {copyMsg && <span className="digest-copy-msg" role="status">{copyMsg}</span>}
        </div>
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
                  <span>
                    {fmtCount(section.stories.length)} 条 · 合计重要度{" "}
                    {Math.round(section.importance ?? 0)}
                  </span>
                </div>
                <div className="digest-list">
                  {section.stories.map((story, index) => (
                    <DigestCard
                      key={story.id}
                      story={story}
                      rank={index + 1}
                      compact={compact}
                    />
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
