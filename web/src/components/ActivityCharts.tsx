import React, { useState } from "react";
import { navigate } from "../components";

export type ActivityDay = { day: string; total: number; verified: number };
export type TopicStat = { name: string; count: number; verified: number };

const TOPIC_COLORS = [
  "var(--accent)",
  "var(--green)",
  "var(--amber)",
  "var(--blue)",
  "#8c3b5a",
  "#5f6f34",
  "#6d695b",
  "#8a5a2b",
];

export function ActivitySpark({
  data,
  compact = false,
}: {
  data: ActivityDay[];
  compact?: boolean;
}) {
  const [active, setActive] = useState<number | null>(null);
  const days = data.length ? data : [];
  const max = Math.max(1, ...days.map((d) => d.total));
  const current = active !== null ? days[active] : days[days.length - 1];

  if (!days.length) return null;
  return (
    <div className={`activity-spark ${compact ? "compact" : ""}`}>
      <div className="activity-head">
        <span className="k">7 DAY PULSE</span>
        <span>{current ? `${current.total} 事件 · ${current.verified} 已核实` : "—"}</span>
      </div>
      <div className="activity-bars" role="group" aria-label="近 7 日事件与核实数量">
        {days.map((d, i) => (
          <button
            key={d.day}
            type="button"
            className={`activity-col ${active === i ? "on" : ""}`}
            onMouseEnter={() => setActive(i)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(i)}
            onBlur={() => setActive(null)}
            onClick={() => setActive(i)}
            aria-label={`${d.day}：${d.total} 个事件，${d.verified} 个已核实`}
            title={`${d.day} · ${d.total} 事件 · ${d.verified} 已核实`}
          >
            <span className="activity-track">
              <span
                className="activity-fill"
                style={{ height: `${Math.max(7, (d.total / max) * 100)}%` }}
              >
                <i
                  style={{
                    height: `${d.total ? Math.max(0, d.verified / d.total) * 100 : 0}%`,
                  }}
                />
              </span>
            </span>
            <em>{d.day.slice(5).replace("-", "/")}</em>
          </button>
        ))}
      </div>
    </div>
  );
}

export function TopicDonut({ data }: { data: TopicStat[] }) {
  const [active, setActive] = useState<number | null>(null);
  const visible = data.filter((d) => d.count > 0).slice(0, 8);
  const total = visible.reduce((n, d) => n + d.count, 0) || 1;
  const radius = 58;
  const circumference = 2 * Math.PI * radius;
  const focus = active !== null ? visible[active] : null;

  let offset = 0;
  const segments = visible.map((d, i) => {
    const frac = d.count / total;
    const seg = {
      ...d,
      color: TOPIC_COLORS[i % TOPIC_COLORS.length],
      frac,
      offset,
      index: i,
    };
    offset += frac;
    return seg;
  });

  return (
    <div className="topic-donut-wrap">
      <div className="donut-stage">
        <svg viewBox="0 0 160 160" role="img" aria-label="近 7 日事件主题分布">
          <circle cx="80" cy="80" r={radius} className="donut-track" />
          {segments.map((s) => (
            <circle
              key={s.name}
              cx="80"
              cy="80"
              r={radius}
              fill="none"
              stroke={s.color}
              strokeWidth={active === s.index ? 19 : 14}
              strokeDasharray={`${s.frac * circumference} ${circumference - s.frac * circumference}`}
              strokeDashoffset={-s.offset * circumference}
              transform="rotate(-90 80 80)"
              className="donut-seg"
              tabIndex={0}
              role="button"
              aria-label={`${s.name}：${s.count} 个事件`}
              onMouseEnter={() => setActive(s.index)}
              onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(s.index)}
              onBlur={() => setActive(null)}
              onClick={() => navigate(`/feed?category=${encodeURIComponent(s.name)}`)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  navigate(`/feed?category=${encodeURIComponent(s.name)}`);
                }
              }}
            />
          ))}
        </svg>
        <div className="donut-center">
          <b>{focus ? focus.count : total}</b>
          <span>{focus ? focus.name : "7 日事件"}</span>
        </div>
      </div>
      <div className="topic-legend">
        {visible.map((d, i) => (
          <button
            key={d.name}
            type="button"
            className={active === i ? "on" : ""}
            onMouseEnter={() => setActive(i)}
            onMouseLeave={() => setActive(null)}
            onClick={() => navigate(`/feed?category=${encodeURIComponent(d.name)}`)}
          >
            <i style={{ background: TOPIC_COLORS[i % TOPIC_COLORS.length] }} />
            <span>{d.name}</span>
            <b>{d.count}</b>
          </button>
        ))}
      </div>
    </div>
  );
}
