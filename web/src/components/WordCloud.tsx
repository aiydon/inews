import { useEffect, useMemo, useState } from "react";
import type { WordCloudData, WordCloudTerm } from "../api";
import { useApi } from "../api";
import { Empty, Loading, navigate } from "../components";

const RANGES = [
  { hours: 1, label: "1 小时" },
  { hours: 6, label: "6 小时" },
  { hours: 24, label: "24 小时" },
  { hours: 168, label: "7 天" },
];
const MAX_WORDS = 52;

type Placed = WordCloudTerm & {
  x: number;
  y: number;
  w: number;
  h: number;
  size: number;
  rank: number;
};

function textWidthUnits(term: string) {
  let units = 0;
  for (const ch of term) {
    if (/[\u3400-\u9fff]/.test(ch)) units += 1;
    else if (ch === " ") units += 0.32;
    else units += 0.64;
  }
  return units;
}

function layoutWords(terms: WordCloudTerm[], width: number, height: number, compact: boolean): Placed[] {
  const words = terms.slice(0, compact ? 36 : MAX_WORDS);
  const max = Math.max(1, ...words.map((w) => w.weight));
  const rx = width / 2 - 24;
  const ry = height / 2 - 24;
  const base = compact ? 13 : 12;
  const span = compact ? 23 : 30;
  const placed: Placed[] = [];
  for (let i = 0; i < words.length; i++) {
    const item = words[i];
    const size = Math.round(base + span * Math.pow(item.weight / max, 0.46));
    const tw = Math.max(size, textWidthUnits(item.term) * size);
    const th = size * 1.2;
    const seed = i * 2.3999632297;
    let x = 0;
    let y = 0;
    let found = false;
    for (let attempt = 0; attempt < 1400; attempt++) {
      const angle = seed + attempt * 0.35;
      const r = Math.sqrt((attempt + 1) / 1400);
      const cx = width / 2 + Math.cos(angle) * r * rx;
      const cy = height / 2 + Math.sin(angle) * r * ry;
      const tx = cx - tw / 2;
      const ty = cy - th / 2;
      if (tx < 12 || ty < 12 || tx + tw > width - 12 || ty + th > height - 12) continue;
      const pad = 12;
      let overlaps = false;
      for (const p of placed) {
        if (
          tx < p.x + p.w + pad &&
          tx + tw + pad > p.x &&
          ty < p.y + p.h + pad &&
          ty + th + pad > p.y
        ) {
          overlaps = true;
          break;
        }
      }
      if (!overlaps) {
        x = tx;
        y = ty;
        found = true;
        break;
      }
    }
    if (found) placed.push({ ...item, x, y, w: tw, h: th, size, rank: i });
  }
  return placed;
}

function searchTerm(term: string) {
  navigate(`/feed?q=${encodeURIComponent(term)}`);
}

export default function WordCloudPanel() {
  const [hours, setHours] = useState(24);
  const [active, setActive] = useState("");
  const [compact, setCompact] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 640px)").matches,
  );
  const { data, error } = useApi<WordCloudData>(`/api/wordcloud?hours=${hours}`, 60000);
  const ready = data && data.hours === hours ? data : null;
  const width = compact ? 440 : 920;
  const height = compact ? 600 : 420;
  const placed = useMemo(
    () => (ready ? layoutWords(ready.terms, width, height, compact) : []),
    [ready, width, height, compact],
  );
  const activeTerm = ready?.terms.find((t) => t.term === active) ?? null;

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 640px)");
    const onChange = () => setCompact(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return (
    <section className="overview-panel wc-panel">
      <div className="wc-head">
        <div>
          <span className="mono k">近期热词</span>
          <h2>词云</h2>
        </div>
        <div className="wc-ranges" role="tablist" aria-label="词云时间范围">
          {RANGES.map((r) => (
            <button
              key={r.hours}
              role="tab"
              aria-selected={hours === r.hours}
              className={hours === r.hours ? "on" : ""}
              onClick={() => {
                setHours(r.hours);
                setActive("");
              }}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="banner error">{error}</div>}
      {!ready && !error && <Loading label="提取热词" />}
      {ready && ready.terms.length === 0 && (
        <Empty title="这个时间范围还没有热词" sub="换一个更长的时间范围看看。" />
      )}

      {ready && ready.terms.length > 0 && (
        <div className="wc-layout">
          <div className="wc-cloud-wrap">
            <svg
              className="wc-cloud"
              viewBox={`0 0 ${width} ${height}`}
              role="img"
              aria-label="近期新闻关键词词云"
            >
              {placed.map((p) => (
                <text
                  key={p.term}
                  className={`wc-word ${active === p.term ? "on" : ""} ${p.rank < 5 ? "top" : ""}`}
                  x={p.x}
                  y={p.y + p.h / 2}
                  fontSize={p.size}
                  fontWeight={p.rank < 8 ? 700 : 500}
                  dominantBaseline="middle"
                  tabIndex={0}
                  role="button"
                  aria-label={`${p.term}，${p.count} 次提及，点击筛选`}
                  onMouseEnter={() => setActive(p.term)}
                  onMouseLeave={() => setActive("")}
                  onFocus={() => setActive(p.term)}
                  onBlur={() => setActive("")}
                  onClick={() => searchTerm(p.term)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      searchTerm(p.term);
                    }
                  }}
                >
                  <title>{`${p.term} · 提及 ${p.count} 次`}</title>
                  {p.term}
                </text>
              ))}
            </svg>
            <div className="wc-hover-line">
              {activeTerm
                ? `${activeTerm.term} · 提及 ${activeTerm.count} 次 · 点击查看相关事件`
                : `${ready.story_count} 条事件 · 点击词语筛选`}
            </div>
          </div>
          <div className="wc-rank">
            <div className="wc-rank-head">
              <span>高频词</span>
              <span>提及</span>
            </div>
            <div className="wc-rank-list">
              {ready.terms.slice(0, 14).map((t, idx) => (
                <button
                  key={t.term}
                  type="button"
                  className={`wc-rank-row ${active === t.term ? "on" : ""}`}
                  onMouseEnter={() => setActive(t.term)}
                  onMouseLeave={() => setActive("")}
                  onFocus={() => setActive(t.term)}
                  onBlur={() => setActive("")}
                  onClick={() => searchTerm(t.term)}
                >
                  <span className="wc-rank-n">{String(idx + 1).padStart(2, "0")}</span>
                  <b>{t.term}</b>
                  <span className="wc-count">{t.count}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
