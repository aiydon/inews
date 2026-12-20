import { useEffect, useMemo, useState } from "react";
import { getJSON, useApi, type SemanticRelated } from "../api";
import { Empty, Link, Loading, PageHeader, SectionTitle } from "../components";

type VectorPoint = {
  id: number;
  title: string;
  summary: string;
  domain: string;
  category: string;
  status: string;
  cluster_id: number;
  cluster_label: string;
  x: number;
  y: number;
  url: string;
};

type VectorCluster = { id: number; domain: string; label: string; size: number };
type VectorDomain = { domain: string; size: number };
type VectorMapData = {
  total: number;
  limit: number;
  domain: string;
  points: VectorPoint[];
  clusters: VectorCluster[];
  domains: VectorDomain[];
};

type VectorStatus = {
  configured: boolean;
  indexed: number;
  eligible: number;
  pending: number;
  domains: number;
  clusters: number;
  model: string;
  dim: number;
  last_indexed_at: string;
};

const COLORS = [
  "var(--accent)",
  "var(--series-blue)",
  "var(--series-green)",
  "var(--series-amber)",
  "var(--series-purple)",
  "var(--series-rose)",
  "var(--series-teal)",
  "var(--series-olive)",
];

function colorFor(domain: string, domains: string[]): string {
  const index = Math.max(0, domains.indexOf(domain));
  return COLORS[index % COLORS.length];
}

