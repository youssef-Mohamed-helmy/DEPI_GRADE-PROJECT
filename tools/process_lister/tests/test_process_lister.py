from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import psutil
import pytest

TOOL_DIR = Path(__file__).resolve().parents[1]


def _load_main():
    spec = importlib.util.spec_from_file_location("process_lister_main", TOOL_DIR / "main.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_matches_contract():
    manifest = json.loads((TOOL_DIR / "tool.manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "process_lister"
    assert manifest["platforms"] == ["windows"]
    assert manifest["entrypoint"] == "main.py"
    assert manifest["runtime"] == "python3"
    assert manifest["outputs"] == ["log_stream", "files"]
    assert manifest["params"] == [
        {"key": "hash", "type": "bool", "required": False, "default": False},
        {"key": "output", "type": "path", "required": False, "default": "processes.json"},
    ]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_process_lister_without_and_with_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "process_lister"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    assert mod.main(["--output", "no_hash.json"]) == 0
    no_hash = json.loads((run_out / "no_hash.json").read_text(encoding="utf-8"))
    assert no_hash["hash_enabled"] is False
    assert no_hash["total_processes"] > 0
    assert all(p["sha256"] is None for p in no_hash["processes"])

    assert mod.main(["--hash", "--output", "with_hash.json"]) == 0
    with_hash = json.loads((run_out / "with_hash.json").read_text(encoding="utf-8"))
    assert with_hash["hash_enabled"] is True
    assert with_hash["hashed_count"] >= 1


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_process_lister_handles_access_denied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "process_lister"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    class FakeProc:
        pid = 9999

        def name(self):
            return "restricted.exe"

        def exe(self):
            raise psutil.AccessDenied(9999)

        def cmdline(self):
            raise psutil.AccessDenied(9999)

        def username(self):
            raise psutil.AccessDenied(9999)

        def status(self):
            return "running"

    monkeypatch.setattr(mod.psutil, "process_iter", lambda: [FakeProc()])
    assert mod.main(["--hash", "--output", "denied.json"]) == 0
    payload = json.loads((run_out / "denied.json").read_text(encoding="utf-8"))
    assert payload["total_processes"] == 1
    assert payload["access_denied_count"] == 1
    assert len(payload["partial_errors"]) == 3


def test_process_lister_rejects_non_windows(monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    monkeypatch.setattr(mod.os, "name", "posix")
    assert mod.main([]) == 1


def test_process_lister_rejects_bad_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "process_lister"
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
