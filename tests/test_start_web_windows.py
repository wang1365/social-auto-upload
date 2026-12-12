"""Windows lifecycle tests use separate ports and temporary fake HTTP servers."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from tools.start_web_windows import WindowsLauncher


def test_owned_process_requires_project_path_and_server_marker(tmp_path):
    root = tmp_path / "project with spaces"
    launcher = WindowsLauncher(root)
    rows = {
        10: {"ParentProcessId": 0, "CommandLine": f'python -m sau_web.launcher --home "{root}"'},
        11: {"ParentProcessId": 0, "CommandLine": f'node "{root}/sau_frontend/node_modules/vite/bin/vite.js"'},
        12: {"ParentProcessId": 0, "CommandLine": f'python -m sau_web.launcher --home "{root}-other"'},
        13: {"ParentProcessId": 0, "CommandLine": f'python "{root}/other-server.py"'},
        14: {"ParentProcessId": 0, "CommandLine": f'"{root}/.venv/Scripts/python.exe" -m sau_web.launcher'},
        15: {"ParentProcessId": 14, "CommandLine": "external-python.exe -m sau_web.launcher"},
    }
    assert launcher.owned(10, rows)
    assert launcher.owned(11, rows)
    assert launcher.owned(15, rows)
    assert not launcher.owned(12, rows)
    assert not launcher.owned(13, rows)


def test_stale_saved_pid_is_not_terminated(tmp_path, monkeypatch):
    launcher = WindowsLauncher(tmp_path)
    launcher.run_dir.mkdir(parents=True)
    launcher.pid_file.write_text(json.dumps({"processes": [{"pid": 10, "created": "old"}]}))
    row = {"ParentProcessId": 0, "CommandLine": f'python -m sau_web.launcher --home "{tmp_path}"', "CreationDate": "new"}
    monkeypatch.setattr(launcher, "snapshot", lambda: ({10: row}, []))
    stopped = []
    monkeypatch.setattr(launcher, "stop_pid", stopped.append)
    launcher.stop_old()
    assert not stopped


def test_stopping_parent_covers_child_without_killing_pid_twice(tmp_path, monkeypatch):
    launcher = WindowsLauncher(tmp_path)
    launcher.run_dir.mkdir(parents=True)
    rows = {
        10: {"ParentProcessId": 0, "CommandLine": f'python "{tmp_path}/tools/start_web_windows.py"', "CreationDate": "created"},
        11: {"ParentProcessId": 10, "CommandLine": f'python -m sau_web.launcher --home "{tmp_path}"', "CreationDate": "child"},
    }
    launcher.pid_file.write_text(json.dumps({"processes": [{"pid": 10, "created": "created"}]}))
    monkeypatch.setattr(launcher, "snapshot", lambda: (rows, [{"LocalPort": 8765, "OwningProcess": 11}]))
    stopped = []
    monkeypatch.setattr(launcher, "stop_pid", stopped.append)
    launcher.stop_old()
    assert stopped == [10]


@pytest.fixture
def fake_servers(tmp_path):
    if os.name != "nt":
        pytest.skip("Native Windows process management required")
    root = tmp_path / "Windows launcher with spaces"
    root.mkdir()
    script = root / "fake_server.py"
    script.write_text('''import http.server, sys
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"application":"social-auto-upload"}')
    def log_message(self, *_): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
''', encoding="utf-8")
    sockets = [socket.socket(), socket.socket()]
    try:
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        ports = tuple(sock.getsockname()[1] for sock in sockets)
    finally:
        for sock in sockets:
            sock.close()
    commands = [(name, [sys.executable, "-u", str(script), str(port), marker], root)
                for name, port, marker in [
                    ("backend", ports[0], "sau_web.launcher"),
                    ("frontend", ports[1], str(root / "sau_frontend/node_modules/vite/bin/vite.js")),
                ]]
    return root, ports, commands


def test_native_windows_start_restart_and_cleanup(fake_servers):
    root, ports, commands = fake_servers
    first = WindowsLauncher(root, ports=ports)
    second = WindowsLauncher(root, ports=ports)
    try:
        first.start(commands)
        first.wait_ready()
        assert all(child.poll() is None for child in first.children)
        second.start(commands)
        second.wait_ready()
        assert all(child.poll() is not None for child in first.children)
        assert all(child.poll() is None for child in second.children)
    finally:
        second.cleanup()
        first.cleanup()
    assert all(child.poll() is not None for child in second.children)
    assert not second.pid_file.exists()


def test_native_windows_refuses_unrelated_port_owner(fake_servers):
    root, ports, commands = fake_servers
    other_command = commands[0][1][:-1]
    other = subprocess.Popen(other_command, creationflags=subprocess.CREATE_NO_WINDOW,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    launcher = WindowsLauncher(root, ports=ports)
    try:
        launcher.children = [other]
        # Only the backend needs to respond for this foreign-listener test.
        launcher.ports = (ports[0], ports[0])
        launcher.wait_ready()
        launcher.children = []
        with pytest.raises(RuntimeError, match="被其他程序占用"):
            launcher.stop_old()
        assert other.poll() is None
    finally:
        other.terminate()
        other.wait(timeout=10)


def test_owned_recognizes_vite_through_windows_node_modules_bin_symlink(tmp_path):
    launcher = WindowsLauncher(tmp_path)
    process = {
        "CommandLine": f'"node" "{tmp_path}\\sau_frontend\\node_modules\\.bin\\..\\vite\\bin\\vite.js" --host 127.0.0.1'
    }

    assert launcher.owned(30848, {30848: process})


def test_owned_rejects_vite_from_another_project_with_node_modules_bin_symlink(tmp_path):
    launcher = WindowsLauncher(tmp_path / "social-auto-upload")
    process = {
        "CommandLine": '"node" "D:\\other-project\\node_modules\\.bin\\..\\vite\\bin\\vite.js" --host 127.0.0.1'
    }

    assert not launcher.owned(30848, {30848: process})
