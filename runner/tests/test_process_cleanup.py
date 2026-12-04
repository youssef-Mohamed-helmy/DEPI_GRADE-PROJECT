import json
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

RUNNER_DIR = Path(__file__).resolve().parent.parent
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

import process_manager as pm

import sandbox as sb

SPAWNER = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
print(f"child_pid={child.pid}", flush=True)
if "--leave-child" in sys.argv:
    sys.exit(0)  # exits while the child still holds stdout/stderr
time.sleep(120)
"""


class Req:
    def __init__(self, tool_id, params=None):
        self.id, self.params = tool_id, params or {}


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    runs_dir = tmp_path / "sandbox" / "runs"
    runs_dir.mkdir(parents=True)
    tools_dir = tmp_path / "tools"
    monkeypatch.setattr(sb, "SANDBOX", (tmp_path / "sandbox").resolve())
    monkeypatch.setattr(sb, "RUNS_DIR", runs_dir.resolve())
    monkeypatch.setattr(pm, "RUNS_DIR", runs_dir.resolve())
    monkeypatch.setattr(pm, "KILL_GRACE", 2)
    manager = pm.ProcessManager(tools_dir)
    spawned: list[int] = []
    yield {"manager": manager, "tools_dir": tools_dir, "spawned": spawned}
    for pid in spawned:  # never leave test processes behind
        try:
            psutil.Process(pid).kill()
        except psutil.Error:
            pass


def _tool(env, tool_id="spawner", params=None, body=SPAWNER):
    tool_dir = env["tools_dir"] / tool_id
    tool_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": tool_id, "name": tool_id, "platforms": ["windows", "linux"],
        "entrypoint": "main.py", "runtime": "python3",
        "params": params or [{"key": "leave_child", "type": "bool", "required": False}],
        "outputs": ["log_stream", "files"],
    }
    (tool_dir / "tool.manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tool_dir / "main.py").write_text(body, encoding="utf-8")
    return manifest


def _start(env, manifest, params=None):
    tool_id = manifest["id"]
    return env["manager"].start_run("linux", [Req(tool_id, params)], {tool_id: manifest})


def _child_pid(env, run, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        for event in list(run.events):
            if event["message"].startswith("child_pid="):
                pid = int(event["message"].split("=")[1])
                env["spawned"].append(pid)
                return pid
        time.sleep(0.05)
    raise AssertionError("tool never reported its child pid")


def _alive(pid):
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def _wait_dead(pid, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return False


def test_timeout_emits_error_event_and_kills_child_tree(env, monkeypatch):
    monkeypatch.setattr(pm, "TOOL_TIMEOUT", 1)
    run = _start(env, _tool(env))
    pid = _child_pid(env, run)
    assert run.finished.wait(15)
    assert run.status == "error"
    # the contract says a timeout is an `error` event, not a plain log line
    assert any(e["type"] == "error" and "timeout" in e["message"] for e in run.events)
    assert _wait_dead(pid), "grandchild survived the timeout"


def test_stop_kills_child_tree(env):
    run = _start(env, _tool(env))
    pid = _child_pid(env, run)
    env["manager"].stop_run(run.run_id)
    assert run.status == "stopped"
    assert _wait_dead(pid), "grandchild survived stop"


def test_shutdown_kills_running_tools(env):
    run = _start(env, _tool(env))
    pid = _child_pid(env, run)
    env["manager"].shutdown()
    assert _wait_dead(pid), "grandchild survived Runner shutdown"


def test_cleanup_orphans_kills_leftovers_of_a_dead_runner(env):
    orphan = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    env["spawned"].append(orphan.pid)
    created = psutil.Process(orphan.pid).create_time()
    pm._pid_file().write_text(json.dumps({str(orphan.pid): created}), encoding="utf-8")
    env["manager"].cleanup_orphans()
    assert orphan.wait(timeout=8) is not None
    assert json.loads(pm._pid_file().read_text(encoding="utf-8")) == {}


def test_cleanup_orphans_ignores_a_reused_pid(env):
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    env["spawned"].append(bystander.pid)
    stale = psutil.Process(bystander.pid).create_time() - 1000  # same PID, different process
    pm._pid_file().write_text(json.dumps({str(bystander.pid): stale}), encoding="utf-8")
    env["manager"].cleanup_orphans()
    assert bystander.poll() is None


def test_internal_error_does_not_leave_run_stuck(env):
    manifest = _tool(env)
    del manifest["entrypoint"]  # makes _execute raise KeyError
    run = _start(env, manifest)
    assert run.finished.wait(5), "run hung after an internal error"
    assert run.status == "error"
    assert any(e["type"] == "error" for e in run.events)


def test_leftover_child_holding_pipes_does_not_hang_run(env):
    manifest = _tool(env)
    run = _start(env, manifest, {"leave_child": True})
    _child_pid(env, run)
    assert run.finished.wait(10), "run hung on a child holding stdout"
    assert run.status == "done"


def test_entrypoint_cannot_escape_tool_folder(env):
    manifest = _tool(env)
    manifest["entrypoint"] = "../outside.py"
    (env["tools_dir"] / "outside.py").write_text("print('pwned')", encoding="utf-8")
    run = _start(env, manifest)
    assert run.finished.wait(5)
    assert run.status == "error"
    assert not any("pwned" in e["message"] for e in run.events)