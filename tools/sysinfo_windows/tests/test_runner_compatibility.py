from __future__ import annotations

import itertools
import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUNNER_DIR = ROOT / "runner"
sys.path.insert(0, str(RUNNER_DIR))

from process_manager import ProcessManager

from sandbox import RUNS_DIR


def _manifest(tool_id: str) -> dict:
    return json.loads((ROOT / "tools" / tool_id / "tool.manifest.json").read_text(encoding="utf-8"))


@pytest.mark.skipif(os.name != "nt", reason="Person 6 tools require Windows")
def test_all_person6_windows_tools_run_through_runner_process_manager():
    tool_ids = [
        "sysinfo_windows",
        "process_lister",
        "persistence_checker",
        "network_conn_checker",
    ]
    manifests = {tool_id: _manifest(tool_id) for tool_id in tool_ids}
    requests = [
        SimpleNamespace(id="sysinfo_windows", params={}),
        SimpleNamespace(id="process_lister", params={"hash": True}),
        SimpleNamespace(id="persistence_checker", params={"sections": "registry,startup"}),
        SimpleNamespace(id="network_conn_checker", params={"protocol": "tcp"}),
    ]

    manager = ProcessManager(ROOT / "tools")
    manager._counter = itertools.count(int(time.time() * 1000) % 1_000_000_000)
    run = manager.start_run("windows", requests, manifests)
    assert run.finished.wait(timeout=45), "Person 6 tools did not finish through Runner ProcessManager"

    try:
        assert run.status == "done", run.to_dict()
        expected = {
            ("sysinfo_windows", "sysinfo.json"),
            ("process_lister", "processes.json"),
            ("persistence_checker", "persistence.json"),
            ("network_conn_checker", "connections.json"),
        }
        assert expected.issubset(set(run.files))
        for key in expected:
            data = json.loads(run.files[key].read_text(encoding="utf-8"))
            assert "collected_at" in data

        event_types = {ev["type"] for ev in run.events}
        assert {"status", "log", "artifact", "done"}.issubset(event_types)
    finally:
        shutil.rmtree(RUNS_DIR / run.run_id, ignore_errors=True)
