import React, { useEffect, useState } from "react";
import { Bootstrap, money, nextRunText, storyTitle, useApi } from "./api";
import { Link } from "./components";
import Feed from "./pages/Feed";
import Overview from "./pages/Overview";
import Story from "./pages/Story";
import Cost from "./pages/Cost";
import Keywords from "./pages/Keywords";
import Sources from "./pages/Sources";

function usePath() {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  return path;
}

const NAV = [
  { to: "/", label: "总览", key: "overview" },
  { to: "/feed", label: "信息流", key: "feed" },
  { to: "/keywords", label: "关键词", key: "keywords" },
  { to: "/sources", label: "信源", key: "sources" },
  { to: "/cost", label: "成本", key: "cost" },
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
  const next = nextRunText(b?.last_run ?? null);

  const topStory = b?.stories?.slice().sort((x, y) => y.importance - x.importance)[0];
  const rootKeywords = b?.keywords?.filter(
    (k) => k.enabled && (k.tier === "root" || !k.tier),
  ) ?? [];
  const sourceTotal = (b?.stats.sources_ok ?? 0) + (b?.stats.sources_error ?? 0);
  const sourceHealth = sourceTotal > 0 ? Math.round(((b?.stats.sources_ok ?? 0) / sourceTotal) * 100) : 0;

  return (
    <div className="app">
      <aside className="sidebar">
        <Link to="/" className="brand side-brand">
          <span className="brand-cn">inews</span>
          <span className="brand-en">EVIDENCE FIRST</span>
        </Link>
        <p className="side-dek">多源核查 · 证据优先</p>
        <SideNav active={active} />
        {b && (
          <div className="side-brief">
            <div className="side-brief-head">
              <span>LIVE PULSE</span>
              <i className={`side-pulse-dot ${b.worker_live ? "on" : "off"}`} />
            </div>
            <div className="side-pulse-grid">
              <div>
                <b>{b.stats.verified_24h ?? "—"}</b>
                <span>24h 已核实</span>
              </div>
              <div>
                <b>{b.stats.new_24h ?? "—"}</b>
                <span>24h 新事件</span>
              </div>
              <div>
                <b>{b.stats.claims_supported ?? "—"}</b>
                <span>声明有据</span>
              </div>
              <div>
                <b>{b.stats.sources_ok ?? "—"}</b>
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
            {topStory && (
              <Link to={`/story/${topStory.id}`} className="side-story">
                <span className="side-story-kicker">TOP SIGNAL</span>
                <b>{storyTitle(topStory)}</b>
                <em>重要度 {Math.round(topStory.importance)} · {topStory.source_count} 源</em>
              </Link>
            )}
            {rootKeywords.length > 0 && (
              <div className="side-tags" aria-label="根主题">
                {rootKeywords.map((k) => (
                  <Link
                    key={k.id}
                    to={`/feed?keyword=${encodeURIComponent(k.term)}`}
                    className="side-tag"
                  >
                    {k.term}
                  </Link>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="side-runtime">
          <div className="side-runtime-line">
            <span className={`live ${b?.worker_live ? "on" : "off"}`}>
              <i />
              {b?.worker_live ? "守护中" : "未运行"}
            </span>
            <span className="mono dim">LOOP #{b?.last_run?.id ?? "—"}</span>
          </div>
          <div className="side-next">
            <span>下一轮</span>
            <b>{next.time}</b>
            <em>{next.hint}</em>
          </div>
          <Link to="/cost" className="side-cost">
            <span>已用 {b ? money(b.budget.spent) : "—"}</span>
            <span>明细 →</span>
          </Link>
        </div>
      </aside>

      <div className="shell">
        <header className="mobilebar">
          <Link to="/" className="brand">
            <span className="brand-cn">inews</span>
            <span className="brand-en">EVIDENCE FIRST</span>
          </Link>
          <button className="menu-btn" onClick={() => setMenu((m) => !m)} aria-label="菜单">
            ☰
          </button>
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
          {page === "story" && <Story id={Number(path.split("/")[2] || 0)} />}
          {page === "keywords" && <Keywords />}
          {page === "sources" && <Sources />}
          {page === "cost" && <Cost />}
          {!["overview", "feed", "story", "keywords", "sources", "cost"].includes(page) && (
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
