"""Cloud-mode authentication, job routing, and artifact access tests."""
from __future__ import annotations

from pathlib import Path

import main
from fastapi.testclient import TestClient


class FakeWebSocket:
    def __init__(self):
        self.messages: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.messages.append(payload)


def test_cloud_auth_routes_run_and_limits_artifact_upload(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(main, "CLOUD_MODE", True)
    monkeypatch.setenv("ORBIT_ACCESS_PASSWORD", "a-long-test-password")
    monkeypatch.setenv("ORBIT_SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("ORBIT_AGENT_TOKEN", "a" * 48)
    with TestClient(main.app) as startup_client:
        assert startup_client.get("/health").json() == {"status": "ok"}
    client = TestClient(main.app)

    assert client.get("/auth/status").json() == {"auth_required": True}
    assert client.get("/runs").status_code == 401
    assert client.post("/auth/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/auth/login", json={"password": "كلمةمرورغيرصحيحة"}).status_code == 401
    assert main.valid_agent_token("كلمةمرورغيرصحيحة") is False
    login = client.post("/auth/login", json={"password": "a-long-test-password"})
    assert login.status_code == 200
    session_token = login.json()["access_token"]
    user_headers = {"Authorization": f"Bearer {session_token}"}
    assert client.get("/runs", headers=user_headers).status_code == 200

    fake_socket = FakeWebSocket()
    main.cloud.register_agent("test-agent-01", "TEST-HOST", ["linux"], ["dummy_echo"], fake_socket)
    started = client.post(
        "/runs",
        headers=user_headers,
        json={"platform": "linux", "tools": [{"id": "dummy_echo", "params": {}}]},
    )
    assert started.status_code == 201
    run_id = started.json()["run_id"]
    assert fake_socket.messages[-1]["type"] == "start_run"

    artifact_url = f"/agent/runs/{run_id}/artifacts/dummy_echo/result.txt"
    agent_headers = {"Authorization": f"Bearer {'a' * 48}"}
    rejected = client.post(
        artifact_url,
        headers={**agent_headers, "X-ORBIT-Agent-ID": "other-agent"},
        content=b"forged",
    )
    assert rejected.status_code == 403

    stored = client.post(
        artifact_url,
        headers={**agent_headers, "X-ORBIT-Agent-ID": "test-agent-01"},
        content=b"trusted result",
    )
    assert stored.status_code == 200
    assert client.get(f"/runs/{run_id}/artifacts", headers=user_headers).json() == [
        {"tool_id": "dummy_echo", "name": "result.txt", "size": 14}
    ]
    download = client.get(
        f"/runs/{run_id}/artifacts/dummy_echo/result.txt", headers=user_headers
    )
    assert download.status_code == 200
    assert download.content == b"trusted result"

    main.cloud.complete_run("test-agent-01", {
        "run_id": run_id,
        "status": "done",
        "tools": [{"id": "dummy_echo", "status": "done", "exit_code": 0}],
    })
    main.cloud.unregister_agent("test-agent-01", fake_socket)


def test_cloud_mode_requires_strong_secrets_at_startup(monkeypatch):
    monkeypatch.setattr(main, "CLOUD_MODE", True)
    monkeypatch.setenv("ORBIT_ACCESS_PASSWORD", "weak")
    monkeypatch.setenv("ORBIT_SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("ORBIT_AGENT_TOKEN", "a" * 48)
    client = TestClient(main.app)
    # Startup validation runs on context entry, not on plain TestClient requests.
    try:
        with client:
            response = client.get("/health")
            assert response.status_code == 200
    except RuntimeError as exc:
        assert "ORBIT_ACCESS_PASSWORD" in str(exc)
    else:
        raise AssertionError("weak cloud password should be rejected at startup")
