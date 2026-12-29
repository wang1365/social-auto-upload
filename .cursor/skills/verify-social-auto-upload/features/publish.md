# 本机发布草稿选片与恢复

用户从工作台、发布中心或素材库把已有视频加入本标签页的发布草稿。刷新后应保留相同的视频，不能生成平台发布任务。

## Sub-features

- `draft-picker` 从三个入口打开发布页并在选择窗口确定素材。
- `draft-row` 从单条素材的发布按钮带入视频。
- `draft-batch` 勾选两条视频后一起带入草稿。
- `draft-reload` 逐个入口验证刷新恢复和移除。

## How to get to it (user POV)

- 侧栏「发布中心」、工作台「新建发布」按钮、工作台「编辑文案并发布」快捷链接，进入后点「选择素材」。
- 「素材库」→ `sample` 行「发布」。
- 「素材库」→ 勾选 `sample` 和 `second` →「去发布」。

## Driving it with Playwright

Preconditions: [导入流程](import.md)完成，当前标签页的本地草稿为空，无平台账号。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py publish
```

- **发布页选片。** 分别点击 `role(p, "link", "发布中心")`、`button(p, "新建发布")`、`p.get_by_role("link", name="编辑文案并发布")`。每次用 `button(p, "选择素材").click()`，在 `role(p, "dialog", "选择视频素材")` 内勾选 `sample` 行。确认「已选 1 条」再点「确定选择」。
- **单条带入。** 用 `button(row(p.locator(".material-browser"), "sample"), "发布").click()`。发布页应显示 `sample.mp4`。
- **多条带入。** 在两条目标行分别点 `.el-checkbox`，确认「已选 2 条素材」再点 `button(p, "去发布")`。应显示 `sample.mp4` 和 `second.mp4` 各一条。
- **逐次刷新。** 每次等「下一步：预处理」可用后执行 `p.reload()`，待「选择素材」可用，核对 `.selected-material` 的数量与文件名。对照 `draft-before-*`、`draft-selected-*`、`draft-reloaded-*` 三个阶段。逐条点「移除此素材」再测下一入口。`GET /api/v2/tasks?kind=publish` 必须为空。

## Gotchas

- 同一标签页刷新后，素材不能丢失、重复或被另一条替换。验证前不要额外编辑标题或重选一次，这可能掩盖首次带入后未保存的问题。
- 本机草稿和平台暂存行为不同。测试停在选片步骤。新标签页独立性、外部上传和发布回执需单独验证。
- 合并已有草稿及重复选片的回归测试位于 `tests/test_material_selection_ui.py`，用例为 `test_library_publish_selection_survives_reload_and_merges_existing_draft`。
