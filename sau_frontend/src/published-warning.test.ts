import { afterEach, describe, expect, it, vi } from "vitest";
const { showWarning } = vi.hoisted(() => ({ showWarning: vi.fn() }));
vi.mock("element-plus", () => ({ ElMessageBox: { confirm: showWarning } }));
vi.mock("./state", () => ({ date: (value: string) => value }));
import { ApiError } from "./api";
import { withPublishedWarning } from "./published-warning";

afterEach(() => vi.clearAllMocks());
const warning = () =>
  new ApiError("视频已发布", 409, {
    code: "video_already_published",
    published_at: "2026-12-09",
  });
describe("已发布视频提醒", () => {
  it("取消后不重发请求", async () => {
    const submit = vi.fn().mockRejectedValue(warning());
    showWarning.mockRejectedValueOnce("cancel");
    expect(await withPublishedWarning("收藏", submit)).toBeUndefined();
    expect(submit.mock.calls).toEqual([[false]]);
  });
  it("确认后仅带本次授权重发一次", async () => {
    const submit = vi
      .fn()
      .mockRejectedValueOnce(warning())
      .mockResolvedValue({ id: "download" });
    showWarning.mockResolvedValueOnce("confirm");
    expect(await withPublishedWarning("下载", submit)).toEqual({
      id: "download",
    });
    expect(submit.mock.calls).toEqual([[false], [true]]);
    expect(showWarning).toHaveBeenCalledWith(
      expect.stringContaining("2026-12-09"),
      "视频已发布过",
      expect.objectContaining({ confirmButtonText: "继续下载" }),
    );
  });
  it("其他错误不会弹确认或自动重发", async () => {
    const submit = vi.fn().mockRejectedValue(new ApiError("提交冲突", 409, {}));
    await expect(withPublishedWarning("下载", submit)).rejects.toThrow(
      "提交冲突",
    );
    expect(submit).toHaveBeenCalledTimes(1);
    expect(showWarning).not.toHaveBeenCalled();
  });
});
