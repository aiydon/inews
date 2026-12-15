import { useEffect, useState } from "react";
import { Loading } from "../components";

const PERIODS = [
  { key: "daily", label: "每日" },
  { key: "weekly", label: "每周" },
];

function localToday(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export default function Agent() {
  const [period, setPeriod] = useState("daily");
  const [date, setDate] = useState(localToday);
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    setPrompt("");
    setError("");
    fetch(`/api/digest/prompt?period=${period}&date=${date}`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
        return r.text();
      })
      .then((text) => {
        if (alive) setPrompt(text);
      })
      .catch((e) => {
        if (alive) setError(String(e.message || e));
      });
    return () => {
      alive = false;
    };
  }, [period, date]);

  async function copyPrompt() {
    if (!prompt) return;
    try {
      await navigator.clipboard.writeText(prompt);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="agent-page">
      <header className="page-head compact single">
        <div>
          <h1>Agent</h1>
        </div>
      </header>

      <div className="agent-controls">
        <div className="page-tabs" role="tablist" aria-label="提示词周期">
          {PERIODS.map((p) => (
            <button
              key={p.key}
              type="button"
              role="tab"
              aria-selected={period === p.key}
              className={period === p.key ? "on" : ""}
              onClick={() => setPeriod(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <input
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
          aria-label="提示词日期"
        />
        <button type="button" className="btn-ghost" onClick={copyPrompt} disabled={!prompt}>
          {copied ? "已复制" : "复制提示词"}
        </button>
      </div>

      {error && <div className="banner error">{error}</div>}
      {!prompt && !error && <Loading label="读取提示词" />}
      {prompt && <pre className="agent-prompt">{prompt}</pre>}
    </div>
  );
}
