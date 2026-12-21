import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Bootstrap, nextRunText, useApi } from "./api";
import { Link, Loading, navigate } from "./components";
import { fmtTimeOnly, money } from "./ui";

const Overview = lazy(() => import("./pages/Overview"));
const Feed = lazy(() => import("./pages/Feed"));
const Digest = lazy(() => import("./pages/Digest"));
const Search = lazy(() => import("./pages/Search"));
const Agent = lazy(() => import("./pages/Agent"));
const Story = lazy(() => import("./pages/Story"));
const Keywords = lazy(() => import("./pages/Keywords"));
const Vectors = lazy(() => import("./pages/Vectors"));
const Sources = lazy(() => import("./pages/Sources"));
const Cost = lazy(() => import("./pages/Cost"));

const KNOWN_PAGES: Record<string, true> = {
  overview: true,
  search: true,
  feed: true,
  digest: true,
  agent: true,
  story: true,
  keywords: true,
  vectors: true,
  sources: true,
  cost: true,
};

const NAV_GROUPS: {
  label: string;
  items: { to: string; label: string; key: string }[];
}[] = [
  {
    label: "阅读",
    items: [
      { to: "/", label: "总览", key: "overview" },
      { to: "/feed", label: "信息流", key: "feed" },
      { to: "/digest", label: "简报", key: "digest" },
      { to: "/search", label: "搜索", key: "search" },
    ],
  },
  {
    label: "探索",
    items: [
      { to: "/keywords", label: "关键词", key: "keywords" },
      { to: "/vectors", label: "语义图谱", key: "vectors" },
    ],
  },
  {
    label: "工具",
    items: [
      { to: "/sources", label: "信源", key: "sources" },
      { to: "/cost", label: "成本", key: "cost" },
      { to: "/agent", label: "Agent API", key: "agent" },
    ],
  },
];

const PAGE_TITLES: Record<string, string> = {
  overview: "总览",
  search: "搜索",
  feed: "信息流",
  digest: "简报",
  keywords: "关键词",
  vectors: "语义图谱",
  sources: "信源",
  cost: "成本",
  agent: "Agent API",
  story: "新闻详情",
};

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
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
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
      className={className || "icon-btn"}
      onClick={onToggle}
      aria-label={dark ? "切换到浅色模式" : "切换到深色模式"}
      aria-pressed={dark}
      title={dark ? "浅色模式" : "深色模式"}
    >
      <ThemeIcon theme={theme} />
    </button>
  );
}


