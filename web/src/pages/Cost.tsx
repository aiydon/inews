import { useState } from "react";
import { Budget, BudgetLimits, BudgetStatus, Run, fmtDate, money, num, useApi } from "../api";
import { Link, Loading, SectionTitle, Sparkline } from "../components";

type CostData = {
  budget: Budget;
  today_cost?: number;
  cycle_cost_avg?: number;
  cost_per_verified?: number;
  budget_limits?: Partial<BudgetLimits>;
  budget_status?: Partial<BudgetStatus>;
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

export default function Cost() {
  const [tab, setTab] = useState<CostTab>("overview");
  const { data, error } = useApi<CostData>("/api/cost", 30000);
  if (error) return <div className="banner error">{error}</div>;
  if (!data) return <Loading label="读取成本账本" />;
  const b = data.budget;
  const todayCost = data.today_cost ?? b.today_cost ?? b.today;
  const cycleCostAvg = data.cycle_cost_avg ?? b.cycle_cost_avg;
  const costPerVerified = data.cost_per_verified ?? b.cost_per_verified;
  const limits = data.budget_limits ?? b.budget_limits;
  const budgetState = data.budget_status ?? b.budget_status;
  const budgetLabel = budgetState?.stopped
    ? "已停止"
    : budgetState?.daily_reached
      ? "日预算已达"
      : budgetState?.cycle_reached
        ? "周期预算已达"
        : "正常";
  const budgetClass = budgetState?.stopped
    ? "halt"
    : budgetState?.daily_reached || budgetState?.cycle_reached
      ? "warn"
      : "ok";
  const tabs: { key: CostTab; label: string; meta: string }[] = [
    { key: "overview", label: "概览", meta: "费用趋势" },
    { key: "purpose", label: "用途", meta: `${data.by_purpose.length} 类` },
    { key: "stories", label: "事件", meta: `${data.stories.length} 条` },
    { key: "runs", label: "循环", meta: `${data.runs.length} 轮` },
    { key: "calls", label: "流水", meta: `${data.calls.length} 次` },
  ];

  return (
    <div className="cost-page page">
      <div className="page-head compact single">
        <div>
          <h1>成本</h1>
        </div>
      </div>

      <section className="budget-hero">
        <div className="budget-big">
          <span className="mono k">累计花费</span>
          <div className="big-number">
            <span>¥</span>
            {b.spent.toFixed(2)}
          </div>
          <div className="big-sub">
            累计 {b.calls} 次调用 · 今日 {money(todayCost)}
          </div>
          <div className={`budget-state budget-state-${budgetClass}`} role="status">
            <span className="mono k">预算状态</span>
            <b>{budgetLabel}</b>
            {budgetState?.remaining_cny !== undefined && (
              <span>剩余 {money(budgetState.remaining_cny)}</span>
            )}
            {limits && (
              <span className="budget-limits">
                上限：总 {money(limits.stop_cny)} · 日 {money(limits.daily_cny)} · 轮{" "}
                {money(limits.cycle_cny)}
              </span>
            )}
          </div>
        </div>
        <div className="budget-facts">
          <div>
            <span>今日花费</span>
            <b>{money(todayCost)}</b>
          </div>
          <div>
            <span>每轮平均成本</span>
            <b>{money(cycleCostAvg)}</b>
          </div>
          <div>
            <span>单个已核实事件成本</span>
            <b>{money(costPerVerified)}</b>
          </div>
          <div>
            <span>预算状态</span>
            <b className={`budget-fact-state budget-fact-${budgetClass}`}>{budgetLabel}</b>
            {budgetState?.remaining_cny !== undefined && (
              <span className="budget-fact-note">剩余 {money(budgetState.remaining_cny)}</span>
            )}
          </div>
          <div>
            <span>模型调用</span>
            <b>{b.calls}</b>
          </div>
          <div>
            <span>输入 tokens</span>
            <b>{num(b.input_tokens)}</b>
          </div>
          <div>
            <span>输出 tokens</span>
            <b>{num(b.output_tokens)}</b>
          </div>
          <div>
            <span>缓存命中 tokens</span>
            <b>{num(b.cache_read)}</b>
          </div>
          <div>
            <span>每百万 tokens 单价</span>
            <b>
              输入 ¥{b.prices.input} 输出 ¥{b.prices.output}
            </b>
          </div>
          <div>
            <span>预算上限</span>
            <b>
              总 {money(limits?.stop_cny)} · 日 {money(limits?.daily_cny)} · 轮{" "}
              {money(limits?.cycle_cny)}
            </b>
          </div>
        </div>
      </section>

      <div className="page-tabs cost-tabs" role="tablist" aria-label="成本视图">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            className={tab === t.key ? "on" : ""}
            onClick={() => setTab(t.key)}
          >
            <b>{t.label}</b>
            <span>{t.meta}</span>
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="cost-tab-body">
          <div className="cost-grid">
            <section className="panel">
              <SectionTitle k="近 14 日">每日花费</SectionTitle>
              <div className="spark-wrap">
                <Sparkline data={data.daily} height={110} />
              </div>
              <div className="spark-labels">
                <span>{data.daily[0]?.day || "暂无"}</span>
                <span>{data.daily[data.daily.length - 1]?.day || "暂无"}</span>
              </div>
            </section>
            <section className="panel">
              <SectionTitle k="按引擎">引擎分布</SectionTitle>
              <div className="engine-list">
                {data.engines.length === 0 && <p className="dim">暂无调用。</p>}
                {data.engines.map((e) => (
                  <div key={e.engine} className="engine-row">
                    <span className="engine-name">
                      {e.engine === "pi" ? "pi-coding-agent" : "DeepSeek API"}
                    </span>
                    <div className="engine-bar">
                      <div style={{ width: `${(e.cost / Math.max(b.spent, 0.0001)) * 100}%` }} />
                    </div>
                    <span className="mono">{e.calls} 次</span>
                    <b>{money(e.cost)}</b>
                  </div>
                ))}
              </div>
              <div className="price-note">
                输入 ¥{b.prices.input}/M，输出 ¥{b.prices.output}/M，缓存读 ¥
                {b.prices.cache_read}/M，按实际 usage 记账。
              </div>
            </section>
          </div>
        </div>
      )}

      {tab === "purpose" && (
        <div className="cost-tab-body">
          <section className="panel">
            <SectionTitle k="按用途">用途拆分</SectionTitle>
            <div className="table-scroll">
              <table className="table">
                <thead>
                  <tr>
                    <th>用途</th>
                    <th>调用</th>
                    <th>输入</th>
                    <th>输出</th>
                    <th>花费</th>
                    <th>占比</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_purpose.map((p) => (
                    <tr key={p.purpose}>
                      <td>{PURPOSE_LABEL[p.purpose] || p.purpose}</td>
                      <td className="mono">{p.calls}</td>
                      <td className="mono">{num(p.input)}</td>
                      <td className="mono">{num(p.output)}</td>
                      <td className="mono">{money(p.cost)}</td>
                      <td>
                        <div className="mini-bar">
                          <div style={{ width: `${(p.cost / Math.max(b.spent, 0.0001)) * 100}%` }} />
                        </div>
                      </td>
                    </tr>
                  ))}
                  {data.by_purpose.length === 0 && (
                    <tr>
                      <td colSpan={6} className="dim">
                        还没有模型调用。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {tab === "stories" && (
        <div className="cost-tab-body">
          <section className="panel">
            <SectionTitle k="按事件">事件成本</SectionTitle>
            <ul className="cost-stories">
              {data.stories.map((s) => (
                <li key={s.id}>
                  <Link to={`/story/${s.id}`}>{s.title}</Link>
                  <span className="mono">
                    {s.calls} 次 · {money(s.cost_cny)}
                  </span>
                </li>
              ))}
              {data.stories.length === 0 && <li className="dim">暂无。</li>}
            </ul>
          </section>
        </div>
      )}

      {tab === "runs" && (
        <div className="cost-tab-body">
          <section className="panel">
            <SectionTitle k="最近循环">最近采集循环</SectionTitle>
            <div className="table-scroll">
              <table className="table compact">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>时间</th>
                    <th>状态</th>
                    <th>核查</th>
                    <th>花费</th>
                  </tr>
                </thead>
                <tbody>
                  {data.runs.map((r) => (
                    <tr key={r.id}>
                      <td className="mono">{r.id}</td>
                      <td>{fmtDate(r.started_at)}</td>
                      <td>
                        <span className={`run-status rs-${r.status}`}>{r.status}</span>
                      </td>
                      <td className="mono">
                        {r.verified} 件 / {r.repos} 库
                      </td>
                      <td className="mono">{money(r.cost_cny)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {tab === "calls" && (
        <div className="cost-tab-body">
          <section className="panel">
            <SectionTitle k="调用流水">调用流水</SectionTitle>
            <div className="table-scroll">
              <table className="table compact mono-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>用途</th>
                    <th>引擎</th>
                    <th>in</th>
                    <th>out</th>
                    <th>cache</th>
                    <th>reason</th>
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
                      <td>{c.input_tokens}</td>
                      <td>{c.output_tokens}</td>
                      <td>{c.cache_read}</td>
                      <td>{c.reasoning_tokens}</td>
                      <td>{(c.latency_ms / 1000).toFixed(1)}s</td>
                      <td>{money(c.cost_cny)}</td>
                    </tr>
                  ))}
                  {data.calls.length === 0 && (
                    <tr>
                      <td colSpan={9} className="dim">
                        暂无调用记录。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
