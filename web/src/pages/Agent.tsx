import { useEffect, useRef, useState } from "react";
import type { AgentMeta, Health } from "../api";
import { Loading } from "../components";

const FALLBACK_EXAMPLES: { title: string; request: string }[] = [
  {
    title: "读取 AI 核心候选",
    request: "/api/digest/candidates?topic=AI&status=verified,mostly&sort=diverse&limit=20&offset=0",
  },
  {
    title: "读取事件详情与证据",
    request: "/api/stories/642",
  },
  {
    title: "批量读取事件详情",
    request: "/api/stories/batch?ids=642,643",
  },
  {
    title: "查看信源健康与质量",
    request: "/api/sources",
  },
  {
    title: "读取每日简报",
    request: "/api/digest?period=daily",
  },
  {
    title: "检查服务与契约版本",
    request: "/api/health",
  },
];

async function writeClipboard(text: string): Promise<boolean> {
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // insecure context, permission or focus failure: fall through to execCommand
    }
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "-9999px";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.focus();
  area.select();
  area.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(area);
  return ok;
}

export default function Agent() {
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");
  const [meta, setMeta] = useState<AgentMeta | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err" | ""; text: string }>({
    kind: "",
    text: "",
  });
  const [copied, setCopied] = useState(false);
  const preRef = useRef<HTMLPreElement>(null);
  const feedbackTimer = useRef<number | undefined>(undefined);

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

  useEffect(() => {
    let alive = true;
    fetch("/api/agent/meta")
      .then((r) => (r.ok ? r.json() : null))
      .then((data: AgentMeta | null) => {
        if (alive && data) setMeta(data);
      })
      .catch(() => undefined);
    fetch("/api/health")
      .then((r) => (r.ok ? r.json() : null))
      .then((data: Health | null) => {
        if (alive && data) setHealth(data);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  useEffect(
    () => () => {
      if (feedbackTimer.current) window.clearTimeout(feedbackTimer.current);
    },
    [],
  );

  const baseUrl = (meta?.base_url || window.location.origin).replace(/\/+$/, "");
  const docsUrl = meta?.docs_url || "/docs";
  const openapiUrl = meta?.openapi_url || "/openapi.json";
  const promptUrl = meta?.prompt_url || "/api/agent/prompt";
  const contractVersion = meta?.contract_version || health?.contract_version || "未知";
  const examples = meta?.examples && meta.examples.length > 0 ? meta.examples : FALLBACK_EXAMPLES;
  const resolveUrl = (url: string) =>
    /^https?:\/\//i.test(url) ? url : `${baseUrl}${url.startsWith("/") ? "" : "/"}${url}`;

  function showFeedback(kind: "ok" | "err", text: string) {
    setFeedback({ kind, text });
    if (feedbackTimer.current) window.clearTimeout(feedbackTimer.current);
    feedbackTimer.current = window.setTimeout(() => {
      setFeedback((cur) => (cur.text === text ? { kind: "", text: "" } : cur));
    }, 4000);
  }

  function selectPrompt(): boolean {
    const node = preRef.current;
    if (!node) return false;
    const selection = window.getSelection();
    if (!selection) return false;
    const range = document.createRange();
    range.selectNodeContents(node);
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  }

  async function copyPrompt() {
    if (!prompt) return;
    const ok = await writeClipboard(prompt);
    if (ok) {
      setCopied(true);
      showFeedback("ok", "提示词已复制到剪贴板");
      window.setTimeout(() => setCopied(false), 1800);
      return;
    }
    setCopied(false);
    const selected = selectPrompt();
    if (selected) {
      showFeedback(
        "err",
        "当前浏览器环境不支持自动写入剪贴板（常见于 HTTP 非安全上下文），已选中提示词，请按 Ctrl+C / ⌘C 手动复制。",
      );
    } else {
      showFeedback("err", "复制失败，请点击“全选提示词”后手动复制。");
    }
  }

  function selectAllPrompt() {
    if (!prompt) return;
    if (selectPrompt()) {
      showFeedback("ok", "已全选提示词，请按 Ctrl+C / ⌘C 手动复制。");
    } else {
      showFeedback("err", "无法自动选中，请手动在提示词区域选择文本。");
    }
  }

  return (
    <div className="agent-page">
      <header className="page-head compact single">
        <div>
          <h1>Agent</h1>
          <p className="page-dek">
            将提示词与接口地址交给任意 Agent，即可检索新闻、核查事件并生成简报。
          </p>
        </div>
      </header>

      <section className="agent-meta" aria-label="Agent 接口信息">
        <div>
          <span>API Base URL</span>
          <code>{baseUrl}</code>
        </div>
        <div>
          <span>接口契约版本</span>
          <b className="mono">{contractVersion}</b>
        </div>
        <div>
          <span>API 文档</span>
          <a href={resolveUrl(docsUrl)} target="_blank" rel="noreferrer">
            {resolveUrl(docsUrl)}
          </a>
        </div>
        <div>
          <span>OpenAPI</span>
          <a href={resolveUrl(openapiUrl)} target="_blank" rel="noreferrer">
            {resolveUrl(openapiUrl)}
          </a>
        </div>
      </section>

      <div className="agent-controls">
        <button type="button" className="btn-ghost" onClick={copyPrompt} disabled={!prompt}>
          {copied ? "已复制" : "复制提示词"}
        </button>
        <button type="button" className="btn-ghost" onClick={selectAllPrompt} disabled={!prompt}>
          全选提示词
        </button>
        <a className="btn-ghost" href={resolveUrl(promptUrl)} target="_blank" rel="noreferrer">
          打开纯文本
        </a>
        <span
          className={`agent-feedback ${feedback.kind}`}
          role="status"
          aria-live="polite"
        >
          {feedback.text || "非 HTTPS 环境无法使用剪贴板时，会提供手动复制方案。"}
        </span>
      </div>

      {error && (
        <div className="banner error" role="alert">
          读取提示词失败：{error}
        </div>
      )}
      {!prompt && !error && <Loading label="读取提示词" />}
      {prompt && (
        <pre ref={preRef} className="agent-prompt" tabIndex={0}>
          {prompt}
        </pre>
      )}

      <section className="agent-examples" aria-label="常见任务示例">
        <div className="section-title">
          <span className="k">示例请求</span>
          <h2>常见调用</h2>
        </div>
        <div className="agent-example-list">
          {examples.map((ex) => {
            const request = /^https?:\/\//i.test(ex.request)
              ? ex.request
              : ex.request.startsWith("/")
                ? `${baseUrl}${ex.request}`
                : ex.request;
            const methodMatch = request.match(/^(GET|POST|PUT|DELETE|PATCH)\s+(.+)$/i);
            const method = methodMatch ? methodMatch[1].toUpperCase() : "GET";
            const rawTarget = methodMatch ? methodMatch[2] : request;
            const target = rawTarget.startsWith("/") ? `${baseUrl}${rawTarget}` : rawTarget;
            return (
              <div key={ex.title} className="agent-example">
                <div className="agent-example-head">
                  <b>{ex.title}</b>
                  <span className="agent-method mono">{method}</span>
                </div>
                <code className="agent-example-url">{target}</code>
                <button
                  type="button"
                  className="text-toggle"
                  onClick={async () => {
                    const ok = await writeClipboard(target);
                    if (ok) showFeedback("ok", `已复制示例：${ex.title}`);
                    else showFeedback("err", "复制失败，请手动选择请求地址复制。");
                  }}
                >
                  复制请求
                </button>
              </div>
            );
          })}
        </div>
        <p className="agent-examples-note">
          列表接口只返回媒体摘要；需要完整证据、媒体或来源溯源时请请求事件详情（
          <code>/api/stories/{"{id}"}</code>）或简报。完整参数与响应字段以
          <a href={resolveUrl(docsUrl)} target="_blank" rel="noreferrer">
            API 文档
          </a>
          为准。
        </p>
      </section>
    </div>
  );
}
