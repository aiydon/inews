import React, { useEffect, useState } from "react";
import { Bootstrap, useApi, money } from "./api";
import { Link } from "./components";
import Feed from "./pages/Feed";
import Story from "./pages/Story";
import Cost from "./pages/Cost";
import Keywords from "./pages/Keywords";
import Sources from "./pages/Sources";
import World from "./pages/World";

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
  { to: "/", label: "信息流", key: "feed" },
  { to: "/world", label: "世界", key: "world" },
  { to: "/keywords", label: "关键词", key: "keywords" },
  { to: "/sources", label: "信源", key: "sources" },
  { to: "/cost", label: "成本", key: "cost" },
];

export default function App() {
  const path = usePath();
  const boot = useApi<Bootstrap>("/api/bootstrap", 30000);
  const b = boot.data;
  const norm = path.replace(/\/$/, "") || "/";
  const page = path.startsWith("/story/") ? "story" : norm === "/" ? "/" : norm.slice(1);
  const [menu, setMenu] = useState(false);

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand">
            <span className="brand-cn">inews</span>
            <span className="brand-en">GLOBAL AI NEWS</span>
          </Link>
          <nav className={`nav ${menu ? "open" : ""}`}>
            {NAV.map((n) => (
              <Link
                key={n.key}
                to={n.to}
                className={`nav-link ${page === n.key || (page === "story" && n.key === "feed") ? "active" : ""}`}
                onClick={() => setMenu(false)}
              >
                {n.label}
              </Link>
            ))}
          </nav>
          <div className="topbar-right">
            <span className={`live ${b?.worker_live ? "on" : "off"}`}>
              <i />
              {b?.worker_live ? "守护中" : "未运行"}
            </span>
            {b && (
              <Link to="/cost" className="budget-mini">
                已用 {money(b.budget.spent)}
              </Link>
            )}
            <button className="menu-btn" onClick={() => setMenu((m) => !m)} aria-label="菜单">
              ☰
            </button>
          </div>
        </div>
      </header>

      <main className="main">
        {boot.error && (
          <div className="banner error">
            无法连接后端：{boot.error}。确认 <code>make start</code> 已运行。
          </div>
        )}
        {page === "/" && <Feed boot={b} />}
        {page === "story" && <Story id={Number(path.split("/")[2] || 0)} />}
        {page === "world" && <World />}
        {page === "keywords" && <Keywords />}
        {page === "sources" && <Sources />}
        {page === "cost" && <Cost />}
        {!["/", "story", "world", "keywords", "sources", "cost"].includes(page) && (
          <div className="notfound">
            <h1>404</h1>
            <p>此页面不存在。</p>
            <Link to="/">返回信息流</Link>
          </div>
        )}
      </main>

      <footer className="footer">
        <div>
          <span className="brand-cn small">inews</span>
          <span className="footer-sep">/</span>
          多源聚合 · 逐句溯源 · 规则化判定
        </div>
        <div className="footer-meta">
          {b && (
            <>
              <span>{b.stats.stories} 个事件</span>
              <span>{b.stats.claims} 条声明</span>
              <span>{b.stats.repos_checked} 个仓库已核</span>
            </>
          )}
        </div>
      </footer>
    </div>
  );
}
