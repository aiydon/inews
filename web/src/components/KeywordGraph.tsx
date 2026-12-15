import React, { useMemo } from "react";
import type { KeywordGraph, KeywordGraphNode } from "../api";
// @ts-ignore — Bun inlines the stylesheet as text, keeping the bundle self-contained.
import graphStyles from "../keyword-graph.css" with { type: "text" };

const ROOT_FALLBACK = [
  "AI", "数学", "政治", "经济", "文化", "科技", "科学", "社会", "区域", "军事",
];
const PALETTE = [
  "#c0431f", "#2f5368", "#1f6b4a", "#9c6a10", "#76506b",
  "#3f6f89", "#8a5a2b", "#5f6f34", "#8c3b5a", "#5b4b8a",
];
const CENTER_X = 460;
const CENTER_Y = 330;
const ROOT_RADIUS = 110;
const INNER_RADIUS = 148;
const MID_RADIUS = 178;
const OUTER_RADIUS = 208;
const SINGLE_RADIUS = 178;
const SECTOR_GAP = (Math.PI * 2 * 5) / 360;
const CHILD_LABEL_MAX = 10;

type PlacedNode = KeywordGraphNode & {
  x: number;
  y: number;
  angle: number;
  root: string;
  color: string;
  rank?: number;
};

type ParentEdge = {
  key: string;
  path: string;
  root: string;
  term: string;
};

type CooccurEdge = {
  key: string;
  path: string;
  source: string;
  target: string;
  weight: number;
};

function truncate(term: string, max: number) {
  return term.length > max ? `${term.slice(0, max - 1)}…` : term;
}

function parentPath(root: PlacedNode, child: PlacedNode, index: number) {
  const dx = child.x - root.x;
  const dy = child.y - root.y;
  const dist = Math.hypot(dx, dy) || 1;
  const nx = -dy / dist;
  const ny = dx / dist;
  const bend = (index % 2 === 0 ? 1 : -1) * Math.min(9, dist * 0.045);
  const cx = (root.x + child.x) / 2 + nx * bend;
  const cy = (root.y + child.y) / 2 + ny * bend;
  return `M${root.x.toFixed(1)},${root.y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${child.x.toFixed(1)},${child.y.toFixed(1)}`;
}

function cooccurPath(a: PlacedNode, b: PlacedNode) {
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  const cx = mx + (CENTER_X - mx) * 0.28;
  const cy = my + (CENTER_Y - my) * 0.28;
  return `M${a.x.toFixed(1)},${a.y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`;
}

