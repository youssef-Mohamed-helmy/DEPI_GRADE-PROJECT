"""End-to-end checks against the Runner process started by the CI workflow."""

from __future__ import annotations

import json
import os
import socket
import sys
import time

import httpx
import pytest

BASE = os.environ.get("RUNNER_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
IS_CI = os.environ.get("CI", "").lower() == "true" or os.environ.get("GITHUB_ACTIONS", "").lower() == "true"


def _runner_available() -> bool:
    try:
        return httpx.get(f"{BASE}/health", timeout=1.0).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _runner_available() and not IS_CI, reason="Runner not running locally"),
]


def _wait_for_run(client: httpx.Client, run_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"{BASE}/runs/{run_id}", timeout=5.0)
        response.raise_for_status()
        run = response.json()
        if run["status"] != "running":
            return run
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} did not finish within {timeout} seconds")


def test_tools_endpoint_returns_all_project_manifests():
    response = httpx.get(f"{BASE}/tools", timeout=5.0)
    response.raise_for_status()
    manifests = response.json()
    assert len(manifests) >= 12
    assert {manifest["id"] for manifest in manifests} >= {
        "file_encryptor", "python_listener", "device_info_collector", "zip_packager",
        "apk_info", "android_device_info", "apk_permission_analyzer", "logcat_collector",
        "sysinfo_windows", "process_lister", "persistence_checker", "network_conn_checker",
    }


def test_history_endpoint_shape_and_redaction():
    response = httpx.get(f"{BASE}/runs", timeout=5.0)
    response.raise_for_status()
    body = response.json()
    assert isinstance(body.get("runs"), list)
    for run in body["runs"]:
        assert {"run_id", "platform", "status", "created_at", "tools"} == set(run)
        assert all("params" not in tool for tool in run["tools"])


def test_real_tool_run_streams_events_and_downloads_artifact():
    platform = "windows" if sys.platform == "win32" else "linux"
    payload = {
        "platform": platform,
        "tools": [{"id": "device_info_collector", "params": {"output_format": "json", "output": "qa/device_info.json"}}],
    }
    response = httpx.post(f"{BASE}/runs", json=payload, timeout=5.0)
    assert response.status_code == 201, response.text
    run_id = response.json()["run_id"]

    from websockets.sync.client import connect

    ws_url = BASE.replace("https://", "wss://").replace("http://", "ws://") + f"/ws/runs/{run_id}"
    events = []
    with connect(ws_url, open_timeout=10, close_timeout=10) as websocket:
        while True:
            event = json.loads(websocket.recv())
            events.append(event)
            if event["type"] == "done":
                break

    event_types = {event["type"] for event in events}
    assert {"log", "status", "artifact", "done"} <= event_types
    assert events[-1]["tool_id"] is None
    assert all(set(event) == {"ts", "run_id", "tool_id", "type", "level", "message"} for event in events)

    with httpx.Client() as client:
        run = _wait_for_run(client, run_id)
    assert run["status"] == "done"
    artifacts_response = httpx.get(f"{BASE}/runs/{run_id}/artifacts", timeout=5.0)
    artifacts_response.raise_for_status()
    artifacts = artifacts_response.json()
    artifact = next(item for item in artifacts if item["name"] == "qa/device_info.json")
    download = httpx.get(
        f"{BASE}/runs/{run_id}/artifacts/{artifact['tool_id']}/{artifact['name']}",
        timeout=5.0,
    )
    download.raise_for_status()
    data = download.json()
    assert data["collected_at"]

    history = httpx.get(f"{BASE}/runs", timeout=5.0).json()["runs"]
    entry = next(item for item in history if item["run_id"] == run_id)
    assert entry["status"] == "done"
    assert "params" not in entry["tools"][0]


def test_failing_tool_emits_error_and_done_events():
    payload = {
        "platform": "android",
        "tools": [{"id": "apk_permission_analyzer", "params": {"apk": "corrupt.apk"}}],
    }
    response = httpx.post(f"{BASE}/runs", json=payload, timeout=5.0)
    assert response.status_code == 201, response.text
    run_id = response.json()["run_id"]

    from websockets.sync.client import connect

    ws_url = BASE.replace("https://", "wss://").replace("http://", "ws://") + f"/ws/runs/{run_id}"
    events = []
    with connect(ws_url, open_timeout=10, close_timeout=10) as websocket:
        while True:
            event = json.loads(websocket.recv())
            events.append(event)
            if event["type"] == "done":
                break
    assert any(event["type"] == "error" for event in events)
    assert events[-1]["type"] == "done"
    assert events[-1]["message"] == "error"
    with httpx.Client() as client:
        assert _wait_for_run(client, run_id)["status"] == "error"


def test_stop_endpoint_stops_local_listener():
    host_platform = "windows" if sys.platform == "win32" else "linux"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    response = httpx.post(
        f"{BASE}/runs",
        json={"platform": host_platform, "tools": [{"id": "python_listener", "params": {"port": port, "protocol": "tcp", "duration": 30}}]},
        timeout=5.0,
    )
    assert response.status_code == 201, response.text
    run_id = response.json()["run_id"]

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        state = httpx.get(f"{BASE}/runs/{run_id}", timeout=5.0).json()
        if state["tools"][0]["status"] == "running":
            break
        time.sleep(0.1)
    else:
        raise AssertionError("python_listener did not enter running state")

    stop = httpx.post(f"{BASE}/runs/{run_id}/stop", timeout=10.0)
    stop.raise_for_status()
    assert stop.json()["status"] == "stopped"
