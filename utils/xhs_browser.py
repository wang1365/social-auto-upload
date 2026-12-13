"""小红书草稿存在浏览器本地存储，草稿模式必须复用同一份 Chrome 资料目录。"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from utils.network import launch_persistent_browser_direct

_logger = logging.getLogger(__name__)
_MARKER = ".sau-credentials.json"
_SESSION = ".sau-session.json"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ProfileInUse(RuntimeError):
    pass


def account_profile_dir(account_file) -> Path:
    cookie = Path(account_file).resolve()
    key = hashlib.sha256(os.path.normcase(cookie.name).encode()).hexdigest()[:24]
    return cookie.parent.parent / "runtime" / "xhs-browser" / key


@contextmanager
def profile_lock(profile_dir):
    profile = Path(profile_dir)
    profile.parent.mkdir(parents=True, exist_ok=True)
    lock_path = profile.with_suffix(".lock")
    with lock_path.open("a+b") as lock:
        lock.seek(0, 2)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            holder = ""
            try:
                holder = lock_path.read_text(encoding="utf-8").strip()
            except Exception:
                holder = ""
            pid = holder.split()[0] if holder else ""
            hint = f"；占用它的进程 pid={pid}" if pid.isdigit() and int(pid) > 0 else ""
            raise ProfileInUse(
                "此小红书账号的草稿浏览器还开着（草稿窗口或上一份暂存），请先关闭那个窗口再试" + hint
            ) from None
        # 记下占用者，冲突时才能告诉用户该关哪个进程
        try:
            lock.seek(0)
            lock.truncate()
            lock.write(f"{os.getpid()}\n".encode())
            lock.flush()
        except OSError:
            pass
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _fingerprint(account_file):
    path = Path(account_file)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


async def _seed_cookies(context, account_file: Path, profile: Path) -> None:
    fingerprint = _fingerprint(account_file)
    metadata = _read_json(profile / _MARKER)
    if fingerprint and metadata.get("credentials_sha256") != fingerprint:
        # 重新登录或导入过凭据：以账号文件为准重建登录态，草稿数据保留。
        state = json.loads(account_file.read_text(encoding="utf-8"))
        await context.clear_cookies()
        await context.add_cookies(state.get("cookies") or [])
        _write_json(profile / _MARKER, {"credentials_sha256": fingerprint})
        return
    saved = _read_json(profile / _SESSION)
    if saved.get("credentials_sha256") == fingerprint and saved.get("cookies"):
        # Chrome 干净退出时会丢掉会话 cookie，补回来避免打开编辑页就掉登录。
        await context.add_cookies(saved["cookies"])


@asynccontextmanager
async def open_xhs_profile(playwright, account_file, *, headless=True):
    """打开账号专属的持久化浏览器资料；退出时同步登录凭据。"""
    account_file = Path(account_file)
    profile = account_profile_dir(account_file)
    with profile_lock(profile):
        profile.mkdir(parents=True, exist_ok=True)
        context = await launch_persistent_browser_direct(
            playwright.chromium,
            str(profile),
            headless=headless,
            channel="chrome",
            permissions=["geolocation"],
        )
        try:
            await _seed_cookies(context, account_file, profile)
            yield context
        finally:
            try:
                await context.storage_state(path=str(account_file))
            except Exception:
                _logger.warning("小红书登录凭据未能更新，下次打开时会以账号文件为准")
            try:
                session = [
                    item
                    for item in await context.cookies()
                    if item.get("expires", -1) < 0
                ]
                _write_json(
                    profile / _SESSION,
                    {"credentials_sha256": _fingerprint(account_file), "cookies": session},
                )
            except Exception:
                _logger.warning("小红书浏览器会话未能保存")
            await context.close()


def launch_editor_keeper(profile_dir, target: str = "video") -> int:
    """把编辑页交给独立进程保留，任务进程退出后窗口仍然可用。"""
    command = (
        [sys.executable, "--keep-xhs-editor", str(profile_dir), target]
        if getattr(sys, "frozen", False)
        else [
            sys.executable,
            "-m",
            "uploader.xiaohongshu_uploader.keep_editor",
            str(profile_dir),
            target,
        ]
    )
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        start_new_session=os.name != "nt",
        cwd=str(PROJECT_ROOT),
        # venv redirector 的残留变量会让子进程启动失败（退出码 5，无输出）
        env={key: value for key, value in os.environ.items() if key.upper() != "__PYVENV_LAUNCHER__"},
    )
    return process.pid