function buildLayout(data: KeywordGraph) {
  const roots = data.roots.length ? data.roots : ROOT_FALLBACK;
  const byTerm = new Map(data.nodes.map((n) => [n.term, n]));
  const rootSet = new Set(roots);

  const childrenByRoot = new Map<string, KeywordGraphNode[]>();
  roots.forEach((term) => {
    childrenByRoot.set(
      term,
      data.nodes
        .filter((n) => n.parent === term && !rootSet.has(n.term))
        .sort((a, b) => b.hits - a.hits || a.term.localeCompare(b.term, "zh-CN")),
    );
  });
  const counts = roots.map((term) => childrenByRoot.get(term)?.length ?? 0);

  // Give each root a sector proportional to its child count, but keep empty
  // clusters wide enough to hold a root label. The fixed gaps keep neighboring
  // clusters visually separate while still using the full 360°.
  const usable = Math.PI * 2 - SECTOR_GAP * roots.length;
  const weights = counts.map((count) => Math.max(count, 2));
  const weightTotal = weights.reduce((sum, weight) => sum + weight, 0) || 1;
  const spans = weights.map((weight) => (weight / weightTotal) * usable);

  let cursor = -Math.PI / 2 - (spans[0] ?? 0) / 2;
  const sectors = spans.map((span) => {
    const start = cursor;
    const center = start + span / 2;
    cursor += span + SECTOR_GAP;
    return { start, center, span };
  });

  const rootNodes: PlacedNode[] = roots.map((term, i) => {
    const node: KeywordGraphNode = byTerm.get(term) ?? {
      term,
      parent: "",
      tier: "root",
      note: "",
      enabled: 1,
      hits: 0,
    };
    const angle = sectors[i]?.center ?? -Math.PI / 2;
    return {
      ...node,
      tier: "root",
      parent: "",
      x: CENTER_X + Math.cos(angle) * ROOT_RADIUS,
      y: CENTER_Y + Math.sin(angle) * ROOT_RADIUS,
      angle,
      root: term,
      color: PALETTE[i % PALETTE.length],
    };
  });
  const rootPos = new Map(rootNodes.map((n) => [n.term, n]));

  const childNodes: PlacedNode[] = [];
  const parentEdges: ParentEdge[] = [];

  rootNodes.forEach((root, rootIndex) => {
    const children = childrenByRoot.get(root.term) ?? [];
    if (!children.length) return;

    const sector = sectors[rootIndex];
    const childSpan = sector.span * 0.9;
    const ringCount = children.length > 16 ? 3 : children.length > 8 ? 2 : 1;
    const step = children.length > 1 ? childSpan / (children.length - 1) : 0;
    let childIndex = 0;

    children.forEach((node, i) => {
      // Alternate radii for large clusters so adjacent labels are not only
      // angularly separated but also offset by a full ring gap.
      const ringIndex = ringCount > 1 ? i % ringCount : 0;
      const radius =
        ringCount === 3
          ? [INNER_RADIUS, MID_RADIUS, OUTER_RADIUS][ringIndex]
          : ringCount === 2
            ? ringIndex === 0
              ? INNER_RADIUS
              : OUTER_RADIUS
            : SINGLE_RADIUS;
      const angle =
        children.length > 1 ? sector.center - childSpan / 2 + i * step : sector.center;
      const placed: PlacedNode = {
        ...node,
        x: CENTER_X + Math.cos(angle) * radius,
        y: CENTER_Y + Math.sin(angle) * radius,
        angle,
        root: root.term,
        color: root.color,
        rank: i,
      };
      childNodes.push(placed);
      parentEdges.push({
        key: `${root.term}->${node.term}`,
        path: parentPath(root, placed, ringIndex * 5 + childIndex + rootIndex),
        root: root.term,
        term: node.term,
      });
      childIndex += 1;
    });
  });

  const cooccurEdges: CooccurEdge[] = data.edges
    .filter((e) => e.kind === "cooccur")
    .flatMap((e) => {
      const a = rootPos.get(e.source);
      const b = rootPos.get(e.target);
      if (!a || !b) return [];
      return [
        {
          key: `co:${e.source}:${e.target}`,
          path: cooccurPath(a, b),
          source: e.source,
          target: e.target,
          weight: e.weight,
        },
      ];
    });

  return { roots: rootNodes, rootPos, childNodes, parentEdges, cooccurEdges, byTerm };
}

