import React, { useEffect, useState } from "react";
import type { Story } from "./api";
import { storyCoverUrl, storySummary, storyTitle } from "./api";
import {
  STATUS_LABEL,
  evidenceScopeLabel,
  fmtFullDate,
  timeAgo,
  verificationKindLabel,
} from "./ui";

export { STATUS_LABEL, timeAgo };

const READ_KEY = "inews-read-stories";

function readSet(): Set<number> {
  try {
    const raw = window.localStorage.getItem(READ_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((x) => typeof x === "number").slice(-600));
  } catch {
    return new Set();
  }
}

function rememberRead(id: number) {
  try {
    const current = readSet();
    current.add(id);
    window.localStorage.setItem(READ_KEY, JSON.stringify([...current].slice(-600)));
  } catch {
    // storage can be unavailable in private or locked-down contexts
  }
}

export function StatusBadge({
  status,
  small,
}: {
  status: string;
  small?: boolean;
  solo?: boolean;
}) {
  const label = STATUS_LABEL[status] || status || "等待核查";
  return (
    <span className={`status-badge status-${status}${small ? " status-badge-sm" : ""}`}>
      <i aria-hidden="true" />
      {label}
    </span>
  );
}

export function VerificationKind({
  kind,
  className,
}: {
  kind?: string | null;
  className?: string;
}) {
  const label = verificationKindLabel(kind);
  if (!label) return null;
  return <span className={`kind-label ${className || ""}`.trim()}>{label}</span>;
}

export function EvidenceScope({ scope }: { scope?: string | null }) {
  const label = evidenceScopeLabel(scope);
  return <span className={`scope-label scope-${scope || "unknown"}`}>{label}</span>;
}

export function WashFlag({ risk, detail }: { risk: string; detail?: string }) {
  if (!risk || risk === "unknown" || risk === "low") return null;
  return (
    <span className={`wash-flag wash-${risk}`} title={detail || ""}>
      {risk === "high" ? "洗稿风险高" : "疑似洗稿"}
    </span>
  );
}

export function navigate(to: string) {
  window.history.pushState({}, "", to);
  window.dispatchEvent(new PopStateEvent("popstate"));
  window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
}

export function Link({
  to,
  children,
  className,
  onClick,
  title,
  ...rest
}: {
  to: string;
  children: React.ReactNode;
  className?: string;
  onClick?: () => void;
  title?: string;
} & Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, "href" | "onClick" | "title">) {
  return (
    <a
      href={to}
      className={className}
      title={title}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        onClick?.();
        navigate(to);
      }}
      {...rest}
    >
      {children}
    </a>
  );
}

export function StoryCover({
  url,
  alt,
  className,
  priority = false,
}: {
  url: string;
  alt: string;
  className?: string;
  priority?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
  }, [url]);
  if (!url || failed) return null;
  return (
    <span className={`story-cover${className ? ` ${className}` : ""}`}>
      <img
        src={url}
        alt={alt}
        loading={priority ? "eager" : "lazy"}
        decoding={priority ? "sync" : "async"}
        onError={() => setFailed(true)}
      />
    </span>
  );
}

function sourceSummary(names: string[], channelCount: number): string {
  const clean = names.filter(Boolean);
  if (!clean.length) return "来源待确认";
  const total = Math.max(channelCount, clean.length);
  if (clean.length <= 2 && total <= 2) return clean.join("、");
  const shown = clean.slice(0, 2).join("、");
  return `${shown} 等 ${total} 个报道渠道`;
}

