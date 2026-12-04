import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from main import app
from starlette.websockets import WebSocketDisconnect

client = TestClient(app)


def start(params=None, tool="dummy_echo", platform="linux"):
    body = {"platform": platform, "tools": [{"id": tool, "params": params or {}}]}
    return client.post("/runs", json=body)


def wait_finished(run_id, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        run = client.get(f"/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_health_and_tools():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/tools").json()[0]["id"] == "dummy_echo"
    assert client.get("/tools", params={"platform": "linux"}).status_code == 200
    assert client.get("/tools", params={"platform": "bad"}).status_code == 400


def test_run_completes_with_artifact():
    response = start({"count": 2, "delay": 0.01})
    assert response.status_code == 201
    run_id = response.json()["run_id"]
    assert wait_finished(run_id)["status"] == "done"
    artifacts = client.get(f"/runs/{run_id}/artifacts").json()
    assert artifacts[0]["name"] == "dummy.txt"
    download = client.get(f"/runs/{run_id}/artifacts/dummy_echo/dummy.txt")
    assert download.text.strip() == "ok"


def test_history_endpoint_shape_and_redaction():
    response = start({"count": 1, "delay": 0.01})
    run_id = response.json()["run_id"]
    wait_finished(run_id)
    history = client.get("/runs").json()["runs"]
    entry = next(item for item in history if item["run_id"] == run_id)
    assert set(entry) == {"run_id", "platform", "status", "created_at", "tools"}
    assert "params" not in entry["tools"][0]


def test_run_ids_are_unique_and_history_is_newest_first():
    first = start({"count": 1, "delay": 0.01}).json()["run_id"]
    second = start({"count": 1, "delay": 0.01}).json()["run_id"]
    assert first != second
    wait_finished(first)
    wait_finished(second)
    history = client.get("/runs").json()["runs"]
    assert history[0]["run_id"] == second


def test_failing_tool_marks_run_error():
    run_id = start({"count": 1, "delay": 0.01, "fail": True}).json()["run_id"]
    assert wait_finished(run_id)["status"] == "error"


def test_stop_terminates_process():
    run_id = start({"count": 100, "delay": 0.5}).json()["run_id"]
    time.sleep(0.5)
    assert client.post(f"/runs/{run_id}/stop").json()["status"] == "stopped"


def test_websocket_streams_events_until_done():
    run_id = start({"count": 3, "delay": 0.02}).json()["run_id"]
    events = []
    with client.websocket_connect(f"/ws/runs/{run_id}") as websocket:
        while True:
            event = websocket.receive_json()
            events.append(event)
            if event["type"] == "done":
                break
    kinds = {event["type"] for event in events}
    assert {"log", "status", "artifact", "done"} <= kinds
    assert all(set(event) == {"ts", "run_id", "tool_id", "type", "level", "message"} for event in events)


def test_websocket_replays_completed_run_and_closes_normally():
    run_id = start({"count": 1, "delay": 0.01}).json()["run_id"]
    wait_finished(run_id)
    with client.websocket_connect(f"/ws/runs/{run_id}") as websocket:
        events = []
        while True:
            try:
                events.append(websocket.receive_json())
            except WebSocketDisconnect:
                break
    assert events[-1]["type"] == "done"
    assert events[-1]["tool_id"] is None


def test_rejects_bad_requests():
    assert start(platform="windows", tool="nope").status_code == 400
    assert start({"output": "../../evil.txt"}).status_code == 400
    assert start({"output": "C:/Windows/evil.txt"}).status_code == 400
    assert start({"output": "\\\\server\\share\\evil.txt"}).status_code == 400
    assert start({"bogus": 1}).status_code == 400
    assert client.get("/runs/r_999").status_code == 404


def test_bool_is_not_accepted_as_number():
    response = start({"count": True})
    assert response.status_code == 400


def test_timeout_marks_run_as_error(monkeypatch):
    import process_manager

    monkeypatch.setattr(process_manager, "TOOL_TIMEOUT", 0.2)
    run_id = start({"count": 100, "delay": 0.1}).json()["run_id"]
    run = wait_finished(run_id, timeout=5)
    assert run["status"] == "error"
    assert run["tools"][0]["status"] == "error"


def test_empty_required_path_is_rejected(tmp_path, monkeypatch):
    from sandbox import ParamError, build_args

    manifest = {"params": [{"key": "input_dir", "type": "path", "required": True}]}
    with pytest.raises(ParamError):
        build_args(manifest, {"input_dir": ""}, tmp_path)


def test_symlink_cannot_escape_sandbox(tmp_path, monkeypatch):
    from sandbox import ParamError, resolve_in

    root = tmp_path / "sandbox"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    link = root / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this host")
    with pytest.raises(ParamError):
        resolve_in(root, "escape/secret.txt", root)


def test_child_environment_contract_and_secret_isolation(monkeypatch):
    from main import manager

    monkeypatch.setenv("PERSON4_ENCRYPTOR_KEY", "local-ci-secret-value")
    monkeypatch.setenv("ORBIT_AGENT_TOKEN", "agent-ci-secret-value")
    monkeypatch.setenv("ORBIT_SESSION_SECRET", "session-ci-secret-value")
    monkeypatch.setenv("ORBIT_ACCESS_PASSWORD", "access-ci-secret-value")
    monkeypatch.setenv("ORBIT_CLOUD_URL", "https://orbit.example.invalid")
    raw_secret_request = client.post(
        "/runs",
        json={"platform": "linux", "tools": [{"id": "file_encryptor", "params": {"key": "do-not-put-secret-on-command-line"}}]},
    )
    assert raw_secret_request.status_code == 400

    env_run_id = client.post("/runs", json={"platform": "linux", "tools": [{"id": "env_probe", "params": {}}]}).json()["run_id"]
    assert wait_finished(env_run_id)["status"] == "done"
    env_artifact = client.get(f"/runs/{env_run_id}/artifacts/env_probe/environment.json")
    assert env_artifact.status_code == 200
    env_data = env_artifact.json()
    assert env_data["pythonunbuffered"] == "1"
    assert env_data["pythonioencoding"] == "utf-8"
    assert env_data["pythonutf8"] == "1"
    assert Path(env_data["artifacts_dir"]).is_dir()
    assert env_data["secret_present"] is False
    assert env_data["agent_token_present"] is False
    assert env_data["session_secret_present"] is False
    assert env_data["access_password_present"] is False
    assert env_data["cloud_url_present"] is False

    secret_run_response = client.post(
        "/runs",
        json={"platform": "linux", "tools": [{"id": "file_encryptor", "params": {"key": "env:PERSON4_ENCRYPTOR_KEY"}}]},
    )
    assert secret_run_response.status_code == 201
    secret_run_id = secret_run_response.json()["run_id"]
    secret_run = wait_finished(secret_run_id)
    assert secret_run["status"] == "done"
    detail = client.get(f"/runs/{secret_run_id}").json()
    assert detail["tools"][0]["params"]["key"] == "<REDACTED>"
    secret_artifact = client.get(f"/runs/{secret_run_id}/artifacts/file_encryptor/secret-check.json")
    assert secret_artifact.status_code == 200
    assert secret_artifact.json() == {"secret_present": True, "secret_value": "local-ci-secret-value"}
    events = manager.runs[secret_run_id].events
    assert all("local-ci-secret-value" not in event["message"] for event in events)


def test_run_model_redacts_nested_sensitive_parameters():
    from types import SimpleNamespace

    from process_manager import Run

    run = Run(
        "r_test",
        "linux",
        [SimpleNamespace(id="dummy_echo", params={"key": "secret", "nested": {"password": "secret2", "note": "safe"}})],
    )
    result = run.to_dict()
    assert result["tools"][0]["params"] == {
        "key": "<REDACTED>",
        "nested": {"password": "<REDACTED>", "note": "safe"},
    }


def test_file_encryptor_requires_runner_secret(monkeypatch):
    monkeypatch.delenv("PERSON4_ENCRYPTOR_KEY", raising=False)
    response = client.post(
        "/runs",
        json={"platform": "linux", "tools": [{"id": "file_encryptor", "params": {"key": "env:PERSON4_ENCRYPTOR_KEY"}}]},
    )
    assert response.status_code == 400
    assert "PERSON4_ENCRYPTOR_KEY" in response.json()["detail"]
