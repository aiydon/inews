import { useState } from "react";
import { Budget, Run, fmtDate, money, num, useApi } from "../api";
import { Link, Loading, PageHeader, SectionTitle, Sparkline } from "../components";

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

      <div className="budget-line">
        <span className={`budget-status budget-${budget.tone}`}>
          <i aria-hidden="true" />
          预算状态：{budget.label}
        </span>
        <span>输入 {num(b.input_tokens)} tokens · 输出 {num(b.output_tokens)} tokens · 缓存读取 {num(b.cache_read)} tokens</span>
        <span>单价：输入 ¥{b.prices.input} / 百万，输出 ¥{b.prices.output} / 百万，缓存读取 ¥{b.prices.cache_read} / 百万</span>
      </div>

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
            <SectionTitle k="近 14 日">每日花费</SectionTitle>
            <div className="spark-wrap">
              <Sparkline data={data.daily} height={110} />
            </div>
            <div className="spark-axis">
              <span>{data.daily[0]?.day || "暂无"}</span>
              <span>{data.daily[data.daily.length - 1]?.day || "暂无"}</span>
            </div>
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
