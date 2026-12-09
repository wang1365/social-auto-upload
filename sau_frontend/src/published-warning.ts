import { ElMessageBox } from "element-plus";
import { ApiError } from "./api";
import { date } from "./state";

/** The server checks before creating anything, including when the UI list is stale. */
export async function withPublishedWarning<T>(
  action: "下载" | "收藏",
  submit: (allowPublished: boolean) => Promise<T>,
): Promise<T | undefined> {
  try {
    return await submit(false);
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      error.code !== "video_already_published"
    )
      throw error;
    try {
      await ElMessageBox.confirm(
        `这个视频已${error.publishedAt ? "于 " + date(error.publishedAt) + " " : ""}发布过，是否仍要${action}？`,
        "视频已发布过",
        {
          type: "warning",
          confirmButtonText: `继续${action}`,
          cancelButtonText: "取消",
          closeOnClickModal: false,
        },
      );
    } catch {
      return;
    }
    return submit(true);
  }
}
