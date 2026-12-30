import { expect, it } from "vitest";
import {
  approval,
  defaultRule,
  mergeReviews,
  scanSummary,
  type ScanRecord,
  type Review,
} from "./automation";

it("distinguishes first checks, no updates, duplicate candidates and legacy results", () => {
  const scan: ScanRecord = {
    id: "scan",
    status: "succeeded",
    created_at: "",
    updated_at: "",
    error: null,
    source: "manual",
    initial: 0,
    backfill: 0,
    inspected: 20,
    baseline_count: null,
    found: 0,
    added: 0,
  };
  expect(scanSummary({ ...scan, initial: 1 })).toContain("首次检查");
  expect(scanSummary(scan)).toContain("未发现新视频");
  expect(scanSummary({ ...scan, found: 3 })).toContain("跳过已有记录 3 条");
  expect(scanSummary({ ...scan, added: null, inspected: null, found: 3 })).toBe(
    "发现 3 条",
  );
  expect(scanSummary({ ...scan, status: "processing" })).not.toContain(
    "未发现",
  );
});

function review(version = 1): Review {
  return {
    id: 2,
    title: "成片",
    status: "review",
    recipe: defaultRule().recipe,
    regions: [],
    paused: false,
    version,
    original: 11,
    final: 22,
    account_ids: [3],
    copies: { "3": { title: "生成标题", description: "正文" } },
  };
}
it("approves the displayed version and final material only", () => {
  const item = review();
  const result = approval([item]).items[0];
  expect(result.material_id).toBe(22);
  expect(result).not.toHaveProperty("original");
  expect(result.version).toBe(1);
});
it("keeps edits on refresh but discards them on a new cut", () => {
  const edited = review();
  edited.copies[3].title = "用户修改";
  expect(mergeReviews([edited], [review()])[0].copies[3].title).toBe(
    "用户修改",
  );
  expect(mergeReviews([edited], [review(2)])[0].copies[3].title).toBe(
    "生成标题",
  );
  expect(mergeReviews([edited], [])).toEqual([]);
});
it("never carries accounts or removal settings into a new rule", () => {
  const a = defaultRule();
  a.recipe.account_ids.push(1);
  a.recipe.detect = true;
  expect(defaultRule().recipe.account_ids).toEqual([]);
  expect(defaultRule().recipe.detect).toBe(false);
});
