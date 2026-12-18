import { useEffect, useRef, useState } from "react";

export type StoryMediaSummary = {
  media_count?: number;
  video_count?: number;
  cover_url?: string;
  cover_kind?: string;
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
  first_seen: string;
  first_published_at: string;
  updated_at: string;
  verified_at: string | null;
  primary_url: string;
  cost_cny: number;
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
  repos: RepoCheck[];
  related: Story[];
  semantic_related?: SemanticRelated[];
  media: Media[];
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

export type HotListItem = {
  rank: number;
  title: string;
  url: string;
  heat?: string;
  source?: string;
};

export type HotListPlatform = {
  key: string;
  name: string;
  items: HotListItem[];
  error?: string;
};

export type HotLists = {
  fetched_at: string | null;
  platforms: HotListPlatform[];
};

export type HotTopic = {
  rank: number;
  id: string;
  story_public_id: string;
  title: string;
  source: string;
  source_count: number;
  signal_count: number;
  participant_count: number;
  source_names: string[];
  latest_at: string;
  aihot_url: string;
  original_url: string;
  story_url: string;
  local_story_id: number | null;
  fetched_at: string;
};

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
  id: number;
  title: string;
  summary: string;
  topic: string;
  domain?: string;
  category: string;
  status: string;
  confidence: number;
  importance: number;
  source_count: number;
  published_at: string;
  url: string;
  primary_url: string;
  source_names: string[];
  keywords: string[];
  claims: string[];
  media?: Media[];
  external?: boolean;
} & StoryMediaSummary;

export type DigestSection = {
  topic: string;
  domain?: string;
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

export async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export async function sendJSON<T>(url: string, method: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export function useApi<T>(path: string | null, pollMs = 0): {
  data: T | null;
  error: string | null;
  reload: () => void;
} {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const pathRef = useRef(path);
  pathRef.current = path;

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const load = () => {
      getJSON<T>(path)
        .then((d) => alive && (setData(d), setError(null)))
        .catch((e) => alive && setError(String(e.message || e)));
    };
    load();
    const t = pollMs ? setInterval(load, pollMs) : undefined;
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [path, pollMs, tick]);

  return { data, error, reload: () => setTick((x) => x + 1) };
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

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "暂无";
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return "暂无";
  const diff = Date.now() - t;
  const m = Math.round(diff / 60000);
  if (m < 1) return "刚刚";
  if (m < 60) return `${m} 分钟前`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} 小时前`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d} 天前`;
  return new Date(iso).toLocaleDateString("zh-CN");
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "暂无";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "暂无";
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function money(n: number | null | undefined): string {
  if (n === null || n === undefined) return "暂无";
  if (n === 0) return "¥0";
  if (n < 0.01) return `¥${n.toFixed(4)}`;
  if (n < 1) return `¥${n.toFixed(3)}`;
  return `¥${n.toFixed(2)}`;
}

export function num(n: number | null | undefined): string {
  if (n === null || n === undefined) return "暂无";
  if (n >= 1e8) return `${(n / 1e8).toFixed(1)}亿`;
  if (n >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
  return n.toLocaleString("zh-CN");
}
