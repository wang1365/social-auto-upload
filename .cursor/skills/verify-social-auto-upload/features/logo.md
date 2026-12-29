# 新建并导出 Logo

用户制作圆章署名，重新打开已保存的设计并下载透明 PNG。

## Sub-features

- `logo-create` 创建独立设计并保留默认 Logo。
- `logo-reopen` 刷新后从「我的 Logo」重新载入。
- `logo-export` 下载并核对 PNG。

## How to get to it (user POV)

侧栏「Logo 水印」→「新建 Logo」→「圆章署名」→「保存 Logo」。刷新后在「我的 Logo」中点刚保存的预览图，再点「导出 PNG」。

## Driving it with Playwright

Preconditions: 默认 Logo 已初始化，「我的 Logo」中只有一项。此命令独立运行时不导入视频。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py logo
```

- **新建。** 点 `role(p, "link", "Logo 水印")` 和 `button(p, "新建 Logo")`。用 `role(p, "textbox", "Logo 名称").fill("Verify Badge")` 命名，点击 `p.get_by_role("button", name="圆章署名")`。核对 `logo-before.png`。
- **保存。** 点 `button(p, "保存 Logo")`，观察创建返回 201，名称匹配、模板为 `badge`，列表由一个变为两个。检查本次运行目录 `logoFile` 中对应资源的 PNG 头和尺寸。
- **重新打开并导出。** `p.reload()` 后点击 `button(p, "编辑 Verify Badge")`，名称和选中的模板都应恢复。用 `p.expect_download()` 包裹 `button(p, "导出 PNG").click()`，核对文件名 `Verify Badge.png`。查阅 `logo-reopened.png` 和保存为 `badge.png` 的 1000 × 260 图像。

## Gotchas

- 必须先新建，否则保存可能覆盖默认设计。列表没出现默认项时报告初始化失败。
- 实时预览和本地下载都可能在未保存时工作。必须检查刷新后的设计和本机保存文件。
