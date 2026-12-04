import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RUNNER_DIR = Path(__file__).resolve().parent.parent
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

import main as runner_main
import process_manager as pm

import sandbox as sb


def _write_tool(
    tools_root: Path,
    tool_id: str,
    script_body: str,
    platforms: list[str] | None = None,
    params: list[dict] | None = None,
) -> None:
    tool_dir = tools_root / tool_id
    tool_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": tool_id,
        "name": tool_id.replace("_", " ").title(),
        "platforms": platforms or ["windows", "linux"],
        "entrypoint": "main.py",
        "runtime": "python3",
        "params": params or [],
        "outputs": ["log_stream", "files"],
    }
    (tool_dir / "tool.manifest.json").write_text(
        __import__("json").dumps(manifest), encoding="utf-8"
    )
    (tool_dir / "main.py").write_text(script_body, encoding="utf-8")


@pytest.fixture
def isolated_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sandbox_dir = tmp_path / "sandbox"
    runs_dir = sandbox_dir / "runs"
    test_data_dir = sandbox_dir / "test_data"
    tools_dir = tmp_path / "tools"
    runs_dir.mkdir(parents=True, exist_ok=True)
    test_data_dir.mkdir(parents=True, exist_ok=True)
    tools_dir.mkdir(parents=True, exist_ok=True)
    (test_data_dir / "sample.txt").write_text("hello sandbox\n", encoding="utf-8")

    monkeypatch.setattr(sb, "SANDBOX", sandbox_dir.resolve())
    monkeypatch.setattr(sb, "RUNS_DIR", runs_dir.resolve())
    monkeypatch.setattr(pm, "RUNS_DIR", runs_dir.resolve())
    monkeypatch.setattr(runner_main, "RUNS_DIR", runs_dir.resolve())
    monkeypatch.setattr(runner_main, "TOOLS_DIR", tools_dir.resolve())

    fresh_manager = pm.ProcessManager(tools_dir.resolve())
    monkeypatch.setattr(runner_main, "manager", fresh_manager)

    client = TestClient(runner_main.app)
    return {
        "client": client,
        "manager": fresh_manager,
        "tools_dir": tools_dir,
        "sandbox_dir": sandbox_dir,
        "runs_dir": runs_dir,
    }