export default function KeywordGraph({
  data,
  selected,
  onSelect,
}: {
  data: KeywordGraph;
  selected: string;
  onSelect: (term: string) => void;
}) {
  const layout = useMemo(() => buildLayout(data), [data]);
  const { roots, rootPos, childNodes, parentEdges, cooccurEdges, byTerm } = layout;

  const selectedNode =
    byTerm.get(selected) ?? roots.find((n) => n.term === selected) ?? roots[0];
  const activeRoot = selectedNode
    ? selectedNode.tier === "root"
      ? selectedNode.term
      : selectedNode.parent
    : "";

  const nodeIsActive = (node: PlacedNode) => {
    if (!selectedNode) return true;
    if (selectedNode.tier === "root") {
      return node.term === selectedNode.term || node.parent === selectedNode.term;
    }
    return node.term === selectedNode.term || node.term === selectedNode.parent;
  };
  const isChosen = (node: PlacedNode) => node.term === selectedNode?.term;
  const edgeIsActive = (root: string, term?: string) => {
    if (!selectedNode) return true;
    if (selectedNode.tier === "root") return root === selectedNode.term;
    return term === selectedNode.term && root === selectedNode.parent;
  };

  return (
    <div className="kwg-graph">
      <style>{graphStyles}</style>
      <div className="kwg-legend" role="group" aria-label="根主题图例">
        {roots.map((root) => (
          <button
            key={root.term}
            type="button"
            className={`kwg-legend-item ${activeRoot === root.term ? "on" : ""}`}
            onClick={() => onSelect(root.term)}
            aria-pressed={activeRoot === root.term}
          >
            <span className="kwg-legend-dot" style={{ background: root.color }} />
            <span>{root.term}</span>
            <span className="kwg-legend-count">{root.hits ?? 0}</span>
          </button>
        ))}
      </div>

      <div className="kwg-stage">
        <svg
          className="kwg-svg"
          viewBox="0 0 920 660"
          role="img"
          aria-label={`关键词知识图谱：${roots.length} 个根主题及其派生词`}
        >
          <desc>
            {roots.length} 个根主题以实心节点显示，派生词以空心节点显示；虚线连接共现的根主题。
          </desc>

          <circle className="kwg-ring" cx={CENTER_X} cy={CENTER_Y} r={ROOT_RADIUS} />
          <circle className="kwg-ring" cx={CENTER_X} cy={CENTER_Y} r={INNER_RADIUS} />
          <circle className="kwg-ring" cx={CENTER_X} cy={CENTER_Y} r={MID_RADIUS} />
          <circle className="kwg-ring" cx={CENTER_X} cy={CENTER_Y} r={OUTER_RADIUS} />

          <g className="kwg-edges">
            {cooccurEdges.map((edge) => (
              <path
                key={edge.key}
                d={edge.path}
                className={`kwg-cooccur ${
                  edge.source === activeRoot || edge.target === activeRoot ? "on" : "dim"
                }`}
                strokeWidth={Math.min(2.4, 0.8 + edge.weight * 0.12)}
              />
            ))}
            {parentEdges.map((edge) => (
              <path
                key={edge.key}
                d={edge.path}
                className={`kwg-parent ${edgeIsActive(edge.root, edge.term) ? "on" : "dim"}`}
              />
            ))}
          </g>

          <g className="kwg-nodes">
            {[...childNodes, ...roots].map((node) => {
              const rootNode = rootPos.has(node.term);
              const dotRadius = rootNode
                ? 8.5
                : 3.5 + Math.min(3.5, Math.sqrt(node.hits ?? 0) * 0.7);
              const labelDeg = (node.angle * 180) / Math.PI;
              const flipped = labelDeg > 90 || labelDeg < -90;
              const labelVisible =
                rootNode ||
                node.term === selectedNode?.term ||
                (activeRoot === node.root && (node.rank ?? 99) < 10) ||
                (!selectedNode && (node.hits ?? 0) > 0);

              return (
                <g
                  key={`${node.root}:${node.term}`}
                  transform={`translate(${node.x.toFixed(1)} ${node.y.toFixed(1)})`}
                  className={`kwg-node ${rootNode ? "root" : "derived"} ${
                    nodeIsActive(node) ? "on" : "dim"
                  } ${isChosen(node) ? "selected" : ""}`}
                  style={{ color: node.color }}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isChosen(node)}
                  aria-label={`${node.term}，${rootNode ? "根主题" : "派生词"}，${node.hits ?? 0} 个事件`}
                  onClick={() => onSelect(node.term)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelect(node.term);
                    }
                  }}
                >
                  <title>
                    {node.term} · {node.hits ?? 0} 个事件
                  </title>
                  <circle className="kwg-node-hit" r={rootNode ? 24 : 16} />
                  {isChosen(node) && (
                    <circle className="kwg-halo" r={rootNode ? 15 : dotRadius + 6} />
                  )}
                  <circle className="kwg-dot" r={dotRadius} />
                  {rootNode ? (
                    <text
                      className="kwg-root-label"
                      x={0}
                      y={Math.sin(node.angle) < -0.3 ? -18 : 24}
                      textAnchor="middle"
                    >
                      {truncate(node.term, 10)}
                    </text>
                  ) : labelVisible ? (
                    <text
                      className="kwg-node-label"
                      transform={`rotate(${(flipped ? labelDeg + 180 : labelDeg).toFixed(1)})`}
                      x={flipped ? -(dotRadius + 5) : dotRadius + 5}
                      y={3}
                      textAnchor={flipped ? "end" : "start"}
                    >
                      {truncate(node.term, CHILD_LABEL_MAX)}
                    </text>
                  ) : null}
                </g>
              );
            })}
          </g>
        </svg>
      </div>
      <div className="kwg-scroll-hint">图谱较宽，左右拖动查看完整结构。</div>
    </div>
  );
}
