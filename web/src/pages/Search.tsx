import { useEffect, useMemo, useRef, useState } from "react";
import type { SearchClaim, SearchItem, SearchResponse, SearchSource, Story, WordCloudData } from "../api";
import { timeAgo, useApi } from "../api";
import { Empty, ErrorState, Link, Loading, PageHeader, StatusBadge, StoryCard } from "../components";
import { ROLE_LABEL, fmtFullDate, statusLabel } from "../ui";

type SearchTab = "all" | "stories" | "items" | "claims" | "sources";

const SEARCH_TABS: { key: SearchTab; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "stories", label: "事件" },
  { key: "items", label: "原始报道" },
  { key: "claims", label: "声明" },
  { key: "sources", label: "信源" },
];


const CLAIM_STATUS: Record<string, string> = {
  supported: "有原文支持",
  partly: "单一来源支持",
  unsupported: "未见支持",
  contradicted: "存在反证",
};

function initialQuery(): string {
  return new URLSearchParams(window.location.search).get("q") || "";
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function Highlight({ text, terms }: { text: string; terms: string[] }) {
  const value = text || "";
  const clean = terms.map((t) => t.trim()).filter(Boolean);
  if (!clean.length || !value) return <>{value}</>;
  const re = new RegExp(`(${clean.map(escapeRegExp).join("|")})`, "ig");
  const lowerTerms = new Set(clean.map((t) => t.toLowerCase()));
  return (
    <>
      {value.split(re).map((part, index) =>
        lowerTerms.has(part.toLowerCase()) ? (
          <mark key={`${part}-${index}`} className="search-mark">{part}</mark>
        ) : (
          <span key={`${part}-${index}`}>{part}</span>
        ),
      )}
    </>
  );
}

function ItemResult({ item, terms }: { item: SearchItem; terms: string[] }) {
  const storyHref = item.story_id ? `/story/${item.story_id}` : "";
  const title = item.title || "未命名报道";
  const target = item.url || item.original_url || "";
  const source = item.source_name || item.publisher || item.source_key;
  const dateValue = item.published_at || item.fetched_at;
  return (
    <article className="search-item">
      <div className="search-item-head">
        <span className="search-item-source">{source}</span>
        {item.publisher && item.publisher !== source && (
          <span className="search-item-publisher">{item.publisher}</span>
        )}
        <span className="meta-sep" aria-hidden="true">·</span>
        <time title={fmtFullDate(dateValue)}>{timeAgo(dateValue)}</time>
        {item.story_status && <StatusBadge status={item.story_status} small />}
      </div>
      <h3 className="search-item-title">
        {storyHref ? (
          <Link to={storyHref}><Highlight text={title} terms={terms} /></Link>
        ) : target ? (
          <a href={target} target="_blank" rel="noreferrer">
            <Highlight text={title} terms={terms} />
          </a>
        ) : (
          <Highlight text={title} terms={terms} />
        )}
      </h3>
      {item.excerpt && (
        <p className="search-item-excerpt">
          <Highlight text={item.excerpt} terms={terms} />
        </p>
      )}
      <div className="search-item-links">
        {storyHref && <Link to={storyHref}>查看事件{ item.story_title_zh || item.story_title ? ` · ${item.story_title_zh || item.story_title}` : ""}</Link>}
        {item.original_url && (
          <a href={item.original_url} target="_blank" rel="noreferrer">原文</a>
        )}
        {item.url && item.url !== item.original_url && (
          <a href={item.url} target="_blank" rel="noreferrer">采集页</a>
        )}
      </div>
    </article>
  );
}

function ClaimResult({ claim, terms }: { claim: SearchClaim; terms: string[] }) {
  return (
    <article className="search-claim">
      <div className="search-claim-meta">
        <span className="search-claim-status">{CLAIM_STATUS[claim.status] || statusLabel(claim.status)}</span>
        {claim.story_id > 0 && (
          <Link to={`/story/${claim.story_id}`}>
            {claim.story_title_zh || claim.story_title || `事件 ${claim.story_id}`}
          </Link>
        )}
        {claim.story_status && <StatusBadge status={claim.story_status} small />}
        <span className="meta-sep" aria-hidden="true">·</span>
        <span>独立来源 {claim.independent_support_count ?? 0}</span>
        {(claim.contradiction_count ?? 0) > 0 && <span>反证 {claim.contradiction_count}</span>}
      </div>
      <p className="search-claim-text">
        <Highlight text={claim.text || ""} terms={terms} />
      </p>
    </article>
  );
}

function SourceResult({ source, terms }: { source: SearchSource; terms: string[] }) {
  const href = source.home || source.url || "";
  const feedHref = `/feed?q=${encodeURIComponent(source.name || source.key || "")}`;
  return (
    <article className="search-source-row">
      <div>
        <h3><Highlight text={source.name || source.key || ""} terms={terms} /></h3>
        <p>
          {source.publisher && source.publisher !== source.name ? `${source.publisher} · ` : ""}
          {ROLE_LABEL[source.channel_role || ""] || source.channel_role || "信源"}
          {source.topic ? ` · ${source.topic}` : ""}
          {source.country ? ` · ${source.country}` : ""}
        </p>
      </div>
      <div className="search-source-actions">
        <span className={`search-source-state is-${source.last_status === "ok" ? "ok" : "warn"}`}>
          {source.last_status === "ok" ? "最近采集成功" : source.last_status === "error" ? "采集异常" : "尚未采集"}
        </span>
        <Link to={feedHref}>查看相关报道</Link>
        {href && <a href={href} target="_blank" rel="noreferrer">打开信源</a>}
      </div>
    </article>
  );
}

function StoryResult({ story }: { story: Story }) {
  return <StoryCard story={story} />;
}

export default function Search() {
  const [query, setQuery] = useState(initialQuery);
  const [submitted, setSubmitted] = useState(initialQuery);
  const [tab, setTab] = useState<SearchTab>("all");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setSubmitted(query.trim()), 220);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    setTab("all");
  }, [submitted]);

  useEffect(() => {
    const q = submitted;
    const next = q
      ? `${window.location.pathname}?q=${encodeURIComponent(q)}`
      : window.location.pathname;
    if (next !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(window.history.state, "", next);
    }
  }, [submitted]);

  useEffect(() => {
    const onPop = () => {
      const value = initialQuery();
      setQuery(value);
      setSubmitted(value.trim());
    };
    window.addEventListener("popstate", onPop);
    inputRef.current?.focus();
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const apiPath = submitted
    ? `/api/search?q=${encodeURIComponent(submitted)}&limit=20`
    : null;
  const { data, error, reload } = useApi<SearchResponse>(apiPath);
  const suggestions = useApi<WordCloudData>(
    submitted ? null : "/api/wordcloud?hours=24&limit=10",
    0,
  );
  const trendingTerms = useMemo(
    () =>
      (suggestions.data?.terms ?? [])
        .map((item) => item.term.trim())
        .filter((term) => term.length >= 2)
        .slice(0, 6),
    [suggestions.data],
  );
  const terms = data?.terms ?? submitted.split(/\s+/).filter(Boolean);
  const counts = useMemo(() => ({
    all: (data?.story_count ?? 0) + (data?.item_count ?? 0) + (data?.claim_count ?? 0) + (data?.source_count ?? 0),
    stories: data?.story_count ?? 0,
    items: data?.item_count ?? 0,
    claims: data?.claim_count ?? 0,
    sources: data?.source_count ?? 0,
  }), [data]);

  const showStories = tab === "all" || tab === "stories";
  const showItems = tab === "all" || tab === "items";
  const showClaims = tab === "all" || tab === "claims";
  const showSources = tab === "all" || tab === "sources";
  const hasAny = Boolean(data && (data.stories.length || data.items.length || data.claims.length || data.sources.length));

  function submitSearch(value: string) {
    const clean = value.trim();
    setQuery(clean);
    setSubmitted(clean);
    setTab("all");
    if (!clean) inputRef.current?.focus();
  }

  return (
    <div className="page search-page">
      <PageHeader
        title="搜索"
        dek="检索事件标题、摘要、声明、原始报道与信源。"
      />

      <section className="search-panel" aria-label="全站搜索">
        <form
          className="search-form"
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            submitSearch(query);
          }}
        >
          <div className="search-input-wrap">
            <svg className="search-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
              <circle cx="11" cy="11" r="6.5" />
              <path d="m16 16 4.5 4.5" />
            </svg>
            <input
              ref={inputRef}
              type="search"
              className="search-input"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="输入模型、机构、事件、关键词或来源"
              aria-label="搜索标题、摘要、声明和来源"
              autoComplete="off"
            />
            {query && (
              <button
                type="button"
                className="search-clear"
                onClick={() => {
                  setQuery("");
                  setSubmitted("");
                  setTab("all");
                  inputRef.current?.focus();
                }}
                aria-label="清空搜索"
              >×</button>
            )}
          </div>
          <button type="submit" className="btn-primary search-submit">搜索</button>
        </form>

        {!submitted && trendingTerms.length > 0 && (
          <div className="search-examples">
            <span>当前热词</span>
            {trendingTerms.map((example) => (
              <button
                key={example}
                type="button"
                className="search-example-chip"
                onClick={() => submitSearch(example)}
              >
                {example}
              </button>
            ))}
          </div>
        )}
      </section>

      {submitted && data && (
        <>
          <div className="search-meta" role="status" aria-live="polite">
            <span>
              “<b>{data.query}</b>” 共找到 <b>{counts.all}</b> 条相关内容
            </span>
            <span className="search-meta-counts">
              事件 {counts.stories} · 原始报道 {counts.items} · 声明 {counts.claims} · 信源 {counts.sources}
              {typeof data.took_ms === "number" ? ` · ${data.took_ms.toFixed(1)}ms` : ""}
            </span>
          </div>
          <div className="search-tabs" role="tablist" aria-label="搜索结果类型">
            {SEARCH_TABS.map((item) => (
              <button
                key={item.key}
                type="button"
                role="tab"
                aria-selected={tab === item.key}
                className={tab === item.key ? "is-active" : ""}
                onClick={() => setTab(item.key)}
              >
                {item.label}
                <span>{counts[item.key]}</span>
              </button>
            ))}
          </div>
        </>
      )}

      {submitted && error && <ErrorState message={error} onRetry={reload} />}
      {submitted && !data && !error && <Loading label="正在搜索" />}
      {!submitted && (
        <Empty
          title="输入关键词开始检索"
          sub="可以搜索事件标题、中文摘要、核查声明、原始报道和已配置信源;多个词用空格分隔。"
        />
      )}

      {submitted && data && !hasAny && (
        <Empty
          title="没有找到相关内容"
          sub="尝试缩短关键词、换一个模型名或公司名，或清除部分限定词。"
          action={<button type="button" className="btn-quiet" onClick={() => submitSearch("")}>清空搜索</button>}
        />
      )}

      {submitted && data && hasAny && (
        <div className="search-results">
          {showStories && data.stories.length > 0 && (
            <section className="search-section" aria-labelledby="search-stories-title">
              <div className="search-section-head">
                <h2 id="search-stories-title">事件</h2>
                <span>{data.story_count} 条</span>
              </div>
              <div className="search-story-list">
                {data.stories.map((story) => (
                  <StoryResult key={story.id} story={story} />
                ))}
              </div>
              {data.story_count > data.stories.length && (
                <p className="search-more-note">仅显示最相关的前 {data.stories.length} 条事件。</p>
              )}
            </section>
          )}

          {showItems && data.items.length > 0 && (
            <section className="search-section" aria-labelledby="search-items-title">
              <div className="search-section-head">
                <h2 id="search-items-title">原始报道与条目</h2>
                <span>{data.item_count} 条</span>
              </div>
              <div className="search-item-list">
                {data.items.map((item) => (
                  <ItemResult key={item.id} item={item} terms={terms} />
                ))}
              </div>
              {data.item_count > data.items.length && (
                <p className="search-more-note">仅显示最相关的前 {data.items.length} 条原始条目。</p>
              )}
            </section>
          )}

          {showClaims && data.claims.length > 0 && (
            <section className="search-section" aria-labelledby="search-claims-title">
              <div className="search-section-head">
                <h2 id="search-claims-title">核查声明</h2>
                <span>{data.claim_count} 条</span>
              </div>
              <div className="search-claim-list">
                {data.claims.map((claim) => (
                  <ClaimResult key={claim.id} claim={claim} terms={terms} />
                ))}
              </div>
              {data.claim_count > data.claims.length && (
                <p className="search-more-note">仅显示最相关的前 {data.claims.length} 条声明。</p>
              )}
            </section>
          )}

          {showSources && data.sources.length > 0 && (
            <section className="search-section" aria-labelledby="search-sources-title">
              <div className="search-section-head">
                <h2 id="search-sources-title">信源</h2>
                <span>{data.source_count} 个</span>
              </div>
              <div className="search-source-list">
                {data.sources.map((source) => (
                  <SourceResult key={source.key} source={source} terms={terms} />
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
