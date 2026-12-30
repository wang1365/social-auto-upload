#!/usr/bin/env bash
# Linux/macOS and Windows Git Bash: restart the local API and Vite server.
set -euo pipefail

SAU_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
SAU_PYTHON="$SAU_ROOT/.venv/bin/python"
SAU_FRONTEND="$SAU_ROOT/sau_frontend"
SAU_RUN_DIR="$SAU_ROOT/runtime/start-web"
SAU_PID_FILE="$SAU_RUN_DIR/processes.pid"
BACKEND_PID=""
FRONTEND_PID=""

cd "$SAU_ROOT"
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    SAU_PYTHON="$SAU_ROOT/.venv/Scripts/python.exe"
    ;;
esac

# Chat Completions works with the base dependencies. Only Harness needs the SDK.
if [[ $# -eq 1 && "$1" == --agent ]]; then
  if [[ ! -x "$SAU_PYTHON" ]] || ! "$SAU_PYTHON" -c 'from sau_web.agent_harness import installed; raise SystemExit(not installed())'; then
    if ! command -v uv >/dev/null 2>&1; then
      echo "安装 Harness SDK 需要 uv。其他供应商可直接运行 bash start.sh。" >&2
      exit 1
    fi
    uv sync --extra dev --extra agent --inexact
  fi
elif [[ $# -ne 0 ]]; then
  echo "用法：bash start.sh [--agent]（--agent 可选安装 DeepSeek Harness SDK）" >&2
  exit 2
fi
if [[ ! -x "$SAU_PYTHON" ]]; then
  echo "未找到 $SAU_PYTHON，请先执行：uv sync --extra dev --inexact" >&2
  exit 1
fi
if [[ "$SAU_PYTHON" == *.exe ]]; then
  exec "$SAU_PYTHON" -u "$SAU_ROOT/tools/start_web_windows.py" "$SAU_ROOT"
fi
for command in npm lsof ps; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "缺少命令：$command。请安装后重试（Linux 可通过包管理器安装 lsof）。" >&2
    exit 1
  fi
done
if [[ ! -f "$SAU_FRONTEND/node_modules/vite/bin/vite.js" ]]; then
  echo "未安装前端依赖，请先执行：npm --prefix sau_frontend ci" >&2
  exit 1
fi

belongs_to_project() {
  local pid="$1" cwd args
  cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
  [[ "$cwd" == "$SAU_ROOT" || "$cwd" == "$SAU_FRONTEND" ]] || return 1
  args="$(ps -p "$pid" -o args= 2>/dev/null)"
  case "$args" in
    *sau_web.launcher*|*sau-web*|*vite*|*"npm run dev"*|*start.sh*) return 0 ;;
    *) return 1 ;;
  esac
}

stop_process() {
  local pid="$1" group target attempt
  kill -0 "$pid" 2>/dev/null || return 0
  group="$(ps -p "$pid" -o pgid= 2>/dev/null | tr -d ' ')"
  target="$pid"
  # Services started below each own a session, including their worker children.
  if [[ "$group" == "$pid" ]]; then target="-$pid"; fi
  echo "停止旧进程：$pid"
  kill -TERM -- "$target" 2>/dev/null || true
  for ((attempt = 0; attempt < 40; attempt++)); do
    kill -0 -- "$target" 2>/dev/null || return 0
    sleep 0.2
  done
  kill -KILL -- "$target" 2>/dev/null || true
}

mkdir -p "$SAU_RUN_DIR"
# Include saved PIDs so a previous launch that has not bound its ports is stopped.
OLD_PIDS="$(
  if [[ -f "$SAU_PID_FILE" ]]; then cat "$SAU_PID_FILE"; fi
  lsof -tiTCP:8765 -sTCP:LISTEN 2>/dev/null || true
  lsof -tiTCP:5173 -sTCP:LISTEN 2>/dev/null || true
)"
PORT_PIDS="$(
  lsof -tiTCP:8765 -sTCP:LISTEN 2>/dev/null || true
  lsof -tiTCP:5173 -sTCP:LISTEN 2>/dev/null || true
)"
# Validate both ports before stopping anything.
for pid in $PORT_PIDS; do
  if ! belongs_to_project "$pid"; then
    echo "端口 8765 或 5173 被其他程序占用（PID $pid），请先释放该端口。" >&2
    exit 1
  fi
done
for pid in $(printf '%s\n' "$OLD_PIDS" | sort -u); do
  [[ "$pid" =~ ^[1-9][0-9]*$ && "$pid" != "$$" ]] || continue
  if belongs_to_project "$pid"; then stop_process "$pid"; fi
done

cleanup() {
  local pid owner
  trap '' INT TERM
  for pid in "$FRONTEND_PID" "$BACKEND_PID"; do
    [[ -n "$pid" ]] || continue
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  done
  for pid in "$FRONTEND_PID" "$BACKEND_PID"; do
    [[ -n "$pid" ]] || continue
    for ((attempt = 0; attempt < 25; attempt++)); do
      kill -0 -- "-$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 -- "-$pid" 2>/dev/null; then
      kill -KILL -- "-$pid" 2>/dev/null || true
    fi
    wait "$pid" 2>/dev/null || true
  done
  owner="$(head -n 1 "$SAU_PID_FILE" 2>/dev/null || true)"
  if [[ "$owner" == "$$" ]]; then rm -f -- "$SAU_PID_FILE"; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# exec preserves the PID; setsid lets cleanup stop npm/Vite and API workers together.
START_SESSION='import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])'
"$SAU_PYTHON" -c "$START_SESSION" "$SAU_PYTHON" -u -m sau_web.launcher --no-browser \
  --home "$SAU_ROOT" >"$SAU_RUN_DIR/backend.log" 2>&1 &
BACKEND_PID=$!
(
  cd "$SAU_FRONTEND"
  exec "$SAU_PYTHON" -c "$START_SESSION" npm run dev -- --port 5173 --strictPort
) >"$SAU_RUN_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!
printf '%s\n' "$$" "$BACKEND_PID" "$FRONTEND_PID" >"$SAU_PID_FILE"

echo "正在启动前后端，日志目录：$SAU_RUN_DIR"
if ! "$SAU_PYTHON" - "$BACKEND_PID" "$FRONTEND_PID" <<'PY'
import json
import os
import sys
import time
import urllib.request

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
pending = {"http://127.0.0.1:8765/api/v2/health", "http://127.0.0.1:5173/"}
deadline = time.monotonic() + 30
while pending and time.monotonic() < deadline:
    for pid in sys.argv[1:]:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            raise SystemExit("启动进程已退出")
    for url in list(pending):
        try:
            with opener.open(url, timeout=1) as response:
                if url.endswith("/health") and json.load(response).get("application") != "social-auto-upload":
                    continue
                if response.status == 200:
                    pending.remove(url)
        except (OSError, ValueError):
            pass
    if pending:
        time.sleep(0.2)
if pending:
    raise SystemExit("启动超时：" + ", ".join(sorted(pending)))
PY
then
  tail -n 20 "$SAU_RUN_DIR/backend.log" "$SAU_RUN_DIR/frontend.log" >&2
  exit 1
fi

echo "前端：http://127.0.0.1:5173"
echo "后端：http://127.0.0.1:8765"
echo "按 Ctrl+C 同时停止前后端；再次运行本脚本会先停止旧进程。"
while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do
  sleep 1
done
echo "前端或后端已退出，正在停止另一服务。" >&2
tail -n 20 "$SAU_RUN_DIR/backend.log" "$SAU_RUN_DIR/frontend.log" >&2
exit 1
