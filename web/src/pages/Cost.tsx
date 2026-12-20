import { useEffect, useState } from "react";
import { Budget, Run, fmtDate, money, num, useApi } from "../api";
import { Link, Loading, PageHeader, SectionTitle } from "../components";

type CostLimits = {
  stop_cny?: number;
  daily_cny?: number;
  cycle_cny?: number;
  stop?: number;
  daily?: number;
  cycle?: number;
};

type CostData = {
  budget: Budget;
  today_cost?: number;
  cycle_avg_cost?: number;
  cost_per_verified?: number;
  budget_limits?: CostLimits;
  budget_status?: "ok" | "stop_reached" | "daily_limit" | string;
  by_purpose: { purpose: string; calls: number; input: number; output: number; cost: number }[];
  daily: { day: string; cost: number; calls: number; tokens: number }[];
  engines: { engine: string; calls: number; cost: number }[];
  calls: {
    id: number;
    ts: string;
    purpose: string;
    engine: string;
    model: string;
    input_tokens: number;
    output_tokens: number;
    cache_read: number;
    reasoning_tokens: number;
    cost_cny: number;
    latency_ms: number;
    story_id: number | null;
  }[];
  runs: Run[];
  stories: { id: number; title: string; status: string; cost_cny: number; calls: number }[];
};

type CostTab = "overview" | "purpose" | "stories" | "runs" | "calls";

const PURPOSE_LABEL: Record<string, string> = {
  verify_story: "事件核查",
  cluster_merge: "事件归并",
  pair_merge: "跨语言事件归并",
  repo_agent: "仓库深查",
  repo_fallback: "仓库深查兜底",
  translate_story: "翻译",
  pair_check: "事件配对检查",
};

const RUN_STATUS_LABEL: Record<string, string> = {
  ok: "正常",
  error: "异常",
  budget_stop: "预算停止",
  running: "进行中",
};

function limitValue(limits: CostLimits | undefined, key: "stop" | "daily" | "cycle"): number {
  if (!limits) return 0;
  const modern = limits[`${key}_cny` as keyof CostLimits];
  if (typeof modern === "number") return modern;
  const legacy = limits[key as keyof CostLimits];
  return typeof legacy === "number" ? legacy : 0;
}

function budgetLabel(status: unknown): { label: string; tone: "ok" | "warn" | "halt" } {
  const text = typeof status === "string" ? status : (status as { stopped?: boolean; daily_reached?: boolean } | null)?.stopped ? "stop_reached" : (status as { daily_reached?: boolean } | null)?.daily_reached ? "daily_limit" : "ok";
  if (text === "stop_reached") return { label: "已停止", tone: "halt" };
  if (text === "daily_limit") return { label: "日预算已达", tone: "warn" };
  return { label: "正常", tone: "ok" };
}


