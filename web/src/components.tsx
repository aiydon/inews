import React from "react";
import type { Story } from "./api";
import { timeAgo } from "./api";

export const STATUS_LABEL: Record<string, string> = {
  verified: "已核实",
  mostly: "基本可信",
  disputed: "存在冲突",
  unverified: "未充分核实",
};

export function StatusBadge({ status, small }: { status: string; small?: boolean }) {
  return (
    <span className={`stamp status-${status} ${small ? "stamp-sm" : ""}`}>
      <span className="dot" />
      {STATUS_LABEL[status] || status}
    </span>
  );
}

export function WashFlag({ risk, detail }: { risk: string; detail?: string }) {
  if (!risk || risk === "unknown" || risk === "low") return null;
  return (
    <span className={`wash wash-${risk}`} title={detail || ""}>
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
}: {
  to: string;
  children: React.ReactNode;
  className?: string;
  onClick?: () => void;
}) {
  return (
    <a
      href={to}
      className={className}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        onClick?.();
        navigate(to);
      }}
    >
      {children}
    </a>
  );
}

export function StoryCard({ story, index }: { story: Story; index: number }) {
  return (
    <article className={`story-card s-${story.status}`}>
      <div className="card-index">{String(index + 1).padStart(2, "0")}</div>
      <div className="card-body">
        <div className="card-top">
          <StatusBadge status={story.status} small />
          <span className="cat">{story.category}</span>
          <span className="sep">/</span>
          <span className="time">{timeAgo(story.updated_at)}</span>
          <WashFlag risk={story.wash_risk} detail={story.wash_detail} />
        </div>
        <Link to={`/story/${story.id}`} className="card-title">
          {story.title}
        </Link>
        {story.summary && <p className="card-summary">{story.summary}</p>}
        <div className="card-meta">
          <span className="sources">
            {story.source_names.slice(0, 3).join(" · ")}
            {story.source_names.length > 3 ? ` +${story.source_names.length - 3}` : ""}
          </span>
          <span className="meta-item">
            <b>{story.supported_count}</b>/{story.claim_count} 条声明有据
          </span>
          {story.repo_count > 0 && <span className="meta-item repo-flag">仓库已核</span>}
          <span className="meta-item conf">
            可信度 <b>{story.confidence}</b>
          </span>
        </div>
      </div>
      <Link to={`/story/${story.id}`} className="card-arrow" aria-label="查看详情">
        ↗
      </Link>
    </article>
  );
}

export function ConfidenceBar({ value }: { value: number }) {
  return (
    <div className="confbar" aria-label={`可信度 ${value}`}>
      <div className="confbar-fill" style={{ width: `${Math.max(3, value)}%` }} />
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
  const pts = data.length === 1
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

export function Empty({ title, sub }: { title: string; sub?: string }) {
  return (
    <div className="empty">
      <div className="empty-mark">∅</div>
      <h3>{title}</h3>
      {sub && <p>{sub}</p>}
    </div>
  );
}

export function Loading({ label = "读取中" }: { label?: string }) {
  return (
    <div className="loading">
      <span className="pulse" />
      {label}
    </div>
  );
}

export function SectionTitle({ k, children }: { k?: string; children: React.ReactNode }) {
  return (
    <div className="section-title">
      {k && <span className="k">{k}</span>}
      <h2>{children}</h2>
    </div>
  );
}
