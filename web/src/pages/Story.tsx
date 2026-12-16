import { useEffect, useState } from "react";
import {
  Claim,
  Media,
  StoryDetail,
  fmtDate,
  money,
  num,
  storySummary,
  storyTitle,
  timeAgo,
  useApi,
} from "../api";
import {
  ConfidenceBar,
  Empty,
  Link,
  Loading,
  STATUS_LABEL,
  StatusBadge,
  WashFlag,
} from "../components";

const CLAIM_LABEL: Record<string, string> = {
  supported: "多源有据",
  partly: "仅单源",
  unsupported: "未见支持",
  contradicted: "来源冲突",
};

const VERDICT_TEXT: Record<string, string> = {
  verified: "多个独立来源逐字支持核心声明，证据覆盖达到已核实阈值。",
  mostly: "核心事实有据，但独立来源或一手证据不足二项之一。",
  disputed: "来源之间存在可定位的冲突，或仓库核查否定了关键声明。",
  unverified: "目前只有转述或单一来源，尚不足以确认。",
};

function ClaimRow({ c, idx, solo }: { c: Claim; idx: number; solo?: boolean }) {
  const [open, setOpen] = useState(idx === 0);
  return (
    <div className={`claim claim-${c.status}`}>
      <div className="claim-head" onClick={() => setOpen((o) => !o)}>
        <span className="claim-idx">{String(idx + 1).padStart(2, "0")}</span>
        <div className="claim-main">
          <p>{c.text}</p>
          <div className="claim-meta">
            <span className={`claim-status cs-${c.status}`}>
              {c.status === "supported" && solo ? "一手有据" : CLAIM_LABEL[c.status]}
            </span>
            <span>{c.source_count} 个来源</span>
            <span>{c.evidence.filter((e) => e.quote_ok).length} 条引文</span>
          </div>
        </div>
        <span className="chev">{open ? "−" : "+"}</span>
      </div>
      {open && (
        <div className="evidence-list">
          {c.evidence.length === 0 && (
            <div className="evidence empty-ev">模型没有找到可落地的原文引文，该声明按未见支持计。</div>
          )}
          {c.evidence.map((e) => (
            <div key={e.id} className={`evidence ${e.quote_ok ? "" : "unverified-quote"}`}>
              <div className="quote">{e.quote}</div>
              <div className="ev-meta">
                <a href={e.source_url} target="_blank" rel="noreferrer">
                  {e.source_name}
                </a>
                {e.quote_ok ? (
                  <span className="grounded">原文命中</span>
                ) : e.source_name.startsWith("GitHub") ? (
                  <span className="grounded">仓库实证</span>
                ) : (
                  <span className="not-grounded">未逐字命中，已降权</span>
                )}
                <span className={e.supports ? "supports" : "contradicts"}>
                  {e.supports ? "支持" : "冲突"}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function Story({ id }: { id: number }) {
  const { data: s, error } = useApi<StoryDetail>(`/api/stories/${id}`, 30000);
  const [tab, setTab] = useState<"claims" | "repos" | "sources">("claims");
  const [showOriginal, setShowOriginal] = useState(
    () => new URLSearchParams(window.location.search).get("original") === "1",
  );
  const [preview, setPreview] = useState<Media | null>(null);
  const [showAllMedia, setShowAllMedia] = useState(false);

  useEffect(() => {
    if (s && s.claims.length === 0 && s.repos.length > 0) setTab("repos");
  }, [s?.id, s?.claims.length, s?.repos.length]);
  useEffect(() => {
    if (!preview) return;
    const close = (e: KeyboardEvent) => { if (e.key === "Escape") setPreview(null); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [preview]);

  if (error) return <div className="banner error">{error}</div>;
  if (!s) return <Loading label="读取核查档案" />;

  const supported = s.claims.filter((c) => c.status === "supported").length;
  const repoOnly = s.claims.length === 0 && s.repos.length > 0;
  const solo = s.source_count <= 1;
  const verdictText = repoOnly
    ? "仓库已由 pi agent 只读核验；该项目只有单一来源，未做跨源新闻比对。"
    : s.status === "verified" && solo
      ? "一手官方源逐字确认了该声明；事件只有单一来源，未做跨源比对。"
      : VERDICT_TEXT[s.status];
  const contradicted = s.claims.filter((c) => c.status === "contradicted").length;
  const grounded = s.claims.flatMap((c) => c.evidence).filter((e) => e.quote_ok).length;
  const uniqueSources = Array.from(new Set(s.items.map((i) => i.source_name)));
  const domains = uniqueSources.length;
  const hasTitleOriginal = Boolean(s.title_zh && s.title && s.title_zh !== s.title);
  const hasSummaryOriginal = Boolean(s.summary_zh && s.summary && s.summary_zh !== s.summary);
  const hasOriginal = hasTitleOriginal || hasSummaryOriginal;
  const visibleMedia = showAllMedia ? s.media : s.media.slice(0, 8);

  const timeline = [
    ...(s.first_published_at && s.first_published_at !== s.first_seen
      ? [{ t: s.first_published_at, label: "事件最早出现" }] : []),
    { t: s.first_seen, label: "首次进入聚合" },
    ...s.items.slice(0, 4).map((i) => ({ t: i.published_at, label: `${i.source_name} 发布` })),
    ...(s.verified_at ? [{ t: s.verified_at, label: "完成本轮核查" }] : []),
  ].sort((a, b) => new Date(a.t).getTime() - new Date(b.t).getTime());

  return (
    <div className="story-page">
      <div className="crumbs">
        <Link to="/feed">信息流</Link>
        <span>/</span>
        <span className="mono">EVENT {String(s.id).padStart(4, "0")}</span>
      </div>

      <header className="story-head">
        <div className="story-head-main">
          <div className="story-labels">
            <StatusBadge status={s.status} solo={solo} />
            <span className="cat">{s.category}</span>
            <WashFlag risk={s.wash_risk} detail={s.wash_detail} />
            <span className="time" title="合并前的最早发布时间">最初出现 {timeAgo(s.first_published_at || s.first_seen)}</span>
            {hasOriginal && (
              <button
                type="button"
                className="text-toggle"
                aria-expanded={showOriginal}
                onClick={() => setShowOriginal((v) => !v)}
              >
                {showOriginal ? "收起原文" : "对照原文"}
              </button>
            )}
          </div>
          <h1>{storyTitle(s)}</h1>
          {storySummary(s) && <p className="story-dek">{storySummary(s)}</p>}
          {showOriginal && hasOriginal && (
            <div className="story-original">
              <div className="story-original-head">
                <span className="k">原文</span>
                <span>机器翻译 原文对照</span>
              </div>
              {hasTitleOriginal && <p className="original-title">{s.title}</p>}
              {hasSummaryOriginal && <p className="original-summary">{s.summary}</p>}
            </div>
          )}
          <div className="story-sources-line">
            {uniqueSources.slice(0, 4).map((name) => <span key={name}>{name}</span>)}
            {uniqueSources.length > 4 && <span className="dim">+{uniqueSources.length - 4}</span>}
            <span className="dim">·</span>
            <span>{s.items.length} 篇报道</span>
            <span className="story-cost">核查 {money(s.cost_cny)}</span>
          </div>
        </div>
        <div className="verdict-card">
          <div className="verdict-top">
            <span className="mono k">核查结论</span>
          </div>
          <div className="verdict-score">
            <b>{s.confidence}</b>
            <span>/ 100 可信度</span>
          </div>
          <ConfidenceBar value={s.confidence} />
          <div
            className="verdict-importance"
            title="综合可信度、独立来源、一手信源、报道规模、核实状态与时效"
          >
            <span>重要度</span>
            <b>{Math.round(s.importance)}</b>
            <span>/ 100</span>
          </div>
          <p>{verdictText}</p>
          <div className="verdict-facts">
            <div>
              <b>{repoOnly ? s.repos.length : supported}</b>
              <span>{repoOnly ? "仓库已核" : "有据声明"}</span>
            </div>
            <div>
              <b>{domains}</b>
              <span>{solo ? "一手来源" : "独立来源"}</span>
            </div>
            <div>
              <b>{grounded}</b>
              <span>逐字引文</span>
            </div>
            <div>
              <b>{contradicted}</b>
              <span>冲突项</span>
            </div>
          </div>
        </div>
      </header>

      {s.media.length > 0 && (
        <section className="story-media" aria-label="媒体素材">
          <div className="story-media-head">
            <span className="mono k">媒体</span>
            <span>{s.media.length} 项配图与视频</span>
            {s.media.length > 8 && (
              <button type="button" className="media-more" onClick={() => setShowAllMedia((v) => !v)}>
                {showAllMedia ? "收起" : `查看全部 ${s.media.length} 项`}
              </button>
            )}
          </div>
          <div className={`story-media-grid ${visibleMedia.length === 1 ? "single" : visibleMedia.length === 2 ? "duo" : ""}`}>
            {visibleMedia.map((m, idx) => (
              <figure key={m.id} className={`media-card kind-${m.kind}`}>
                {m.kind === "image" ? (
                  <button type="button" className="media-image-btn" onClick={() => setPreview(m)} aria-label="查看大图">
                    <img src={m.url} alt={m.alt || m.caption || "新闻配图"} loading={idx < 2 ? "eager" : "lazy"} />
                  </button>
                ) : m.kind === "video" ? (
                  <video src={m.url} controls preload="metadata" playsInline />
                ) : m.kind === "embed" ? (
                  <iframe
                    src={m.url}
                    title={m.caption || m.alt || "视频"}
                    loading="lazy"
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                    allowFullScreen
                  />
                ) : m.kind === "audio" ? (
                  <audio src={m.url} controls preload="metadata" />
                ) : null}
                {(m.caption || m.alt || m.source_url) && (
                  <figcaption>
                    <span>{m.caption || m.alt}</span>
                    {m.source_url && (
                      <a href={m.source_url} target="_blank" rel="noreferrer">
                        {m.source_name || "来源"}
                      </a>
                    )}
                  </figcaption>
                )}
              </figure>
            ))}
          </div>
        </section>
      )}

      {preview && (
        <div className="media-lightbox" role="dialog" aria-modal="true" aria-label="图片预览" onClick={() => setPreview(null)}>
          <div className="media-lightbox-inner" onClick={(e) => e.stopPropagation()}>
            <button type="button" className="media-lightbox-close" onClick={() => setPreview(null)} aria-label="关闭">
              ×
            </button>
            <img src={preview.url} alt={preview.alt || preview.caption || "新闻配图"} />
            {(preview.caption || preview.alt) && <p>{preview.caption || preview.alt}</p>}
            {preview.source_url && (
              <a href={preview.source_url} target="_blank" rel="noreferrer">查看来源</a>
            )}
          </div>
        </div>
      )}

      <div className="story-layout">
        <article className="story-body">
          <div className="story-tabs" role="tablist">
            <button role="tab" aria-selected={tab === "claims"} className={tab === "claims" ? "on" : ""} onClick={() => setTab("claims")}>
              声明 <b>{s.claims.length}</b>
            </button>
            {s.repos.length > 0 && (
              <button role="tab" aria-selected={tab === "repos"} className={tab === "repos" ? "on" : ""} onClick={() => setTab("repos")}>
                代码仓库 <b>{s.repos.length}</b>
              </button>
            )}
            <button role="tab" aria-selected={tab === "sources"} className={tab === "sources" ? "on" : ""} onClick={() => setTab("sources")}>
              聚合来源 <b>{s.items.length}</b>
            </button>
          </div>

          {tab === "claims" && (
          <section className="block">
            <div className="claims">
              {s.claims.length === 0 && (repoOnly ? (
                <div className="repo-only-note">
                  这是 GitHub 仓库条目，事实核查以下方仓库实证为准；未进行跨源新闻声明比对。
                </div>
              ) : (
                <Empty title="尚未抽取声明" sub="等待下一轮核查。" />
              ))}
              {s.claims.map((c, i) => (
                <ClaimRow key={c.id} c={c} idx={i} solo={solo} />
              ))}
            </div>
          </section>
          )}

          {tab === "repos" && s.repos.length > 0 && (
            <section className="block">
              {s.repos.map((r) => (
                <div key={r.id} className={`repo-card rv-${r.verdict}`}>
                  <div className="repo-head">
                    <div>
                      <a href={r.url} target="_blank" rel="noreferrer" className="repo-name">
                        {r.repo}
                      </a>
                      <div className="repo-sub">
                        {r.result?.what_it_is || "仓库已下载并核查"}
                      </div>
                    </div>
                    <span className={`repo-verdict rv-${r.verdict}`}>
                      {r.verdict === "supported"
                        ? "仓库支持声明"
                        : r.verdict === "refuted"
                          ? "仓库否定声明"
                          : r.verdict === "mixed"
                            ? "部分相符"
                            : "待进一步确认"}
                    </span>
                  </div>
                  <div className="repo-facts">
                    <div>
                      <span>Stars</span>
                      <b>{num(r.stars)}</b>
                    </div>
                    <div>
                      <span>Forks</span>
                      <b>{num(r.forks)}</b>
                    </div>
                    <div>
                      <span>License</span>
                      <b>{r.license || "暂无"}</b>
                    </div>
                    <div>
                      <span>语言</span>
                      <b>{r.language || "暂无"}</b>
                    </div>
                    <div>
                      <span>最近推送</span>
                      <b>{fmtDate(r.pushed_at)}</b>
                    </div>
                    <div>
                      <span>本地缓存</span>
                      <b>{r.cache_path ? "已下载" : "仅 API"}</b>
                    </div>
                  </div>
                  {r.summary && <p className="repo-summary">{r.summary}</p>}
                  {!!r.result?.claims?.length && (
                    <div className="repo-claims">
                      {r.result.claims.map((c, i) => (
                        <div key={i} className={`repo-claim rc-${c.verdict}`}>
                          <span className="rc-dot" />
                          <div>
                            <p>{c.claim}</p>
                            <span>
                              {c.verdict === "confirmed"
                                ? "确认"
                                : c.verdict === "refuted"
                                  ? "否定"
                                  : "不明确"}{" "}
                              ，{c.evidence}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  {!!r.result?.red_flags?.length && (
                    <div className="redflags">
                      <span className="mono k">风险点</span>
                      {r.result.red_flags.map((f, i) => (
                        <p key={i}>{f}</p>
                      ))}
                    </div>
                  )}
                  <div className="repo-cost">
                    核查成本 {money(r.cost_cny)}，{fmtDate(r.checked_at)}，{r.readme_chars} 字符 README
                  </div>
                </div>
              ))}
            </section>
          )}

          {tab === "sources" && (
          <section className="block">
            <div className="source-list">
              {s.items.map((i) => (
                <div key={i.id} className={`source-item ${i.src_primary ? "primary" : ""}`}>
                  <div className="source-item-head">
                    <span className="src-name">{i.source_name}</span>
                    {!!i.src_primary && <span className="primary-tag">一手信源</span>}
                    <span className="src-time">{fmtDate(i.published_at)}</span>
                  </div>
                  <a href={i.url} target="_blank" rel="noreferrer" className="source-title">
                    {i.title}
                  </a>
                </div>
              ))}
            </div>
          </section>
          )}
        </article>

        <aside className="story-side">
          <details className="side-block why-block">
            <summary>
              <span className="mono k">规则</span>
              <span>判定规则</span>
            </summary>
            <div className="why">
              <p><b>支持</b>：至少两个独立域名，且有逐字命中的引文；一手来源会额外提高可信度。</p>
              <p><b>冲突</b>：两个来源对同一事实给出不相容表述，且双方引文都命中原文。</p>
              <p><b>降权</b>：正文跨源重合度 ≥55% 判为高风险洗稿，可信度封顶 55。</p>
              <p className="why-note">机器辅助判定，不是终审。所有结论都能沿引文回看原文。</p>
            </div>
            {s.wash_detail && (
              <div className={`wash-note wr-${s.wash_risk}`}>
                <span className="mono k">洗稿检查</span>
                <p>{s.wash_detail}</p>
              </div>
            )}
          </details>

          <div className="side-block">
            <div className="side-head">
              <span className="mono k">时间线</span>
            </div>
            <ul className="timeline">
              {timeline.map((t, i) => (
                <li key={i}>
                  <span className="tl-dot" />
                  <span className="tl-label">{t.label}</span>
                  <span className="tl-time">{fmtDate(t.t)}</span>
                </li>
              ))}
            </ul>
          </div>

          {s.related.length > 0 && (
            <div className="side-block">
              <div className="side-head">
                <span className="mono k">相关事件</span>
              </div>
              <ul className="related">
                {s.related.map((r) => (
                  <li key={r.id}>
                    <Link to={`/story/${r.id}`}>{storyTitle(r)}</Link>
                    <span>{STATUS_LABEL[r.status]} · {timeAgo(r.updated_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

        </aside>
      </div>
    </div>
  );
}
