# 导入本地视频

用户从工作台或侧栏进入素材库，通过文件选择器或拖放导入本地视频，刷新后仍可找到原文件。

## Sub-features

- `import-button` 从页头导入。
- `import-link` 从拖放区打开文件选择器。
- `import-drop` 把文件拖入放置区。
- `import-reload` 核对本机副本与缩略图。

## How to get to it (user POV)

- 侧栏「素材库」→「导入视频」。
- 工作台「管理素材」→「选择本地文件」。
- 工作台「准备视频素材」→「将视频拖到这里」区域。

## Driving it with Playwright

Preconditions: 诊断通过，素材库为空，FFmpeg 可编码 H.264。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py import
```

- **页头导入。** 点击 `role(p, "link", "素材库")`，确认「暂无素材，先导入视频或新建下载」。用 `p.expect_file_chooser()` 包裹 `button(p, "导入视频").click()`，选择 `sample.mp4`。应出现标题 `sample`。
- **文本入口。** 回到工作台点「管理素材」，用 `button(p, "选择本地文件").click()` 选择 `second.mp4`。原素材仍在。
- **拖放。** 回到工作台点包含「准备视频素材」的链接，向 `p.locator(".drop-strip")` 依次发出 `dragEnter`、`dragOver`、`drop`，携带 `third.mp4`。第三行出现。
- **核对。** 在 `events.jsonl` 中确认三次导入均返回 201、三个落盘文件与各自原文件逐字节相同。`p.reload()` 后的 `import-reloaded.png` 应显示「共 3 条素材」和三个本地标题。核对 `import-before-*`、缩略图和 `results.json` 中的预览结果。

## Gotchas

- 标题默认省略扩展名，本机副本文件名带随机前缀。
- 导入成功后预览仍可能排队。缺少 FFmpeg、缩略图为空、任务失败或超时都算失败。
