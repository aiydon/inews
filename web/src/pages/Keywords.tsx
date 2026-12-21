import { useEffect, useMemo, useState } from "react";
import { KeywordGraph, getJSON } from "../api";
import { Link, Loading, PageHeader } from "../components";
import KeywordGraphView from "../components/KeywordGraph";

type SuggestionMode = "one" | "multi" | "recent";

const SUGGESTION_MODES: { key: SuggestionMode; label: string }[] = [
  { key: "one", label: "直接关联" },
  { key: "multi", label: "多步关联" },
  { key: "recent", label: "近 24 小时" },
];

export default function Keywords() {
  const [graph, setGraph] = useState<KeywordGraph | null>(null);
  const [selected, setSelected] = useState("");
  const [mode, setMode] = useState<SuggestionMode>("one");
  const [msg, setMsg] = useState("");
  const [search, setSearch] = useState("");

  useEffect(() => {
    getJSON<KeywordGraph>("/api/keyword-graph")
      .then((data) => {
        setGraph(data);
        setSelected(data.roots[0] ?? data.nodes.find((n) => n.tier === "root")?.term ?? "");
      })
      .catch(() => setMsg("暂时无法读取关键词图谱"));
  }, []);

  const selectedNode = graph?.nodes.find((n) => n.term === selected) ?? null;
  const activeRoot = selectedNode
    ? selectedNode.tier === "root"
      ? selectedNode.term
      : selectedNode.parent
    : (graph?.roots[0] ?? "");
  const nodeSuggestions = graph
    ? graph.suggestions.filter((s) => s.anchor === selectedNode?.term)
    : [];
  const rootSuggestions = graph
    ? graph.suggestions.filter((s) => s.anchor === activeRoot)
    : [];
  const baseSuggestions = nodeSuggestions.length ? nodeSuggestions : rootSuggestions;
  const suggestions = baseSuggestions
    .filter((s) => {
      if (mode === "one") return s.hop !== 2;
      if (mode === "multi") return s.hop === 2;
      return (s.recent ?? 0) > 0;
    })
    .sort((a, b) => {
      if (mode === "recent") {
        return (b.recent ?? 0) - (a.recent ?? 0) || (b.count ?? 0) - (a.count ?? 0);
      }
      return (b.count ?? 0) - (a.count ?? 0) || (b.recent ?? 0) - (a.recent ?? 0);
    })
    .slice(0, 12);

  const matches = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!graph || !q) return [];
    return graph.nodes
      .filter((n) => n.term.toLowerCase().includes(q) || (n.domain || "").toLowerCase().includes(q))
      .slice(0, 8);
  }, [graph, search]);

  const emptyCopy: Record<SuggestionMode, string> = {
    one: `暂无与「${selectedNode?.term ?? "该词"}」直接共现的词。`,
    multi: `暂无与「${selectedNode?.term ?? "该词"}」多步关联的词。`,
    recent: "近 24 小时暂无新增关联词。",
  };

  const domainCount = graph?.roots.length ?? graph?.stats.roots ?? 0;
  const stats = [
    { label: "领域", value: domainCount },
    { label: "词条", value: graph?.stats.terms },
    { label: "关系", value: graph?.stats.links },
    { label: "事件", value: graph?.stats.stories },
  ];

  function submitSearch() {
    if (matches.length > 0) {
      setSelected(matches[0].term);
      setSearch("");
    }
  }

  return (
    <div className="page keywords-page">
      <PageHeader
        title="关键词"
        dek={`从 ${domainCount} 个领域向下派生，查看共现关系与近期新增联想。`}
        meta={
          <span>
            {stats.map((s) => `${s.label} ${s.value ?? 0}`).join(" · ")}
          </span>
        }
      />

      {msg && <div className="inline-error" role="alert">{msg}</div>}
      {!graph && !msg && <Loading label="正在读取关键词图谱" />}

      {graph && (
        <>
          <div className="keywords-toolbar">
            <div className="keyword-search-wrap">
              <input
                className="search"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") submitSearch();
                }}
                placeholder="搜索词条或领域"
                aria-label="搜索关键词"
              />
              {matches.length > 0 && (
                <div className="keyword-suggestions" role="listbox" aria-label="关键词搜索建议">
                  {matches.map((m) => (
                    <button
                      key={m.term}
                      type="button"
                      role="option"
                      aria-selected={selected === m.term}
                      onClick={() => {
                        setSelected(m.term);
                        setSearch("");
                      }}
                    >
                      <span>{m.term}</span>
                      <small>{m.domain || m.parent || (m.tier === "root" ? "领域" : "派生词")}</small>
                    </button>
                  ))}
                </div>
              )}
            </div>
            <label className="mobile-term-select">
              <span>选择词条</span>
              <select value={selected} onChange={(e) => setSelected(e.target.value)}>
                {graph.nodes.map((n) => (
                  <option key={n.term} value={n.term}>
                    {n.tier === "root" ? `领域 · ${n.term}` : `${n.domain || n.parent} · ${n.term}`}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => setSelected(graph.roots[0] ?? graph.nodes[0]?.term ?? "")}
            >
              复位焦点
            </button>
          </div>

          <div className="kwg-layout">
            <section className="kwg-panel">
              <div className="section-heading">
                <div className="section-heading-main">
                  <h2>共现关系</h2>
                </div>
                <p className="section-note">桌面显示关联度最高的 12 个派生词，移动端使用上方选择框与联想列表浏览全部词条。连线表示同一事件中的共现关系，颜色仅用于区分领域。</p>
              </div>
              <KeywordGraphView data={graph} selected={selected} onSelect={setSelected} />
            </section>

            <aside className="kwg-inspector" aria-label="关键词详情">
              {selectedNode ? (
                <>
                  <span className="eyebrow">{selectedNode.tier === "root" ? "领域词" : "派生词"}</span>
                  <h2 className="kwg-term">{selectedNode.term}</h2>
                  <div className="kwg-tier">
                    {selectedNode.tier !== "root" && (
                      <span>
                        所属领域{" "}
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => setSelected(selectedNode.domain || selectedNode.parent || "")}
                        >
                          {selectedNode.domain || selectedNode.parent || "未归类"}
                        </button>
                      </span>
                    )}
                    <span>{selectedNode.hits ?? 0} 个关联事件</span>
                  </div>
                  <Link
                    to={`/feed?keyword=${encodeURIComponent(selectedNode.term)}`}
                    className="btn-primary kwg-cta"
                  >
                    在信息流中筛选
                  </Link>
                  <div className="kwg-suggest">
                    <div className="kwg-suggest-head">
                      <b>继续联想</b>
                      <span>以「{selectedNode.term}」为锚点</span>
                    </div>
                    <div className="segmented segmented-sm" role="tablist" aria-label="联想方式">
                      {SUGGESTION_MODES.map((m) => (
                        <button
                          key={m.key}
                          type="button"
                          role="tab"
                          aria-selected={mode === m.key}
                          className={mode === m.key ? "is-active" : ""}
                          onClick={() => setMode(m.key)}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                    {suggestions.length ? (
                      <div className="kwg-suggest-list">
                        {suggestions.map((s) => {
                          const meta = [
                            s.recent ? `近 24 小时 ${s.recent}` : "",
                            s.tracked ? `图谱 ${s.count}` : `候选 ${s.count}`,
                          ]
                            .filter(Boolean)
                            .join(" · ");
                          return s.tracked ? (
                            <button
                              key={`${s.anchor}:${s.term}:tracked`}
                              type="button"
                              onClick={() => setSelected(s.term)}
                            >
                              <span>{s.term}</span>
                              <span>{meta}</span>
                            </button>
                          ) : (
                            <Link
                              key={`${s.anchor}:${s.term}:candidate`}
                              to={`/feed?keyword=${encodeURIComponent(s.term)}`}
                            >
                              <span>{s.term}</span>
                              <span>{meta}</span>
                            </Link>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="kwg-suggest-empty">{emptyCopy[mode]}</p>
                    )}
                  </div>
                </>
              ) : (
                <p className="kwg-suggest-empty">选择一个节点查看词条详情。</p>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
