export const STATUS_LABEL: Record<string, string> = {
  verified: "已核实",
  mostly: "基本可信",
  disputed: "存在冲突",
  unverified: "证据不足",
  hot: "热榜",
};

export const VERIFICATION_KIND_LABEL: Record<string, string> = {
  independent_verification: "独立验证",
  official_self_report: "官方自述",
  single_origin: "单一来源",
  conflict: "来源冲突",
  repository_review: "仓库公开",
  repository_self_report: "仓库自述",
  preprint_self_report: "作者自述",
};

export const EVIDENCE_SCOPE_LABEL: Record<string, string> = {
  official_announcement: "官方原文",
  preprint: "预印本 / 作者自述",
  repository: "代码仓库自述",
  research_blog: "研究博客自述",
  discovery_only: "聚合转述",
  independent_media: "独立来源",
  independent: "独立来源",
};

export const ROLE_LABEL: Record<string, string> = {
  official: "官方",
  official_update: "官方更新",
  independent_media: "独立媒体",
  preprint: "预印本",
  repository: "代码仓库",
  aggregator: "聚合",
  community: "社区",
  hot_signal: "热榜信号",
};


export function formatSourceSummary(
  publishers: string[] | undefined,
  channels: string[] | undefined,
  channelCount = 0,
): string {
  const cleanP = (publishers || []).map((x) => x.trim()).filter(Boolean);
  if (cleanP.length) {
    if (cleanP.length <= 2) return cleanP.join("、");
    return `${cleanP.slice(0, 2).join("、")} 等 ${cleanP.length} 家出版机构`;
  }
  const cleanC = (channels || []).map((x) => x.trim()).filter(Boolean);
  if (!cleanC.length) return "来源待确认";
  const total = Math.max(channelCount, cleanC.length);
  if (cleanC.length <= 2 && total <= 2) return cleanC.join("、");
  return `${cleanC.slice(0, 2).join("、")} 等 ${total} 个报道渠道`;
}

export function statusLabel(status: string | null | undefined): string {
  if (!status) return "等待核查";
  return STATUS_LABEL[status] || status;
}

export function reviewReasonLabel(reason?: string): string {
  const raw = String(reason || "").trim();
  if (!raw) return "";
  if (raw === "no_claims") return "尚未抽取可核查声明。";
  const match = raw.match(
    /^(verified|mostly|unverified|disputed): supported=(\d+)\/(\d+), max_independent=(\d+), ratio=([\d.]+), kind=([a-z_]*)/,
  );
  if (match) {
    const [, , supported, total, independent, , kind] = match;
    const kindText = kind && kind !== "none" ? verificationKindLabel(kind) : "尚未形成独立验证";
    return `支持声明 ${supported}/${total} 条，独立来源 ${independent} 个，判定类型：${kindText}。`;
  }
  return raw;
}

export function verificationKindLabel(kind: string | null | undefined): string {
  if (!kind) return "";
  return VERIFICATION_KIND_LABEL[kind] || kind;
}

export function evidenceScopeLabel(scope: string | null | undefined, fallback?: string): string {
  if (scope && EVIDENCE_SCOPE_LABEL[scope]) return EVIDENCE_SCOPE_LABEL[scope];
  return fallback || "来源待确认";
}

const BEIJING = "Asia/Shanghai";

