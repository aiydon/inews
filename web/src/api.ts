import { useCallback, useEffect, useRef, useState } from "react";
import { fmtDate, money, timeAgo } from "./ui";

export { fmtDate, money, timeAgo };

declare global {
  interface PromiseConstructor {
    withResolvers<T>(): {
      promise: Promise<T>;
      resolve: (value: T | PromiseLike<T>) => void;
      reject: (reason?: unknown) => void;
    };
  }
}

export type StoryMediaSummary = {
  media_count?: number;
  video_count?: number;
  cover_url?: string;
  cover_kind?: string;
};

export type SearchItem = {
  id: number;
  story_id: number | null;
  source_key: string;
  source_name?: string;
  publisher?: string;
  publisher_key?: string;
  title: string;
  excerpt?: string;
  url?: string;
  original_url?: string;
  published_at?: string;
  fetched_at?: string;
  date_status?: string;
  story_title?: string;
  story_title_zh?: string;
  story_status?: string;
};

export type SearchClaim = {
  id: number;
  story_id: number;
  text: string;
  status: string;
  importance: number;
  confidence: number;
  independent_support_count?: number;
  contradiction_count?: number;
  story_title?: string;
  story_title_zh?: string;
  story_status?: string;
};

export type SearchSource = {
  key: string;
  name: string;
  kind?: string;
  url?: string;
  home?: string;
  lang?: string;
  country?: string;
  topic?: string;
  publisher?: string;
  publisher_key?: string;
  channel_role?: string;
  last_status?: string;
  last_success_at?: string;
  weight?: number;
  item_count?: number;
  status?: string;
  review_reason?: string;
};

export type SearchResponse = {
  query: string;
  terms: string[];
  stories: Story[];
  story_count: number;
  items: SearchItem[];
  item_count: number;
  claims: SearchClaim[];
  claim_count: number;
  sources: SearchSource[];
  source_count: number;
  took_ms: number;
  snapshot_version?: string;
};

export type Story = {
  id: number;
  title: string;
  title_zh: string;
  summary: string;
  summary_zh: string;
  category: string;
  status: "verified" | "mostly" | "disputed" | "unverified";
  confidence: number;
  importance: number;
  heat: number;
  source_count: number;
  item_count: number;
  claim_count: number;
  supported_count: number;
  repo_count: number;
  wash_risk: "low" | "medium" | "high" | "unknown";
  wash_detail: string;
  keywords: string[];
  source_names: string[];
  publisher_names?: string[];
  first_seen: string;
  first_published_at: string;
  updated_at: string;
  verified_at: string | null;
  primary_url: string;
  cost_cny: number;
  evaluated_status?: string;
  verification_review_required?: boolean;
  verification_suggestion?: string | null;
  verification_reason?: string;
  verification_kind?: string;
  independent_source_count?: number;
} & StoryMediaSummary;

export type Evidence = {
  id: number;
  claim_id: number;
  source_url: string;
  source_name: string;
  quote: string;
  quote_ok: number;
  supports: number;
  note?: string;
  item_id?: number | null;
  original_url?: string;
  publisher?: string;
  publisher_key?: string;
  origin_key?: string;
  channel_key?: string;
  source_key?: string;
  is_primary?: boolean;
  known?: boolean;
  evidence_id?: number;
  verification_kind?: string;
  evidence_scope?: string;
  item_published_at?: string;
};

export type Claim = {
  id: number;
  story_id: number;
  text: string;
  importance: number;
  status: "supported" | "partly" | "unsupported" | "contradicted";
  confidence: number;
  support_count: number;
  source_count: number;
  independent_support_count?: number;
  contradiction_count?: number;
  reason?: string;
  evidence: Evidence[];
};

export type Item = {
  id: number;
  source_key: string;
  source_name: string;
  url: string;
  title: string;
  excerpt: string;
  content: string;
  author: string;
  published_at: string;
  lang: string;
  src_primary: number;
  source_home: string;
  canonical_url?: string;
  raw_url?: string;
  original_url?: string;
  aggregate_url?: string;
  origin_key?: string;
  publisher?: string;
  publisher_key?: string;
  channel_key?: string;
  provenance_known?: boolean;
  date_status?: string;
  date_source?: string;
  date_reliable?: boolean;
  effective_published_at?: string;
  fetched_at?: string;
  source_updated_at?: string;
  relation?: string;
};

