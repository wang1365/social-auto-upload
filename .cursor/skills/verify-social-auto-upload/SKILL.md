---
name: verify-social-auto-upload
description: "验证拾光分发（social-auto-upload）本机 Web 工作台。在修改 Vue 页面、FastAPI 接口或预览任务后，用 Playwright 和真实 Chrome 复现本地素材、选片及 Logo 流程，保留可复查的证据。"
---

# 验证拾光分发 Web 工作台

先读 [功能索引](features/README.md) 和目标功能页。从仓库根目录运行。这里验证浏览器用户看到的行为，`sau` 平台 CLI、安装包、扫码登录和真实发布另行验证。

## Launch

按 `docs/web-2.0.md` 准备 Python 3.11 或 3.12、uv、Node.js 22.12+、Google Chrome、带 libx264 的 FFmpeg 和 FFprobe。首次安装依赖时在 PowerShell 执行以下命令，已有可用依赖时跳过。

```powershell
uv sync --extra dev --inexact
npm.cmd --prefix sau_frontend ci
```

从空数据目录验证完整功能图只需一条命令。指定单个功能时也会自动启动、诊断、准备所需素材并清理。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py all
```

脚本将当前 `sau_web` 源码和 `conf.example.py` 复制到独立临时目录，后者仅作为验证配置 `conf.py`。通过 `npm.cmd --prefix sau_frontend run build -- --outDir` 将这次构建写到副本的 `static`。`sau_core` 等其余模块直接使用工作区源码。脚本为每次运行指定新的 `SAU_HOME`、Chrome 上下文和 `127.0.0.1` 随机端口。`create_app` 按正常生命周期迁移空库、初始化默认 Logo、启动任务调度器。服务和预览子进程共用本次配置。

看到 `READY` 和本次 URL 后才进入功能操作。脚本结束即关闭服务。可并行运行已安装好依赖的验证命令。不要接管日常的 `sau-web` 实例，启动器检测到同端口已有服务时可能直接复用它。开发服务器 `5173` 默认代理到 `8765`，也不要用它连接本次运行。

## Doctor

遇到异常时先运行下面的只读检查。它会自行启动并关闭干净实例。每条功能命令也会在自己的实例上先做同一检查。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py doctor
```

检查脚本持有的监听套接字、当前构建的首页字节、工作台标题、`GET /api/v2/health` 的应用名、版本 `2.0.0` 和 `ready`。页面通过 `/api/v2/session` 获取本机会话，随后使用同一浏览器的 Cookie 读取素材、账号、任务和 Logo 列表。前三者应为空，Logo 应有一个，临时目录中应存在数据库和运行锁。侧栏显示的 `2.1` 与健康接口版本分开判断。诊断不提交任何写请求。若失败，按输出路径检查 `build.log`、终端异常和已有快照。

## Drive

沿用 `tests/test_browser_cookie_ui.py` 的 Uvicorn 套接字模式和 `tests/test_material_selection_ui.py` 的同步 Playwright 选择器。页面自行处理 Cookie 和 `X-SAU-Token`。用 `role(page, "link", "素材库").click()` 导航，`button(page, "导入视频").click()` 触发真实文件选择器，重复的控件按对话框或含目标文件名的行定位。拖放使用 Chrome 的文件拖放事件和当前放置区边界。

从索引选命令，按对应功能页核对所有入口。等待明确的列表、媒体状态和任务结果。脚本只放行浏览器发往当前服务的读取，以及导入素材和保存 Logo 两个 POST。平台账号、外部网络、模型密钥和用户 Cookie 均无需提供。禁止用真实发布或“只暂存草稿”探测界面。

## Evidence

每次命令首先打印独立的 `Evidence` 目录，位于 Git 忽略的 `.cache/web-qa/verify-social-auto-upload/`。按本次打印的精确路径读取，避免与并发或失败记录混淆。

- `doctor.json` 记录 URL、临时目录、版本、首页摘要及空库基线。`events.jsonl` 按顺序记录入口、动作、同源 API 路径、状态码及导入文件摘要。不要记录会话令牌或凭据。
- 对照每个操作前后的 `.png` 和 `.aria.txt`。文件导入还要核对落盘字节、素材 ID、缩略图和预览任务。Logo 验证另存 `badge.png`。`results.json` 记录素材 ID、任务状态和页面问题。
- 要求退出码 0、`PASS`、对应入口证据齐全。发现缺失前提、浏览器异常、意外请求或非预览任务即报失败。失败时保留终端输出和已有文件，页面可用时查看 `failure.txt`、`failure.png` 和 `failure.aria.txt`。
- 扩展时通过真实界面执行操作，用只读接口和文件复核副作用。不得直接改状态、写库、调用测试端点或手动完成任务。仅在产品已有外部系统边界时使用替身。核对浏览器请求和任务清单，不能仅凭“草稿”或“试运行”判断无副作用。浏览器拦截记录不覆盖后端进程全部网络流量。

## Cleanup

正常结束和异常退出均由脚本关闭本次 Chrome、通知 Uvicorn 停止并等待调度器清理子进程。父进程在应用退出释放日志后清除本次 `.cache/sau-check-*` 临时目录，保留独立证据目录。不要按进程名结束服务或通配删除目录。若遭强制中断，依据本次 `doctor.json` 和终端输出核对准确路径及进程归属，确认该实例已退出后仅清理它的临时目录。重跑会生成新目录。

## Helpers

唯一入口为 [verify.py](verify.py)。`all` 和 `doctor` 见上文。单项命令如下。

```powershell
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py import
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py preview
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py processing
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py publish
uv run --no-sync python -X utf8 .cursor/skills/verify-social-auto-upload/verify.py logo
```