function CostTrendChart({ data }: { data: CostData["daily"] }) {
  const [narrow, setNarrow] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 720px)").matches,
  );
  useEffect(() => {
    const media = window.matchMedia("(max-width: 720px)");
    const update = () => setNarrow(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  if (!data.length) {
    return <div className="cost-chart-empty">近 14 天还没有每日成本记录。</div>;
  }
  const width = narrow ? 380 : 760;
  const height = 230;
  const padL = narrow ? 46 : 62;
  const padR = narrow ? 10 : 20;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const rawMax = Math.max(...data.map((d) => d.cost), 0);
  const magnitude = rawMax > 0 ? Math.pow(10, Math.floor(Math.log10(rawMax))) : 1;
  const stepBase = rawMax > 0 ? magnitude / 2 : 0.25;
  const niceMax = rawMax > 0 ? Math.ceil(rawMax / stepBase) * stepBase : 1;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((p) => p * niceMax);
  const xFor = (index: number) =>
    data.length === 1 ? padL + plotW / 2 : padL + (index / (data.length - 1)) * plotW;
  const yFor = (value: number) => padT + plotH - (value / niceMax) * plotH;
  const points = data.map((d, i) => `${xFor(i).toFixed(1)},${yFor(d.cost).toFixed(1)}`).join(" ");
  const area = `${padL},${padT + plotH} ${points} ${padL + plotW},${padT + plotH}`;
  const tickLabel = (value: number) => {
    if (value === 0) return "¥0";
    if (niceMax < 0.05) return `¥${value.toFixed(4)}`;
    if (niceMax < 1) return `¥${value.toFixed(2)}`;
    return `¥${value.toFixed(1)}`;
  };
  const labelEvery = Math.max(1, Math.ceil(data.length / (narrow ? 3 : 5)));
  return (
    <figure className="cost-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="近 14 日每日模型调用花费趋势">
        {ticks.map((tick) => {
          const y = yFor(tick);
          return (
            <g key={tick} className="cost-chart-grid">
              <line x1={padL} y1={y} x2={padL + plotW} y2={y} />
              <text x={padL - 10} y={y + 4} textAnchor="end">{tickLabel(tick)}</text>
            </g>
          );
        })}
        <line className="cost-chart-axis" x1={padL} y1={padT + plotH} x2={padL + plotW} y2={padT + plotH} />
        <polygon className="cost-chart-area" points={area} />
        <polyline className="cost-chart-line" points={points} />
        {data.map((d, i) => (
          <g key={d.day} className="cost-chart-point">
            <circle cx={xFor(i)} cy={yFor(d.cost)} r={data.length > 14 ? 3 : 3.8}>
              <title>{`${d.day}：${money(d.cost)}，${d.calls} 次调用，${num(d.tokens)} tokens`}</title>
            </circle>
            {(i % labelEvery === 0 || i === data.length - 1) && (
              <text
                x={xFor(i)}
                y={height - 9}
                textAnchor={i === data.length - 1 ? "end" : i === 0 ? "start" : "middle"}
              >
                {d.day.slice(5)}
              </text>
            )}
          </g>
        ))}
      </svg>
      <figcaption>
        近 {data.length} 天累计 {money(data.reduce((sum, d) => sum + d.cost, 0))} ·
        峰值 {money(rawMax)} / 日 · 单位：人民币
      </figcaption>
    </figure>
  );
}

export default function Cost() {
  const [tab, setTab] = useState<CostTab>("overview");
  const { data, error, reload } = useApi<CostData>("/api/cost", 30000);
  if (error) {
    return (
      <div className="page">
        <PageHeader title="成本" />
        <div className="inline-error" role="alert">
          <span>暂时无法读取成本数据。</span>
          <button type="button" onClick={reload}>重试</button>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="page">
        <PageHeader title="成本" />
        <Loading label="正在读取成本记录" />
      </div>
    );
  }
  const b = data.budget;
  const todayCost = data.today_cost ?? b.today_cost ?? b.today;
  const cycleCostAvg = data.cycle_avg_cost ?? b.cycle_cost_avg ?? 0;
  const costPerVerified = data.cost_per_verified ?? b.cost_per_verified ?? 0;
  const limits = data.budget_limits;
  const stopLimit = limitValue(limits, "stop");
  const dailyLimit = limitValue(limits, "daily");
  const cycleLimit = limitValue(limits, "cycle");
  const remaining = Math.max(0, stopLimit - b.spent);
  const budget = budgetLabel(data.budget_status ?? b.budget_status);
  const tabs: { key: CostTab; label: string; meta: string }[] = [
    { key: "overview", label: "概览", meta: "趋势与引擎" },
    { key: "purpose", label: "用途", meta: `${data.by_purpose.length} 类` },
    { key: "stories", label: "事件", meta: `${data.stories.length} 条` },
    { key: "runs", label: "采集循环", meta: `${data.runs.length} 轮` },
    { key: "calls", label: "调用流水", meta: `${data.calls.length} 次` },
  ];
  const maxPurposeCost = Math.max(0.0001, ...data.by_purpose.map((p) => p.cost));
  const maxEngineCost = Math.max(0.0001, ...data.engines.map((e) => e.cost));

  return (
    <div className="page cost-page">
      <PageHeader
        title="成本"
        dek="记录每次模型调用的用途、用量与花费；金额单位为人民币。"
        actions={
          <button type="button" className="btn-quiet" onClick={reload}>
            刷新
          </button>
        }
      />

      <section className="cost-kpis" aria-label="成本概览">
        <div className="cost-kpi primary">
          <span>累计花费</span>
          <b>{money(b.spent)}</b>
          <small>{b.calls} 次调用 · 模型 {b.model}</small>
        </div>
        <div className="cost-kpi">
          <span>今日花费</span>
          <b>{money(todayCost)}</b>
          <small>日上限 {dailyLimit > 0 ? money(dailyLimit) : "不限"}</small>
        </div>
        <div className="cost-kpi">
          <span>可用预算</span>
          <b>{money(remaining)}</b>
          <small>总上限 {money(stopLimit)} · 单轮上限 {money(cycleLimit)}</small>
        </div>
        <div className="cost-kpi">
          <span>单个已核实事件成本</span>
          <b>{money(costPerVerified)}</b>
          <small>近 {data.runs.length} 轮平均 {money(cycleCostAvg)}</small>
        </div>
      </section>

      <section className="cost-budget-panel" aria-label="预算与用量">
        <div className="budget-line">
          <span className={`budget-status budget-${budget.tone}`}>
            <i aria-hidden="true" />
            预算状态：{budget.label}
          </span>
          <span>累计调用 {b.calls} 次 · 用量与单价按 Token 分开统计</span>
        </div>
        <dl className="cost-token-grid">
          <div>
            <dt>输入 Token</dt>
            <dd>{num(b.input_tokens)}</dd>
            <small>¥{b.prices.input} / 百万 Token</small>
          </div>
          <div>
            <dt>输出 Token</dt>
            <dd>{num(b.output_tokens)}</dd>
            <small>¥{b.prices.output} / 百万 Token</small>
          </div>
          <div>
            <dt>缓存读取 Token</dt>
            <dd>{num(b.cache_read)}</dd>
            <small>¥{b.prices.cache_read} / 百万 Token</small>
          </div>
        </dl>
      </section>

      <div className="tabs-row cost-tabs" role="tablist" aria-label="成本视图">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            className={tab === t.key ? "is-active" : ""}
            onClick={() => setTab(t.key)}
          >
            {t.label}
            <span>{t.meta}</span>
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="cost-overview">
          <section className="cost-section">
            <SectionTitle k="金额单位：人民币">每日花费趋势</SectionTitle>
            <CostTrendChart data={data.daily} />
          </section>
          <section className="cost-section">
            <SectionTitle k="按用途">主要花费任务</SectionTitle>
            <div className="bar-list">
              {data.by_purpose.slice(0, 6).map((p) => (
                <div className="bar-row" key={p.purpose}>
                  <span className="bar-label">{PURPOSE_LABEL[p.purpose] || p.purpose}</span>
                  <div className="bar-track">
                    <i style={{ width: `${Math.max(2, (p.cost / maxPurposeCost) * 100)}%` }} />
                  </div>
                  <span className="bar-value">{money(p.cost)}</span>
                </div>
              ))}
              {data.by_purpose.length === 0 && <p className="dim">还没有模型调用。</p>}
            </div>
          </section>
          <section className="cost-section">
            <SectionTitle k="按引擎">引擎分布</SectionTitle>
            <div className="bar-list">
              {data.engines.map((e) => (
                <div className="bar-row" key={e.engine}>
                  <span className="bar-label">
                    {e.engine === "pi" ? "pi-coding-agent" : "DeepSeek API"}
                  </span>
                  <div className="bar-track">
                    <i style={{ width: `${Math.max(2, (e.cost / maxEngineCost) * 100)}%` }} />
                  </div>
                  <span className="bar-value">{money(e.cost)} · {e.calls} 次</span>
                </div>
              ))}
              {data.engines.length === 0 && <p className="dim">暂无调用。</p>}
            </div>
          </section>
        </div>
      )}

      {tab === "purpose" && (
        <section className="cost-section">
          <SectionTitle k="用途拆分">按任务统计</SectionTitle>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>用途</th>
                  <th>调用次数</th>
                  <th>输入 tokens</th>
                  <th>输出 tokens</th>
                  <th>花费</th>
                  <th>占比</th>
                </tr>
              </thead>
              <tbody>
                {data.by_purpose.map((p) => (
                  <tr key={p.purpose}>
                    <td>{PURPOSE_LABEL[p.purpose] || p.purpose}</td>
                    <td className="num">{p.calls}</td>
                    <td className="num">{num(p.input)}</td>
                    <td className="num">{num(p.output)}</td>
                    <td className="num">{money(p.cost)}</td>
                    <td>
                      <div className="mini-bar">
                        <i style={{ width: `${(p.cost / Math.max(b.spent, 0.0001)) * 100}%` }} />
                      </div>
                    </td>
                  </tr>
                ))}
                {data.by_purpose.length === 0 && (
                  <tr><td colSpan={6} className="dim">还没有模型调用。</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tab === "stories" && (
        <section className="cost-section">
          <SectionTitle k="按事件">核查花费最高的事件</SectionTitle>
          <ul className="cost-story-list">
            {data.stories.map((s) => (
              <li key={s.id}>
                <Link to={`/story/${s.id}`}>{s.title}</Link>
                <span>{s.calls} 次调用 · {money(s.cost_cny)}</span>
              </li>
            ))}
            {data.stories.length === 0 && <li className="dim">暂无事件成本。</li>}
          </ul>
        </section>
      )}

      {tab === "runs" && (
        <section className="cost-section">
          <SectionTitle k="最近循环">采集与核查循环</SectionTitle>
          <div className="table-scroll">
            <table className="data-table compact">
              <thead>
                <tr>
                  <th>编号</th>
                  <th>开始时间</th>
                  <th>状态</th>
                  <th>核查</th>
                  <th>花费</th>
                </tr>
              </thead>
              <tbody>
                {data.runs.map((r) => (
                  <tr key={r.id}>
                    <td className="num">#{r.id}</td>
                    <td>{fmtDate(r.started_at)}</td>
                    <td>{RUN_STATUS_LABEL[r.status] || r.status}</td>
                    <td>{r.verified} 条事件 / {r.repos} 个仓库</td>
                    <td className="num">{money(r.cost_cny)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tab === "calls" && (
        <section className="cost-section">
          <SectionTitle k="最近 60 次">调用流水</SectionTitle>
          <div className="table-scroll">
            <table className="data-table compact">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>用途</th>
                  <th>引擎</th>
                  <th>输入</th>
                  <th>输出</th>
                  <th>缓存</th>
                  <th>推理</th>
                  <th>延迟</th>
                  <th>费用</th>
                </tr>
              </thead>
              <tbody>
                {data.calls.map((c) => (
                  <tr key={c.id}>
                    <td>{fmtDate(c.ts)}</td>
                    <td>{PURPOSE_LABEL[c.purpose] || c.purpose}</td>
                    <td>{c.engine}</td>
                    <td className="num">{num(c.input_tokens)}</td>
                    <td className="num">{num(c.output_tokens)}</td>
                    <td className="num">{num(c.cache_read)}</td>
                    <td className="num">{num(c.reasoning_tokens)}</td>
                    <td className="num">{(c.latency_ms / 1000).toFixed(1)}s</td>
                    <td className="num">{money(c.cost_cny)}</td>
                  </tr>
                ))}
                {data.calls.length === 0 && (
                  <tr><td colSpan={9} className="dim">暂无调用记录。</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
