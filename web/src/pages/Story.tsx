import { useEffect, useState } from "react";
import {
  Claim,
  StoryDetail,
  fmtDate,
  money,
  num,
  storySummary,
  storyTitle,
  useApi,
} from "../api";
import MediaCarousel, { summarizeMedia } from "../components/MediaCarousel";
import {
  ConfidenceBar,
  Empty,
  ErrorState,
  Link,
  Loading,
  StatusBadge,
  VerificationKind,
  WashFlag,
} from "../components";
import {
  evidenceNaturalConclusion,
  evidenceScopeLabel,
  fmtFullDate,
  reviewReasonLabel,
  statusLabel,
  timeAgo,
} from "../ui";

const CLAIM_LABEL: Record<string, string> = {
  supported: "多个独立来源支持",
  partly: "单一来源支持",
  unsupported: "未见支持",
  contradicted: "存在反证",
};

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function sourceLinks(item: {
  url?: string;
  raw_url?: string;
  canonical_url?: string;
  original_url?: string;
  aggregate_url?: string;
}): { label: string; href: string }[] {
  const links: { label: string; href: string }[] = [];
  const add = (label: string, href?: string) => {
    const value = (href || "").trim();
    if (value && !links.some((l) => l.href === value)) links.push({ label, href: value });
  };
  add("原文", item.original_url);
  add("采集页面", item.raw_url || item.url);
  add("聚合页", item.aggregate_url);
  add("页面地址", item.canonical_url);
  return links;
}

function claimStatusLabel(c: Claim): string {
  if (c.status === "supported") {
    const supports = c.evidence.filter((e) => e.quote_ok && e.supports);
    const allOfficial =
      supports.length > 0 && supports.every((e) => e.evidence_scope === "official_announcement");
    if (allOfficial) return "官方原文支持";
    if ((c.independent_support_count ?? 0) >= 2) return "多个独立来源支持";
    return "原文支持";
  }
  return CLAIM_LABEL[c.status] || c.status;
}

