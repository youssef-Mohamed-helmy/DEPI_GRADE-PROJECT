from __future__ import annotations

import importlib.util
import json
import os
import socket
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

TOOL_DIR = Path(__file__).resolve().parents[1]


def _load_main():
    spec = importlib.util.spec_from_file_location("network_conn_checker_main", TOOL_DIR / "main.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_matches_contract():
    manifest = json.loads((TOOL_DIR / "tool.manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "network_conn_checker"
    assert manifest["platforms"] == ["windows"]
    assert manifest["entrypoint"] == "main.py"
    assert manifest["runtime"] == "python3"
    assert manifest["outputs"] == ["log_stream", "files"]
    assert manifest["params"] == [
        {
            "key": "protocol",
            "type": "string",
            "required": False,
            "default": "all",
            "choices": ["tcp", "udp", "all"],
        },
        {"key": "output", "type": "path", "required": False, "default": "connections.json"},
    ]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_network_conn_checker_good_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "network_conn_checker"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    for proto in ("all", "tcp", "udp"):
        fname = f"conn_{proto}.json"
        assert mod.main(["--protocol", proto, "--output", fname]) == 0
        payload = json.loads((run_out / fname).read_text(encoding="utf-8"))
        assert payload["protocol_filter"] == proto
        assert isinstance(payload["connections"], list)
        if proto in ("tcp", "udp"):
            assert all(c["protocol"] == proto for c in payload["connections"])


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_network_conn_checker_handles_access_denied_pid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "network_conn_checker"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    fake_conn = SimpleNamespace(
        type=socket.SOCK_STREAM,
        family=socket.AF_INET,
        laddr=SimpleNamespace(ip="127.0.0.1", port=8000),
        raddr=(),
        status="LISTEN",
        pid=4321,
    )
    monkeypatch.setattr(mod.psutil, "net_connections", lambda kind="inet": [fake_conn])

    def _deny_proc(_pid: int):
        raise psutil.AccessDenied(4321)

    monkeypatch.setattr(mod.psutil, "Process", _deny_proc)

    assert mod.main(["--protocol", "tcp", "--output", "denied.json"]) == 0
    payload = json.loads((run_out / "denied.json").read_text(encoding="utf-8"))
    assert payload["total_connections"] == 1
    assert payload["connections"][0]["process_name"] is None
    assert any("4321" in err for err in payload["partial_errors"])


def test_network_conn_checker_rejects_non_windows(monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    monkeypatch.setattr(mod.os, "name", "posix")
    assert mod.main([]) == 1


def test_network_conn_checker_rejects_invalid_protocol():
    mod = _load_main()
    with pytest.raises(SystemExit) as exc:
        mod.build_parser().parse_args(["--protocol", "icmp"])
    assert exc.value.code != 0

    with pytest.raises(mod.ToolError):
        mod.collect_connections(protocol="icmp")


def test_network_conn_checker_rejects_bad_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "network_conn_checker"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    with pytest.raises(mod.ToolError):
        mod.resolve_output_path("../bad.json")
    with pytest.raises(mod.ToolError):
        mod.resolve_output_path("sub/../../bad.json")
    if os.name == "nt":
        with pytest.raises(mod.ToolError):
            mod.resolve_output_path("..\\bad.json")
    with pytest.raises(mod.ToolError):
        mod.resolve_output_path(str(tmp_path / "outside.json"))
