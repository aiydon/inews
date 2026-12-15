import { useEffect, useState } from "react";
import { KeywordGraph, getJSON } from "../api";
import { Link, Loading, SectionTitle } from "../components";
import KeywordGraphView from "../components/KeywordGraph";

type SuggestionMode = "one" | "multi" | "recent";

const SUGGESTION_MODES: { key: SuggestionMode; label: string }[] = [
  { key: "one", label: "一步" },
  { key: "multi", label: "多步" },
  { key: "recent", label: "实时" },
];

export default function Keywords() {
  const [graph, setGraph] = useState<KeywordGraph | null>(null);
  const [selected, setSelected] = useState("");
  const [mode, setMode] = useState<SuggestionMode>("one");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    getJSON<KeywordGraph>("/api/keyword-graph")
      .then((data) => {
        setGraph(data);
        setSelected(data.roots[0] ?? data.nodes.find((n) => n.tier === "root")?.term ?? "");
      })
      .catch((e) => setMsg(String(e.message || e)));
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

  const emptyCopy: Record<SuggestionMode, string> = {
    one: `还没有直接共现词建议。继续采集后，与 ${selectedNode?.term ?? "该词"} 同时出现的词会显示在这里。`,
    multi: `还没有多步关联建议。图谱扩展后，与 ${selectedNode?.term ?? "该词"} 间接相关的词会显示在这里。`,
    recent: `近 24 小时暂无新增关联词。与 ${selectedNode?.term ?? "该词"} 相关的新词出现后会显示在这里。`,
  };

  const stats = [
    { label: "领域", value: graph?.stats.roots },
    { label: "词条", value: graph?.stats.terms },
    { label: "关系", value: graph?.stats.links },
    { label: "事件", value: graph?.stats.stories },
  ];

  return (
    <div className="page keywords-page kwg-page">
      <div className="page-head compact single">
        <div>
          <h1>关键词</h1>
        </div>
      </div>

      <div className="kwg-stats" aria-label="图谱统计">
        {stats.map((s) => (
          <div className="kwg-stat" key={s.label}>
            <b>{s.value ?? "暂无"}</b>
            <span>{s.label}</span>
          </div>
        ))}
      </div>

      {!graph && !msg && (
        <section className="panel">
          <SectionTitle k="加载中">读取图谱</SectionTitle>
          <Loading label="读取关键词图谱" />
        </section>
      )}
      {msg && <div className="banner error">{msg}</div>}

      {graph && (
        <div className="kwg-layout">
          <section className="panel kwg-panel">
            <SectionTitle k="网络结构">关键词网络</SectionTitle>
            <KeywordGraphView data={graph} selected={selected} onSelect={setSelected} />
          </section>

          <aside className="panel kwg-inspector" aria-label="关键词详情">
            {selectedNode ? (
              <>
                <h2 className="kwg-term">{selectedNode.term}</h2>
                <div className="kwg-tier">
                  <span className="tag">
                    {selectedNode.tier === "root" ? "领域" : "派生词"}
                  </span>
                  {selectedNode.tier !== "root" && (
                    <span>
                      <span className="dim">领域 </span>
                      <button
                        type="button"
                        className="kwg-parent-link"
                        onClick={() => setSelected(selectedNode.parent || selectedNode.domain || "")}
                      >
                        {selectedNode.domain || selectedNode.parent || "未归类"}
                      </button>
                    </span>
                  )}
                </div>
                <div className="kwg-hits">
                  <b>{selectedNode.hits ?? 0}</b>
                  <span>关联事件</span>
                </div>
                <Link
                  to={`/feed?keyword=${encodeURIComponent(selectedNode.term)}`}
                  className="kwg-cta"
                >
                  <span>筛选此关键词</span>
                  <span>查看信息流</span>
                </Link>
                <div className="kwg-suggest">
                  <div className="kwg-suggest-head">
                    <b>继续联想</b>
                    <span>{selectedNode.term} · 共现联想</span>
                  </div>
                  <div className="kwg-mode-tabs" role="tablist" aria-label="联想方式">
                    {SUGGESTION_MODES.map((m) => (
                      <button
                        key={m.key}
                        type="button"
                        role="tab"
                        aria-selected={mode === m.key}
                        className={mode === m.key ? "on" : ""}
                        onClick={() => setMode(m.key)}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                  {suggestions.length ? (
                    <div className="kwg-suggest-list">
                      {suggestions.map((s) => {
                        const countLabel = s.tracked ? `图谱 ${s.count}` : `候选 ${s.count}`;
                        const recentLabel = mode === "recent" && (s.recent ?? 0) > 0 ? `24h ${s.recent} · ` : "";
                        const meta = `${recentLabel}${countLabel}`;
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
      )}
    </div>
  );
}
