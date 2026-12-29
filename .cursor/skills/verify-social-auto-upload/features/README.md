# 拾光分发 Web 验证地图

这是本机 Web 工作台的用户流程索引。先按 [SKILL.md](../SKILL.md) 装好依赖，再从仓库根目录执行对应功能页的命令。

## Baseline preconditions

每次命令都从自己的空运行目录、临时 Chrome 会话和本机随机端口开始。内置诊断检查默认 Logo、零账号、零任务及空素材库。只有验证脚本启动的服务可用于操作。需要预置素材的功能会先通过素材库的三个入口导入 `sample.mp4`、`second.mp4` 和 `third.mp4`，等待三个真实预览任务成功。视频为 FFmpeg 生成的无声 H.264 测试图，画面为 320 × 240。

## Driving conventions

`p` 是脚本当前的 Playwright Page。`role(p, "link", "素材库")` 和 `button(p, "导入视频")` 精确匹配可访问名称，`row(scope, "sample")` 只匹配含该标题按钮的行。每条命令覆盖该页列出的全部入口。`all` 共用同一个新实例依次运行五页，视频处理会额外导入 `fresh.mp4`。只需验证单个功能时运行该页命令。

## Proof and skip reporting

按功能 ID 和入口核对事件、动作前后截图、ARIA 快照和副作用。单个入口成功不能代表其他入口。前提不满足时记录失败命令、缺少的条件和证据目录，不能改用其他入口算通过。运行目录由脚本删除，证据保存在 `.cache/web-qa/verify-social-auto-upload/`。功能变化时同步更新对应页面、索引和脚本断言。

## Features

| 命令参数 | 用户流程 | 验证终点 |
| --- | --- | --- |
| [import](import.md) | 三个入口导入本地视频 | 文件一致，预览完成，刷新后仍有三行 |
| [preview](preview.md) | 搜索并打开视频 | 命中、无结果、清空和三种预览入口 |
| [processing](processing.md) | 选择或更换待处理视频 | 正确的素材、画面开关和提交按钮状态 |
| [logo](logo.md) | 新建、重新打开并导出 Logo | 本机保存和浏览器下载的 PNG |
| [publish](publish.md) | 将已有素材加入本机发布草稿 | 五个入口刷新后保留选片，发布任务为零 |

外部下载、平台登录、在线模型、视频渲染、真实提交与发布回执不在这五条流程内。