function NavIcon({ name }: { name: string }) {
  const common = {
    width: 17, height: 17, viewBox: "0 0 24 24", fill: "none",
    stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const, "aria-hidden": true,
  };
  switch (name) {
    case "overview":
      return <svg {...common}><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></svg>;
    case "feed":
      return <svg {...common}><path d="M4 6h16M4 12h16M4 18h11" /><circle cx="20" cy="18" r="1.5" /></svg>;
    case "digest":
      return <svg {...common}><path d="M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2V4Z" /><path d="M8 8h7M8 12h7M8 16h4" /></svg>;
    case "search":
      return <svg {...common}><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>;
    case "keywords":
      return <svg {...common}><circle cx="6" cy="12" r="2.2" /><circle cx="18" cy="6" r="2.2" /><circle cx="18" cy="18" r="2.2" /><path d="M8.1 11.2 15.9 7M8.1 12.8l7.8 4.2" /></svg>;
    case "vectors":
      return <svg {...common}><circle cx="6" cy="8" r="1.8" /><circle cx="12" cy="16" r="1.8" /><circle cx="18" cy="7" r="1.8" /><circle cx="19" cy="17" r="1.4" /><path d="M7.7 8.8 10.3 14M13.7 14.6l3.8-5.8" /></svg>;
    case "sources":
      return <svg {...common}><circle cx="12" cy="12" r="2" /><path d="M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7M5.6 18.4a9 9 0 0 1 0-12.8M18.4 5.6a9 9 0 0 1 0 12.8" /></svg>;
    case "cost":
      return <svg {...common}><path d="M4 19V5M4 19h16" /><path d="m7 15 4-4 3 2 4-6" /></svg>;
    case "agent":
      return <svg {...common}><rect x="3" y="4" width="18" height="16" rx="2" /><path d="m7 9 3 3-3 3M13 15h4" /></svg>;
    default:
      return null;
  }
}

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
    <nav
      className={variant === "mobile" ? "mobile-nav" : "side-nav"}
      aria-label={variant === "mobile" ? "移动导航" : "主导航"}
    >
      {NAV_GROUPS.map((group) => (
        <div className="nav-group" key={group.label}>
          <span className="nav-group-label">{group.label}</span>
          {group.items.map((n) => {
            const isCurrent = active === n.key;
            return (
              <Link
                key={n.key}
                to={n.to}
                className={`nav-link${isCurrent ? " is-active" : ""}`}
                onClick={onPick}
                aria-current={isCurrent ? "page" : undefined}
              >
                <NavIcon name={n.key} />
                <span>{n.label}</span>
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}

function MobileRuntime({ boot }: { boot: Bootstrap | null }) {
  const next = nextRunText(boot?.last_run ?? null);
  const live = Boolean(boot?.worker_live);
  return (
    <div className="mobile-runtime">
      <span className={`live-dot ${live ? "on" : "off"}`} aria-hidden="true" />
      <span>{boot ? (live ? "采集正常" : "采集已暂停") : "正在连接"}</span>
      <span className="runtime-time">下次采集 {next.time}</span>
    </div>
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
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const next = nextRunText(b?.last_run ?? null);
  const lastUpdated = b?.last_run?.finished_at || b?.last_run?.started_at || "";
  const live = Boolean(b?.worker_live);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    try {
      window.localStorage.setItem("inews-theme", theme);
    } catch {
      // ignore storage access failures
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    meta?.setAttribute("content", theme === "dark" ? "#171816" : "#f8f7f4");
  }, [theme]);

  useEffect(() => {
    setMenu(false);
    const title = PAGE_TITLES[page];
    document.title = title ? `${title} · inews` : "inews · 多源新闻核查";
  }, [path, page]);

  useEffect(() => {
    if (!menu) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setMenu(false);
      menuButtonRef.current?.focus();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [menu]);

  useEffect(() => {
    const desktop = window.matchMedia?.("(min-width: 901px)");
    if (!desktop) return;
    const onChange = (e: MediaQueryListEvent) => {
      if (e.matches) setMenu(false);
    };
    desktop.addEventListener("change", onChange);
    return () => desktop.removeEventListener("change", onChange);
  }, []);

  return (
    <div className="app">
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      <aside className="sidebar" aria-label="侧边栏">
        <div className="brand-block">
          <Link to="/" className="brand">
            <span className="brand-cn">inews</span>
            <span className="brand-tag">多源新闻 · 证据核查</span>
          </Link>
        </div>
        <SideNav active={active} />
        <div className="sidebar-footer">
          <div className="sidebar-status">
            <span className={`live-dot ${live ? "on" : "off"}`} aria-hidden="true" />
            <span>{b ? (live ? "采集正常" : "采集已暂停") : "正在连接"}</span>
            {lastUpdated && <span className="sidebar-time">更新 {fmtTimeOnly(lastUpdated)}</span>}
          </div>
          <div className="sidebar-footer-row">
            <Link to="/cost" className="sidebar-cost">
              {b ? `累计成本 ${money(b.budget.spent)}` : "成本明细"}
            </Link>
            <ThemeToggle
              theme={theme}
              onToggle={() => setTheme(theme === "dark" ? "light" : "dark")}
            />
          </div>
        </div>
      </aside>

      <div className="shell">
        <header className="mobilebar">
          <Link to="/" className="brand">
            <span className="brand-cn">inews</span>
            <span className="brand-tag">多源新闻 · 证据核查</span>
          </Link>
          <div className="mobile-actions">
            <Link to="/search" className="icon-btn mobile-search-btn" aria-label="搜索新闻" title="搜索">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
            </Link>
            <ThemeToggle
              theme={theme}
              onToggle={() => setTheme(theme === "dark" ? "light" : "dark")}
              className="icon-btn"
            />
            <button
              ref={menuButtonRef}
              type="button"
              className="menu-btn icon-btn"
              onClick={() => setMenu((m) => !m)}
              aria-label={menu ? "关闭导航菜单" : "打开导航菜单"}
              aria-expanded={menu}
              aria-controls="mobile-nav"
            >
              {menu ? (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
              ) : (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
              )}
            </button>
          </div>
        </header>
        {menu && (
          <button
            type="button"
            className="mobile-backdrop"
            aria-label="关闭导航菜单"
            onClick={() => setMenu(false)}
          />
        )}
        <div
          id="mobile-nav"
          className={`mobile-drawer${menu ? " is-open" : ""}`}
          aria-hidden={!menu}
        >
          <SideNav active={active} variant="mobile" onPick={() => setMenu(false)} />
          <MobileRuntime boot={b} />
        </div>

        <main id="main-content" className="main" tabIndex={-1}>
          {boot.error && (
            <div className="inline-error" role="alert">
              <span>暂时无法连接服务，已显示本地可用内容。</span>
              <button type="button" onClick={boot.reload}>
                重试
              </button>
            </div>
          )}
          <Suspense fallback={<Loading label="载入页面" />}>
            {page === "overview" && <Overview boot={b} />}
            {page === "feed" && <Feed boot={b} />}
            {page === "digest" && <Digest />}
            {page === "search" && <Search />}
            {page === "agent" && <Agent />}
            {page === "story" && <Story id={Number(path.split("/")[2] || 0)} />}
            {page === "keywords" && <Keywords />}
            {page === "vectors" && <Vectors />}
            {page === "sources" && <Sources />}
            {page === "cost" && <Cost />}
            {!Object.hasOwn(KNOWN_PAGES, page) && (
              <div className="not-found">
                <h1>页面不存在</h1>
                <p>该地址没有对应的新闻页面。</p>
                <button type="button" className="btn-primary" onClick={() => navigate("/")}>
                  返回总览
                </button>
              </div>
            )}
          </Suspense>
        </main>
      </div>
    </div>
  );
}