export function StoryCard({ story }: { story: Story }) {
  const [read, setRead] = useState(false);
  useEffect(() => {
    setRead(readSet().has(story.id));
  }, [story.id]);
  const translated = Boolean(
    (story.title_zh && story.title_zh !== story.title) ||
      (story.summary_zh && story.summary_zh !== story.summary),
  );
  const cover = storyCoverUrl(story);
  const mediaCount = story.media_count ?? 0;
  const videoCount = story.video_count ?? 0;
  const date = story.first_published_at || story.first_seen;
  const independent = story.independent_source_count;
  return (
    <article className={`news-item${read ? " is-read" : ""} status-row-${story.status}`}>
      <div className="news-item-main">
        <div className="news-meta">
          <StatusBadge status={story.status} small />
          <VerificationKind kind={story.verification_kind} />
          <span className="news-category">{story.category}</span>
          <span className="meta-sep" aria-hidden="true">·</span>
          <time dateTime={date || undefined} title={fmtFullDate(date)}>
            {timeAgo(date)}
          </time>
          <WashFlag risk={story.wash_risk} detail={story.wash_detail} />
        </div>
        <Link
          to={`/story/${story.id}`}
          className="news-title"
          onClick={() => {
            rememberRead(story.id);
            setRead(true);
          }}
        >
          {storyTitle(story)}
        </Link>
        {storySummary(story) && <p className="news-summary">{storySummary(story)}</p>}
        <div className="news-foot">
          <span className="news-sources">{sourceSummary(story.source_names, story.source_count)}</span>
          {typeof independent === "number" && independent > 0 && (
            <span
              className="news-independent"
              title="满足逐字引文核对、实际支持，且原文与出版机构不重复的独立来源数"
            >
              {independent} 个独立来源
            </span>
          )}
          {story.repo_count > 0 && <span className="news-aux">含代码仓库核查</span>}
          {mediaCount > 0 && (
            <span className="news-aux">
              {videoCount > 0 ? `${Math.max(0, mediaCount - videoCount)} 张图片 · ${videoCount} 个视频` : `${mediaCount} 张图片`}
            </span>
          )}
          {translated && (
            <Link
              to={`/story/${story.id}?original=1`}
              className="news-original"
              title="打开详情并展开原文对照"
            >
              原文对照
            </Link>
          )}
        </div>
      </div>
      {cover && (
        <StoryCover
          url={cover}
          alt={`${storyTitle(story)} 配图`}
          className="news-thumb"
          priority={false}
        />
      )}
    </article>
  );
}

export function ConfidenceBar({ value }: { value: number }) {
  return (
    <div className="confidence-bar" aria-label={`系统可信度评分 ${value} / 100`}>
      <div
        className="confidence-fill"
        style={{ width: `${Math.max(3, Math.min(100, value))}%` }}
      />
    </div>
  );
}

export function Sparkline({
  data,
  height = 60,
}: {
  data: { day: string; cost: number }[];
  height?: number;
}) {
  const w = 560;
  const h = height;
  if (!data.length) return <div className="spark-empty">暂无调用数据</div>;
  const max = Math.max(...data.map((d) => d.cost), 0.0001);
  const step = data.length > 1 ? w / (data.length - 1) : w;
  const pts =
    data.length === 1
      ? [[0, h - (data[0].cost / max) * (h - 8) - 4], [w, h - (data[0].cost / max) * (h - 8) - 4]]
      : data.map((d, i) => [i * step, h - (d.cost / max) * (h - 8) - 4]);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const area = `${path} L${w},${h} L0,${h} Z`;
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img">
      <path d={area} fill="currentColor" opacity="0.08" />
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.6" />
      {pts.map((p, i) => (
        <circle key={i} cx={p[0]} cy={p[1]} r={i === pts.length - 1 ? 3 : 1.5} fill="currentColor" />
      ))}
    </svg>
  );
}

export function Empty({
  title,
  sub,
  action,
}: {
  title: string;
  sub?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="empty-state" role="status">
      <h3>{title}</h3>
      {sub && <p>{sub}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function ErrorState({
  title = "暂时无法加载",
  message,
  onRetry,
}: {
  title?: string;
  message?: string;
  onRetry?: () => void;
}) {
  return (
    <div className="error-state" role="alert">
      <h3>{title}</h3>
      <p>{message || "请稍后重试。"}</p>
      {onRetry && (
        <button type="button" className="btn-quiet" onClick={onRetry}>
          重新加载
        </button>
      )}
    </div>
  );
}

export function Loading({ label = "正在读取" }: { label?: string }) {
  return (
    <div className="loading-state" role="status">
      <span className="loading-line" aria-hidden="true" />
      {label}
    </div>
  );
}

export function SectionTitle({
  k,
  children,
  aside,
}: {
  k?: React.ReactNode;
  children: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <div className="section-heading">
      <div className="section-heading-main">
        {k && <span className="eyebrow">{k}</span>}
        <h2>{children}</h2>
      </div>
      {aside && <div className="section-heading-aside">{aside}</div>}
    </div>
  );
}

export function PageHeader({
  title,
  dek,
  meta,
  actions,
}: {
  title: React.ReactNode;
  dek?: React.ReactNode;
  meta?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header-main">
        <h1>{title}</h1>
        {dek && <p className="page-dek">{dek}</p>}
        {meta && <div className="page-meta">{meta}</div>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}
