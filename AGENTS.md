# 拾光分发

工作台用简洁中文，保持 Web 交互，不恢复 Qt/mpv 桌面端。业务校验、任务编排和回执判定由 Python 后端负责。

## 安全边界

- Web 发布以平台回执为准。已提交未确认时保留 `unknown`，人工核实，禁止自动重发。暂存和手动标记不算回执。智能运营须经人工审核才能发布。
- SQLite 迁移前备份，增量升级，保留账号和素材 ID、路径、Cookie 及浏览器资料。在用资源不可删，清理任务历史须保留原片。
- 仅监听回环地址。媒体和事件流需本机会话，写请求还需 `X-SAU-Token`。勿提交凭据，日志和截图须脱敏。
- 验证用独立数据目录和浏览器会话，模拟外部平台，禁止真实发布或平台暂存。`start.sh` 会重启服务，先确认没有运行中任务。

## 按任务查阅

- [构建与测试](docs/web-2.0.md#开发与验证) · [迁移与回退](docs/web-2.0.md#从-10-升级)。改接口时先导出 OpenAPI，再生成前端类型。
- [Web 验证技能](.cursor/skills/verify-social-auto-upload/SKILL.md)按[功能地图](.cursor/skills/verify-social-auto-upload/features/README.md)取证。`publish` 只测本机草稿。回执与重试见 [Web 测试](tests/test_web.py)和[防重发测试](tests/test_web_receipts.py)。
- [CLI 与平台技能](docs/CLI.md)。含智能运营的版本另见 `docs/agent.md` 中的权限与验证说明。
