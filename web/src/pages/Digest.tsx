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
  digestRangeLabel,
  fmtFullDate,
  formatIssueDate,
  formatSourceSummary,
  isValidIsoDate,
  isTodayBeijing,
  shiftIsoDate,
  statusLabel,
  timeAgo,
  verificationKindLabel,
} from "../ui";

const RESEARCH_DOMAIN = "研究进展";
const HOT_DOMAIN = "热榜";
const DIGEST_SECTION_ORDER = ["AI", "科技", "财经", "政治", "社会", "文化", RESEARCH_DOMAIN, HOT_DOMAIN];
const RESEARCH_TYPE_LABEL: Record<string, string> = {
  paper: "论文",
  project: "项目",
  model: "模型",
};

const PERIODS = [
  { key: "daily" as const, label: "每日" },
  { key: "weekly" as const, label: "每周" },
];

type ReadingMode = "full" | "compact";
type SectionKind = "topic" | "research" | "hot";

function validDate(value: string | null): string | null {
  return isValidIsoDate(value) ? value : null;
}

function initialPeriod(): "daily" | "weekly" {
  return new URLSearchParams(window.location.search).get("period") === "weekly" ? "weekly" : "daily";
}

function initialPeriodForDate(): "daily" | "weekly" {
  return initialPeriod();
}

