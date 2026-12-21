import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { DigestData, DigestSection, DigestStory } from "../api";
import { useApi } from "../api";
import {
  Empty,
  ErrorState,
  Link,
  Loading,
  StatusBadge,
  VerificationKind,
} from "../components";
import MediaCarousel, { summarizeMedia } from "../components/MediaCarousel";
import {
  beijingDateKey,
  defaultDigestDate,
  fmtFullDate,
  formatIssueDate,
  formatSourceSummary,
  isTodayBeijing,
  shiftIsoDate,
  statusLabel,
  timeAgo,
} from "../ui";

const RESEARCH_DOMAIN = "研究进展";
const RESEARCH_STATUSES = [
  { key: "all", label: "全部" },
  { key: "verified", label: "已核实" },
  { key: "mostly", label: "基本可信" },
  { key: "disputed", label: "存在冲突" },
  { key: "unverified", label: "证据不足" },
];
const RESEARCH_TYPES = [
  { key: "all", label: "全部" },
  { key: "paper", label: "论文" },
  { key: "project", label: "项目" },
  { key: "model", label: "模型" },
];

const PERIODS = [
  { key: "daily" as const, label: "每日" },
  { key: "weekly" as const, label: "每周" },
];

type ReadingMode = "full" | "compact";

function validDate(value: string | null): string | null {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

function initialPeriod(): "daily" | "weekly" {
  return new URLSearchParams(window.location.search).get("period") === "weekly" ? "weekly" : "daily";
}

function initialPeriodForDate(): "daily" | "weekly" {
  return initialPeriod();
}

function initialDate(period: "daily" | "weekly"): string {
  return validDate(new URLSearchParams(window.location.search).get("date")) || defaultDigestDate(period);
}

function initialDomain(): string {
  return new URLSearchParams(window.location.search).get("domain") || "AI";
}

function initialMode(): ReadingMode {
  return new URLSearchParams(window.location.search).get("view") === "compact" ? "compact" : "full";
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
      byDomain.set(domain, { ...section, domain, topic: domain, stories: [...stories] });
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
  lines.push(`- 规模：${data.story_count} 条事件，${data.eligible_count} 条候选，${sections.length} 个领域`);
  lines.push(`- 链接：${shareUrl}`);
  for (const section of sections) {
    lines.push("", `## ${sectionDomain(section)}（${section.stories.length} 条）`);
    section.stories.forEach((story, index) => {
      const title = story.title || "未命名事件";
      const link = absoluteUrl(story.url || story.primary_url || "");
      lines.push("", `### ${index + 1}. ${title}`);
      const meta = [
        `状态：${statusLabel(story.status)}`,
        story.verification_kind ? `核实方式：${story.verification_kind === "official_self_report" ? "官方自述" : story.verification_kind === "independent_verification" ? "独立验证" : story.verification_kind}` : "",
        `报道渠道：${fmtCount(story.source_count)}`,
      ].filter(Boolean);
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
    // fall through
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
  const images = mediaCount - videoCount;
  const sourceNames = story.source_names ?? [];
  const claims = (story.claims ?? []).filter(Boolean);
  const sourceCount = Math.max(story.source_count ?? 0, sourceNames.length);
  const url = story.url || story.primary_url || "";
  const external = story.external ?? /^https?:\/\//.test(url);
  const title = story.title || "未命名事件";
  const visibleClaims = compact ? [] : claims.slice(0, 3);
  const hiddenClaims = compact ? 0 : Math.max(0, claims.length - visibleClaims.length);
  const dateText = timeAgo(story.published_at);
  const sourceLabel = formatSourceSummary(story.publisher_names, sourceNames, sourceCount);

  return (
    <article className={`digest-item${compact ? " is-compact" : ""}`}>
      <div className="digest-rank" aria-label={`第 ${rank} 条`}>
        {String(rank).padStart(2, "0")}
      </div>
      <div className="digest-item-body">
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
          <div className="digest-evidence">
            <span className="digest-evidence-label">关键事实</span>
            <ul className="digest-claims">
              {visibleClaims.map((claim, idx) => (
                <li key={idx}>{claim}</li>
              ))}
            </ul>
            {hiddenClaims > 0 && (
              <details className="digest-more-claims">
                <summary>另有 {hiddenClaims} 条关键事实</summary>
                <ul className="digest-claims">
                  {claims.slice(3).map((claim, idx) => (
                    <li key={idx}>{claim}</li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}

        {!compact && media.length > 0 && (
          <details className="digest-media">
            <summary>
              图片与视频
              <span>
                {images > 0 ? `${images} 张图片` : ""}
                {images > 0 && videoCount > 0 ? " · " : ""}
                {videoCount > 0 ? `${videoCount} 个视频` : ""}
              </span>
            </summary>
            <MediaCarousel media={media} compact />
          </details>
        )}

        <div className="digest-item-foot">
          <span className="digest-sources">{sourceLabel}</span>
          {url && (
            <span className="digest-links">
              {external ? (
                <a href={url} target="_blank" rel="noreferrer">
                  打开来源 ↗
                </a>
              ) : (
                <Link to={url}>查看证据与原文 →</Link>
              )}
            </span>
          )}
          <div className="news-meta digest-item-meta">
            <StatusBadge status={story.status || "unverified"} small />
            <VerificationKind kind={story.verification_kind} />
            {story.category && <span className="news-category">{story.category}</span>}
            <time title={fmtFullDate(story.published_at)}>{dateText}</time>
          </div>
        </div>
      </div>
    </article>
  );
});
export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">(initialPeriodForDate);
  const [date, setDate] = useState(() => initialDate(initialPeriodForDate()));
  const [domain, setDomain] = useState(initialDomain);
  const [mode, setMode] = useState<ReadingMode>(initialMode);
  const [copyMsg, setCopyMsg] = useState("");
  const [researchStatus, setResearchStatus] = useState("all");
  const [researchType, setResearchType] = useState("all");
  const [researchQuery, setResearchQuery] = useState("");
  const [researchLimit, setResearchLimit] = useState(30);
  const menuRef = useRef<HTMLDetailsElement>(null);
  const { data, error, reload } = useApi<DigestData>(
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
    if (compact) params.set("view", "compact");
    return `${window.location.origin}${window.location.pathname}?${params.toString()}`;
  }, [period, date, activeDomain, compact]);
  const isToday = isTodayBeijing(date);
  const isDefaultDate = date === defaultDigestDate(period);

  useEffect(() => {
    setResearchStatus("all");
    setResearchType("all");
    setResearchQuery("");
    setResearchLimit(30);
  }, [period, date]);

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
    const timer = window.setTimeout(() => setCopyMsg(""), 2400);
    return () => window.clearTimeout(timer);
  }, [copyMsg]);

  useEffect(() => {
    const closeOutside = (event: MouseEvent) => {
      const menu = menuRef.current;
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false;
    };
    const closeEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && menuRef.current?.open) {
        menuRef.current.open = false;
        menuRef.current.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("mousedown", closeOutside);
    document.addEventListener("keydown", closeEscape);
    return () => {
      document.removeEventListener("mousedown", closeOutside);
      document.removeEventListener("keydown", closeEscape);
    };
  }, []);

  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname !== "/digest") return;
      const params = new URLSearchParams(window.location.search);
      const nextPeriod = params.get("period") === "weekly" ? "weekly" : "daily";
      setPeriod(nextPeriod);
      setDate(validDate(params.get("date")) || defaultDigestDate(nextPeriod));
      setDomain(params.get("domain") || "AI");
      setMode(params.get("view") === "compact" ? "compact" : "full");
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  function switchPeriod(next: "daily" | "weekly") {
    setPeriod(next);
    setDate(defaultDigestDate(next));
    setDomain("AI");
  }

  async function copyMarkdown() {
    if (!ready) return;
    const markdown = buildDigestMarkdown(ready, sections, shareLink);
    const ok = await copyToClipboard(markdown);
    setCopyMsg(ok ? "已复制全部领域 Markdown" : "复制失败，请检查浏览器权限");
  }

  async function copyLink() {
    if (!ready) return;
    const ok = await copyToClipboard(shareLink);
    setCopyMsg(ok ? "已复制当前链接" : "复制失败，请检查浏览器权限");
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
    setCopyMsg(ok ? "已复制当前链接" : "分享失败，请检查浏览器权限");
  }

  return (
    <div className="digest-page">
      <header className="digest-masthead">
        <div>
          <h1>{period === "weekly" ? "每周简报" : "每日简报"}</h1>
        </div>
        <div className="segmented" role="tablist" aria-label="简报刊期">
          {PERIODS.map((p) => (
            <button
              key={p.key}
              type="button"
              role="tab"
              aria-selected={period === p.key}
              className={period === p.key ? "is-active" : ""}
              onClick={() => switchPeriod(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
      </header>

      <div className="issue-bar">
        <div className="issue-date">
          <h2>{formatIssueDate(date)}</h2>
          <span className="issue-meta">
            {period === "daily" ? "Asia/Shanghai 自然日" : "Asia/Shanghai 自然周"}
            {isToday && period === "daily" && " · 今日简报，持续更新"}
            {!isDefaultDate && " · 历史刊期"}
          </span>
        </div>
        <div className="issue-controls">
          <button
            type="button"
            className="btn-quiet issue-prev"
            aria-label="上一期"
            onClick={() => setDate(shiftIsoDate(date, -step))}
          >
            ‹ <span className="btn-label">上一期</span>
          </button>
          <label className="date-field">
            <span className="sr-only">选择简报日期（YYYY-MM-DD）</span>
            <input
              type="text"
              inputMode="numeric"
              value={date}
              maxLength={10}
              placeholder="YYYY-MM-DD"
              aria-label="选择简报日期，格式为年-月-日"
              onChange={(e) => {
                const value = e.target.value.trim();
                if (validDate(value)) setDate(value);
              }}
              onBlur={(e) => {
                if (!validDate(e.target.value.trim())) e.target.value = date;
              }}
            />
          </label>
          <button
            type="button"
            className="btn-quiet issue-next"
            aria-label="下一期"
            disabled={date >= beijingDateKey()}
            onClick={() => setDate(shiftIsoDate(date, step))}
          >
            <span className="btn-label">下一期</span> ›
          </button>
          {!isDefaultDate && (
            <button
              type="button"
              className="btn-quiet"
              onClick={() => setDate(defaultDigestDate(period))}
            >
              最新一期
            </button>
          )}
        </div>
      </div>

      <div className="digest-subbar">
        {ready ? (
          <p className="digest-summary-line">
            {fmtCount(ready.story_count)} 条事件 · {sections.length} 个领域 · 北京时间自然日
          </p>
        ) : (
          <span className="digest-summary-line">正在整理简报</span>
        )}
        <div className="digest-toolbar-right">
          <div className="segmented segmented-sm" role="group" aria-label="阅读模式">
            <button
              type="button"
              className={mode === "full" ? "is-active" : ""}
              aria-pressed={mode === "full"}
              onClick={() => setMode("full")}
            >
              完整
            </button>
            <button
              type="button"
              className={mode === "compact" ? "is-active" : ""}
              aria-pressed={mode === "compact"}
              onClick={() => setMode("compact")}
            >
              精简
            </button>
          </div>
          <details className="action-menu" ref={menuRef}>
            <summary>分享与导出</summary>
            <div className="action-menu-panel">
              <button type="button" onClick={shareDigest} disabled={!ready}>
                分享当前简报
              </button>
              <button type="button" onClick={copyMarkdown} disabled={!ready}>
                复制全部领域 Markdown
              </button>
              <button type="button" onClick={copyLink} disabled={!ready}>
                复制当前链接
              </button>
            </div>
          </details>
          {copyMsg && (
            <span className="copy-feedback" role="status">
              {copyMsg}
            </span>
          )}
        </div>
      </div>

      {sections.length > 0 && (
        <div className="topic-tabs digest-topic-tabs" role="tablist" aria-label="简报领域">
          {sections.map((section) => {
            const label = sectionDomain(section);
            return (
              <button
                key={label}
                type="button"
                role="tab"
                aria-selected={activeDomain === label}
                className={activeDomain === label ? "is-active" : ""}
                onClick={() => setDomain(label)}
              >
                {label}
                <span>{fmtCount(section.stories.length)}</span>
              </button>
            );
          })}
        </div>
      )}

      {error && (
        <ErrorState title="暂时无法生成简报" message="请稍后重试。" onRetry={reload} />
      )}
      {!ready && !error && <Loading label="正在生成简报" />}
      {ready && sections.length === 0 && (
        <Empty title="这个时间范围还没有可汇总的事件" sub="换一个日期或周期查看。" />
      )}

      {ready && visibleSections.length > 0 && (
        <div className="digest-sections">
          {visibleSections.map((section) => {
            const label = sectionDomain(section);
            const isResearch = label === RESEARCH_DOMAIN;
            const allStories = section.stories;
            const statusCounts = new Map<string, number>();
            const typeCounts = new Map<string, number>();
            for (const story of allStories) {
              statusCounts.set(story.status, (statusCounts.get(story.status) ?? 0) + 1);
              for (const kind of story.research_types ?? []) {
                typeCounts.set(kind, (typeCounts.get(kind) ?? 0) + 1);
              }
            }
            const q = researchQuery.trim().toLowerCase();
            const filtered = isResearch
              ? allStories.filter((story) => {
                  if (researchStatus !== "all" && story.status !== researchStatus) return false;
                  if (
                    researchType !== "all" &&
                    !(story.research_types ?? []).includes(researchType)
                  ) {
                    return false;
                  }
                  if (q && !`${story.title || ""} ${story.summary || ""}`.toLowerCase().includes(q)) {
                    return false;
                  }
                  return true;
                })
              : allStories;
            const displayed = isResearch ? filtered.slice(0, researchLimit) : allStories;
            const researchFiltersActive =
              researchStatus !== "all" || researchType !== "all" || Boolean(researchQuery.trim());
            return (
              <section key={label} className="digest-section">
                {isResearch && (
                  <div className="research-filters" role="group" aria-label="研究进展筛选">
                    <div className="research-filter-top">
                      <label className="research-search">
                        <span className="sr-only">筛选研究进展</span>
                        <input
                          type="search"
                          value={researchQuery}
                          placeholder="按标题或摘要筛选"
                          onChange={(event) => {
                            setResearchQuery(event.target.value);
                            setResearchLimit(30);
                          }}
                        />
                      </label>
                      <span className="research-filter-count">
                        显示 {fmtCount(displayed.length)} / {fmtCount(filtered.length)} 条，共{" "}
                        {fmtCount(allStories.length)} 条
                      </span>
                      {researchFiltersActive && (
                        <button
                          type="button"
                          className="btn-quiet research-clear"
                          onClick={() => {
                            setResearchStatus("all");
                            setResearchType("all");
                            setResearchQuery("");
                            setResearchLimit(30);
                          }}
                        >
                          清除筛选
                        </button>
                      )}
                    </div>
                    <div className="research-filter-chips">
                      <span className="research-filter-label">状态</span>
                      {RESEARCH_STATUSES.map((item) => (
                        <button
                          key={item.key}
                          type="button"
                          className={researchStatus === item.key ? "is-active" : ""}
                          aria-pressed={researchStatus === item.key}
                          onClick={() => {
                            setResearchStatus(item.key);
                            setResearchLimit(30);
                          }}
                        >
                          {item.label}
                          <em>
                            {item.key === "all"
                              ? allStories.length
                              : statusCounts.get(item.key) ?? 0}
                          </em>
                        </button>
                      ))}
                      <span className="research-filter-label">类型</span>
                      {RESEARCH_TYPES.map((item) => (
                        <button
                          key={item.key}
                          type="button"
                          className={researchType === item.key ? "is-active" : ""}
                          aria-pressed={researchType === item.key}
                          onClick={() => {
                            setResearchType(item.key);
                            setResearchLimit(30);
                          }}
                        >
                          {item.label}
                          <em>
                            {item.key === "all"
                              ? allStories.length
                              : typeCounts.get(item.key) ?? 0}
                          </em>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                <div className="digest-list">
                  {displayed.map((story, index) => (
                    <DigestCard
                      key={story.id}
                      story={story}
                      rank={index + 1}
                      compact={isResearch ? true : compact}
                    />
                  ))}
                </div>
                {isResearch && filtered.length === 0 && (
                  <Empty
                    title="没有符合当前筛选的研究进展"
                    sub="尝试切换状态、类型或清除筛选。"
                  />
                )}
                {isResearch && displayed.length < filtered.length && (
                  <button
                    type="button"
                    className="btn-quiet research-more"
                    onClick={() => setResearchLimit((n) => n + 30)}
                  >
                    加载更多（剩余 {fmtCount(filtered.length - displayed.length)} 条）
                  </button>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
