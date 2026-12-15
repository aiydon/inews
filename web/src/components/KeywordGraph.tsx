import React, { useEffect, useMemo, useRef } from "react";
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
const VIEW_W = 840;
const VIEW_H = 520;
const CENTER_X = 420;
const CENTER_Y = 260;
const RING_RADII = [96, 150, 202];
const SINGLE_RADII = [158, 132];
const CHILD_LABEL_MAX = 12;

type RootNode = KeywordGraphNode & {
  color: string;
  hits: number;
};

type LeafNode = KeywordGraphNode & {
  x: number;
  y: number;
  angle: number;
  root: string;
  color: string;
  radius: number;
};

type LeafEdge = {
  key: string;
  term: string;
  path: string;
};

type RelatedRoot = {
  term: string;
  weight: number;
  color: string;
};

function truncate(term: string, max: number) {
  return term.length > max ? `${term.slice(0, max - 1)}…` : term;
}

function ringPlan(count: number): { count: number; radius: number }[] {
  if (count <= 0) return [];
  if (count <= 7) return [{ count, radius: count <= 3 ? SINGLE_RADII[1] : SINGLE_RADII[0] }];
  if (count <= 15) {
    return [
      { count: 6, radius: RING_RADII[0] },
      { count: count - 6, radius: 172 },
    ];
  }
  return [
    { count: 6, radius: RING_RADII[0] },
    { count: 9, radius: RING_RADII[1] },
    { count: count - 15, radius: RING_RADII[2] },
  ];
}

function branchPath(leaf: LeafNode, index: number) {
  const dx = leaf.x - CENTER_X;
  const dy = leaf.y - CENTER_Y;
  const dist = Math.hypot(dx, dy) || 1;
  const nx = -dy / dist;
  const ny = dx / dist;
  const bend = (index % 2 === 0 ? 1 : -1) * Math.min(9, dist * 0.055);
  const cx = CENTER_X + dx * 0.55 + nx * bend;
  const cy = CENTER_Y + dy * 0.55 + ny * bend;
  return `M${CENTER_X},${CENTER_Y} Q${cx.toFixed(1)},${cy.toFixed(1)} ${leaf.x.toFixed(1)},${leaf.y.toFixed(1)}`;
}