export type RepoCheck = {
  id: number;
  repo: string;
  url: string;
  cache_path: string;
  stars: number | null;
  forks: number | null;
  license: string | null;
  language: string | null;
  pushed_at: string | null;
  last_commit: string | null;
  readme_chars: number;
  verdict: string;
  summary: string;
  cost_cny: number;
  checked_at: string;
  result: {
    what_it_is?: string;
    verdict?: string;
    red_flags?: string[];
    summary_zh?: string;
    claims?: { claim: string; verdict: string; evidence: string; confidence: number }[];
  };
};

export type Media = {
  id: number;
  url: string;
  original_url: string;
  kind: string;
  mime: string;
  width: number | null;
  height: number | null;
  duration: number | null;
  quality_score: number | null;
  bytes: number;
  alt: string;
  caption: string;
  source_url: string;
  source_name: string;
  local: boolean;
  status: string;
};

export type SemanticRelated = {
  id: number;
  title: string;
  summary: string;
  domain: string;
  same_domain: boolean;
  score: number;
  category: string;
  status: string;
  cluster_label: string;
  url: string;
};

export type StoryDetail = Story & {
  claims: Claim[];
  items: Item[];
  source_items?: Item[];
  repos: RepoCheck[];
  related: Story[];
  semantic_related?: SemanticRelated[];
  media: Media[];
  snapshot_version?: number;
  merged_story_ids?: number[];
  member_ids?: number[];
  conflict_ids?: number[];
  date_status?: string;
  date_source?: string;
  date_reliable?: boolean;
  first_seen_date?: string;
};

export type Keyword = {
  id: number;
  term: string;
  enabled: number;
  note: string;
  parent?: string;
  tier?: string;
  created_at: string;
  hits?: number;
};

export type KeywordGraphTier = "root" | "derived";

export type KeywordGraphNode = {
  term: string;
  parent: string;
  domain?: string;
  tier: KeywordGraphTier;
  note: string;
  enabled: number | boolean;
  hits: number;
};

export type KeywordGraphEdge = {
  source: string;
  target: string;
  kind: "parent" | "cooccur";
  weight: number;
};

export type KeywordGraphSuggestion = {
  term: string;
  anchor: string;
  count: number;
  tracked: boolean;
  hop?: number;
  recent?: number;
};

export type KeywordGraph = {
  nodes: KeywordGraphNode[];
  edges: KeywordGraphEdge[];
  roots: string[];
  suggestions: KeywordGraphSuggestion[];
  stats: { terms: number; roots: number; stories: number; links: number };
};

export type Source = {
  key: string;
  name: string;
  kind: string;
  url: string;
  home: string;
  lang: string;
  country: string;
  country_name?: string;
  topic?: string;
  media_total?: number;
  media_usable?: number;
  media_rejected?: number;
  media_videos?: number;
  media_avg_quality?: number;
  media_score?: number;
  media_grade?: string;
  media_label?: string;
  is_primary: number;
  weight: number;
  enabled: number;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  item_count: number;
  items?: number;
  items_30d?: number;
  items_7d?: number;
  active_days_30d?: number;
  latest_published?: string | null;
  age_days?: number | null;
  quality_grade?: "A" | "B" | "C" | "D";
  quality_score?: number;
  quality_label?: string;
  quality_breakdown?: Record<string, unknown>;
  health_score?: number;
  content_score?: number;
  increment_score?: number;
  value_score?: number;
  cost_score?: number;
  publisher?: string;
  publisher_key?: string;
  channel_role?: string;
  content_types?: string | string[];
  evidence_scope?: string;
  topics?: string | string[];
  status?: "active" | "observe" | "paused" | "retired" | string;
  review_reason?: string;
  reviewed_at?: string;
  fetch_interval_min?: number;
  next_run_at?: string;
  last_success_at?: string;
  last_http_status?: number;
  avg_latency_ms?: number;
  consecutive_failures?: number;
  proxy_mode?: string;
  last_items_count?: number;
};

export type BudgetLimits = {
  stop_cny: number;
  daily_cny: number;
  cycle_cny: number;
};

export type BudgetStatus = {
  stopped: boolean;
  daily_reached: boolean;
  cycle_reached: boolean;
  remaining_cny: number;
};

export type Budget = {
  spent: number;
  today: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cache_read: number;
  prices: { input: number; output: number; cache_read: number };
  model: string;
  today_cost?: number;
  cycle_cost_avg?: number;
  cost_per_verified?: number;
  budget_limits?: Partial<BudgetLimits>;
  budget_status?: Partial<BudgetStatus>;
};

export type AgentMeta = {
  base_url?: string;
  contract_version?: string;
  docs_url?: string;
  openapi_url?: string;
  prompt_url?: string;
  examples?: { title: string; request: string }[];
};

