# 选择待处理视频

用户将已有视频送入处理页，在单选窗口更换视频，也可以导入新视频或直接进入配乐模式。

## Sub-features

- `processing-pick` 从空状态的两个按钮打开单选窗口。
- `processing-replace` 更换已选视频。
- `processing-shortcut` 从素材行按画面或配乐模式进入。
- `processing-import` 从处理页导入新的本地视频。

## How to get to it (user POV)

- 侧栏「视频处理」→「从素材库选择」或「选择视频」，选定后点「更换视频」。
- 「素材库」→ 目标行「更多」→「处理视频」或「设置背景音乐」。
- 「视频处理」→ 页头「导入视频」。

## Driving it with Playwright

Preconditions: [导入流程](import.md)完成，素材库中有三段测试片。无需添加音乐。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py processing
```

- **选择。** 从工作台点 `role(p, "link", "视频处理")`，确认「生成新素材」禁用。分别点 `button(p, "从素材库选择")` 和 `button(p, "选择视频")`。在 `role(p, "dialog", "选择待处理视频")` 确认没有复选框，在 `sample` 行点「选择此视频」。
- **更换。** 点 `button(p, "更换视频")`，改选 `second`。`role(p, "region", "待处理视频")` 中的标题和地址栏中的素材编号应一起改变。
- **快捷入口。** 回素材库点 `sample` 行「更多」，分别用 `role(p, "menuitem", "处理视频")`、`role(p, "menuitem", "设置背景音乐")` 进入。前者显示 `mode=process` 且「画面预处理」开启，后者显示 `mode=music` 且开关关闭。
- **直接导入。** 在空处理页通过 `button(p, "导入视频")` 选择 `fresh.mp4`，预览任务完成后，视频区域显示 `fresh`，画面宽度 320。
- **核对。** 对照 `picker-*` 和 `processing-*` 快照。画面模式有视频后「生成新素材」应可用，纯配乐模式未选择音频时应禁用。清单应有四个预览任务，未提交处理或发布。

## Gotchas

- 标题旁按钮会随选片状态改名。更换流程必须换到另一条素材。
- 这里只证明选片和模式切换。要验证输出成片必须另行执行渲染并核对输出文件。
