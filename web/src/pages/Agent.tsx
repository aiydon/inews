import { useEffect, useRef, useState } from "react";
import type { AgentMeta, Health } from "../api";
import { Loading, PageHeader } from "../components";

const FALLBACK_EXAMPLES: { title: string; request: string }[] = [
  {
    title: "读取昨日 AI 核心候选",
    request: "/api/digest/candidates?topic=AI&status=verified,mostly&sort=diverse&limit=20&offset=0&view=list",
  },
  {
    title: "读取事件详情与证据",
    request: "/api/stories/{id}",
  },
  {
    title: "批量读取轻量列表",
    request: "/api/stories/batch?ids={id1},{id2}&view=list",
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
      // fall through to legacy path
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

function inlineMarkdown(text: string) {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).filter(Boolean);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={idx}>{part.slice(1, -1)}</code>;
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

function PromptReader({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  let inCode = false;
  return (
    <div className="prompt-reader" tabIndex={0}>
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (trimmed.startsWith("```")) {
          inCode = !inCode;
          return null;
        }
        if (!trimmed) return <span className="prompt-gap" key={idx} />;
        if (inCode) {
          return <pre key={idx} className="prompt-code">{line}</pre>;
        }
        if (line.startsWith("# ")) {
          return <h2 key={idx}>{inlineMarkdown(line.slice(2))}</h2>;
        }
        if (line.startsWith("## ")) {
          return <h3 key={idx}>{inlineMarkdown(line.slice(3))}</h3>;
        }
        if (/^\d+\.\s/.test(trimmed) || trimmed.startsWith("- ")) {
          return <p key={idx} className="prompt-list-line">{inlineMarkdown(trimmed.replace(/^-\s/, "· "))}</p>;
        }
        return <p key={idx}>{inlineMarkdown(line)}</p>;
      })}
    </div>
  );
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
  const feedbackTimer = useRef<number | undefined>(undefined);

  useEffect(() => {
    let alive = true;
    fetch("/api/agent/prompt")
      .then(async (r) => {
        if (!r.ok) throw new Error(`${r.status}`);
        return r.text();
      })
      .then((text) => {
        if (alive) setPrompt(text);
      })
      .catch(() => {
        if (alive) setError("暂时无法读取提示词");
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

  async function copyText(text: string, success: string, failure: string) {
    const ok = await writeClipboard(text);
    showFeedback(ok ? "ok" : "err", ok ? success : failure);
    return ok;
  }

  async function copyPrompt() {
    if (!prompt) return;
    const ok = await copyText(prompt, "提示词已复制到剪贴板", "当前环境无法写入剪贴板，请手动选择正文复制。");
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    }
  }

  function selectAllPrompt() {
    const reader = document.querySelector(".prompt-reader");
    if (!reader) return;
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(reader);
    selection?.removeAllRanges();
    selection?.addRange(range);
    showFeedback("ok", "已选中提示词正文，请按 Ctrl+C / ⌘C 手动复制。");
  }

  return (
    <div className="page agent-page">
      <PageHeader
        title="Agent API"
        dek="把接入地址和提示词交给任意 Agent，即可检索新闻、核对证据并生成简报或视频选题。"
      />

      <section className="agent-hero" aria-label="快速接入">
        <div className="agent-hero-main">
          <h2>让 Agent 完成新闻检索与事实核查</h2>
          <ul className="agent-capabilities">
            <li><b>新闻检索与日报</b><span>按北京时间、领域、核实状态分页读取候选与简报。</span></li>
            <li><b>证据核查</b><span>读取原始来源、逐字引文、独立验证来源与冲突记录。</span></li>
            <li><b>选题与视频脚本</b><span>筛选含本地媒体、代码仓库或存在争议的事件。</span></li>
          </ul>
          <div className="agent-hero-actions">
            <button type="button" className="btn-primary" onClick={copyPrompt} disabled={!prompt}>
              {copied ? "提示词已复制" : "复制完整提示词"}
            </button>
            <button type="button" className="btn-quiet" onClick={selectAllPrompt} disabled={!prompt}>
              全选正文
            </button>
            <a className="btn-quiet" href={resolveUrl(promptUrl)} target="_blank" rel="noreferrer">
              打开纯文本提示词 ↗
            </a>
          </div>
          <div className={`copy-status ${feedback.kind}`} role="status" aria-live="polite">
            {feedback.text || "剪贴板不可用时可使用“全选正文”手动复制，复制内容始终是原始纯文本。"}
          </div>
        </div>
        <aside className="agent-endpoint-card" aria-label="API 服务地址">
          <span className="detail-label">API Base URL</span>
          <code>{baseUrl}</code>
          <button
            type="button"
            className="btn-quiet"
            onClick={() => copyText(baseUrl, "接入地址已复制", "复制失败，请手动选择地址复制。")}
          >
            复制接入地址
          </button>
          <p>全部接口只读，不会触发付费核查或修改数据。</p>
        </aside>
      </section>

      <section className="agent-docs" aria-label="接口契约与文档">
        <div className="section-heading">
          <div className="section-heading-main">
            <h2>接口契约与文档</h2>
          </div>
          <p className="section-note">网页文档与机器可读契约分开提供。</p>
        </div>
        <dl className="agent-meta-grid">
          <div>
            <dt>接口契约版本</dt>
            <dd>{contractVersion}</dd>
          </div>
          <div>
            <dt>网页 API 文档</dt>
            <dd><a href={resolveUrl(docsUrl)} target="_blank" rel="noreferrer">Swagger 文档 ↗</a></dd>
          </div>
          <div>
            <dt>机器可读契约</dt>
            <dd><a href={resolveUrl(openapiUrl)} target="_blank" rel="noreferrer">OpenAPI JSON ↗</a></dd>
          </div>
          <div>
            <dt>纯文本提示词</dt>
            <dd><a href={resolveUrl(promptUrl)} target="_blank" rel="noreferrer">/api/agent/prompt ↗</a></dd>
          </div>
        </dl>
      </section>

      <section className="agent-quickstart" aria-label="快速开始">
        <div className="section-heading">
          <div className="section-heading-main">
            <h2>快速开始</h2>
          </div>
        </div>
        <ol>
          <li>复制完整提示词，作为 Agent 的系统指令或工作说明。</li>
          <li>让 Agent 以 API Base URL 作为接口根地址，按用户目标自行选择接口。</li>
          <li>分页读取时携带第一页返回的 <code>snapshot_version</code>；返回 409 时从第一页重新读取。</li>
          <li>列表使用 <code>view=list</code> 降低上下文消耗，确定选题后再读取事件详情与媒体。</li>
        </ol>
      </section>

      <section className="agent-prompt-section" aria-label="完整提示词">
        <div className="section-toolbar">
          <div>
            <h2>完整提示词</h2>
            <p>以下为可读排版预览；复制时保留原始纯文本。</p>
          </div>
          <div className="section-actions">
            <button type="button" className="btn-primary" onClick={copyPrompt} disabled={!prompt}>
              {copied ? "已复制" : "复制提示词"}
            </button>
            <button type="button" className="btn-quiet" onClick={selectAllPrompt} disabled={!prompt}>
              全选正文
            </button>
          </div>
        </div>
        {error && <div className="inline-error" role="alert">{error}</div>}
        {!prompt && !error && <Loading label="正在读取提示词" />}
        {prompt && <PromptReader text={prompt} />}
      </section>

      <section className="agent-examples" aria-label="常见查询示例">
        <div className="section-heading">
          <div className="section-heading-main">
            <h2>按任务查询示例</h2>
          </div>
          <p className="section-note">请求地址可直接复制，配合上方接入地址使用。</p>
        </div>
        <div className="agent-example-list">
          {examples.map((ex) => {
            const raw = /^https?:\/\//i.test(ex.request)
              ? ex.request
              : ex.request.startsWith("/")
                ? `${baseUrl}${ex.request}`
                : ex.request;
            const match = raw.match(/^(GET|POST|PUT|DELETE|PATCH)\s+(.+)$/i);
            const method = match ? match[1].toUpperCase() : "GET";
            const target = match ? match[2] : raw;
            return (
              <article className="agent-example" key={ex.title}>
                <div className="agent-example-head">
                  <b>{ex.title}</b>
                  <span className="method-label">{method}</span>
                </div>
                <code>{target}</code>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() =>
                    copyText(target, `已复制示例：${ex.title}`, "复制失败，请手动选择请求地址。")
                  }
                >
                  复制请求
                </button>
              </article>
            );
          })}
        </div>
        <p className="agent-note">
          完整参数、返回字段与错误结构以 <a href={resolveUrl(docsUrl)} target="_blank" rel="noreferrer">API 文档</a> 为准。
          所有接口只读，不会触发付费核查或修改数据。
        </p>
      </section>
    </div>
  );
}