export type Health = {
  ok: boolean;
  time?: string;
  contract_version?: string;
};

export type Run = {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: string;
  fetched: number;
  new_items: number;
  new_stories: number;
  verified: number;
  repos: number;
  cost_cny: number;
  error: string;
  next_run_at?: string | null;
  sources?: Record<string, { items?: number; new?: number; error?: string }>;
};

export function nextRunText(run: Run | null): { time: string; hint: string } {
  if (!run) return { time: "暂无", hint: "等待首轮" };
  if (run.status === "running") return { time: "运行中", hint: "正在核查" };
  if (!run.next_run_at) return { time: "暂无", hint: "待调度" };
  const d = new Date(run.next_run_at);
  if (Number.isNaN(d.getTime())) return { time: "暂无", hint: "待调度" };
  const diff = Math.round((d.getTime() - Date.now()) / 60000);
  const time = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  if (diff <= 0) return { time, hint: "即将开始" };
  if (diff < 60) return { time, hint: `约 ${diff} 分钟后` };
  return { time, hint: `约 ${Math.round(diff / 60)} 小时后` };
}

export type WordCloudTerm = {
  term: string;
  weight: number;
  count: number;
};

export type WordCloudData = {
  hours: number;
  story_count: number;
  terms: WordCloudTerm[];
  generated_at: string;
};

export type HotFeedItem = {
  id: number;
  platform: string;
  platform_name: string;
  title: string;
  url: string;
  heat: string;
  source: string;
  rank: number;
  first_seen: string;
  last_seen: string;
  captured_at?: string;
  times_seen: number;
};

export type FeedEntryCommon = {
  id: number;
  title: string;
  summary: string;
  category: string;
  status: string;
  confidence: number | null;
  importance: number | null;
  published_at: string | null;
  url: string;
  external: boolean;
  source_names: string[];
} & StoryMediaSummary;

export type FeedEntry =
  | (FeedEntryCommon & { kind: "story"; story: Story })
  | (FeedEntryCommon & { kind: "hot"; hot: HotFeedItem });

export type FeedResponse = {
  items: FeedEntry[];
  total: number;
  story_total: number;
  hot_total: number;
};

export type DigestStory = {
  id: number | string;
  title: string;
  summary: string;
  topic: string;
  domain?: string;
  category: string;
  status: string;
  verification_kind?: string;
  independent_source_count?: number;
  confidence: number;
  importance: number;
  source_count: number;
  published_at: string;
  tracked_at?: string;
  original_published_at?: string;
  url: string;
  primary_url: string;
  source_names: string[];
  publisher_names?: string[];
  source_keys?: string[];
  research_types?: string[];
  research_signal?: number;
  keywords: string[];
  claims: string[];
  media?: Media[];
  external?: boolean;
  rank_score?: number;
  primary_source_weight?: number;
  hot_id?: number;
  story_id?: number | null;
  platform?: string;
  platform_name?: string;
  heat?: string;
  rank?: number;
  captured_at?: string;
  last_seen?: string;
  first_seen?: string;
  times_seen?: number;
} & StoryMediaSummary;

export type DigestSection = {
  topic: string;
  domain?: string;
  kind?: string;
  stories: DigestStory[];
  importance: number;
};

export type DigestData = {
  period: "daily" | "weekly";
  date: string;
  domain?: string;
  label: string;
  range_label: string;
  window_hours: number;
  start: string;
  end: string;
  start_date: string;
  end_date: string;
  generated_at: string;
  story_count: number;
  eligible_count: number;
  editorial_count?: number;
  research_count?: number;
  hot_count?: number;
  candidate_row_count?: number;
  sections: DigestSection[];
  keywords: { term: string; weight: number; count: number }[];
  api_url: string;
};

export type Bootstrap = {
  stories: Story[];
  stats: Record<string, number>;
  keywords: Keyword[];
  sources: Source[];
  budget: Budget;
  last_run: Run | null;
  categories: string[];
  activity: { day: string; total: number; verified: number }[];
  topics: { name: string; count: number; verified: number }[];
  worker_live: boolean;
  cycle_minutes: number;
};

export type ApiErrorInit = {
  status: number;
  statusText?: string;
  code?: string | null;
  detail?: string;
  field?: string | null;
  retryable?: boolean;
  requestId?: string | null;
  url: string;
  body?: unknown;
};

export class ApiError extends Error {
  readonly status: number;
  readonly statusText: string;
  readonly code: string | null;
  readonly detail: string;
  readonly field: string | null;
  readonly retryable: boolean;
  readonly requestId: string | null;
  readonly url: string;
  readonly body: unknown;