function parts(iso: string | null | undefined): Record<string, string> | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return null;
  const formatter = new Intl.DateTimeFormat("zh-CN", {
    timeZone: BEIJING,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const out: Record<string, string> = {};
  for (const part of formatter.formatToParts(date)) {
    if (part.type !== "literal") out[part.type] = part.value;
  }
  return out;
}

export function beijingDateKey(date = new Date()): string {
  const formatter = new Intl.DateTimeFormat("en-CA", {
    timeZone: BEIJING,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
  return formatter.format(date);
}

export function shiftIsoDate(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + days);
  return dt.toISOString().slice(0, 10);
}

export function isValidIsoDate(value: string | null | undefined): boolean {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split("-").map(Number);
  if (m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

export function digestRangeLabel(
  period: "daily" | "weekly",
  anchorDate: string,
  rangeLabel?: string | null,
  startDate?: string | null,
  endDate?: string | null,
): string {
  if (rangeLabel && rangeLabel.trim()) return rangeLabel.trim();
  if (period === "daily") return anchorDate;
  const end = isValidIsoDate(endDate) ? (endDate as string) : anchorDate;
  const start = isValidIsoDate(startDate) ? (startDate as string) : shiftIsoDate(end, -6);
  return `${start} ~ ${end}`;
}

export function defaultDigestDate(period: "daily" | "weekly"): string {
  const today = beijingDateKey();
  return period === "daily" ? shiftIsoDate(today, -1) : today;
}

export function isTodayBeijing(dateIso: string): boolean {
  return dateIso === beijingDateKey();
}

export function formatIssueDate(dateIso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateIso);
  if (!match) return dateIso;
  const dt = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  const weekday = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "UTC",
    weekday: "long",
  }).format(dt);
  return `${Number(match[1])} 年 ${Number(match[2])} 月 ${Number(match[3])} 日 · ${weekday}`;
}

export function beijingTodayLabel(): string {
  const today = beijingDateKey();
  const [y, m, d] = today.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const weekday = new Intl.DateTimeFormat("zh-CN", { timeZone: "UTC", weekday: "long" }).format(dt);
  return `${m} 月 ${d} 日 ${weekday}`;
}

export function timeAgo(iso: string | null | undefined): string {
  const p = parts(iso);
  if (!p) return "时间待查";
  const date = new Date(iso as string);
  const diffMs = Date.now() - date.getTime();
  const future = diffMs < -60_000;
  const minutes = Math.max(0, Math.round(Math.abs(diffMs) / 60_000));
  if (future) {
    if (minutes < 60) return `${Math.max(1, minutes)} 分钟后`;
    return fullTimeLabel(iso);
  }
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const today = beijingDateKey();
  const yesterday = shiftIsoDate(today, -1);
  const key = `${p.year}-${p.month}-${p.day}`;
  if (key === yesterday) return `昨天 ${p.hour}:${p.minute}`;
  if (key === today) return `今天 ${p.hour}:${p.minute}`;
  if (p.year === today.slice(0, 4)) return `${Number(p.month)} 月 ${Number(p.day)} 日`;
  return `${p.year} 年 ${Number(p.month)} 月 ${Number(p.day)} 日`;
}

export function fmtDate(iso: string | null | undefined): string {
  const p = parts(iso);
  if (!p) return "时间待查";
  return `${Number(p.month)} 月 ${Number(p.day)} 日 ${p.hour}:${p.minute}`;
}

export function fmtFullDate(iso: string | null | undefined): string {
  const p = parts(iso);
  if (!p) return "时间待查";
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute} 北京时间`;
}

export function fullTimeLabel(iso: string | null | undefined): string {
  const p = parts(iso);
  if (!p) return "时间待查";
  return `${p.month}-${p.day} ${p.hour}:${p.minute}`;
}

export function fmtTimeOnly(iso: string | null | undefined): string {
  const p = parts(iso);
  if (!p) return "时间待查";
  return `${p.hour}:${p.minute}`;
}

export function money(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "暂无";
  if (n === 0) return "¥0";
  if (n < 0.01) return `¥${n.toFixed(4)}`;
  if (n < 1) return `¥${n.toFixed(3)}`;
  return `¥${n.toFixed(2)}`;
}

export function mediaFlags(mediaCount?: number, videoCount?: number): string[] {
  const total = mediaCount ?? 0;
  const videos = videoCount ?? 0;
  const images = Math.max(0, total - videos);
  const flags: string[] = [];
  if (images > 0) flags.push(`${images} 张图片`);
  if (videos > 0) flags.push(`${videos} 个视频`);
  return flags;
}

export function evidenceNaturalConclusion(input: {
  status: string;
  verificationKind?: string;
  independentCount: number;
  supportedClaims: number;
  totalClaims: number;
  contradictedClaims: number;
  repoOnly: boolean;
  repoVerdicts?: string[];
  reviewRequired?: boolean;
}): { title: string; detail: string } {
  const {
    status,
    verificationKind,
    independentCount,
    supportedClaims,
    totalClaims,
    contradictedClaims,
    repoOnly,
    repoVerdicts = [],
    reviewRequired,
  } = input;
  if (repoOnly) {
    const supported = repoVerdicts.filter((v) => v === "supported").length;
    const refuted = repoVerdicts.filter((v) => v === "refuted").length;
    return {
      title: "仅有仓库资料",
      detail:
        refuted > 0
          ? `仓库只读核查否定了部分关键声明（${refuted} 项），其余内容仍需新闻来源交叉验证。`
          : supported > 0
            ? `仓库已公开并可只读核验；其中 ${supported} 项描述与仓库内容相符，但这不等于独立新闻核实。`
            : "仓库已公开，当前只有代码和仓库自述，没有独立新闻来源交叉验证。",
    };
  }
  if (status === "disputed" || contradictedClaims > 0) {
    return {
      title: "存在冲突",
      detail:
        contradictedClaims > 0
          ? `有 ${contradictedClaims} 条声明存在可定位的反证或冲突，现有证据不足以判断哪一方准确。`
          : "来源对同一事实给出了不相容的表述，需要人工复核后再引用。",
    };
  }
  if (status === "verified") {
    if (verificationKind === "official_self_report") {
      return {
        title: "官方自述",
        detail:
          independentCount <= 1
            ? "发布方原文确认了核心发布行为，属于官方自述；目前没有独立机构交叉验证其效果或性能声明。"
            : `发布方原文确认了核心发布行为，并有 ${independentCount} 个独立来源交叉支持。`,
      };
    }
    if (independentCount >= 2) {
      return {
        title: "已核实",
        detail: `核心声明得到 ${independentCount} 个独立来源的原文支持，引文与发布机构已去重核算。`,
      };
    }
    return {
      title: "已核实",
      detail: "核心声明有原文证据支持，但独立来源数量有限，引用时请结合具体声明判断。",
    };
  }
  if (status === "mostly") {
    if (verificationKind === "official_self_report") {
      return {
        title: "官方自述",
        detail: "发布方原文确认了核心发布行为，但独立验证来源不足，效果或性能声明仍需谨慎引用。",
      };
    }
    return {
      title: reviewRequired ? "等待复核" : "基本可信",
      detail:
        independentCount <= 1
          ? `当前只有 ${Math.max(1, independentCount)} 个独立来源，${supportedClaims}/${Math.max(1, totalClaims)} 条声明有原文支持。`
          : `已有 ${supportedClaims}/${Math.max(1, totalClaims)} 条声明获得原文支持，但独立验证或证据覆盖仍不完整。`,
    };
  }
  return {
    title: reviewRequired ? "等待复核" : "证据不足",
    detail:
      totalClaims === 0
        ? "尚未抽取可核查声明，或仍等待下一轮核查。"
        : `目前 ${supportedClaims}/${Math.max(1, totalClaims)} 条声明获得原文支持，尚不足以确认核心事实。`,
  };
}
