"""Focused tests for remote Agent routing and event ownership."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from cloud_manager import CloudManager
from process_manager import ProcessManager


class FakeWebSocket:
    def __init__(self):
        self.messages: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.messages.append(payload)


def test_cloud_manager_routes_only_to_agent_with_all_requested_tools(tmp_path: Path):
    manager = ProcessManager(tmp_path)
    cloud = CloudManager(manager)
    socket = FakeWebSocket()
    cloud.register_agent("agent-win-01", "DESKTOP", ["windows"], ["sysinfo_windows", "process_lister"], socket)

    async def execute():
        return await cloud.start_run(
            "windows",
            [SimpleNamespace(id="sysinfo_windows", params={}), SimpleNamespace(id="process_lister", params={})],
            {"sysinfo_windows": {"id": "sysinfo_windows", "params": []}, "process_lister": {"id": "process_lister", "params": []}},
        )

    run = asyncio.run(execute())
    assert cloud.owns_run("agent-win-01", run.run_id) is True
    assert cloud.owns_run("other-agent", run.run_id) is False
    assert socket.messages[0]["type"] == "start_run"
    assert socket.messages[0]["run_id"] == run.run_id
    assert [item["id"] for item in socket.messages[0]["tools"]] == ["sysinfo_windows", "process_lister"]


def test_cloud_manager_refuses_unavailable_agent(tmp_path: Path):
    cloud = CloudManager(ProcessManager(tmp_path))

    async def execute():
        return await cloud.start_run(
            "windows", [SimpleNamespace(id="sysinfo_windows", params={})],
            {"sysinfo_windows": {"id": "sysinfo_windows", "params": []}},
        )

    try:
        asyncio.run(execute())
    except RuntimeError as exc:
        assert "No connected Agent" in str(exc)
    else:
        raise AssertionError("expected missing Agent to be rejected")


def test_cloud_manager_rejects_events_from_non_owner(tmp_path: Path):
    manager = ProcessManager(tmp_path)
    cloud = CloudManager(manager)
    owner_socket = FakeWebSocket()
    cloud.register_agent("agent-owner", "DESKTOP", ["windows"], ["sysinfo_windows"], owner_socket)
    run = asyncio.run(cloud.start_run(
        "windows", [SimpleNamespace(id="sysinfo_windows", params={})],
        {"sysinfo_windows": {"id": "sysinfo_windows", "params": []}},
    ))

    cloud.receive_event("agent-attacker", {
        "run_id": run.run_id,
        "tool_id": "sysinfo_windows",
        "type": "log",
        "level": "info",
        "message": "forged event",
    })
    assert all(event["message"] != "forged event" for event in run.events)

    cloud.complete_run("agent-attacker", {"run_id": run.run_id, "status": "done", "tools": []})
    assert run.finished.is_set() is False

    cloud.receive_event("agent-owner", {
        "run_id": run.run_id,
        "tool_id": "sysinfo_windows",
        "type": "log",
        "level": "info",
        "message": "legitimate event",
    })
    assert any(event["message"] == "legitimate event" for event in run.events)

    cloud.complete_run("agent-owner", {
        "run_id": run.run_id,
        "status": "done",
        "tools": [{"id": "sysinfo_windows", "status": "done", "exit_code": 0}],
    })
    assert run.finished.is_set() is True
    assert run.status == "done"
    assert cloud.owns_run("agent-owner", run.run_id) is False


def test_cloud_manager_marks_active_run_failed_after_agent_disconnect(tmp_path: Path):
    manager = ProcessManager(tmp_path)
    cloud = CloudManager(manager)
    socket = FakeWebSocket()
    cloud.register_agent("agent-win-02", "DESKTOP", ["windows"], ["sysinfo_windows"], socket)
    run = asyncio.run(cloud.start_run(
        "windows", [SimpleNamespace(id="sysinfo_windows", params={})],
        {"sysinfo_windows": {"id": "sysinfo_windows", "params": []}},
    ))

    cloud.unregister_agent("agent-win-02", socket)
    assert run.finished.is_set() is True
    assert run.status == "error"
    assert run.events[-1]["type"] == "done"
