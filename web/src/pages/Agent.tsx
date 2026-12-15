import { useEffect, useState } from "react";
import { Loading } from "../components";

export default function Agent() {
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    fetch("/api/agent/prompt")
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
  }, []);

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
