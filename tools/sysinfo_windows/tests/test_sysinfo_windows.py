from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

TOOL_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = TOOL_DIR.parents[1]


def _load_main():
    spec = importlib.util.spec_from_file_location("sysinfo_windows_main", TOOL_DIR / "main.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_matches_contract():
    manifest = json.loads((TOOL_DIR / "tool.manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "sysinfo_windows"
    assert manifest["platforms"] == ["windows"]
    assert manifest["entrypoint"] == "main.py"
    assert manifest["runtime"] == "python3"
    assert manifest["outputs"] == ["log_stream", "files"]
    assert manifest["params"] == [
        {"key": "output", "type": "path", "required": False, "default": "sysinfo.json"}
    ]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_sysinfo_windows_good_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "sysinfo_windows"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    code = mod.main(["--output", "sysinfo.json"])
    assert code == 0

    out_file = run_out / "sysinfo.json"
    assert out_file.is_file()
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    for key in ("os", "cpu", "memory", "disks", "bios", "network_adapters", "logged_in_users", "partial_errors"):
        assert key in payload
    assert payload["os"]["hostname"]
    assert payload["cpu"]["logical_cores"] >= 1
    assert payload["memory"]["total_bytes"] > 0


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_sysinfo_windows_partial_error_does_not_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "sysinfo_windows"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    def _fail_ps(*_args, **_kwargs):
        raise OSError("CIM unavailable")

    monkeypatch.setattr(mod, "_run_powershell_json", _fail_ps)
    code = mod.main(["--output", "partial.json"])
    assert code == 0
    payload = json.loads((run_out / "partial.json").read_text(encoding="utf-8"))
    assert any("CIM unavailable" in err for err in payload["partial_errors"])


def test_sysinfo_windows_rejects_non_windows(monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    monkeypatch.setattr(mod.os, "name", "posix")
    assert mod.main([]) == 1


def test_sysinfo_windows_rejects_bad_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "sysinfo_windows"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    with pytest.raises(mod.ToolError):
        mod.resolve_output_path("../escape.json")
    with pytest.raises(mod.ToolError):
        mod.resolve_output_path("sub/../../escape.json")
    if os.name == "nt":
        with pytest.raises(mod.ToolError):
            mod.resolve_output_path("..\\escape.json")
    with pytest.raises(mod.ToolError):
        mod.resolve_output_path(str(tmp_path / "outside.json"))