  constructor(message: string, init: ApiErrorInit) {
    super(message);
    this.name = "ApiError";
    this.status = init.status;
    this.statusText = init.statusText ?? "";
    this.code = init.code ?? null;
    this.detail = init.detail ?? "";
    this.field = init.field ?? null;
    this.retryable = init.retryable ?? false;
    this.requestId = init.requestId ?? null;
    this.url = init.url;
    this.body = init.body ?? null;
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

export type GetJSONOptions = {
  signal?: AbortSignal;
};

type InflightRequest = {
  controller: AbortController;
  promise: Promise<unknown>;
  subscribers: number;
};

const inflight = new Map<string, InflightRequest>();

export function isAbortError(err: unknown): boolean {
  if (err instanceof DOMException) return err.name === "AbortError";
  return err instanceof Error && err.name === "AbortError";
}

function abortError(url: string): DOMException {
  return new DOMException(`请求已取消：${url}`, "AbortError");
}

function describeErrorBody(body: unknown): {
  detail: string;
  code: string | null;
  field: string | null;
  retryable: boolean;
  requestId: string | null;
} {
  let detail = "";
  let code: string | null = null;
  let field: string | null = null;
  let retryable = false;
  let requestId: string | null = null;
  if (typeof body === "string") {
    detail = body;
  } else if (body && typeof body === "object" && !Array.isArray(body)) {
    const record = body as Record<string, unknown>;
    if (typeof record.code === "string") code = record.code;
    const err = record.error;
    if (typeof err === "string") {
      detail = err;
    } else if (err && typeof err === "object") {
      const nested = err as Record<string, unknown>;
      if (typeof nested.code === "string") code = nested.code;
      if (typeof nested.message === "string") detail = nested.message;
      else if (typeof nested.detail === "string") detail = nested.detail;
      if (typeof nested.field === "string") field = nested.field;
      if (typeof nested.retryable === "boolean") retryable = nested.retryable;
      if (typeof nested.request_id === "string" && nested.request_id) {
        requestId = nested.request_id;
      }
    }
    if (!detail && typeof record.detail === "string") detail = record.detail;
    if (!detail && Array.isArray(record.detail)) {
      detail = record.detail
        .map((entry) => {
          if (typeof entry === "string") return entry;
          if (entry && typeof entry === "object") {
            const item = entry as Record<string, unknown>;
            if (typeof item.msg === "string") return item.msg;
          }
          return JSON.stringify(entry);
        })
        .join("; ");
    }
    if (!detail && typeof record.message === "string") detail = record.message;
  }
  detail = detail.replace(/\s+/g, " ").trim();
  if (detail.length > 400) detail = `${detail.slice(0, 400)}…`;
  return { detail, code, field, retryable, requestId };
}

async function apiErrorFromResponse(response: Response, url: string): Promise<ApiError> {
  let body: unknown = null;
  try {
    const text = await response.text();
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = text;
      }
    }
  } catch {
    // ignore body read failures; status still describes the failure
  }
  const { detail, code, field, retryable, requestId } = describeErrorBody(body);
  const suffix = detail || response.statusText || "请求失败";
  return new ApiError(`${response.status} ${suffix}`, {
    status: response.status,
    statusText: response.statusText,
    code,
    detail: suffix,
    field,
    retryable,
    requestId,
    url,
    body,
  });
}

async function fetchJSON<T>(url: string, signal: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, { headers: { Accept: "application/json" }, signal });
  } catch (err) {
    if (isAbortError(err)) throw err;
    const detail = err instanceof Error ? err.message : String(err);
    throw new ApiError(`网络错误：${detail}`, {
      status: 0,
      statusText: "Network Error",
      code: "network_error",
      detail,
      url,
      body: null,
    });
  }
  if (!response.ok) throw await apiErrorFromResponse(response, url);
  if (response.status === 204) return undefined as T;
  let text: string;
  try {
    text = await response.text();
  } catch (err) {
    if (isAbortError(err)) throw err;
    const detail = err instanceof Error ? err.message : String(err);
    throw new ApiError(`读取响应失败：${detail}`, {
      status: response.status,
      statusText: response.statusText,
      code: "response_read_error",
      detail,
      url,
      body: null,
    });
  }
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError(`${response.status} 响应不是有效 JSON`, {
      status: response.status,
      statusText: response.statusText,
      code: "invalid_json",
      detail: "响应不是有效 JSON",
      url,
      body: text,
    });
  }
}