function buildFocusLayout(data: KeywordGraph, activeRoot: string) {
  const roots = data.roots.length ? data.roots : ROOT_FALLBACK;
  const rootSet = new Set(roots);
  const byTerm = new Map(data.nodes.map((n) => [n.term, n]));
  const colorByRoot = new Map(roots.map((term, i) => [term, PALETTE[i % PALETTE.length]]));

  const rootNodes: RootNode[] = roots.map((term, i) => {
    const node = byTerm.get(term) ?? {
      term,
      parent: "",
      tier: "root",
      note: "",
      enabled: 1,
      hits: 0,
    };
    return {
      ...node,
      tier: "root",
      parent: "",
      color: PALETTE[i % PALETTE.length],
      hits: node.hits ?? 0,
    };
  });
  const rootByTerm = new Map(rootNodes.map((n) => [n.term, n]));

  const children = data.nodes
    .filter((n) => n.parent === activeRoot && !rootSet.has(n.term))
    .sort((a, b) => (b.hits ?? 0) - (a.hits ?? 0) || a.term.localeCompare(b.term, "zh-CN"));

  const color = colorByRoot.get(activeRoot) ?? PALETTE[0];
  const plan = ringPlan(children.length);
  const leaves: LeafNode[] = [];
  const edges: LeafEdge[] = [];
  let cursor = 0;
  let edgeIndex = 0;

  plan.forEach((ring, ringIndex) => {
    const slice = children.slice(cursor, cursor + ring.count);
    cursor += slice.length;
    if (!slice.length) return;
    const step = (Math.PI * 2) / slice.length;
    const start = -Math.PI / 2 + step / 2 + ringIndex * (Math.PI / 6);
    slice.forEach((node, i) => {
      const angle = start + i * step;
      const leaf: LeafNode = {
        ...node,
        x: CENTER_X + Math.cos(angle) * ring.radius,
        y: CENTER_Y + Math.sin(angle) * ring.radius,
        angle,
        root: activeRoot,
        color,
        radius: ring.radius,
      };
      leaves.push(leaf);
      edges.push({
        key: `${activeRoot}->${node.term}`,
        term: node.term,
        path: branchPath(leaf, edgeIndex),
      });
      edgeIndex += 1;
    });
  });

  const related: RelatedRoot[] = data.edges
    .filter((e) => e.kind === "cooccur" && (e.source === activeRoot || e.target === activeRoot))
    .map((e) => {
      const term = e.source === activeRoot ? e.target : e.source;
      return { term, weight: e.weight, color: colorByRoot.get(term) ?? PALETTE[0] };
    })
    .filter((r) => rootByTerm.has(r.term))
    .sort((a, b) => b.weight - a.weight)
    .slice(0, 8);

  return { roots, rootNodes, rootByTerm, leaves, edges, related, colorByRoot, activeRoot };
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
  const selectedNode = useMemo(() => {
    if (!data.nodes.length && !data.roots.length) return null;
    const found = data.nodes.find((n) => n.term === selected);
    if (found) return found;
    const root = data.roots[0] ?? ROOT_FALLBACK[0];
    return data.nodes.find((n) => n.term === root) ?? {
      term: root,
      parent: "",
      tier: "root",
      note: "",
      enabled: 1,
      hits: 0,
    };
  }, [data, selected]);

  const activeRoot = selectedNode
    ? selectedNode.tier === "root"
      ? selectedNode.term
      : selectedNode.parent
    : data.roots[0] ?? "";
  const layout = useMemo(() => buildFocusLayout(data, activeRoot), [data, activeRoot]);
  const { roots, rootByTerm, leaves, edges, related, colorByRoot } = layout;
  const rootNode = rootByTerm.get(activeRoot);
  const activeColor = rootNode?.color ?? PALETTE[0];
  const chosenChild = selectedNode?.tier === "derived" ? selectedNode.term : null;
  const childCount = leaves.length;
  const stageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    if (el.scrollWidth > el.clientWidth + 4) {
      el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2;
    }
  }, [activeRoot]);

  return (
    <div className="kwg-graph">
      <style>{graphStyles}</style>
      <div className="kwg-legend" role="group" aria-label="根主题切换">
        {roots.map((term, i) => {
          const node = rootByTerm.get(term);
          const color = colorByRoot.get(term) ?? PALETTE[i % PALETTE.length];
          const active = activeRoot === term;
          return (
            <button
              key={term}
              type="button"
              className={`kwg-legend-item ${active ? "on" : ""}`}
              style={active ? { borderColor: color } : undefined}
              onClick={() => onSelect(term)}
              aria-pressed={active}
            >
              <span className="kwg-legend-dot" style={{ background: color }} />
              <span>{term}</span>
              <span className="kwg-legend-count">{node?.hits ?? 0}</span>
            </button>
          );
        })}
      </div>

      <div className="kwg-stage" ref={stageRef}>
        <svg
          className="kwg-svg"
          viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
          role="img"
          aria-label={`${activeRoot} 关键词簇：${childCount} 个派生词，${rootNode?.hits ?? 0} 个关联事件`}
        >
          <desc>
            当前根主题 {activeRoot}，派生词按层级环绕排列；点击节点查看详情，点击图例切换根主题。
          </desc>

          <circle
            className="kwg-hub-glow"
            cx={CENTER_X}
            cy={CENTER_Y}
            r={Math.max(...RING_RADII) + 18}
            fill={activeColor}
          />
          {[...RING_RADII, 230].map((radius) => (
            <circle
              key={radius}
              className="kwg-orbit"
              cx={CENTER_X}
              cy={CENTER_Y}
              r={radius}
            />
          ))}

          <g className="kwg-leaf-edges">
            {edges.map((edge) => (
              <path
                key={edge.key}
                d={edge.path}
                stroke={activeColor}
                className={`kwg-leaf-edge ${
                  chosenChild && edge.term !== chosenChild ? "dim" : "on"
                }`}
              />
            ))}
          </g>

          {leaves.map((leaf) => {
            const chosen = leaf.term === chosenChild;
            const dim = chosenChild && !chosen;
            const dotRadius = 4.2 + Math.min(4, Math.sqrt(leaf.hits ?? 0) * 0.55);
            const direction = Math.cos(leaf.angle) >= 0 ? 1 : -1;
            const labelX = direction > 0 ? dotRadius + 7 : -(dotRadius + 7);
            const textAnchor = direction > 0 ? "start" : "end";
            return (
              <g
                key={leaf.term}
                transform={`translate(${leaf.x.toFixed(1)} ${leaf.y.toFixed(1)})`}
                className={`kwg-leaf ${chosen ? "selected" : ""} ${dim ? "dim" : ""}`}
                style={{ color: leaf.color }}
                role="button"
                tabIndex={0}
                aria-pressed={chosen}
                aria-label={`${leaf.term}，派生词，${leaf.hits ?? 0} 个事件`}
                onClick={() => onSelect(leaf.term)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(leaf.term);
                  }
                }}
              >
                <title>
                  {leaf.term} · {leaf.hits ?? 0} 个事件
                </title>
                <circle className="kwg-leaf-hit" r={16} />
                {chosen && <circle className="kwg-leaf-halo" r={dotRadius + 6} />}
                <circle className="kwg-leaf-dot" r={dotRadius} />
                <text
                  className="kwg-leaf-label"
                  x={labelX}
                  y={4}
                  textAnchor={textAnchor}
                >
                  {truncate(leaf.term, CHILD_LABEL_MAX)}
                </text>
              </g>
            );
          })}

          <g
            className="kwg-hub"
            role="button"
            tabIndex={0}
            aria-label={`${activeRoot}，根主题，${rootNode?.hits ?? 0} 个事件，${childCount} 个派生词`}
            onClick={() => onSelect(activeRoot)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onSelect(activeRoot);
              }
            }}
          >
            <circle className="kwg-hub-ring" cx={CENTER_X} cy={CENTER_Y} r={46} stroke={activeColor} />
            <circle className="kwg-hub-core" cx={CENTER_X} cy={CENTER_Y} r={35} stroke={activeColor} />
            <text className="kwg-hub-term" x={CENTER_X} y={CENTER_Y - 1}>
              {activeRoot}
            </text>
            <text className="kwg-hub-hits" x={CENTER_X} y={CENTER_Y + 16}>
              {rootNode?.hits ?? 0} 事件
            </text>
          </g>
        </svg>
      </div>

      {related.length > 0 && (
        <div className="kwg-relations" role="group" aria-label="共现根主题">
          <span className="kwg-rel-label">共现</span>
          {related.map((r) => (
            <button
              key={r.term}
              type="button"
              className="kwg-rel-chip"
              onClick={() => onSelect(r.term)}
            >
              <i style={{ background: r.color }} />
              <span>{r.term}</span>
              <em>×{r.weight}</em>
            </button>
          ))}
        </div>
      )}
      <div className="kwg-scroll-hint">图谱较宽，左右拖动查看完整结构。</div>
    </div>
  );
}
