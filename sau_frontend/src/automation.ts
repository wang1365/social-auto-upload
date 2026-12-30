import type { components } from "./api-schema";
import type { WatermarkRegion } from "./watermark";
type Schema = components["schemas"];
export type Recipe = Schema["Recipe"] & { account_ids: number[] };
export type Rule = Schema["Subscription"] & { recipe: Recipe };
export type Subscription = {
  id: number;
  enabled: boolean;
  task?: string;
  config: Rule;
  checked?: string;
  error?: string;
  last_scan?: ScanRecord | null;
};
export type ScanRecord = {
  id: string;
  status: string;
  created_at: string;
  updated_at: string;
  error: string | null;
  source: "manual" | "scheduled" | "chat" | null;
  initial: number;
  backfill: number;
  inspected: number | null;
  baseline_count: number | null;
  found: number | null;
  added: number | null;
};
export function scanTitle(scan: ScanRecord) {
  if (scan.backfill) return "补采历史";
  if (scan.source === "manual") return "立即检查";
  if (scan.source === "chat") return "助手检查";
  if (scan.source === "scheduled") return "自动检查";
  return "频道检查";
}
export function scanActive(scan: ScanRecord) {
  return ["queued", "running", "processing"].includes(scan.status);
}
export function scanSummary(scan: ScanRecord) {
  if (scan.status === "queued") return "已排队，等待检查";
  if (scan.status === "running") return "正在读取频道视频";
  if (scan.status === "processing") return "正在去重并整理候选";
  if (scan.status === "cancelled") return "检查已取消";
  if (scan.status === "interrupted") return "检查已中断，请重新检查";
  if (scan.status !== "succeeded")
    return "检查失败，" + (scan.error || "请稍后重试");
  const read =
    scan.inspected == null ? "" : "读取 " + scan.inspected + " 条视频，";
  if (scan.initial && !scan.backfill)
    return (
      read + "首次检查已记录当前位置。要处理已有视频，请使用「补采历史」。"
    );
  if (!scan.found)
    return read + (scan.backfill ? "未发现可补采的视频" : "未发现新视频");
  const found = read + "发现 " + scan.found + " 条";
  if (scan.added == null) return found;
  return (
    found +
    "，新增候选 " +
    scan.added +
    " 条，跳过已有记录 " +
    (scan.found - scan.added) +
    " 条"
  );
}
export type Candidate = {
  id: number;
  url: string;
  title: string;
  score: number | null;
  reason: string;
  status: string;
  duration: number;
};
export type Session = {
  id: string;
  pending?: string;
  messages: {
    role: string;
    message: string;
    subscription?: Rule;
    runs?: number[];
  }[];
};
export type Run = {
  id: number;
  title: string;
  status: string;
  recipe: Recipe;
  regions: WatermarkRegion[];
  original: number;
  final: number;
  task?: string;
  error?: string;
  phase?: string;
  progress?: number;
  paused: boolean;
  version: number;
  score?: number;
  reason?: string;
  url?: string;
  receipts?: {
    id: string;
    account_id: number;
    phase: string;
    status: string;
  }[];
  schedule_at?: number | null;
  approved_at?: string | null;
  simulation?: boolean | number;
};
export type Review = Run & Omit<Schema["Review"], "material_id">;
export type Config = Schema["Settings"] & {
  providers: {
    id: Schema["Settings"]["provider"];
    name: string;
    model: string;
    base_url: string;
    has_key: boolean;
  }[];
  ready: boolean;
  installed: boolean;
  has_key: boolean;
  used: number;
  usage?: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost?: number;
    by_purpose?: {
      purpose: string;
      calls: number;
      input_tokens: number;
      output_tokens: number;
      elapsed_ms: number;
      estimated_cost: number;
    }[];
  };
};
export function defaultRule(): Rule {
  return {
    url: "",
    topic: "",
    exclude: "",
    interval: 30,
    daily_limit: 5,
    min_seconds: 0,
    max_seconds: 600,
    threshold: 80,
    feed: "both",
    recipe: {
      detect: false,
      logo_id: "",
      logo_x: 3,
      logo_y: 3,
      logo_width: 18,
      logo_opacity: 85,
      use_defaults: false,
      instructions: "",
      account_ids: [],
    },
  };
}
export function approval(items: Review[]): Schema["Approve"] {
  return {
    items: items.map(({ id, version, final, account_ids, copies }) => ({
      id,
      version,
      material_id: final,
      account_ids,
      copies,
    })),
  };
}
export function mergeReviews(current: Review[], incoming: Review[]) {
  return incoming.map(
    (item) =>
      current.find(
        (old) => old.id === item.id && old.version === item.version,
      ) ?? item,
  );
}
export const labels: Record<string, string> = {
  new: "等待选题",
  scoring: "评估中",
  hold: "待挑选",
  skipped: "已跳过",
  ready: "等待下载",
  started: "已入队",
  download: "下载中",
  detect: "水印识别",
  correct: "待校正",
  processing: "视频加工",
  copy: "生成文案",
  review: "待审核",
  scheduled: "已排程",
  failed: "需处理",
  publishing: "发布中",
  publish_failed: "发布失败",
  unknown: "待核实",
  published: "已发布",
  simulated: "模拟完成",
  cancelled: "已取消",
};
