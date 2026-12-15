import React, { useEffect, useState } from "react";
import { KeywordGraph, getJSON } from "../api";
import { Link, Loading, SectionTitle } from "../components";
import KeywordGraphView from "../components/KeywordGraph";

export default function Keywords() {
  const [graph, setGraph] = useState<KeywordGraph | null>(null);
  const [selected, setSelected] = useState("");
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
  const suggestions = (nodeSuggestions.length ? nodeSuggestions : rootSuggestions).slice(0, 8);

  const stats = [
    { label: "词条", value: graph?.stats.terms },
    { label: "关系", value: graph?.stats.links },
    { label: "事件", value: graph?.stats.stories },
  ];

  return (
    <div className="page keywords-page kwg-page">
      <div className="page-head compact">
        <div>
          <div className="hero-kicker">WATCHLIST</div>
          <h1>关键词图谱</h1>
        </div>
        <p className="page-dek">
          {graph
            ? `${graph.roots.length} 个根主题向下生长出派生词。点击节点查看关联事件，或沿共现词继续联想。`
            : "根主题向下生长出派生词。点击节点查看关联事件，或沿共现词继续联想。"}
        </p>
      </div>

      <div className="kwg-stats" aria-label="图谱统计">
        {stats.map((s) => (
          <div className="kwg-stat" key={s.label}>
            <b>{s.value ?? "—"}</b>
            <span>{s.label}</span>
          </div>
        ))}
      </div>

      {!graph && !msg && (
        <section className="panel">
          <SectionTitle k="LOADING">读取图谱</SectionTitle>
          <Loading label="读取关键词图谱" />
        </section>
      )}
      {msg && <div className="banner error">{msg}</div>}

      {graph && (
        <div className="kwg-layout">
          <section className="panel kwg-panel">
            <SectionTitle k="TOPOLOGY">关键词网络</SectionTitle>
            <p className="kwg-sub">节点大小 = 命中事件数 · 实线 = 隶属 · 虚线 = 共现</p>
            <KeywordGraphView data={graph} selected={selected} onSelect={setSelected} />
          </section>

          <aside className="panel kwg-inspector" aria-label="关键词详情">
            {selectedNode ? (
              <>
                <h2 className="kwg-term">{selectedNode.term}</h2>
                <div className="kwg-tier">
                  <span className="tag">
                    {selectedNode.tier === "root" ? "根主题" : "派生词"}
                  </span>
                  {selectedNode.tier !== "root" && (
                    <span>
                      <button
                        type="button"
                        className="kwg-parent-link"
                        onClick={() => setSelected(selectedNode.parent)}
                      >
                        {selectedNode.parent || "未归类"}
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
                  <span>FEED →</span>
                </Link>
                <div className="kwg-suggest">
                  <div className="kwg-suggest-head">
                    <b>继续联想</b>
                    <span>{selectedNode.term} · 共现联想</span>
                  </div>
                  {suggestions.length ? (
                    <div className="kwg-suggest-list">
                      {suggestions.map((s) => (
                        s.tracked ? (
                          <button
                            key={`${s.anchor}:${s.term}:tracked`}
                            type="button"
                            onClick={() => setSelected(s.term)}
                          >
                            <span>{s.term}</span>
                            <span>图谱 ×{s.count}</span>
                          </button>
                        ) : (
                          <Link
                            key={`${s.anchor}:${s.term}:candidate`}
                            to={`/feed?keyword=${encodeURIComponent(s.term)}`}
                          >
                            <span>{s.term}</span>
                            <span>候选 ×{s.count}</span>
                          </Link>
                        )
                      ))}
                    </div>
                  ) : (
                    <p className="kwg-suggest-empty">
                      还没有共现词建议。再跑几轮采集后，与「{selectedNode.term}」同时出现的词会出现在这里。
                    </p>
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