export function getJSON<T>(url: string, options?: GetJSONOptions): Promise<T> {
  const signal = options?.signal;
  if (signal?.aborted) return Promise.reject(abortError(url));

  let entry = inflight.get(url);
  if (!entry) {
    const controller = new AbortController();
    const promise = fetchJSON<T>(url, controller.signal);
    const created: InflightRequest = { controller, promise, subscribers: 0 };
    entry = created;
    inflight.set(url, created);
    const clear = () => {
      if (inflight.get(url) === created) inflight.delete(url);
    };
    promise.then(clear, clear);
  }
  const active = entry;
  active.subscribers += 1;

  const { promise: result, resolve, reject } = Promise.withResolvers<T>();
  let settled = false;
  const release = () => {
    if (settled) return;
    settled = true;
    signal?.removeEventListener("abort", onAbort);
    active.subscribers = Math.max(0, active.subscribers - 1);
  };
  const onAbort = () => {
    if (settled) return;
    release();
    if (active.subscribers === 0) {
      active.controller.abort();
      if (inflight.get(url) === active) inflight.delete(url);
    }
    reject(abortError(url));
  };
  signal?.addEventListener("abort", onAbort, { once: true });
  (active.promise as Promise<T>).then(
    (value) => {
      if (settled) return;
      release();
      resolve(value);
    },
    (err) => {
      if (settled) return;
      release();
      reject(err);
    },
  );
  return result;
}

function asApiError(err: unknown, url: string): ApiError {
  if (err instanceof ApiError) return err;
  const detail = err instanceof Error ? err.message : String(err);
  return new ApiError(detail || "请求失败", {
    status: 0,
    statusText: "Error",
    code: "unknown",
    detail,
    url,
    body: null,
  });
}

export function useApi<T>(path: string | null, pollMs = 0): {
  data: T | null;
  error: string | null;
  errorDetail: ApiError | null;
  reload: () => void;
} {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorDetail, setErrorDetail] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);
  const seqRef = useRef(0);
  const reload = useCallback(() => setTick((x) => x + 1), []);

  useEffect(() => {
    if (!path) {
      setError(null);
      setErrorDetail(null);
      return;
    }
    setError(null);
    setErrorDetail(null);
    let disposed = false;
    let controller: AbortController | null = null;
    let inFlight = false;
    let lastAttempt = 0;

    const load = (force: boolean) => {
      if (disposed) return;
      if (inFlight && !force) return;
      controller?.abort();
      const current = new AbortController();
      controller = current;
      const seq = ++seqRef.current;
      inFlight = true;
      lastAttempt = Date.now();

      getJSON<T>(path, { signal: current.signal })
        .then((payload) => {
          if (disposed || current.signal.aborted || seq !== seqRef.current) return;
          setData(payload);
          setError(null);
          setErrorDetail(null);
        })
        .catch((err: unknown) => {
          if (disposed || current.signal.aborted || seq !== seqRef.current) return;
          if (isAbortError(err)) return;
          const apiErr = asApiError(err, path);
          setError(apiErr.message);
          setErrorDetail(apiErr);
        })
        .finally(() => {
          if (seq === seqRef.current) inFlight = false;
        });
    };

    load(true);

    let timer: number | undefined;
    let onVisibility: (() => void) | undefined;
    if (pollMs > 0) {
      timer = window.setInterval(() => {
        if (!document.hidden) load(false);
      }, pollMs);
      onVisibility = () => {
        if (document.hidden) return;
        if (Date.now() - lastAttempt >= pollMs) load(false);
      };
      document.addEventListener("visibilitychange", onVisibility);
    }

    return () => {
      disposed = true;
      controller?.abort();
      if (timer !== undefined) window.clearInterval(timer);
      if (onVisibility) document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, pollMs, tick]);

  return { data, error, errorDetail, reload };
}

export function storyTitle(story: Pick<Story, "title" | "title_zh">): string {
  return story.title_zh || story.title;
}

export function storySummary(story: Pick<Story, "summary" | "summary_zh">): string {
  return story.summary_zh || story.summary || "";
}

export function storyCoverUrl(
  story: Pick<StoryMediaSummary, "cover_url" | "cover_kind">,
): string {
  const url = (story.cover_url ?? "").trim();
  if (!url) return "";
  const kind = (story.cover_kind ?? "").trim();
  if (kind && kind !== "image") return "";
  return url;
}

export function num(n: number | null | undefined): string {
  if (n === null || n === undefined) return "暂无";
  if (n >= 1e8) return `${(n / 1e8).toFixed(1)}亿`;
  if (n >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
  return n.toLocaleString("zh-CN");
}
