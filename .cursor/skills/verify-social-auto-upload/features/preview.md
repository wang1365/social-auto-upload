# 搜索与预览素材

用户按名称查找素材，可以从缩略图、标题或表格行打开同一个视频。

## Sub-features

- `search-match` 验证大小写不敏感的匹配。
- `search-empty` 验证无结果并清空搜索。
- `preview-open` 从三个控件打开原片并退出。

## How to get to it (user POV)

沿用[导入流程](import.md)的三个素材库入口。在搜索框输入名称，点击「预览视频」、文件标题，或双击该行的来源单元格。

## Driving it with Playwright

Preconditions: 三个测试视频均已导入，缩略图就绪。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py preview
```

- **搜索。** 在 `role(p, "textbox", "搜索素材")` 中先 `fill("SAMPLE")`，应只剩 `sample`。再 `fill("no-such-clip")`，应显示「共 0 条素材」。`fill("")` 后应恢复全部三条。核对 `search-*.png`。
- **打开。** 将 `match` 定位为 `row(p.locator(".material-browser"), "sample")`。分别执行 `button(match, "预览视频").click()`、`button(match, "sample").click()` 和 `match.get_by_text("本地导入", exact=True).dblclick()`。
- **核对。** 每次检查 `role(p, "dialog", "sample")` 内的原视频地址对应本次导入的 ID，视频尺寸为 320 × 240。保留三组 `preview-*` 快照，每次按 `p.keyboard.press("Escape")` 并等待弹窗消失。

## Gotchas

- 搜索有防抖。等待总数和目标按钮变化，不能把加载中的空表算作无结果。
- 只出现弹窗不足以证明媒体可读取。缺少解码支持时记录失败，不切换到兼容预览替代原片。
