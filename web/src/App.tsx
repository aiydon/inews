import { useEffect, useState } from "react";
import { Bootstrap, money, nextRunText, useApi } from "./api";
import { Link } from "./components";
import Agent from "./pages/Agent";
import Digest from "./pages/Digest";
import Feed from "./pages/Feed";
import Overview from "./pages/Overview";
import Story from "./pages/Story";
import Cost from "./pages/Cost";
import Keywords from "./pages/Keywords";
import Sources from "./pages/Sources";
import Vectors from "./pages/Vectors";

function usePath() {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  return path;
}

type Theme = "light" | "dark";

function initialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem("inews-theme");
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // ignore storage access failures
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function ThemeIcon({ theme }: { theme: Theme }) {
  return theme === "dark" ? (
    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20.2 15.2A8.3 8.3 0 0 1 8.8 3.8 8.5 8.5 0 1 0 20.2 15.2Z" />
    </svg>
  );
}

function ThemeToggle({
  theme,
  onToggle,
  className,
}: {
  theme: Theme;
  onToggle: () => void;
  className?: string;
}) {
  const dark = theme === "dark";
  return (
    <button
      type="button"
      className={className || "theme-toggle"}
      onClick={onToggle}
      aria-label={dark ? "切换到浅色模式" : "切换到深色模式"}
      title={dark ? "浅色模式" : "深色模式"}
    >
      <ThemeIcon theme={theme} />
    </button>
  );
}

const NAV = [
  { to: "/", label: "总览", key: "overview" },
  { to: "/feed", label: "信息流", key: "feed" },
  { to: "/digest", label: "简报", key: "digest" },
  { to: "/keywords", label: "关键词", key: "keywords" },
  { to: "/vectors", label: "语义", key: "vectors" },
  { to: "/sources", label: "信源", key: "sources" },
  { to: "/cost", label: "成本", key: "cost" },
  { to: "/agent", label: "Agent", key: "agent" },
];

function SideNav({
  active,
  variant,
  onPick,
}: {
  active: string;
  variant?: "mobile";
  onPick?: () => void;
}) {
  return (
    <nav className={variant === "mobile" ? "mobile-nav-links" : "side-nav"}>
      {NAV.map((n) => (
        <Link
          key={n.key}
          to={n.to}
          className={`side-link ${active === n.key ? "active" : ""}`}
          onClick={onPick}
        >
          <span>{n.label}</span>
          <i className="side-mark" />
        </Link>
      ))}
    </nav>
  );
}

export default function App() {
  const path = usePath();
  const boot = useApi<Bootstrap>("/api/bootstrap", 30000);
  const b = boot.data;
  const norm = path.replace(/\/$/, "") || "/";
  const page = path.startsWith("/story/")
    ? "story"
    : norm === "/" || norm === "/world"
      ? "overview"
      : norm.slice(1);
  const active = page === "story" ? "feed" : page;
  const [menu, setMenu] = useState(false);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const next = nextRunText(b?.last_run ?? null);
  const sourceTotal = (b?.stats.sources_ok ?? 0) + (b?.stats.sources_error ?? 0);
  const sourceHealth = sourceTotal > 0 ? Math.round(((b?.stats.sources_ok ?? 0) / sourceTotal) * 100) : 0;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem("inews-theme", theme);
    } catch {
      // ignore storage access failures
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    meta?.setAttribute("content", theme === "dark" ? "#12110d" : "#f4f1e8");
  }, [theme]);

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="side-brand-row">
          <Link to="/" className="brand side-brand">
            <span className="brand-cn">inews</span>
            <span className="brand-en">EVIDENCE FIRST</span>
          </Link>
          <ThemeToggle theme={theme} onToggle={() => setTheme(theme === "dark" ? "light" : "dark")} />
        </div>
        <SideNav active={active} />
        <div className="side-bottom">
        {b && (
          <div className="side-brief">
            <div className="side-brief-head">
              <span>实时脉搏</span>
              <i className={`side-pulse-dot ${b.worker_live ? "on" : "off"}`} />
            </div>
            <div className="side-pulse-grid">
              <div>
                <b>{b.stats.verified_24h ?? "暂无"}</b>
                <span>24h 已核实</span>
              </div>
              <div>
                <b>{b.stats.new_24h ?? "暂无"}</b>
                <span>24h 新事件</span>
              </div>
              <div>
                <b>{b.stats.claims_supported ?? "暂无"}</b>
                <span>声明有据</span>
              </div>
              <div>
                <b>{b.stats.sources_ok ?? "暂无"}</b>
                <span>信源在线</span>
              </div>
            </div>
            <div className="side-meter" aria-label={`信源健康度 ${sourceHealth}%`}>
              <i style={{ width: `${sourceHealth}%` }} />
            </div>
            <div className="side-meter-label">
              <span>信源健康度</span>
              <span>{sourceHealth}%</span>
            </div>
          </div>
        )}
        <div className="side-runtime">
          <div className="side-runtime-line">
            <span className={`live ${b?.worker_live ? "on" : "off"}`}>
              <i />
              {b?.worker_live ? "守护中" : "未运行"}
            </span>
            <span className="mono dim">第 {b?.last_run?.id ?? "暂无"} 轮</span>
          </div>
          <div className="side-next">
            <span>下一轮</span>
            <b>{next.time}</b>
            <em>{next.hint}</em>
          </div>
          <Link to="/cost" className="side-cost">
            <span>已用 {b ? money(b.budget.spent) : "暂无"}</span>
            <span>查看明细</span>
          </Link>
        </div>
        </div>
      </aside>

      <div className="shell">
        <header className="mobilebar">
          <Link to="/" className="brand">
            <span className="brand-cn">inews</span>
            <span className="brand-en">EVIDENCE FIRST</span>
          </Link>
          <div className="mobile-actions">
            <ThemeToggle
              theme={theme}
              onToggle={() => setTheme(theme === "dark" ? "light" : "dark")}
              className="theme-toggle mobile-theme-toggle"
            />
            <button className="menu-btn" onClick={() => setMenu((m) => !m)} aria-label="菜单">
              ☰
            </button>
          </div>
        </header>
        <div className={`mobile-drawer ${menu ? "open" : ""}`}>
          <SideNav active={active} variant="mobile" onPick={() => setMenu(false)} />
          <div className="mobile-runtime">
            <span>下一轮</span>
            <b>{next.time}</b>
            <em>{next.hint}</em>
          </div>
        </div>

        <main className="main">
          {boot.error && (
            <div className="banner error">
              无法连接后端：{boot.error}。确认 <code>make start</code> 已运行。
            </div>
          )}
          {page === "overview" && <Overview boot={b} />}
          {page === "feed" && <Feed boot={b} />}
          {page === "digest" && <Digest />}
          {page === "agent" && <Agent />}
          {page === "story" && <Story id={Number(path.split("/")[2] || 0)} />}
          {page === "keywords" && <Keywords />}
          {page === "vectors" && <Vectors />}
          {page === "sources" && <Sources />}
          {page === "cost" && <Cost />}
          {!["overview", "feed", "digest", "agent", "story", "keywords", "vectors", "sources", "cost"].includes(page) && (
            <div className="notfound">
              <h1>404</h1>
              <p>此页面不存在。</p>
              <Link to="/">返回总览</Link>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