export default function Vectors() {
  const { data: initialMap, error: mapError, reload } = useApi<VectorMapData>("/api/vectors/map?limit=800");
  const { data: status } = useApi<VectorStatus>("/api/vectors/status", 15000);
  const [domain, setDomain] = useState("");
  const [map, setMap] = useState<VectorMapData | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [related, setRelated] = useState<SemanticRelated[]>([]);
  const [relatedLoading, setRelatedLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [searchHits, setSearchHits] = useState<SemanticRelated[]>([]);
  const [searchMsg, setSearchMsg] = useState("");
  const [visibleCount, setVisibleCount] = useState(80);
  const [view, setView] = useState<"map" | "list">(() =>
    typeof window !== "undefined" && window.matchMedia("(max-width: 760px)").matches ? "list" : "map",
  );

  useEffect(() => {
    setMap(initialMap);
  }, [initialMap]);

  useEffect(() => {
    const url = `/api/vectors/map?limit=800${domain ? `&domain=${encodeURIComponent(domain)}` : ""}`;
    getJSON<VectorMapData>(url).then((d) => setMap(d)).catch(() => undefined);
    setVisibleCount(80);
  }, [domain]);

  useEffect(() => {
    if (selectedId === null) {
      setRelated([]);
      return;
    }
    setRelatedLoading(true);
    getJSON<{ items: SemanticRelated[] }>(`/api/vectors/related/${selectedId}?limit=8`)
      .then((d) => setRelated(d.items || []))
      .catch(() => setRelated([]))
      .finally(() => setRelatedLoading(false));
  }, [selectedId]);

  const selected = useMemo(
    () => map?.points.find((p) => p.id === selectedId) || null,
    [map, selectedId],
  );
  const domainNames = useMemo(() => (map?.domains || []).map((d) => d.domain), [map]);
  const points = map?.points || [];

  const runSearch = async () => {
    const q = query.trim();
    if (!q) return;
    setSearchMsg("");
    try {
      const d = await getJSON<{ hits: SemanticRelated[]; query_domain: string }>(
        `/api/vectors/search?q=${encodeURIComponent(q)}&limit=10`,
      );
      setSearchHits(d.hits || []);
      setSearchMsg(d.query_domain ? `查询领域：${d.query_domain}` : "语义检索结果");
    } catch {
      setSearchMsg("语义检索暂时不可用，请稍后重试。");
    }
  };

  return (
    <div className="page vectors-page">
      <PageHeader
        title="语义图谱"
        dek="基于本地向量展示事件聚类与相似文章，仅作关联探索，不替代事实核查。"
        meta={
          status ? (
            <span>
              已索引 {status.indexed} 条 · 待索引 {status.pending} 条 · {status.domains} 个领域 ·{" "}
              {status.clusters} 个聚类 · 模型 {status.model || "未标注"}
            </span>
          ) : undefined
        }
        actions={
          <button
            type="button"
            className="btn-quiet"
            onClick={() => {
              reload();
              getJSON<VectorMapData>(
                `/api/vectors/map?limit=800${domain ? `&domain=${encodeURIComponent(domain)}` : ""}`,
              ).then(setMap);
            }}
          >
            刷新
          </button>
        }
      />

      {mapError && <div className="inline-error" role="alert">暂时无法读取语义图谱。</div>}
      {status && !status.configured && (
        <div className="inline-error" role="alert">
          向量索引尚未配置，当前无法生成相关性分析。
        </div>
      )}

      <div className="vectors-toolbar">
        <div className="topic-tabs" aria-label="领域筛选">
          <button type="button" className={!domain ? "is-active" : ""} onClick={() => setDomain("")}>
            全部 <span>{map?.total ?? 0}</span>
          </button>
          {(map?.domains || []).map((d) => (
            <button
              type="button"
              key={d.domain}
              className={domain === d.domain ? "is-active" : ""}
              onClick={() => setDomain(d.domain)}
            >
              {d.domain} <span>{d.size}</span>
            </button>
          ))}
        </div>
        <div className="vectors-actions">
          <div className="segmented segmented-sm" role="group" aria-label="图谱显示方式">
            <button
              type="button"
              className={view === "map" ? "is-active" : ""}
              aria-pressed={view === "map"}
              onClick={() => setView("map")}
            >
              地图
            </button>
            <button
              type="button"
              className={view === "list" ? "is-active" : ""}
              aria-pressed={view === "list"}
              onClick={() => setView("list")}
            >
              列表
            </button>
          </div>
          <div className="vectors-search">
            <input
              className="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") runSearch();
              }}
              placeholder="搜索相关事件"
              aria-label="语义搜索事件"
            />
            <button type="button" className="btn-primary" onClick={runSearch}>
              搜索
            </button>
          </div>
        </div>
      </div>

      {!map && !mapError && <Loading label="正在读取语义图谱" />}
      {map && points.length === 0 && (
        <Empty title="尚无向量数据" sub="索引完成后可在这里查看事件聚类与语义相关文章。" />
      )}

      {map && points.length > 0 && (
        <div className="vectors-layout">
          <section className="vectors-main">
            {view === "map" ? (
              <>
                <div className="section-heading">
                  <div className="section-heading-main">
                    <h2>主题地图</h2>
                  </div>
                  <p className="section-note">颜色表示领域；点越接近表示向量语义越相近。</p>
                </div>
                <div className="vectors-map-scroll">
                  <svg className="vectors-map" viewBox="0 0 800 520" role="img" aria-label="事件向量聚类地图">
                    <line x1="400" y1="20" x2="400" y2="500" className="vectors-axis" />
                    <line x1="20" y1="260" x2="780" y2="260" className="vectors-axis" />
                    {[...points]
                      .sort((a, b) => Number(a.id === selectedId) - Number(b.id === selectedId))
                      .map((p) => {
                        const active = selectedId === p.id;
                        const cx = 400 + p.x * 360;
                        const cy = 260 - p.y * 220;
                        return (
                          <g
                            key={p.id}
                            className={`vectors-point-group${active ? " is-selected" : ""}`}
                            tabIndex={0}
                            role="button"
                            aria-label={`${p.title}，${p.domain}`}
                            onClick={() => setSelectedId(p.id)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                setSelectedId(p.id);
                              }
                            }}
                          >
                            <title>{p.domain} · {p.title}</title>
                            {active && <circle className="vectors-point-halo" cx={cx} cy={cy} r={13} />}
                            <circle
                              cx={cx}
                              cy={cy}
                              r={active ? 7.5 : 4.8}
                              className="vectors-point"
                              style={{ fill: colorFor(p.domain, domainNames) }}
                            />
                            {active && (
                              <text
                                className="vectors-point-label"
                                x={cx > 600 ? cx - 14 : cx + 14}
                                y={cy + 4}
                                textAnchor={cx > 600 ? "end" : "start"}
                              >
                                {p.title.length > 18 ? `${p.title.slice(0, 17)}…` : p.title}
                              </text>
                            )}
                          </g>
                        );
                      })}
                  </svg>
                </div>
              </>
            ) : (
              <>
                <div className="section-heading">
                  <div className="section-heading-main">
                    <h2>事件列表</h2>
                  </div>
                  <p className="section-note">按领域筛选后点击事件查看相关文章。</p>
                </div>
                <div className="vectors-point-list" role="listbox" aria-label="事件列表">
                  {points.slice(0, visibleCount).map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      role="option"
                      aria-selected={selectedId === p.id}
                      className={`vectors-point-row${selectedId === p.id ? " is-selected" : ""}`}
                      onClick={() => setSelectedId(p.id)}
                    >
                      <i style={{ background: colorFor(p.domain, domainNames) }} aria-hidden="true" />
                      <span>{p.title}</span>
                      <small>{p.domain} · {p.cluster_label || "未聚类"}</small>
                    </button>
                  ))}
                  {points.length > visibleCount && (
                    <button
                      type="button"
                      className="load-more-btn"
                      onClick={() => setVisibleCount((n) => n + 80)}
                    >
                      显示更多事件（剩余 {points.length - visibleCount} 条）
                    </button>
                  )}
                </div>
              </>
            )}
            <div className="vectors-legend">
              {domainNames.map((d) => (
                <span key={d}>
                  <i style={{ background: colorFor(d, domainNames) }} />
                  {d}
                </span>
              ))}
            </div>
          </section>

          <aside className={`vectors-side${selected ? " has-selection" : ""}`}>
            {selected ? (
              <>
                <span className="eyebrow">当前选中</span>
                <h2>{selected.title}</h2>
                <p>{selected.summary}</p>
                <div className="vectors-selected-meta">
                  <span>{selected.domain} · {selected.cluster_label || "未聚类"}</span>
                  <Link to={`/story/${selected.id}`} className="btn-primary">
                    查看事件档案
                  </Link>
                </div>
                <div className="vectors-related">
                  <h3>相关文章</h3>
                  {relatedLoading && <Loading label="正在计算相关文章" />}
                  {!relatedLoading && related.length === 0 && <p className="dim">暂无相关结果。</p>}
                  {related.map((r) => (
                    <Link key={r.id} to={`/story/${r.id}`} className="vectors-related-item">
                      <span>{r.title}</span>
                      <small>
                        {r.domain} · {r.same_domain ? "同领域" : "跨领域"} · 相似度 {r.score.toFixed(2)}
                      </small>
                    </Link>
                  ))}
                </div>
              </>
            ) : (
              <div className="vectors-hint">
                <h2>如何阅读</h2>
                <p>选择地图或列表中的事件，可查看所属领域、聚类与语义相关文章。相似度只说明向量距离，不代表事实成立。</p>
              </div>
            )}
          </aside>
        </div>
      )}

      {searchMsg && (
        <section className="vectors-search-results">
          <SectionTitle k="语义检索">{searchMsg}</SectionTitle>
          {searchHits.length === 0 && <p className="dim">没有匹配事件。</p>}
          <div className="vectors-hit-list">
            {searchHits.map((h) => (
              <Link key={h.id} to={`/story/${h.id}`} className="vectors-related-item">
                <span>{h.title}</span>
                <small>{h.domain} · 相似度 {h.score.toFixed(3)}</small>
              </Link>
            ))}
          </div>
        </section>
      )}

      {map && (map.clusters || []).length > 0 && (
        <section className="vectors-clusters">
          <SectionTitle k="聚类">主题簇</SectionTitle>
          <div className="vectors-cluster-list">
            {(map.clusters || []).slice(0, 24).map((c) => (
              <div className="vectors-cluster" key={c.id}>
                <b>{c.label}</b>
                <span>{c.domain} · {c.size} 条事件</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
