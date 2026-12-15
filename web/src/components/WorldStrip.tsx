import React, { useMemo, useRef, useState } from "react";
import { geoDistance, geoGraticule10, geoInterpolate, geoNaturalEarth1, geoOrthographic, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import worldData from "world-atlas/countries-110m.json";
import { timeAgo, useApi } from "../api";
import { Link, StatusBadge } from "../components";

type CountryPoint = {
  code: string;
  name: string;
  lat: number;
  lon: number;
  stories: number;
  items: number;
  sources: number;
};

type WorldStory = {
  id: number;
  title: string;
  title_zh?: string;
  status: string;
  confidence: number;
  source_count: number;
  heat: number;
  first_published_at: string;
  countries: string[];
};

type WorldSource = { key: string; country: string };

type WorldData = {
  countries: CountryPoint[];
  sources: WorldSource[];
  stories: WorldStory[];
  totals: { countries: number; sources: number; multi_country: number };
};

const topo = worldData as unknown as { objects: { countries: unknown } };
const land = feature(topo as never, topo.objects.countries as never) as unknown as {
  features: { id?: string; properties?: { name?: string } }[];
};

const W = 960;
const H = 500;
const G = 520;

export default function WorldStrip({
  country,
  onCountry,
}: {
  country: string;
  onCountry: (code: string) => void;
}) {
  const { data } = useApi<WorldData>("/api/world", 60000);
  const [mode, setMode] = useState<"map" | "globe">("map");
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

  if (!data) {
    return (
      <section className="world-strip world-strip-loading">
        <div className="world-strip-head">
          <span className="mono k">GLOBAL COVERAGE</span>
          <span className="dim">正在读取全球信源…</span>
        </div>
      </section>
    );
  }

  const active = data.countries.find((c) => c.code === country) || null;
  const maxStories = Math.max(1, ...data.countries.map((c) => c.stories));
  const countryPoint = new Map(points.map((p) => [p.code, p]));

  const arcs = (() => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const story of data.stories) {
      const codes = story.countries.filter((c) => countryPoint.has(c));
      for (let i = 0; i < codes.length; i++) {
        for (let j = i + 1; j < codes.length; j++) {
          const key = codes[i] < codes[j] ? `${codes[i]}-${codes[j]}` : `${codes[j]}-${codes[i]}`;
          if (seen.has(key)) continue;
          seen.add(key);
          const a = countryPoint.get(codes[i])!;
          const b = countryPoint.get(codes[j])!;
          if (mode === "globe" && (geoDistance([a.lon, a.lat], [-rotation[0], -rotation[1]]) > Math.PI / 2 || geoDistance([b.lon, b.lat], [-rotation[0], -rotation[1]]) > Math.PI / 2)) continue;
          const interpolate = geoInterpolate([a.lon, a.lat], [b.lon, b.lat]);
          const line = { type: "LineString" as const, coordinates: Array.from({ length: 24 }, (_, i) => interpolate(i / 23)) };
          const d = path(line as never);
          if (d) out.push(d);
        }
      }
    }
    return out;
  })();

  const sourceDots = (() => {
    const counts = new Map<string, number>();
    const out: { key: string; country: string; x: number; y: number }[] = [];
    for (const source of data.sources) {
      const base = countryPoint.get(source.country);
      if (!base) continue;
      const idx = counts.get(source.country) || 0;
      counts.set(source.country, idx + 1);
      const total = Math.max(1, data.sources.filter((s) => s.country === source.country).length);
      const angle = (idx / total) * Math.PI * 2 + (source.key.length % 7) * 0.18;
      const radius = 12 + (idx % 3) * 4;
      out.push({
        key: source.key,
        country: source.country,
        x: base.x + Math.cos(angle) * radius,
        y: base.y + Math.sin(angle) * radius,
      });
    }
    return out;
  })();

  const labelCodes = new Set<string>();
  for (const p of [...points].sort((a, b) => b.stories - a.stories)) {
    if ([...labelCodes].some((code) => {
      const q = points.find((x) => x.code === code);
      return q && Math.abs(q.x - p.x) < 34 && Math.abs(q.y - p.y) < 11;
    })) continue;
    labelCodes.add(p.code);
  }

  function onPointerDown(e: React.PointerEvent<SVGSVGElement>) {
    if (mode !== "globe") return;
    e.preventDefault();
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
    <section className={`world-strip ${active ? "has-country" : ""}`} aria-label="全球信源分布">
      <div className="world-strip-head">
        <div>
          <span className="mono k">GLOBAL</span>
          <h2>全球信源</h2>
        </div>
        <div className="world-strip-actions">
          {active && (
            <button className="world-clear" onClick={() => onCountry("")}>
              {active.name} · 清除筛选 ×
            </button>
          )}
          <div className="world-toggle">
            <button className={mode === "map" ? "on" : ""} onClick={() => setMode("map")}>地图</button>
            <button className={mode === "globe" ? "on" : ""} onClick={() => setMode("globe")}>地球</button>
          </div>
        </div>
      </div>

      <div className="world-strip-grid">
        <div className="world-strip-map">
          <svg
            className={`world-map ${mode}`}
            viewBox={mode === "globe" ? `0 0 ${G} ${G}` : `0 0 ${W} ${H}`}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerLeave={onPointerUp}
            onDragStart={(e) => e.preventDefault()}
          >
            <defs>
              <radialGradient id="globe-fill-strip" cx="38%" cy="32%" r="75%">
                <stop offset="0%" stopColor="var(--surface)" stopOpacity="0.9" />
                <stop offset="100%" stopColor="var(--paper-3)" stopOpacity="0.7" />
              </radialGradient>
            </defs>
            {mode === "globe" && <circle cx={G / 2} cy={G / 2} r="232" fill="url(#globe-fill-strip)" className="world-sphere" />}
            <path className="world-sphere-line" d={path(sphere as never) || ""} />
            <path className="world-graticule" d={path(graticule) || ""} />
            {land.features.map((f, i) => (
              <path key={f.id || i} className="world-country" d={path(f as never) || ""} />
            ))}
            {mode === "map" && arcs.map((d, i) => <path key={i} className="world-arc" d={d} />)}
            {sourceDots.map((p) => <circle key={p.key} className="world-source-dot" cx={p.x} cy={p.y} r="1.6" />)}
            {points.map((p) => {
              const r = 3 + Math.min(9, Math.sqrt(p.stories) * 1.25);
              return (
                <g
                  key={p.code}
                  className={`world-marker ${country === p.code ? "active" : ""}`}
                  onClick={(e) => { e.stopPropagation(); onCountry(country === p.code ? "" : p.code); }}
                >
                  <circle cx={p.x} cy={p.y} r={r + 4} className="world-marker-halo" />
                  <circle cx={p.x} cy={p.y} r={r} className="world-marker-dot" />
                  {(labelCodes.has(p.code) || country === p.code) && (
                    <text x={p.x + r + 4} y={p.y + 3} className="world-marker-label">{p.code}</text>
                  )}
                  <title>{`${p.name} · ${p.stories} 个事件 / ${p.sources} 个信源`}</title>
                </g>
              );
            })}
          </svg>
          <div className="world-strip-caption">
            <span><i className="legend-dot" />圆圈 = 事件 · 细点 = 信源</span>
            <span>{mode === "globe" ? "拖动旋转地球" : "连线 = 多国共同报道 · 点击筛选"}</span>
          </div>
        </div>

        <div className="world-strip-side">
          <div className="world-strip-totals">
            <div><b>{data.totals.countries}</b><span>信源国家</span></div>
            <div><b>{data.totals.sources}</b><span>在地信源</span></div>
            <div><b>{data.totals.multi_country}</b><span>多国共同报道</span></div>
          </div>
          <div className="world-country-list compact">
            {data.countries.slice(0, 7).map((c) => (
              <button
                key={c.code}
                className={`world-country-row ${country === c.code ? "active" : ""}`}
                onClick={() => onCountry(country === c.code ? "" : c.code)}
              >
                <span className="world-country-code">{c.code}</span>
                <span className="world-country-name">{c.name}</span>
                <span className="world-country-bar"><i style={{ width: `${(c.stories / maxStories) * 100}%` }} /></span>
                <b>{c.stories}</b>
              </button>
            ))}
          </div>
          {data.stories.length > 0 && (
            <div className="world-strip-stories">
              <span className="mono k">GLOBAL STORIES</span>
              {data.stories.slice(0, 2).map((s) => (
                <Link key={s.id} to={`/story/${s.id}`} className="world-strip-story">
                  <span>{s.title_zh || s.title}</span>
                  <StatusBadge
                    status={s.status as "verified" | "mostly" | "disputed" | "unverified"}
                    solo={s.source_count <= 1}
                  />
                  <em>{s.countries.join(" / ")} · {timeAgo(s.first_published_at)}</em>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
