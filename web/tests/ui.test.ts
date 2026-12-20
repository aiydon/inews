import { describe, expect, test } from "bun:test";
import {
  beijingDateKey,
  evidenceNaturalConclusion,
  formatIssueDate,
  formatSourceSummary,
  reviewReasonLabel,
  shiftIsoDate,
  statusLabel,
  verificationKindLabel,
} from "../src/ui";

describe("UI semantic helpers", () => {
  test("status and verification labels are distinct and Chinese", () => {
    expect(statusLabel("verified")).toBe("已核实");
    expect(statusLabel("unverified")).toBe("证据不足");
    expect(verificationKindLabel("official_self_report")).toBe("官方自述");
    expect(verificationKindLabel("independent_verification")).toBe("独立验证");
  });

  test("publisher summaries prefer publishers and fold channel counts", () => {
    expect(formatSourceSummary(["OpenAI News", "Anthropic Research"], ["OpenAI"], 5)).toBe(
      "OpenAI News、Anthropic Research",
    );
    expect(
      formatSourceSummary(["甲机构", "乙机构", "丙机构"], [], 3),
    ).toContain("等 3 家出版机构");
    expect(formatSourceSummary([], ["中国新闻网", "IT之家"], 1)).toBe("中国新闻网、IT之家");
  });

  test("official self-report is never described as independent verification", () => {
    const official = evidenceNaturalConclusion({
      status: "verified",
      verificationKind: "official_self_report",
      independentCount: 0,
      supportedClaims: 3,
      totalClaims: 3,
      contradictedClaims: 0,
      repoOnly: false,
    });
    expect(official.title).toBe("官方自述");
    expect(official.detail).toContain("官方自述");
    const independent = evidenceNaturalConclusion({
      status: "verified",
      verificationKind: "independent_verification",
      independentCount: 3,
      supportedClaims: 3,
      totalClaims: 3,
      contradictedClaims: 0,
      repoOnly: false,
    });
    expect(independent.title).toBe("已核实");
    expect(independent.detail).toContain("3 个独立来源");
  });

  test("review reasons expose reader-facing Chinese instead of internal codes", () => {
    expect(reviewReasonLabel("no_claims")).toBe("尚未抽取可核查声明。");
    expect(reviewReasonLabel("mostly: supported=1/2, max_independent=1, ratio=0.50, kind=official_self_report"))
      .toContain("独立来源 1 个");
  });

  test("Beijing issue dates stay on Asia/Shanghai natural days", () => {
    expect(beijingDateKey(new Date("2026-12-19T16:30:00Z"))).toBe("2026-12-20");
    expect(formatIssueDate("2026-12-19")).toContain("2026 年 12 月 19 日");
    expect(formatIssueDate("2026-12-19")).toContain("星期");
    expect(shiftIsoDate("2026-12-31", 1)).toBe("2027-01-01");
  });
});
