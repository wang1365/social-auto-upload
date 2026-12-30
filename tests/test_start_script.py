"""Exercise launcher lifecycle with fake servers and signals, never real services."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
if not BASH and shutil.which("git"):
    candidate = Path(shutil.which("git")).resolve().parents[1] / "bin" / "bash.exe"
    if candidate.is_file():
        BASH = str(candidate)
pytestmark = pytest.mark.skipif(not BASH, reason="Bash required")


def write_script(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@pytest.fixture
def launcher(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    shutil.copyfile(ROOT / "start.sh", root / "start.sh")
    (root / "sau_frontend/node_modules/vite/bin").mkdir(parents=True)
    (root / "sau_frontend/node_modules/vite/bin/vite.js").touch()
    (root / "old-alive").touch()
    write_script(root / ".venv/bin/python", '''#!/usr/bin/env bash
if [[ "$1" == -c ]]; then
  shift 2
  if [[ "$1" == npm ]]; then echo start_frontend >> "$SAU_MOCK_ROOT/events";
  else echo start_backend >> "$SAU_MOCK_ROOT/events"; fi
  sleep 0.1
else
  echo ready >> "$SAU_MOCK_ROOT/events"
fi
''')
    write_script(root / "bin/npm", "#!/usr/bin/env bash\nexit 0\n")
    # Exercise the POSIX branch even when these tests run from Windows Git Bash.
    write_script(root / "bin/uname", "#!/usr/bin/env bash\necho Linux\n")
    write_script(root / "bin/lsof", '''#!/usr/bin/env bash
if [[ "$*" == *"-d cwd"* ]]; then
  if [[ -f "$SAU_MOCK_ROOT/unrelated" ]]; then echo n/another-project;
  else echo "n$SAU_MOCK_ROOT"; fi
elif [[ "$*" == *8765* && -f "$SAU_MOCK_ROOT/old-alive" ]]; then
  echo 424242
fi
''')
    write_script(root / "bin/ps", '''#!/usr/bin/env bash
if [[ "$*" == *pgid=* ]]; then echo 424242;
else echo "python -m sau_web.launcher --home $SAU_MOCK_ROOT"; fi
''')
    # Intercept signals to make it impossible for these tests to kill real PIDs.
    write_script(root / "mock-env", '''kill() {
  local target="${@: -1}"
  if [[ "$1" == -0 ]]; then
    if [[ "$target" == 424242 || "$target" == -424242 ]]; then
      [[ -f "$SAU_MOCK_ROOT/old-alive" ]]; return
    fi
    builtin kill "$@"; return
  fi
  if [[ "$target" == 424242 || "$target" == -424242 ]]; then
    echo stop_old >> "$SAU_MOCK_ROOT/events"
    rm -f "$SAU_MOCK_ROOT/old-alive"
  else
    echo cleanup_child >> "$SAU_MOCK_ROOT/events"
  fi
}
''')
    return root


def run_launcher(root, *args):
    command = '''fixture_root="$1"
if command -v cygpath >/dev/null 2>&1; then fixture_root="$(cygpath -u "$fixture_root")"; fi
export SAU_MOCK_ROOT="$fixture_root"
export PATH="$fixture_root/bin:$PATH"
export BASH_ENV="$fixture_root/mock-env"
shift
exec bash "$fixture_root/start.sh" "$@"
'''
    return subprocess.run([BASH, "--noprofile", "--norc", "-c", command, "test-start", str(root), *args],
                          env={**os.environ, "BASH_ENV": ""}, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=20)


def test_start_script_syntax():
    subprocess.run([BASH, "-n", str(ROOT / "start.sh")], check=True, capture_output=True)


def test_launcher_stops_old_processes_before_starting_both_and_cleans_up(launcher):
    result = run_launcher(launcher)
    # Fake services exit immediately, exercising the automatic peer cleanup.
    assert result.returncode == 1, result.stdout + result.stderr
    events = (launcher / "events").read_text().splitlines()
    assert events.index("stop_old") < events.index("start_backend")
    assert events.index("stop_old") < events.index("start_frontend")
    assert events.count("cleanup_child") == 2
    assert "http://127.0.0.1:5173" in result.stdout
    assert "http://127.0.0.1:8765" in result.stdout
    assert not (launcher / "runtime/start-web/processes.pid").exists()


def test_launcher_refuses_unrelated_port_owner(launcher):
    (launcher / "unrelated").touch()
    result = run_launcher(launcher)
    assert result.returncode == 1
    assert "424242" in result.stderr
    assert not (launcher / "events").exists()
    assert (launcher / "old-alive").exists()


def test_launcher_checks_dependencies_before_stopping_old_processes(launcher):
    (launcher / ".venv/bin/python").unlink()
    result = run_launcher(launcher)
    assert result.returncode == 1
    assert "uv sync" in result.stderr
    assert not (launcher / "events").exists()
    assert (launcher / "old-alive").exists()


def test_git_bash_uses_windows_venv_and_native_launcher(launcher):
    write_script(launcher / "bin/uname", "#!/usr/bin/env bash\necho MINGW64_NT-10.0\n")
    write_script(launcher / ".venv/Scripts/python.exe", '''#!/usr/bin/env bash
printf '%s\\n' "$@" > "$SAU_MOCK_ROOT/windows-command"
''')
    (launcher / ".venv/bin/python").unlink()
    (launcher / "bin/lsof").unlink()
    result = run_launcher(launcher)
    assert result.returncode == 0, result.stdout + result.stderr
    command = (launcher / "windows-command").read_text()
    assert "tools/start_web_windows.py" in command
    assert not (launcher / "events").exists()


def test_git_bash_agent_installs_only_missing_sdk(launcher):
    write_script(launcher / "bin/uname", "#!/usr/bin/env bash\necho MINGW64_NT-10.0\n")
    write_script(launcher / ".venv/Scripts/python.exe", '''#!/usr/bin/env bash
if [[ "$1" == -c ]]; then
    [[ -f "$SAU_MOCK_ROOT/installed" ]]; exit $?
fi
echo started >> "$SAU_MOCK_ROOT/events"
''')
    write_script(launcher / "bin/uv", '''#!/usr/bin/env bash
echo "$*" >> "$SAU_MOCK_ROOT/events"
touch "$SAU_MOCK_ROOT/installed"
''')
    for _ in range(2):
        result = run_launcher(launcher, "--agent")
        assert result.returncode == 0, result.stderr
    assert (launcher / "events").read_text().splitlines() == [
        "sync --extra dev --extra agent --inexact", "started", "started",
    ]


def test_agent_setup_failure_preserves_running_processes(launcher):
    write_script(launcher / ".venv/bin/python", "#!/usr/bin/env bash\nexit 1\n")
    write_script(launcher / "bin/uv", "#!/usr/bin/env bash\nexit 17\n")
    assert run_launcher(launcher, "--agent").returncode == 17
    assert (launcher / "old-alive").exists()
    assert not (launcher / "events").exists()