def _wait_for_finish(client: TestClient, run_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/runs/{run_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("done", "error", "stopped"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Run {run_id} did not finish within {timeout}s")


def test_sandbox_windows_paths_on_linux_and_choices(tmp_path: Path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    # Windows drive / root / UNC paths must fail even when evaluated on Linux
    for bad_path in [
        r"C:\Windows\System32\drivers\etc\hosts",
        r"C:/secret/data.txt",
        r"\etc\passwd",
        r"\\server\share\file.txt",
        "../outside.txt",
    ]:
        with pytest.raises(sb.ParamError):
            sb.resolve_in(sb.SANDBOX, bad_path, sb.SANDBOX)

    manifest = {
        "id": "demo_tool",
        "params": [
            {"key": "protocol", "type": "string", "required": False, "default": "tcp", "choices": ["tcp", "udp"]},
            {"key": "target_dir", "type": "path", "required": True},
            {"key": "output_file", "type": "path", "required": False, "default": "report.json"},
        ],
    }
    with pytest.raises(sb.ParamError):
        sb.build_args(manifest, {"protocol": "icmp", "target_dir": "test_data"}, out_dir)

    args = sb.build_args(manifest, {"protocol": "udp", "target_dir": "test_data"}, out_dir)
    assert "--protocol" in args and "udp" in args
    assert "--output-file" in args and str((out_dir / "report.json").resolve()) in args


def test_symlink_cannot_escape_sandbox(tmp_path: Path):
    # Fully temporary sandbox: never touches the project's real sandbox/ folder.
    test_sandbox = tmp_path / "sandbox"
    test_sandbox.mkdir()
    outside_file = tmp_path / "outside_secret.txt"
    outside_file.write_text("top secret", encoding="utf-8")
    link_path = test_sandbox / "escape_link.txt"
    try:
        link_path.symlink_to(outside_file)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not permitted in this environment")
    with pytest.raises(sb.ParamError):
        sb.resolve_in(test_sandbox, "escape_link.txt", test_sandbox)


def test_env_vars_secret_redaction_artifacts_and_websocket(
    isolated_runner, monkeypatch: pytest.MonkeyPatch
):
    secret_key = "SuperSecretPassphrase_987!"
    monkeypatch.setenv("PERSON4_ENCRYPTOR_KEY", secret_key)

    _write_tool(
        isolated_runner["tools_dir"],
        "file_encryptor",
        """
import os, pathlib, sys
print("enc_out_line", flush=True)
print("enc_err_line", file=sys.stderr, flush=True)
key_val = os.environ.get("PERSON4_ENCRYPTOR_KEY", "")
if key_val:
    print(f"leaked_check={key_val}", flush=True)
out_dir = pathlib.Path(os.environ["ORCHESTRATOR_ARTIFACTS_DIR"])
(out_dir / "encrypted").mkdir(parents=True, exist_ok=True)
(out_dir / "encrypted" / "sample.txt.enc").write_text("cipher-bytes", encoding="utf-8")
""",
        params=[
            {"key": "target_dir", "type": "path", "required": True},
            {"key": "key", "type": "string", "required": True},
        ],
    )

    _write_tool(
        isolated_runner["tools_dir"],
        "device_info_collector",
        """
import os, pathlib
has_key = "PERSON4_ENCRYPTOR_KEY" in os.environ
print(f"has_enc_key={has_key}", flush=True)
print(f"utf8={os.environ.get('PYTHONUTF8')}|io={os.environ.get('PYTHONIOENCODING')}|buf={os.environ.get('PYTHONUNBUFFERED')}", flush=True)
out_dir = pathlib.Path(os.environ["ORCHESTRATOR_ARTIFACTS_DIR"])
(out_dir / "device_info.json").write_text('{"ok": true}', encoding="utf-8")
""",
    )

    client = isolated_runner["client"]
    r1 = client.post(
        "/runs",
        json={
            "platform": "linux",
            "tools": [
                {
                    "id": "file_encryptor",
                    "params": {"target_dir": "test_data", "key": "env:PERSON4_ENCRYPTOR_KEY"},
                },
                {"id": "device_info_collector", "params": {}},
            ],
        },
    )
    assert r1.status_code == 201
    run_id_1 = r1.json()["run_id"]
    assert len(run_id_1) >= 32

    # Duplicate tool in same run -> 400
    dup = client.post(
        "/runs",
        json={
            "platform": "linux",
            "tools": [
                {"id": "device_info_collector", "params": {}},
                {"id": "device_info_collector", "params": {}},
            ],
        },
    )
    assert dup.status_code == 400

    # Second run has a different UUID run_id (never resets to r_1)
    r2 = client.post(
        "/runs",
        json={"platform": "linux", "tools": [{"id": "device_info_collector", "params": {}}]},
    )
    assert r2.status_code == 201
    run_id_2 = r2.json()["run_id"]
    assert run_id_1 != run_id_2

    state = _wait_for_finish(client, run_id_1)
    assert state["status"] == "done"

    for tool_entry in state["tools"]:
        for k, v in tool_entry.get("params", {}).items():
            if any(m in k.lower() for m in ("key", "password", "token", "secret")):
                assert v == "<REDACTED>"
    assert secret_key not in client.get(f"/runs/{run_id_1}").text

    # GET /runs history newest-first without raw params or secrets
    history = client.get("/runs")
    assert history.status_code == 200
    runs_list = history.json()["runs"]
    assert [item["run_id"] for item in runs_list[:2]] == [run_id_2, run_id_1]
    for item in runs_list:
        assert "params" not in item
        for t in item["tools"]:
            assert set(t.keys()) == {"id", "status", "exit_code"}
    assert secret_key not in history.text

    # Artifacts list + download including nested subpath
    artifacts = client.get(f"/runs/{run_id_1}/artifacts")
    assert artifacts.status_code == 200
    names = {(a["tool_id"], a["name"]) for a in artifacts.json()}
    assert ("file_encryptor", "encrypted/sample.txt.enc") in names
    assert ("device_info_collector", "device_info.json") in names

    dl = client.get(f"/runs/{run_id_1}/artifacts/file_encryptor/encrypted/sample.txt.enc")
    assert dl.status_code == 200
    assert dl.text == "cipher-bytes"

    # WebSocket replay & event fields
    with client.websocket_connect(f"/ws/runs/{run_id_1}") as ws:
        events = []
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "done":
                break
    assert len(events) > 0
    for ev in events:
        assert {"ts", "run_id", "tool_id", "type", "level", "message"} <= set(ev.keys())
        assert ev["run_id"] == run_id_1
        assert secret_key not in ev["message"]
    assert any(ev["type"] == "log" and ev["message"] == "has_enc_key=False" for ev in events)
    assert any(
        ev["type"] == "log" and ev["message"] == "utf8=1|io=utf-8|buf=1" for ev in events
    )


def test_stop_and_timeout(isolated_runner, monkeypatch: pytest.MonkeyPatch):
    _write_tool(
        isolated_runner["tools_dir"],
        "sleeper",
        """
import time
print("sleeping", flush=True)
time.sleep(30)
""",
    )
    client = isolated_runner["client"]

    # Stop test
    r_stop = client.post(
        "/runs", json={"platform": "linux", "tools": [{"id": "sleeper", "params": {}}]}
    )
    assert r_stop.status_code == 201
    stop_id = r_stop.json()["run_id"]
    time.sleep(0.2)
    stop_resp = client.post(f"/runs/{stop_id}/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.json()["status"] == "stopped"

    # Short timeout test
    monkeypatch.setattr(pm, "TOOL_TIMEOUT", 1)
    monkeypatch.setattr(pm, "KILL_GRACE", 1)
    r_to = client.post(
        "/runs", json={"platform": "linux", "tools": [{"id": "sleeper", "params": {}}]}
    )
    assert r_to.status_code == 201
    to_id = r_to.json()["run_id"]
    final_to = _wait_for_finish(client, to_id, timeout=6.0)
    assert final_to["status"] == "error"
    
@pytest.mark.parametrize("bad", ["a\x00b", "..\\x", "a\\..\\..\\x", "", "   ", 5])
def test_unsafe_or_malformed_paths_are_rejected(tmp_path: Path, bad):
    manifest = {"params": [{"key": "source", "type": "path", "required": True}]}
    with pytest.raises(sb.ParamError):
        sb.build_args(manifest, {"source": bad}, tmp_path / "out")