function initialDate(period: "daily" | "weekly"): string {
  const fromUrl = validDate(new URLSearchParams(window.location.search).get("date"));
  if (fromUrl && fromUrl <= beijingDateKey()) return fromUrl;
  return defaultDigestDate(period);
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

function sectionKindOf(section: Pick<DigestSection, "kind" | "domain" | "topic">): SectionKind {
  const label = sectionDomain(section);
  if (section.kind === "hot" || label === HOT_DOMAIN) return "hot";
  if (section.kind === "research" || label === RESEARCH_DOMAIN) return "research";
  return "topic";
}

function fmtCount(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString("zh-CN");
}

function groupSections(data: DigestData): DigestSection[] {
  const byDomain = new Map<string, DigestSection>();
  for (const section of data.sections ?? []) {
    const domain = sectionDomain(section);
    const kind = sectionKindOf(section);
    const stories = section.stories ?? [];
    const existing = byDomain.get(domain);
    if (existing) {
      existing.stories.push(...stories);
      existing.importance = Math.max(existing.importance ?? 0, section.importance ?? 0);
      if (existing.kind !== kind && kind !== "topic") existing.kind = kind;
    } else {
      byDomain.set(domain, { ...section, domain, topic: domain, kind, stories: [...stories] });
    }
  }
  const order = (label: string) => {
    const index = DIGEST_SECTION_ORDER.indexOf(label);
    return index === -1 ? DIGEST_SECTION_ORDER.length : index;
  };
  return [...byDomain.values()].sort(
    (a, b) =>
      order(sectionDomain(a)) - order(sectionDomain(b)) ||
      sectionDomain(a).localeCompare(sectionDomain(b), "zh-CN"),
  );
}

type DigestCounts = {
  total: number;
  editorial: number;
  research: number;
  hot: number;
  candidateRows: number | null;
};

function digestCounts(data: DigestData): DigestCounts {
  let editorial = 0;
  let research = 0;
  let hot = 0;
  for (const section of data.sections ?? []) {
    const count = section.stories?.length ?? 0;
    const kind = sectionKindOf(section);
    if (kind === "hot") hot += count;
    else if (kind === "research") research += count;
    else editorial += count;
  }
  const apiEditorial = data.editorial_count ?? data.eligible_count;
  const finalEditorial = apiEditorial ?? editorial;
  const finalResearch = data.research_count ?? research;
  const finalHot = data.hot_count ?? hot;
  const total = data.story_count ?? finalEditorial + finalResearch + finalHot;
  return {
    total,
    editorial: finalEditorial,
    research: finalResearch,
    hot: finalHot,
    candidateRows: typeof data.candidate_row_count === "number" ? data.candidate_row_count : null,
  };
}

function digestSummaryText(data: DigestData, sectionCount: number): string {
  const counts = digestCounts(data);
  const parts = [`共 ${fmtCount(counts.total)} 条`];
  if (counts.editorial > 0) parts.push(`新闻 ${fmtCount(counts.editorial)}`);
  if (counts.research > 0) parts.push(`研究进展 ${fmtCount(counts.research)}`);
  if (counts.hot > 0) parts.push(`热榜 ${fmtCount(counts.hot)}`);
  parts.push(`${fmtCount(sectionCount)} 个领域`);
  if (data.period === "weekly") {
    const range = digestRangeLabel(data.period, data.date, data.range_label, data.start_date, data.end_date);
    parts.push(`${range}（北京时间，近 7 天）`);
  } else {
    parts.push("北京时间自然日");
  }
  return parts.join(" · ");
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
  const counts = digestCounts(data);
  const rangeLabel = digestRangeLabel(data.period, data.date, data.range_label, data.start_date, data.end_date);
  const startDate = data.start_date || data.start?.slice(0, 10) || data.date;
  const endDate = data.end_date || data.end?.slice(0, 10) || data.date;
  const canonicalLink = absoluteUrl(shareUrl);
  const periodLabel = data.period === "weekly" ? "每周（北京时间近 7 天）" : "每日（北京时间自然日）";
  lines.push(`# inews 简报 · ${rangeLabel}`);
  lines.push("");
  lines.push(`- 周期：${periodLabel}`);
  lines.push(`- 时间范围：${startDate} 至 ${endDate}${data.period === "weekly" ? "（含首尾，共 7 天）" : ""}`);
  lines.push(
    `- 规模：共 ${fmtCount(counts.total)} 条（普通新闻 ${fmtCount(counts.editorial)} · 研究进展 ${fmtCount(counts.research)} · 热榜 ${fmtCount(counts.hot)}），${fmtCount(sections.length)} 个领域`,
  );
  if (counts.candidateRows !== null) {
    lines.push(`- 候选池：${fmtCount(counts.candidateRows)} 行`);
  }
  lines.push(`- 链接：${canonicalLink}`);
  for (const section of sections) {
    const kind = sectionKindOf(section);
    lines.push("", `## ${sectionDomain(section)}（${section.stories.length} 条）`);
    if (kind === "hot") {
      lines.push("", "> 热榜为抓取时点快照，仅表示榜单热度，不代表事件已经独立核实。");
    }
    section.stories.forEach((story, index) => {
      const title = story.title || "未命名事件";
      const link = absoluteUrl(story.url || story.primary_url || "");
      lines.push("", `### ${index + 1}. ${title}`);
      const meta: string[] = [];
      if (kind === "hot") {
        const captured = story.captured_at || story.last_seen || "";
        const platform = story.platform_name || story.source_names?.filter(Boolean).join("、");
        if (platform) meta.push(`平台：${platform}`);
        if (typeof story.rank === "number") meta.push(`第 ${story.rank} 位`);
        if (captured) meta.push(`热榜快照：${fmtFullDate(captured)}`);
      } else if (kind === "research") {
        meta.push(
          `状态：${
            story.status === "unverified"
              ? "来源收录（尚未完成声明级独立核查）"
              : statusLabel(story.status)
          }`,
        );
        const verification = verificationKindLabel(story.verification_kind);
        if (verification) meta.push(`核实方式：${verification}`);
        if (story.research_types?.length) {
          meta.push(
            `研究类型：${story.research_types
              .map((kindName) => RESEARCH_TYPE_LABEL[kindName] || kindName)
              .join("、")}`,
          );
        }
        if (typeof story.research_signal === "number") meta.push(`研究信号：${story.research_signal}`);
        if (story.tracked_at) meta.push(`首次收录：${fmtFullDate(story.tracked_at)}`);
      } else {
        meta.push(`状态：${statusLabel(story.status)}`);
        const verification = verificationKindLabel(story.verification_kind);
        if (verification) meta.push(`核实方式：${verification}`);
        meta.push(`报道渠道：${fmtCount(story.source_count)}`);
      }
      if (meta.length) lines.push(`- ${meta.join(" · ")}`);
      if (kind !== "hot" && story.source_names?.length) {
        lines.push(`- 信源：${story.source_names.join("、")}`);
      }
      const mediaCount = story.media_count ?? story.media?.length ?? 0;
      if (kind !== "hot" && mediaCount > 0) {
        const videoCount = story.video_count ?? 0;
        const imageCount = Math.max(0, mediaCount - videoCount);
        const mediaParts = [
          imageCount > 0 ? `${imageCount} 张图片` : "",
          videoCount > 0 ? `${videoCount} 个视频` : "",
        ].filter(Boolean);
        if (mediaParts.length) lines.push(`- 媒体：${mediaParts.join(" · ")}`);
      }
      if (story.summary) lines.push("", story.summary);
      const claims = kind === "hot" ? [] : (story.claims ?? []).filter(Boolean);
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
const ResearchItem = memo(function ResearchItem({
  story,
  compact,
}: {
  story: DigestStory;
  compact: boolean;
}) {
  const title = story.title || "未命名事件";
  const url = story.url || story.primary_url || "";
  const external = story.external ?? /^https?:\/\//.test(url);
  const tracked = story.tracked_at || story.published_at;
  const sourceNames = (story.source_names ?? []).filter(Boolean);
  const sourceCount = Math.max(story.source_count ?? 0, sourceNames.length);
  const sourceLabel = formatSourceSummary(undefined, sourceNames, sourceCount);
  const types = story.research_types ?? [];
  const claims = (story.claims ?? []).filter(Boolean);
  const visibleClaims = compact ? [] : claims.slice(0, 3);
  const hiddenClaims = compact ? 0 : Math.max(0, claims.length - visibleClaims.length);
  const mediaSummary = useMemo(() => summarizeMedia(story.media), [story.media]);
  const { items: media, total: mediaCount, videos: videoCount } = mediaSummary;
  const images = mediaCount - videoCount;
  const researchSignal =
    typeof story.research_signal === "number" && Number.isFinite(story.research_signal)
      ? story.research_signal
      : null;
  return (
    <article className={`research-item${compact ? " is-compact" : ""}`}>
      <div className="research-item-meta">
        {story.status === "unverified" ? (
          <span className="research-status-indexed" title="按研究来源收录，尚未完成声明级独立核查">
            来源收录
          </span>
        ) : (
          <StatusBadge status={story.status || "unverified"} small />
        )}
        <VerificationKind kind={story.verification_kind} />
        {types.map((kind) => (
          <span className="research-type" key={kind}>
            {RESEARCH_TYPE_LABEL[kind] || kind}
          </span>
        ))}
        {researchSignal !== null && (
          <span className="research-signal" title="由来源权重、引用与公开关注信号计算">
            研究信号 {researchSignal}
          </span>
        )}
        {story.category && story.category !== "其他" && (
          <span className="research-category">{story.category}</span>
        )}
        <time title={fmtFullDate(tracked)}>首次收录 {timeAgo(tracked)}</time>
      </div>
      {!url ? (
        <span className="research-title">{title}</span>
      ) : external ? (
        <a className="research-title" href={url} target="_blank" rel="noreferrer">
          {title}
        </a>
      ) : (
        <Link className="research-title" to={url}>
          {title}
        </Link>
      )}
      {story.summary && <p className="research-summary">{story.summary}</p>}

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

      <div className="research-foot">
        <span>{sourceLabel}</span>
        {url && (
          <span className="research-links">
            {external ? (
              <a href={url} target="_blank" rel="noreferrer">打开来源 ↗</a>
            ) : (
              <Link to={url}>查看事件与证据 →</Link>
            )}
          </span>
        )}
      </div>
    </article>
  );
});

const HotItem = memo(function HotItem({
  story,
  rank,
  compact,
}: {
  story: DigestStory;
  rank: number;
  compact: boolean;
}) {
  const title = story.title || "未命名热榜条目";
  const url = story.url || story.primary_url || "";
  const external = story.external ?? /^https?:\/\//.test(url);
  const capturedAt = story.captured_at || story.last_seen || "";
  const platform = story.platform_name || (story.source_names ?? []).filter(Boolean).join("、");
  const snapshotLabel = capturedAt ? `热榜快照：${fmtFullDate(capturedAt)}` : "热榜快照";
  const rankText = typeof story.rank === "number" ? `第 ${story.rank} 位` : "";
  const summary = (story.summary ?? "").trim();
  const summaryIsMeta =
    !!summary &&
    ((!!platform && (summary === `${platform} ${rankText}` || summary === `${platform} 第${story.rank}位`)) ||
      (!platform && !!rankText && summary === rankText));
  return (
    <article className={`hot-item digest-item${compact ? " is-compact" : ""}`}>
      <div className="digest-rank" aria-label={`热榜第 ${rank} 条`}>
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
        {summary && !summaryIsMeta && <p className="digest-summary hot-summary">{summary}</p>}
        <div className="hot-item-meta">
          {platform && <span className="hot-platform">{platform}</span>}
          {rankText && <span className="hot-rank">{rankText}</span>}
          <span
            className="hot-snapshot"
            title={capturedAt ? fmtFullDate(capturedAt) : "仅表示热榜抓取时点"}
          >
            {snapshotLabel}
          </span>
        </div>
        {url && (
          <div className="hot-item-foot">
            {external ? (
              <a href={url} target="_blank" rel="noreferrer">打开榜单原文 ↗</a>
            ) : (
              <Link to={url}>查看详情 →</Link>
            )}
          </div>
        )}
      </div>
    </article>
  );
});

export default function Digest() {
  const [period, setPeriod] = useState<"daily" | "weekly">(initialPeriodForDate);
  const [date, setDate] = useState(() => initialDate(initialPeriodForDate()));
  const [dateDraft, setDateDraft] = useState(() => initialDate(initialPeriodForDate()));
  const [dateError, setDateError] = useState("");
  const [domain, setDomain] = useState(initialDomain);
  const [mode, setMode] = useState<ReadingMode>(initialMode);
  const [copyMsg, setCopyMsg] = useState("");
  const [urlSync, setUrlSync] = useState(0);
  const menuRef = useRef<HTMLDetailsElement>(null);
  const { data, error, errorDetail, reload } = useApi<DigestData>(
    `/api/digest?period=${period}&date=${date}`,
    60000,
  );
  const ready = data && data.period === period && data.date === date ? data : null;
  const sections = useMemo(() => (ready ? groupSections(ready) : []), [ready]);
  const summaryText = useMemo(
    () => (ready ? digestSummaryText(ready, sections.length) : ""),
    [ready, sections.length],
  );
  const rangeText = ready
    ? digestRangeLabel(ready.period, ready.date, ready.range_label, ready.start_date, ready.end_date)
    : digestRangeLabel(period, date);
  const errorMessage = useMemo(() => {
    const detailText = errorDetail?.detail || error || "";
    const meta = [
      errorDetail?.code ? `错误代码：${errorDetail.code}` : "",
      errorDetail?.requestId ? `请求 ID：${errorDetail.requestId}` : "",
    ].filter(Boolean);
    const text = [detailText, ...meta].filter(Boolean).join(" · ");
    return text || "请稍后重试。";
  }, [error, errorDetail]);
  const activeDomain = useMemo(() => {
    if (sections.some((section) => sectionDomain(section) === domain)) return domain;
    if (sections[0]) return sectionDomain(sections[0]);
    if (ready) return "AI";
    return domain || "AI";
  }, [sections, domain, ready]);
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
  const today = beijingDateKey();
  const weeklyEnd = ready?.end_date || date;
  const isCurrentWeekly = period === "weekly" && weeklyEnd === today;
  const isCurrentIssue = period === "daily" ? isToday : isCurrentWeekly;
  const shiftedNext = shiftIsoDate(date, step);
  const nextDate = shiftedNext > today ? today : shiftedNext;

  useEffect(() => {
    setDateDraft(date);
    setDateError("");
  }, [date, period]);

  useEffect(() => {
    const params = new URLSearchParams();
    params.set("period", period);
    params.set("date", date);
    const canonicalDomain = ready ? activeDomain : domain || "AI";
    params.set("domain", canonicalDomain);
    if (compact) params.set("view", "compact");
    const nextUrl = `${window.location.pathname}?${params.toString()}${window.location.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [period, date, domain, activeDomain, ready, compact, urlSync]);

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
      const nextDateParam = validDate(params.get("date"));
      setPeriod(nextPeriod);
      setDate(
        nextDateParam && nextDateParam <= beijingDateKey()
          ? nextDateParam
          : defaultDigestDate(nextPeriod),
      );
      setDomain(params.get("domain") || "AI");
      setMode(params.get("view") === "compact" ? "compact" : "full");
      setUrlSync((n) => n + 1);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  function switchPeriod(next: "daily" | "weekly") {
    setPeriod(next);
  }

  function commitDateInput() {
    const raw = dateDraft.trim();
    if (!isValidIsoDate(raw)) {
      setDateError("请输入有效日期（YYYY-MM-DD）");
      setDateDraft(date);
      return;
    }
    if (raw > beijingDateKey()) {
      setDateError("不能选择未来日期");
      setDateDraft(date);
      return;
    }
    setDateError("");
    setDateDraft(raw);
    if (raw !== date) setDate(raw);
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
    const shareTitle = `inews 简报 · ${rangeText}`;
    const shareText =
      ready.period === "weekly"
        ? `每周简报 ${rangeText}（北京时间近 7 天）`
        : `每日简报 ${formatIssueDate(ready.date)}`;
    const nav = navigator as Navigator & {
      share?: (payload: { title: string; text: string; url: string }) => Promise<void>;
    };
    if (typeof nav.share === "function") {
      try {
        await nav.share({ title: shareTitle, text: shareText, url: shareLink });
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
          <h2>{period === "weekly" ? rangeText : formatIssueDate(ready?.date || date)}</h2>
          <span className="issue-meta">
            {period === "daily" ? "Asia/Shanghai 自然日" : "Asia/Shanghai 近 7 天（含结束日，北京时间）"}
            {period === "weekly" && ` · 截至 ${weeklyEnd}`}
            {period === "daily" && isToday && " · 今日简报，持续更新"}
            {isCurrentWeekly && " · 当前刊期，持续更新"}
            {!isCurrentIssue && " · 历史刊期"}
          </span>
          {dateError && (
            <span className="issue-date-error" role="alert">
              {dateError}
            </span>
          )}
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
              value={dateDraft}
              maxLength={10}
              placeholder="YYYY-MM-DD"
              aria-label="选择简报日期，格式为年-月-日"
              aria-invalid={dateError ? true : undefined}
              onChange={(e) => {
                setDateDraft(e.target.value);
                if (dateError) setDateError("");
              }}
              onBlur={commitDateInput}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commitDateInput();
                } else if (e.key === "Escape") {
                  setDateDraft(date);
                  setDateError("");
                }
              }}
            />
          </label>
          <button
            type="button"
            className="btn-quiet issue-next"
            aria-label="下一期"
            disabled={date >= today}
            onClick={() => setDate(nextDate)}
          >
            <span className="btn-label">下一期</span> ›
          </button>
          {!isCurrentIssue && (
            <button
              type="button"
              className="btn-quiet"
              onClick={() => setDate(today)}
            >
              最新一期
            </button>
          )}
        </div>
      </div>

      <div className="digest-subbar">
        {ready ? (
          <p className="digest-summary-line">{summaryText}</p>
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
        <ErrorState title="暂时无法生成简报" message={errorMessage} onRetry={reload} />
      )}
      {!ready && !error && <Loading label="正在生成简报" />}
      {ready && sections.length === 0 && (
        <Empty title="这个时间范围还没有可汇总的事件" sub="换一个日期或周期查看。" />
      )}

      {ready && visibleSections.length > 0 && (
        <div className="digest-sections">
          {visibleSections.map((section) => {
            const label = sectionDomain(section);
            const kind = sectionKindOf(section);
            const isResearch = kind === "research";
            const isHot = kind === "hot";
            const allStories = section.stories;
            const latestCaptured = isHot
              ? allStories
                  .map((story) => story.captured_at || story.last_seen || "")
                  .filter(Boolean)
                  .sort()
                  .at(-1) || ""
              : "";
            return (
              <section
                key={label}
                className={`digest-section${isResearch ? " research-section" : ""}${isHot ? " hot-section" : ""}`}
              >
                {isHot ? (
                  <>
                    <div className="hot-list-head">
                      <span>
                        热榜快照 · 抓取时点热度，不代表事件已核实
                        {latestCaptured ? ` · 最近抓取 ${fmtFullDate(latestCaptured)}` : ""}
                      </span>
                      <span>共 {fmtCount(allStories.length)} 条</span>
                    </div>
                    <div className="hot-list">
                      {allStories.map((story, index) => (
                        <HotItem
                          key={story.id}
                          story={story}
                          rank={index + 1}
                          compact={compact}
                        />
                      ))}
                    </div>
                  </>
                ) : isResearch ? (
                  <>
                    <div className="research-list-head">
                      <span>按可信度与来源信号筛选排序 · 每条只记录一次</span>
                      <span>共 {fmtCount(allStories.length)} 条</span>
                    </div>
                    <div className="research-list">
                      {allStories.map((story) => (
                        <ResearchItem key={story.id} story={story} compact={compact} />
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="digest-list">
                    {allStories.map((story, index) => (
                      <DigestCard
                        key={story.id}
                        story={story}
                        rank={index + 1}
                        compact={compact}
                      />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
