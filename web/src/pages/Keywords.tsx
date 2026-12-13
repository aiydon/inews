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
  const suggestions = graph
    ? graph.suggestions
        .filter((s) => s.root === activeRoot)
        .sort((a, b) => b.count - a.count)
        .slice(0, 8)
    : [];

  const stats = [
    { label: "词条 / TOPICS", value: graph?.stats.terms },
    { label: "根主题 / ROOTS", value: graph?.stats.roots },
    { label: "关系 / LINKS", value: graph?.stats.links },
    { label: "事件 / STORIES", value: graph?.stats.stories },
  ];

  return (
    <div className="page keywords-page kwg-page">
      <div className="page-head">
        <div>
          <div className="hero-kicker">
            <span className="rule" />
            WATCHLIST GRAPH
          </div>
          <h1>
            关键词，
            <br />
            正在连成一张网。
          </h1>
        </div>
        <div>
          <p className="page-dek">
            AI、数学、政治、经济、文化五个根主题，向下生长出派生词。实线表示隶属，
            淡虚线表示根主题在同一批事件中共同出现。点击任意节点查看词条，再跳转到信息流筛选。
          </p>
          <div className="kwg-readonly-badge">只读视图 · READ ONLY</div>
        </div>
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
            <p className="kwg-sub">
              径向布局：内环与外环为各根主题下的派生词，节点大小反映命中事件数。
              点击根节点或派生词切换右侧详情；图谱只读，不提供新增、停用或改词入口。
            </p>
            <KeywordGraphView data={graph} selected={selected} onSelect={setSelected} />
          </section>

          <aside className="panel kwg-inspector" aria-label="关键词详情">
            {selectedNode ? (
              <>
                <div className="kwg-kicker">
                  <span>INSPECTOR</span>
                  <em>只读</em>
                </div>
                <h2 className="kwg-term">{selectedNode.term}</h2>
                <div className="kwg-tier">
                  <span className="tag">
                    {selectedNode.tier === "root" ? "根主题" : "派生词"}
                  </span>
                  {selectedNode.tier === "root" ? (
                    <span>顶层 · 汇总全部子孙命中</span>
                  ) : (
                    <span>
                      隶属于{" "}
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
                <p className={`kwg-note ${selectedNode.note ? "" : "empty"}`}>
                  {selectedNode.note || "暂无备注；词条说明由后台维护。"}
                </p>
                <div className="kwg-hits">
                  <b>{selectedNode.hits ?? 0}</b>
                  <span>关联事件 / STORIES</span>
                </div>
                <div className="kwg-readonly">
                  只读视图：此页仅浏览关键词图谱，不新增、不修改、不触发采集；词条由后台维护。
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
                    <span>{activeRoot} · 共现未收录</span>
                  </div>
                  {suggestions.length ? (
                    <div className="kwg-suggest-list">
                      {suggestions.map((s) => (
                        <Link
                          key={`${s.root}:${s.term}`}
                          to={`/feed?keyword=${encodeURIComponent(s.term)}`}
                        >
                          <span>{s.term}</span>
                          <span>×{s.count}</span>
                        </Link>
                      ))}
                    </div>
                  ) : (
                    <p className="kwg-suggest-empty">
                      还没有共现词建议。再跑几轮采集后，与「{activeRoot}」同时出现的未收录标签会出现在这里。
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