function ClaimRow({ c, idx, defaultOpen }: { c: Claim; idx: number; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const independent = c.independent_support_count ?? 0;
  const groundedCount = c.evidence.filter((e) => e.quote_ok && e.supports).length;
  const officialOnly = c.evidence.some(
    (e) => e.quote_ok && e.supports && e.evidence_scope === "official_announcement",
  ) && !c.evidence.some(
    (e) => e.quote_ok && e.supports && e.evidence_scope === "independent_media",
  );
  const evidence = c.evidence.slice();
  const evidenceGroups = [
    { key: "supporting", label: "支持证据", items: evidence.filter((e) => e.quote_ok && e.supports) },
    { key: "opposing", label: "反对证据", items: evidence.filter((e) => e.quote_ok && !e.supports) },
    { key: "uncertain", label: "尚无法确认的引文", items: evidence.filter((e) => !e.quote_ok) },
  ].filter((g) => g.items.length > 0);
  return (
    <section className={`claim claim-${c.status}`}>
      <button
        type="button"
        className="claim-head"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="claim-index">{String(idx + 1).padStart(2, "0")}</span>
        <span className="claim-main">
          <span className="claim-text">{c.text}</span>
          <span className="claim-meta">
            <span className={`claim-label claim-label-${c.status}`}>{claimStatusLabel(c)}</span>
            {independent > 0 && (
              <span>{officialOnly ? `${independent} 个官方来源` : `${independent} 个独立来源`}</span>
            )}
            {c.source_count > 0 && <span>{c.source_count} 个报道渠道</span>}
            {groundedCount > 0 && <span>{groundedCount} 条支持引文</span>}
            {c.contradiction_count ? <span>{c.contradiction_count} 条反证</span> : null}
          </span>
        </span>
        <span className="claim-chevron" aria-hidden="true">
          {open ? "−" : "+"}
        </span>
      </button>
      {open && (
        <div className="evidence-groups">
          {evidence.length === 0 && (
            <p className="evidence-empty">模型没有找到可定位的原文引文，该声明按未见支持计。</p>
          )}
          {evidenceGroups.map((group) => (
            <section key={group.key} className={`evidence-group evidence-group-${group.key}`}>
              <h4 className="evidence-group-title">
                {group.label}
                <span>{group.items.length}</span>
              </h4>
              <div className="evidence-list">
                {group.items.map((e) => {
                  const originalHref = e.original_url || "";
                  const channelHref = e.source_url || "";
                  const hasBoth = Boolean(originalHref && channelHref && originalHref !== channelHref);
                  const mainHref = originalHref || channelHref;
                  const scope = e.evidence_scope || "";
                  const isOfficial = scope === "official_announcement";
                  const quoteDate = e.item_published_at || "";
                  return (
                    <article
                      key={e.id}
                      className={`evidence-item evidence-${group.key}${e.quote_ok ? "" : " is-ungrounded"}${e.supports ? "" : " is-against"}`}
                    >
                      <blockquote className="evidence-quote">“{e.quote}”</blockquote>
                      <div className="evidence-meta">
                        <span className="evidence-source">{e.source_name || "来源待确认"}</span>
                        <span className={`evidence-scope${isOfficial ? " is-official" : ""}`}>
                          {evidenceScopeLabel(scope)}
                        </span>
                        {e.publisher && e.publisher !== e.source_name && (
                          <span>出版机构：{e.publisher}</span>
                        )}
                        {quoteDate && (
                          <time title={fmtFullDate(quoteDate)}>{fmtDate(quoteDate)}</time>
                        )}
                        {mainHref && (
                          <a href={mainHref} target="_blank" rel="noreferrer">
                            {originalHref ? `原文 ${hostOf(originalHref)} ↗` : `来源 ${hostOf(channelHref)} ↗`}
                          </a>
                        )}
                        {hasBoth && (
                          <a href={channelHref} target="_blank" rel="noreferrer">
                            采集页面 ↗
                          </a>
                        )}
                      </div>
                      <div className="evidence-flags">
                        {e.quote_ok ? (
                          <span className="evidence-ok">引文已核对</span>
                        ) : (
                          <span className="evidence-warn">引文未逐字命中，已降权</span>
                        )}
                        <span className={e.supports ? "evidence-supports" : "evidence-contradicts"}>
                          {e.supports ? "支持该声明" : "与该声明冲突"}
                        </span>
                        {e.known === false && <span>来源身份未知</span>}
                      </div>
                      {e.note && <p className="evidence-note">{e.note}</p>}
                    </article>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}
    </section>
  );
}

export default function Story({ id }: { id: number }) {
  const { data: s, error, reload } = useApi<StoryDetail>(`/api/stories/${id}`, 30000);
  const [tab, setTab] = useState<"claims" | "sources" | "repos">("claims");
  const [showOriginal, setShowOriginal] = useState(
    () => new URLSearchParams(window.location.search).get("original") === "1",
  );

  useEffect(() => {
    if (s && s.claims.length === 0 && s.repos.length > 0) setTab("repos");
  }, [s?.id, s?.claims.length, s?.repos.length]);

  useEffect(() => {
    if (!s) return;
    document.title = `${storyTitle(s)} · inews`;
    return () => {
      document.title = "信息流 · inews";
    };
  }, [s?.id, s?.title, s?.title_zh]);

  if (error) {
    return (
      <ErrorState
        title="暂时无法加载该事件"
        message="事件可能不存在，或服务暂时不可用。"
        onRetry={reload}
      />
    );
  }
  if (!s) return <Loading label="正在读取事件档案" />;

  const supported = s.claims.filter((c) => c.status === "supported").length;
  const repoOnly = s.claims.length === 0 && s.repos.length > 0;
  const sourceItems = s.source_items ?? s.items;
  const evaluatedStatus = s.evaluated_status || s.status;
  const reviewRequired = Boolean(s.verification_review_required);
  const independentCount =
    s.independent_source_count ??
    s.claims.reduce((max, c) => Math.max(max, c.independent_support_count ?? 0), 0);
  const officialSelfReport = s.verification_kind === "official_self_report";
  const independentVerified = officialSelfReport ? 0 : independentCount;
  const channelCount =
    s.source_count ??
    new Set(sourceItems.map((i) => i.source_key || i.source_name).filter(Boolean)).size;
  const statusMismatch = Boolean(s.evaluated_status && s.evaluated_status !== s.status);
  const contradicted = s.claims.filter(
    (c) => c.status === "contradicted" || (c.contradiction_count ?? 0) > 0,
  ).length;
  const grounded = s.claims.flatMap((c) => c.evidence).filter((e) => e.quote_ok && e.supports).length;
  const uniqueSources = Array.from(new Set(sourceItems.map((i) => i.source_name).filter(Boolean)));
  const uniquePublishers = Array.from(
    new Set(sourceItems.map((i) => i.publisher || i.source_name).filter(Boolean)),
  );
  const hasTitleOriginal = Boolean(s.title_zh && s.title && s.title_zh !== s.title);
  const hasSummaryOriginal = Boolean(s.summary_zh && s.summary && s.summary_zh !== s.summary);
  const hasOriginal = hasTitleOriginal || hasSummaryOriginal;
  const {
    items: mediaItems,
    total: mediaCount,
    images: imageCount,
    videos: videoCount,
  } = summarizeMedia(s.media);
  const conclusion = evidenceNaturalConclusion({
    status: evaluatedStatus,
    verificationKind: s.verification_kind,
    independentCount: independentVerified,
    supportedClaims: supported,
    totalClaims: s.claims.length,
    contradictedClaims: contradicted,
    repoOnly,
    repoVerdicts: s.repos.map((r) => r.verdict),
    reviewRequired,
  });

  const timeline = [
    ...(s.first_published_at && s.first_published_at !== s.first_seen
      ? [{ t: s.first_published_at, label: "事件最早发布" }]
      : []),
    { t: s.first_seen, label: "首次进入聚合" },
    ...sourceItems.slice(0, 4).map((i) => ({ t: i.published_at, label: `${i.source_name} 报道` })),
    ...(s.verified_at ? [{ t: s.verified_at, label: "最近一次核查" }] : []),
  ]
    .filter((x) => x.t)
    .sort((a, b) => new Date(a.t).getTime() - new Date(b.t).getTime());

  return (
    <div className="story-page">
      <div className="story-crumbs">
        <Link to="/feed">← 返回信息流</Link>
        <span className="event-number">事件 {String(s.id).padStart(4, "0")}</span>
      </div>

      <header className="story-header">
        <div className="story-meta-row">
          <StatusBadge status={evaluatedStatus} />
          <VerificationKind kind={s.verification_kind} />
          <span className="news-category">{s.category}</span>
          <span className="meta-sep" aria-hidden="true">·</span>
          <time title={`最早发布时间：${fmtFullDate(s.first_published_at || s.first_seen)}`}>
            {timeAgo(s.first_published_at || s.first_seen)}
          </time>
          <WashFlag risk={s.wash_risk} detail={s.wash_detail} />
        </div>

        <h1>{storyTitle(s)}</h1>
        {storySummary(s) && <p className="story-dek">{storySummary(s)}</p>}

        <div className="story-source-line">
          <span className="story-sources" title={uniquePublishers.join("、") || uniqueSources.join("、")}>
            {(uniquePublishers.length ? uniquePublishers : uniqueSources).slice(0, 2).join("、")}
            {(uniquePublishers.length || uniqueSources.length) > 2 && (
              <span className="source-count">
                等 {uniquePublishers.length || uniqueSources.length} 家出版机构
              </span>
            )}
          </span>
          <span>{channelCount} 个采集渠道</span>
          <span title="满足逐字引文核对、实际支持且原文与出版机构不重复的独立来源数；官方自述不视为独立验证">
            {officialSelfReport
              ? "官方自述 · 暂无独立验证来源"
              : `${independentVerified} 个独立来源`}
          </span>
          {sourceItems.length > 0 && <span>{sourceItems.length} 篇报道</span>}
          {hasOriginal && (
            <button
              type="button"
              className="link-btn"
              aria-expanded={showOriginal}
              onClick={() => setShowOriginal((v) => !v)}
            >
              {showOriginal ? "收起原文" : "对照原文"}
            </button>
          )}
        </div>

        {showOriginal && hasOriginal && (
          <div className="story-original">
            <span className="eyebrow">原文对照（机器翻译文案见上方）</span>
            {hasTitleOriginal && <p className="original-title">{s.title}</p>}
            {hasSummaryOriginal && <p className="original-summary">{s.summary}</p>}
          </div>
        )}

        {(reviewRequired || statusMismatch) && (
          <div className="review-notice" role="status">
            <strong>等待复核</strong>
            <p>
              当前研判为「{statusLabel(s.status)}」，按最新独立来源规则建议改为「{statusLabel(evaluatedStatus)}」。
              独立验证来源 {independentVerified} 个。
              {s.verification_suggestion && ` 建议复核后调整为「${statusLabel(s.verification_suggestion)}」。`}
            </p>
            {s.verification_reason && <span>依据：{reviewReasonLabel(s.verification_reason)}</span>}
          </div>
        )}

        <section className={`verdict verdict-${evaluatedStatus}`} aria-label="核查结论">
          <div className="verdict-copy">
            <span className="eyebrow">核查结论</span>
            <h2>{conclusion.title}</h2>
            <p>{conclusion.detail}</p>
          </div>
          <dl className="verdict-facts">
            <div>
              <dt>{repoOnly ? "代码仓库核查" : "有原文支持的声明"}</dt>
              <dd>{repoOnly ? `${s.repos.length} 个仓库` : `${supported} / ${s.claims.length}`}</dd>
            </div>
            <div>
              <dt>独立验证来源</dt>
              <dd>{independentVerified}</dd>
            </div>
            <div>
              <dt>支持引文</dt>
              <dd>{grounded}</dd>
            </div>
            <div>
              <dt>冲突 / 反证</dt>
              <dd>{contradicted}</dd>
            </div>
          </dl>
          <details className="verdict-score-details">
            <summary>查看系统评分与判定规则</summary>
            <div className="verdict-score-body">
              <div className="verdict-score-row">
                <span>可信度评分</span>
                <b>{s.confidence} / 100</b>
              </div>
              <ConfidenceBar value={s.confidence} />
              <div className="verdict-score-row">
                <span>重要度评分</span>
                <b>{Math.round(s.importance)} / 100</b>
              </div>
              <p>
                评分为系统根据来源独立性、引文支持、事件规模和时效计算的辅助排序值，不代表事实为真的概率。
                核查成本 {money(s.cost_cny)}。
              </p>
              <p><b>独立验证来源</b>：满足引文核对、实际支持，且原文或出版机构不重复；同一机构多个渠道只计一次。官方自述不计入独立验证。</p>
              <p><b>官方自述</b>：一手官方来源可确认发布行为，但不等于独立验证其性能或效果声明。</p>
              <p><b>冲突</b>：至少两个独立来源对同一事实给出不相容表述，且引文均能定位原文。</p>
              {s.wash_detail && <p><b>洗稿检查</b>：{s.wash_detail}</p>}
            </div>
          </details>
        </section>
      </header>

      {mediaItems.length > 0 && (
        <details className="story-media">
          <summary>
            <span>图片与视频</span>
            <span>
              {mediaCount} 项
              {imageCount > 0 ? ` · ${imageCount} 张图片` : ""}
              {videoCount > 0 ? ` · ${videoCount} 个视频` : ""}
            </span>
          </summary>
          <MediaCarousel media={mediaItems} />
        </details>
      )}

      <div className="story-layout">
        <article className="story-body">
          <div className="story-tabs" role="tablist" aria-label="事件资料">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "claims"}
              className={tab === "claims" ? "is-active" : ""}
              onClick={() => setTab("claims")}
            >
              声明与证据 <span>{s.claims.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "sources"}
              className={tab === "sources" ? "is-active" : ""}
              onClick={() => setTab("sources")}
            >
              原始来源 <span>{sourceItems.length}</span>
            </button>
            {s.repos.length > 0 && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "repos"}
                className={tab === "repos" ? "is-active" : ""}
                onClick={() => setTab("repos")}
              >
                代码仓库 <span>{s.repos.length}</span>
              </button>
            )}
          </div>

          {tab === "claims" && (
            <section className="story-section">
              {s.claims.length === 0 && (
                repoOnly ? (
                  <div className="inline-note">
                    该条目来自代码仓库，当前没有跨新闻来源的声明比对。下方“代码仓库”页保存只读仓库核查结果。
                  </div>
                ) : (
                  <Empty title="尚未抽取可核查声明" sub="下一轮核查完成后会显示声明与原文证据。" />
                )
              )}
              <div className="claims">
                {s.claims.map((c, i) => (
                  <ClaimRow
                    key={c.id}
                    c={c}
                    idx={i}
                    defaultOpen={i === 0 || c.status === "contradicted" || (c.contradiction_count ?? 0) > 0}
                  />
                ))}
              </div>
            </section>
          )}

          {tab === "repos" && s.repos.length > 0 && (
            <section className="story-section">
              {s.repos.map((r) => (
                <article key={r.id} className={`repo-card repo-${r.verdict}`}>
                  <div className="repo-head">
                    <div>
                      <a href={r.url} target="_blank" rel="noreferrer" className="repo-name">
                        {r.repo} ↗
                      </a>
                      <p>{r.result?.what_it_is || "仓库已下载并做只读核查"}</p>
                    </div>
                    <span className={`repo-verdict rv-${r.verdict}`}>
                      {r.verdict === "supported"
                        ? "描述与仓库相符"
                        : r.verdict === "refuted"
                          ? "描述被仓库否定"
                          : r.verdict === "mixed"
                            ? "部分相符"
                            : "待进一步确认"}
                    </span>
                  </div>
                  <dl className="repo-facts">
                    <div><dt>星标</dt><dd>{num(r.stars)}</dd></div>
                    <div><dt>复刻</dt><dd>{num(r.forks)}</dd></div>
                    <div><dt>许可证</dt><dd>{r.license || "未标注"}</dd></div>
                    <div><dt>主要语言</dt><dd>{r.language || "未标注"}</dd></div>
                    <div><dt>最近推送</dt><dd>{fmtDate(r.pushed_at)}</dd></div>
                    <div><dt>本地缓存</dt><dd>{r.cache_path ? "已下载" : "仅 API"}</dd></div>
                  </dl>
                  {r.summary && <p className="repo-summary">{r.summary}</p>}
                  {!!r.result?.claims?.length && (
                    <div className="repo-claims">
                      {r.result.claims.map((c, i) => (
                        <div key={i} className={`repo-claim rc-${c.verdict}`}>
                          <span className="rc-dot" aria-hidden="true" />
                          <div>
                            <p>{c.claim}</p>
                            <span>
                              {c.verdict === "confirmed" ? "确认" : c.verdict === "refuted" ? "否定" : "不明确"} · {c.evidence}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  {!!r.result?.red_flags?.length && (
                    <div className="repo-flags">
                      <span className="eyebrow">风险提示</span>
                      {r.result.red_flags.map((f, i) => <p key={i}>{f}</p>)}
                    </div>
                  )}
                  <p className="repo-foot">
                    仓库核查成本 {money(r.cost_cny)} · {fmtDate(r.checked_at)} · 只读检查 README（{r.readme_chars} 字符），不执行仓库代码。
                  </p>
                </article>
              ))}
            </section>
          )}

          {tab === "sources" && (
            <section className="story-section">
              <div className="source-list">
                {sourceItems.map((i) => {
                  const links = sourceLinks(i);
                  const primaryHref =
                    links.find((l) => l.label === "原文")?.href ||
                    links.find((l) => l.label === "采集页面")?.href ||
                    links[0]?.href ||
                    "";
                  const datePending = ["missing", "updated_only", "fallback"].includes(i.date_status || "");
                  const displayDate = i.effective_published_at || i.published_at;
                  return (
                    <article key={i.id} className={`source-entry${i.src_primary ? " is-primary" : ""}`}>
                      <div className="source-entry-meta">
                        <span className="source-entry-name">{i.source_name}</span>
                        {!!i.src_primary && <span className="label-chip">一手来源</span>}
                        {i.publisher && i.publisher !== i.source_name && (
                          <span>出版机构：{i.publisher}</span>
                        )}
                        <time
                          className={datePending ? "date-pending" : ""}
                          title={datePending ? `日期待查：${i.date_source || i.date_status || ""}` : fmtFullDate(displayDate)}
                        >
                          {datePending ? "日期待查" : timeAgo(displayDate)}
                        </time>
                      </div>
                      {primaryHref ? (
                        <a href={primaryHref} target="_blank" rel="noreferrer" className="source-entry-title">
                          {i.title}
                        </a>
                      ) : (
                        <span className="source-entry-title">{i.title}</span>
                      )}
                      {(i.excerpt || i.content) && (
                        <p className="source-entry-excerpt">
                          {(i.excerpt || i.content || "").replace(/\s+/g, " ").trim().slice(0, 240)}
                        </p>
                      )}
                      <div className="source-entry-links">
                        {links.map((l) => (
                          <a key={`${l.label}-${l.href}`} href={l.href} target="_blank" rel="noreferrer">
                            {l.label}
                            {hostOf(l.href) ? ` · ${hostOf(l.href)}` : ""} ↗
                          </a>
                        ))}
                      </div>
                    </article>
                  );
                })}
                {sourceItems.length === 0 && <Empty title="暂无原始来源" sub="等待采集器补充报道。" />}
              </div>
            </section>
          )}
        </article>

        <aside className="story-aside">
          <section className="aside-block">
            <h2>事件时间线</h2>
            <ol className="timeline">
              {timeline.map((t, i) => (
                <li key={i}>
                  <span className="timeline-dot" aria-hidden="true" />
                  <span className="timeline-label">{t.label}</span>
                  <time title={fmtFullDate(t.t)}>{fmtDate(t.t)}</time>
                </li>
              ))}
            </ol>
          </section>

          {s.related.length > 0 && (
            <section className="aside-block">
              <h2>相关事件</h2>
              <ul className="aside-list">
                {s.related.map((r) => (
                  <li key={r.id}>
                    <Link to={`/story/${r.id}`}>{storyTitle(r)}</Link>
                    <span>{timeAgo(r.updated_at)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {(s.semantic_related?.length || 0) > 0 && (
            <section className="aside-block">
              <h2>语义相关</h2>
              <p className="aside-note">按本地向量相似度推荐，仅作关联参考，不替代事实核查。</p>
              <ul className="aside-list semantic-list">
                {s.semantic_related!.map((r) => (
                  <li key={r.id}>
                    <Link to={`/story/${r.id}`}>{r.title}</Link>
                    <span>
                      {r.domain || "未分类"} · {r.same_domain ? "同领域" : "跨领域"} · 相似度 {r.score.toFixed(2)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
