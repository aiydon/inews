import { useEffect, useMemo, useState } from "react";
import { getJSON, useApi } from "../api";
import { Empty, Link, Loading, SectionTitle } from "../components";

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

type RelatedItem = {
  id: number;
  title: string;
  summary: string;
  domain: string;
  same_domain: boolean;
  score: number;
  status: string;
  cluster_label: string;
  url: string;
};

type SearchHit = RelatedItem;

const COLORS = ["var(--accent)", "var(--blue)", "var(--green)", "var(--amber)", "var(--red)", "#8b5cf6", "#0f766e", "#b45309"];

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
  const [related, setRelated] = useState<RelatedItem[]>([]);
  const [relatedLoading, setRelatedLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchMsg, setSearchMsg] = useState("");

  useEffect(() => {
    setMap(initialMap);
  }, [initialMap]);

  useEffect(() => {
    const url = `/api/vectors/map?limit=800${domain ? `&domain=${encodeURIComponent(domain)}` : ""}`;
    getJSON<VectorMapData>(url).then((d) => setMap(d)).catch(() => undefined);
  }, [domain]);

  useEffect(() => {
    if (selectedId === null) {
      setRelated([]);
      return;
    }
    setRelatedLoading(true);
    getJSON<{ items: RelatedItem[] }>(`/api/vectors/related/${selectedId}?limit=8`)
      .then((d) => setRelated(d.items || []))
      .catch(() => setRelated([]))
      .finally(() => setRelatedLoading(false));
  }, [selectedId]);

  const selected = useMemo(
    () => map?.points.find((p) => p.id === selectedId) || null,
    [map, selectedId],
  );
  const domainNames = useMemo(() => (map?.domains || []).map((d) => d.domain), [map]);

  const runSearch = async () => {
    const q = query.trim();
    if (!q) return;
    setSearchMsg("");
    try {
      const d = await getJSON<{ hits: SearchHit[]; query_domain: string }>(
        `/api/vectors/search?q=${encodeURIComponent(q)}&limit=10`,
      );
      setSearchHits(d.hits || []);
      setSearchMsg(d.query_domain ? `查询领域：${d.query_domain}` : "语义检索");
    } catch (e) {
      setSearchMsg(String((e as Error).message || e));
    }
  };

  const points = map?.points || [];
  const statCards = [
    { label: "已索引", value: status?.indexed ?? map?.total ?? 0 },
    { label: "待索引", value: status?.pending ?? 0 },
    { label: "领域", value: status?.domains ?? map?.domains.length ?? 0 },
    { label: "聚类", value: status?.clusters ?? map?.clusters.length ?? 0 },
  ];

  return (
    <div className="page vectors-page">
      <div className="page-head compact">
        <div>
          <h1>语义图谱</h1>
          <p className="page-dek">本地向量 · 领域正交 · 相关文章</p>
        </div>
        <button type="button" className="btn-ghost" onClick={() => { reload(); getJSON<VectorMapData>(`/api/vectors/map?limit=800${domain ? `&domain=${encodeURIComponent(domain)}` : ""}`).then(setMap); }}>
          刷新
        </button>
      </div>

      <div className="vectors-stats">
        {statCards.map((s) => (
          <div className="vectors-stat" key={s.label}>
            <b>{s.value}</b>
            <span>{s.label}</span>
          </div>
        ))}
      </div>

      {mapError && <div className="banner error">{mapError}</div>}
      {status && !status.configured && (
        <div className="banner error">向量服务尚未配置：请在本地 .env 配置 EMBED_BASE_URL，然后运行 make embed。</div>
      )}

      <div className="vectors-toolbar">
        <div className="vectors-domains" aria-label="领域筛选">
          <button type="button" className={!domain ? "on" : ""} onClick={() => setDomain("")}>全部</button>
          {(map?.domains || []).map((d) => (
            <button
              type="button"
              key={d.domain}
              className={domain === d.domain ? "on" : ""}
              onClick={() => setDomain(d.domain)}
            >
              {d.domain} <small>{d.size}</small>
            </button>
          ))}
        </div>
        <div className="vectors-search">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") runSearch(); }}
            placeholder="语义搜索事件..."
            aria-label="语义搜索事件"
          />
          <button type="button" className="btn" onClick={runSearch}>搜索</button>
        </div>
      </div>

      {!map && !mapError && <section className="panel"><Loading label="读取语义地图" /></section>}
      {map && points.length === 0 && (
        <section className="panel">
          <Empty title="尚无向量" sub="配置 EMBED_BASE_URL 后运行 make embed，系统会为 verified / mostly 事件生成本地向量。" />
        </section>
      )}

      {map && points.length > 0 && (
        <div className="vectors-layout">
          <section className="panel vectors-map-panel">
            <SectionTitle k="主题地图">事件聚类分布</SectionTitle>
            <div className="vectors-map-scroll">
              <svg className="vectors-map" viewBox="0 0 800 520" role="img" aria-label="事件向量聚类地图">
                <line x1="400" y1="20" x2="400" y2="500" className="vectors-grid" />
                <line x1="20" y1="260" x2="780" y2="260" className="vectors-grid" />
                {points.map((p) => {
                  const active = selectedId === p.id;
                  return (
                    <circle
                      key={p.id}
                      cx={400 + p.x * 360}
                      cy={260 - p.y * 220}
                      r={active ? 8 : 5}
                      tabIndex={0}
                      role="button"
                      aria-label={p.title}
                      className={`vectors-point ${active ? "selected" : ""}`}
                      style={{ fill: colorFor(p.domain, domainNames) }}
                      onClick={() => setSelectedId(p.id)}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") setSelectedId(p.id); }}
                    >
                      <title>{p.domain} · {p.title}</title>
                    </circle>
                  );
                })}
              </svg>
            </div>
            <div className="vectors-legend">
              {domainNames.map((d) => (
                <span key={d}><i style={{ background: colorFor(d, domainNames) }} />{d}</span>
              ))}
            </div>
          </section>

          <aside className="panel vectors-side">
            {selected ? (
              <>
                <div className="vectors-selected">
                  <span className="tag">{selected.domain}</span>
                  <h2>{selected.title}</h2>
                  <p>{selected.summary}</p>
                  <div className="vectors-selected-meta">
                    <span>{selected.cluster_label || "未聚类"}</span>
                    <Link to={`/story/${selected.id}`}>查看详情</Link>
                  </div>
                </div>
                <div className="vectors-related">
                  <div className="section-title"><span className="k">相关</span><h2>相关文章</h2></div>
                  {relatedLoading && <Loading label="计算相关文章" />}
                  {!relatedLoading && related.length === 0 && <p className="dim">暂无相关结果。</p>}
                  {related.map((r) => (
                    <Link key={r.id} to={`/story/${r.id}`} className="vectors-related-item">
                      <span>{r.title}</span>
                      <small>{r.domain} · {r.same_domain ? "同领域" : "跨领域"} · {r.score.toFixed(2)}</small>
                    </Link>
                  ))}
                </div>
              </>
            ) : (
              <div className="vectors-hint">
                <span className="mono k">提示</span>
                <p>点击地图上的点查看事件、同步聚类和相关文章。颜色代表领域，点越接近表示语义越相近。</p>
              </div>
            )}
          </aside>
        </div>
      )}

      {searchMsg && (
        <section className="panel vectors-search-results">
          <SectionTitle k="检索">{searchMsg}</SectionTitle>
          {searchHits.length === 0 && <p className="dim">没有匹配事件。</p>}
          <div className="vectors-hit-list">
            {searchHits.map((h) => (
              <Link key={h.id} to={`/story/${h.id}`} className="vectors-related-item">
                <span>{h.title}</span>
                <small>{h.domain} · {h.score.toFixed(3)}</small>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="panel vectors-clusters">
        <SectionTitle k="聚类">主题簇</SectionTitle>
        <div className="vectors-cluster-list">
          {(map?.clusters || []).slice(0, 24).map((c) => (
            <div className="vectors-cluster" key={c.id}>
              <b>{c.label}</b>
              <span>{c.domain} · {c.size} 条</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
