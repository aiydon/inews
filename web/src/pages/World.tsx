import React, { useMemo, useRef, useState } from "react";
import { geoDistance, geoGraticule10, geoNaturalEarth1, geoOrthographic, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import worldData from "world-atlas/countries-110m.json";
import { timeAgo, useApi } from "../api";
import { Link, Loading, SectionTitle, StatusBadge } from "../components";

type CountryPoint = {
  code: string;
  name: string;
  lat: number;
  lon: number;
  stories: number;
  items: number;
  sources: number;
};

type WorldSource = {
  key: string;
  name: string;
  country: string;
  home: string;
  is_primary: number;
  items: number;
};

type WorldStory = {
  id: number;
  title: string;
  status: string;
  confidence: number;
  source_count: number;
  heat: number;
  updated_at: string;
  countries: string[];
};

type WorldData = {
  countries: CountryPoint[];
  sources: WorldSource[];
  stories: WorldStory[];
  totals: { countries: number; sources: number; multi_country: number };
};

const STATUS_LABEL: Record<string, string> = {
  verified: "已核实",
  mostly: "基本可信",
  disputed: "存在冲突",
  unverified: "待核实",
};

const topo = worldData as unknown as {
  objects: { countries: unknown };
};
const land = feature(topo as never, topo.objects.countries as never) as unknown as {
  features: { id?: string; properties?: { name?: string } }[];
};

const W = 960;
const H = 500;
const G = 520;

export default function World() {
  const { data, error } = useApi<WorldData>("/api/world", 60000);
  const [mode, setMode] = useState<"map" | "globe">("map");
  const [selected, setSelected] = useState<string | null>(null);
  const [rotation, setRotation] = useState<[number, number]>([-105, -12]);
  const drag = useRef<{ x: number; y: number } | null>(null);

  const projection = useMemo(() => {
    if (mode === "globe") {
      return geoOrthographic().translate([G / 2, G / 2]).scale(232).rotate([rotation[0], rotation[1], 0]);
    }
    return geoNaturalEarth1().translate([W / 2, H / 2]).scale(158);
  }, [mode, rotation]);

  const path = useMemo(() => geoPath(projection), [projection]);
  const graticule = useMemo(() => geoGraticule10(), []);
  const sphere = useMemo(() => ({ type: "Sphere" } as const), []);

  const points = useMemo(() => {
    if (!data) return [];
    return data.countries
      .filter((c) => Number.isFinite(c.lat) && Number.isFinite(c.lon))
      .map((c) => {
        const p = projection([c.lon, c.lat]);
        const visible =
          mode === "map" ||
          geoDistance([c.lon, c.lat], [-rotation[0], -rotation[1]]) < Math.PI / 2 - 0.06;
        return p && visible ? { ...c, x: p[0], y: p[1] } : null;
      })
      .filter((x): x is CountryPoint & { x: number; y: number } => !!x);
  }, [data, projection, mode, rotation]);

  if (error) return <div className="banner error">{error}</div>;
  if (!data) return <Loading label="读取全球信源" />;

  const sel = data.countries.find((c) => c.code === selected) || null;
  const selSources = selected ? data.sources.filter((s) => s.country === selected) : [];
  const selStories = selected ? data.stories.filter((s) => s.countries.includes(selected)) : [];
  const maxStories = Math.max(1, ...data.countries.map((c) => c.stories));

  function onPointerDown(e: React.PointerEvent<SVGSVGElement>) {
    if (mode !== "globe") return;
    drag.current = { x: e.clientX, y: e.clientY };
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function onPointerMove(e: React.PointerEvent<SVGSVGElement>) {
    if (!drag.current || mode !== "globe") return;
    const dx = e.clientX - drag.current.x;
    const dy = e.clientY - drag.current.y;
    drag.current = { x: e.clientX, y: e.clientY };
    setRotation(([lon, lat]) => [lon + dx * 0.45, Math.max(-75, Math.min(75, lat - dy * 0.35))]);
  }
  function onPointerUp() {
    drag.current = null;
  }

  return (
    <div className="page world-page">
      <div className="page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            WORLD VIEW
          </div>
          <h1>
            一张图，
            <br />
            看全球。
          </h1>
        </div>
        <p className="page-dek">
          按信源所在国家统计事件与条目。多国同时报道的事件优先进入「全球事件」，
          点地图上的标记可以只看该国信源与相关事件。
        </p>
      </div>

      <div className="world-facts">
        <div>
          <b>{data.totals.countries}</b>
          <span>信源国家</span>
        </div>
        <div>
          <b>{data.totals.sources}</b>
          <span>在地信源</span>
        </div>
        <div>
          <b>{data.totals.multi_country}</b>
          <span>多国共同报道</span>
        </div>
        <div className="world-toggle">
          <button className={mode === "map" ? "on" : ""} onClick={() => setMode("map")}>地图</button>
          <button className={mode === "globe" ? "on" : ""} onClick={() => setMode("globe")}>地球</button>
        </div>
      </div>

      <div className="world-layout">
        <section className="panel world-map-panel">
          <div className="world-map-head">
            <SectionTitle k="SOURCE COVERAGE">全球信源分布</SectionTitle>
            <span className="mono dim">
              {mode === "globe" ? "拖动旋转地球" : "圆圈大小 = 事件数"}
            </span>
          </div>
          <svg
            className={`world-map ${mode}`}
            viewBox={mode === "globe" ? `0 0 ${G} ${G}` : `0 0 ${W} ${H}`}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerLeave={onPointerUp}
          >
            <defs>
              <radialGradient id="globe-fill" cx="38%" cy="32%" r="75%">
                <stop offset="0%" stopColor="var(--surface)" stopOpacity="0.9" />
                <stop offset="100%" stopColor="var(--paper-3)" stopOpacity="0.7" />
              </radialGradient>
            </defs>
            {mode === "globe" && <circle cx={G / 2} cy={G / 2} r="232" fill="url(#globe-fill)" className="world-sphere" />}
            <path className="world-sphere-line" d={path(sphere as never) || ""} />
            <path className="world-graticule" d={path(graticule) || ""} />
            {land.features.map((f, i) => (
              <path key={f.id || i} className="world-country" d={path(f as never) || ""} />
            ))}
            {points.map((p) => {
              const r = 3 + Math.min(10, Math.sqrt(p.stories) * 1.45);
              return (
                <g
                  key={p.code}
                  className={`world-marker ${selected === p.code ? "active" : ""}`}
                  onClick={(e) => { e.stopPropagation(); setSelected(selected === p.code ? null : p.code); }}
                >
                  <circle cx={p.x} cy={p.y} r={r + 4} className="world-marker-halo" />
                  <circle cx={p.x} cy={p.y} r={r} className="world-marker-dot" />
                  <text x={p.x + r + 4} y={p.y + 3} className="world-marker-label">
                    {p.code}
                  </text>
                  <title>{`${p.name} · ${p.stories} 个事件 / ${p.sources} 个信源`}</title>
                </g>
              );
            })}
          </svg>
          <div className="world-legend">
            <span><i className="legend-dot" />信源国</span>
            <span>最大 {maxStories} 个事件</span>
            <span className="dim">国家边界：world-atlas 1:110m</span>
          </div>
        </section>

        <aside className="panel world-side">
          <SectionTitle k={sel ? "SELECTED" : "COUNTRIES"}>
            {sel ? sel.name : "按国家浏览"}
          </SectionTitle>
          {sel ? (
            <div className="world-selected">
              <div className="world-selected-stats">
                <div><b>{sel.stories}</b><span>事件</span></div>
                <div><b>{sel.sources}</b><span>信源</span></div>
                <div><b>{sel.items}</b><span>条目</span></div>
              </div>
              <div className="world-source-list">
                {selSources.map((s) => (
                  <a key={s.key} href={s.home || "#"} target="_blank" rel="noreferrer" className="world-source">
                    <b>{s.name}</b>
                    <span>{s.items} 条 {s.is_primary ? "· 一手" : ""} ↗</span>
                  </a>
                ))}
              </div>
              {selStories.length > 0 && (
                <div className="world-story-list">
                  {selStories.map((s) => (
                    <Link key={s.id} to={`/story/${s.id}`} className="world-story">
                      <b>{s.title}</b>
                      <span>{STATUS_LABEL[s.status] || s.status} · {s.confidence} · {timeAgo(s.updated_at)}</span>
                    </Link>
                  ))}
                </div>
              )}
              <button className="btn-ghost" onClick={() => setSelected(null)}>清除选择</button>
            </div>
          ) : (
            <div className="world-country-list">
              {data.countries.map((c) => (
                <button key={c.code} className="world-country-row" onClick={() => setSelected(c.code)}>
                  <span className="world-country-code">{c.code}</span>
                  <span className="world-country-name">{c.name}</span>
                  <span className="world-country-bar"><i style={{ width: `${(c.stories / maxStories) * 100}%` }} /></span>
                  <b>{c.stories}</b>
                </button>
              ))}
            </div>
          )}
        </aside>
      </div>

      <section className="panel">
        <SectionTitle k="GLOBAL STORIES">多国共同报道</SectionTitle>
        <div className="world-stories">
          {data.stories.map((s) => (
            <Link key={s.id} to={`/story/${s.id}`} className="world-story-row">
              <div className="world-story-main">
                <b>{s.title}</b>
                <span>{s.source_count} 个来源 · {s.countries.join(" / ")} · {timeAgo(s.updated_at)}</span>
              </div>
              <div className="world-story-meta">
                <StatusBadge status={s.status as "verified" | "mostly" | "disputed" | "unverified"} />
                <b>{s.confidence}</b>
              </div>
            </Link>
          ))}
          {data.stories.length === 0 && <p className="dim">还没有多国共同报道的事件。</p>}
        </div>
      </section>
    </div>
  );
}
