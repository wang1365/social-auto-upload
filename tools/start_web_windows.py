"""Native Windows process management for start.sh under Git Bash."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request


class WindowsLauncher:
    def __init__(self, root, *, ports=(8765, 5173)):
        self.root = Path(root).resolve()
        self.ports = ports
        self.run_dir = self.root / "runtime" / "start-web"
        self.pid_file = self.run_dir / "windows-processes.json"
        self.children = []
        self.logs = []

    def snapshot(self):
        # Query numeric ports only; project paths and credentials never enter PS code.
        ports = ",".join(str(int(port)) for port in self.ports)
        script = """
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding
$ErrorActionPreference = 'Stop'
$processes = @(Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine,CreationDate)
$listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in @(%s) } | Select-Object LocalPort,OwningProcess)
@{ processes = $processes; listeners = $listeners } | ConvertTo-Json -Depth 4 -Compress
""" % ports
        result = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, encoding="utf-8", errors="replace", check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        data = json.loads(result.stdout.lstrip("\ufeff"))
        return {int(row["ProcessId"]): row for row in data["processes"]}, data["listeners"]

    @staticmethod
    def ancestors(pid, processes):
        seen = {pid}
        while pid in processes:
            pid = int(processes[pid]["ParentProcessId"])
            if not pid or pid in seen:
                break
            seen.add(pid)
            yield pid

    def owned(self, pid, processes):
        command = (processes.get(pid, {}).get("CommandLine") or "").replace("\\", "/").casefold()
        root = self.root.as_posix().casefold()
        marker = any(value in command for value in (
            "sau_web.launcher", "sau-web", "/node_modules/vite/", "/tools/start_web_windows.py",
        )) or bool(re.search(
            r"/node_modules/\.bin/+\.\./vite/bin/vite\.js(?:[\"\']|\s|$)", command,
        ))
        if not marker:
            return False
        if re.search(re.escape(root) + r'(?=[/\s"\']|$)', command):
            return True
        # Windows venv python.exe can forward to a Python binary outside the repo.
        if "sau_web.launcher" in command:
            for parent in self.ancestors(pid, processes):
                parent_command = (processes.get(parent, {}).get("CommandLine") or "").replace("\\", "/").casefold()
                if root + "/.venv/" in parent_command and "sau_web.launcher" in parent_command:
                    return True
        return False

    def stop_pid(self, pid):
        result = subprocess.run(
            ["taskkill.exe", "/PID", str(pid), "/T", "/F"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            processes, _ = self.snapshot()
            if pid in processes:
                raise RuntimeError(f"无法停止旧进程 {pid}，请检查该进程的权限")

    def stop_old(self):
        processes, listeners = self.snapshot()
        candidates = set()
        protected = {os.getpid(), *self.ancestors(os.getpid(), processes)}
        # Validate both ports before stopping either server.
        for listener in listeners:
            pid = int(listener["OwningProcess"])
            if pid in protected or not self.owned(pid, processes):
                raise RuntimeError(f"端口 {listener['LocalPort']} 被其他程序占用（PID {pid}），请先释放端口")
            candidates.add(pid)
        try:
            saved = json.loads(self.pid_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        for row in saved.get("processes", []):
            pid = row.get("pid")
            if (pid in processes and pid not in protected
                    and row.get("created") == processes[pid]["CreationDate"]
                    and self.owned(pid, processes)):
                candidates.add(pid)
        # One taskkill /T covers each selected root and all its descendants.
        roots = [pid for pid in candidates if not candidates.intersection(self.ancestors(pid, processes))]
        for pid in roots:
            print(f"停止旧进程：{pid}", flush=True)
            self.stop_pid(pid)

    def start(self, commands):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.stop_old()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        for name, command, cwd in commands:
            log = (self.run_dir / f"{name}.log").open("w", encoding="utf-8")
            self.logs.append(log)
            self.children.append(subprocess.Popen(
                command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
            ))
        processes, _ = self.snapshot()
        pids = [os.getpid(), *(child.pid for child in self.children)]
        self.pid_file.write_text(json.dumps({
            "owner": os.getpid(),
            "processes": [{"pid": pid, "created": processes[pid]["CreationDate"]}
                          for pid in pids if pid in processes],
        }), encoding="utf-8")

    def wait_ready(self, timeout=30):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        pending = {f"http://127.0.0.1:{self.ports[0]}/api/v2/health",
                   f"http://127.0.0.1:{self.ports[1]}/"}
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            if any(child.poll() is not None for child in self.children):
                raise RuntimeError("启动进程已退出，请查看前后端日志")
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
            raise RuntimeError("启动超时：" + ", ".join(sorted(pending)))

    def cleanup(self):
        for child in reversed(self.children):
            if child.poll() is None:
                self.stop_pid(child.pid)
            child.wait(timeout=10)
        for log in self.logs:
            log.close()
        try:
            if json.loads(self.pid_file.read_text(encoding="utf-8")).get("owner") == os.getpid():
                self.pid_file.unlink()
        except (OSError, ValueError):
            pass


def main(root):
    root = Path(root).resolve()
    node = shutil.which("node.exe")
    vite = root / "sau_frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    if not node:
        print("未找到 Node.js，请安装后重试", file=sys.stderr)
        return 1
    if not vite.is_file():
        print("未安装前端依赖，请先执行：npm --prefix sau_frontend ci", file=sys.stderr)
        return 1
    launcher = WindowsLauncher(root)
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    try:
        launcher.start([
            ("backend", [sys.executable, "-u", "-m", "sau_web.launcher", "--no-browser", "--home", str(root)], root),
            ("frontend", [node, str(vite), "--host", "127.0.0.1", "--port", "5173", "--strictPort"], root / "sau_frontend"),
        ])
        print(f"正在启动前后端，日志目录：{launcher.run_dir}", flush=True)
        launcher.wait_ready()
        print("前端：http://127.0.0.1:5173\n后端：http://127.0.0.1:8765\n按 Ctrl+C 同时停止前后端。", flush=True)
        while all(child.poll() is None for child in launcher.children):
            time.sleep(0.5)
        raise RuntimeError("前端或后端已退出，正在停止另一服务")
    except KeyboardInterrupt:
        return 0
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"启动失败：{exc}\n日志目录：{launcher.run_dir}", file=sys.stderr)
        return 1
    finally:
        launcher.cleanup()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
