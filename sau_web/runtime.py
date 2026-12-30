from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from sau_web.store import Conflict, Store


def configure(home: Path):
    # Services read these paths at call time. Worker processes receive the same home.
    import sau_core.services as services

    home = Path(home).resolve()
    services.DATABASE_PATH = home / "db" / "database.db"
    services.VIDEO_DIR = home / "videoFile"
    services.COOKIE_DIR = home / "cookiesFile"
    services.SYSTEM_COOKIE_DIR = services.COOKIE_DIR / "system"
    return services


class Runtime:
    """One supervisor; task workers are isolated Python processes, never HTTP workers."""

    def __init__(self, home: Path, store: Store):
        self.home, self.store = Path(home), store
        self.stopping = threading.Event()
        self.processes: dict[str, tuple[subprocess.Popen, dict, float]] = {}
        self.thread = None
        self.lock_file = None
        self.process_lock = threading.RLock()
        self.worker_logs = self.home / "runtime" / "worker-logs"

    @staticmethod
    def _python():
        """任务子进程必须用装了依赖的解释器。

        服务可能被系统 Python 或 uv 的基础 Python 拉起，那里没有 patchright、
        loguru 等项目依赖；直接沿用 sys.executable 会让任务一启动就静默退出。
        """
        if getattr(sys, "frozen", False):
            return sys.executable
        root = Path(__file__).resolve().parents[1]
        candidates = (
            [root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "bin" / "python"]
            if os.name == "nt"
            else [root / ".venv" / "bin" / "python"]
        )
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return sys.executable

    def _log_path(self, task_id: str) -> Path:
        self.worker_logs.mkdir(parents=True, exist_ok=True)
        return self.worker_logs / f"{task_id}.log"

    @staticmethod
    def _child_env():
        """Windows 的 venv redirector 会留下 __PYVENV_LAUNCHER__。

        这个变量被继承后，子进程再启动同一个 .venv 解释器会直接失败（退出码 5、
        没有任何输出），任务就成了「执行进程退出或超时」。
        """
        return {
            key: value
            for key, value in os.environ.items()
            if key.upper() != "__PYVENV_LAUNCHER__"
        }

    @staticmethod
    def _tail(path: Path, limit: int = 2000) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace")[-limit:].strip()
        except OSError:
            return ""

    def start(self):
        lock_path = self.home / "runtime" / "web.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_file = lock_path.open("a+b")
        self.lock_file.write(b"0")
        self.lock_file.flush()
        self.lock_file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock_file.close()
            raise RuntimeError("拾光分发服务已运行，请打开已有窗口")
        self.store.recover()
        from sau_web.automation import Automation
        self.automation = Automation(self.home, self.store)
        self.thread = threading.Thread(
            target=self.loop, name="sau-supervisor", daemon=True
        )
        self.thread.start()

    def loop(self):
        next_check = 0
        while not self.stopping.wait(0.5):
            try:
                self.tick()
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + 2
                    self.automation.tick()
            except Exception:
                import logging

                logging.getLogger(__name__).exception("任务调度失败")

    def tick(self):
        with self.process_lock:
            self._tick()

    def _tick(self):
        for task_id, (process, task, started) in list(self.processes.items()):
            timed_out = time.monotonic() - started > (
                2100 if task["kind"] == "publish" else 7200
            )
            if process.poll() is None and not timed_out:
                continue
            if timed_out:
                self._stop_process(process)
            state = self.store.get(task_id)
            if state["status"] == "running":
                status = "unknown" if task["kind"] == "publish" else "interrupted"
                if task["kind"] == "publish" and state["result"].get("confirmed"):
                    status = "succeeded"
                tail = self._tail(self._log_path(task_id))
                if not tail:
                    tail = (
                        f"任务子进程退出码 {process.returncode}，没有任何输出；"
                        f"解释器：{self._python()}"
                    )
                self.store.update(
                    task_id,
                    status=status,
                    phase="发布成功"
                    if status == "succeeded"
                    else (
                        "结果待核实，请先到平台确认"
                        if status == "unknown"
                        else "任务执行中断"
                    ),
                    error=None if status == "succeeded" else "执行进程退出或超时",
                    detail=tail or None,
                )
            if state["status"] == "succeeded":
                self._log_path(task_id).unlink(missing_ok=True)
            del self.processes[task_id]
        from sau_core.services import get_video_processing_settings

        limits = {
            "publish": 1,
            "download": 2,
            "processing": get_video_processing_settings().get("maxConcurrent", 4),
            "login": 2,
            "check": 2,
            "preview": 1,
            "audio_import": 2,
            "agent": 2,
        }
        running = [task for _, task, _ in self.processes.values()]
        accounts = {task["account_id"] for task in running if task["account_id"]}
        counts = {
            kind: sum(task["kind"] == kind for task in running) for kind in limits
        }
        for task in self.store.pending():
            kind = task["kind"]
            if task["status"] != "queued" or counts[kind] >= limits[kind]:
                continue
            if task["account_id"] and task["account_id"] in accounts:
                continue
            if not self.store.claim(task["id"]):
                continue
            try:
                flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                python = self._python()
                command = (
                    [python, "--worker", str(self.home), task["id"]]
                    if getattr(sys, "frozen", False)
                    else [
                        python,
                        "-m",
                        "sau_web.worker",
                        str(self.home),
                        task["id"],
                    ]
                )
                log = self._log_path(task["id"]).open(
                    "w", encoding="utf-8", errors="replace"
                )
                try:
                    process = subprocess.Popen(
                        command,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        creationflags=flags,
                        start_new_session=os.name != "nt",
                        cwd=str(Path(__file__).resolve().parents[1]),
                        env=self._child_env(),
                    )
                finally:
                    log.close()
            except Exception as exc:
                self.store.update(
                    task["id"], status="failed", phase="无法启动任务", error=str(exc)
                )
                continue
            self.processes[task["id"]] = (process, task, time.monotonic())
            counts[kind] += 1
            if task["account_id"]:
                accounts.add(task["account_id"])

    def cancel(self, task_id):
        with self.process_lock:
            task = self.store.get(task_id)
            if task["status"] == "queued":
                self.store.cancel(task_id)
                return
            if task["status"] != "running":
                raise Conflict("只能取消等待中的任务或终止运行中的任务")
            entry = self.processes.get(task_id)
            if not entry:
                raise Conflict("执行进程状态尚未同步，请稍后重试")
            process = entry[0]
            try:
                self._stop_process(process)
                if process.poll() is None:
                    raise RuntimeError()
            except Exception:
                raise Conflict("执行进程尚未退出，任务仍在运行，请稍后重试") from None
            self.store.finish_stop(task_id)
            del self.processes[task_id]

    @staticmethod
    def _stop_process(process):
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            import signal

            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def stop(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=5)
        with self.process_lock:
            for process, _, _ in self.processes.values():
                self._stop_process(process)
            self.store.recover()
        if self.lock_file:
            self.lock_file.close()
