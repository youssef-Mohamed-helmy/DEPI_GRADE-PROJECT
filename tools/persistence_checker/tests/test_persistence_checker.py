from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

TOOL_DIR = Path(__file__).resolve().parents[1]


def _load_main():
    spec = importlib.util.spec_from_file_location("persistence_checker_main", TOOL_DIR / "main.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_matches_contract():
    manifest = json.loads((TOOL_DIR / "tool.manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "persistence_checker"
    assert manifest["platforms"] == ["windows"]
    assert manifest["entrypoint"] == "main.py"
    assert manifest["runtime"] == "python3"
    assert manifest["outputs"] == ["log_stream", "files"]
    assert manifest["params"] == [
        {"key": "sections", "type": "string", "required": False, "default": "registry,tasks,startup"},
        {"key": "output", "type": "path", "required": False, "default": "persistence.json"},
    ]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_persistence_checker_good_run_subset_and_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "persistence_checker"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    assert mod.main(["--sections", "registry,startup,registry", "--output", "subset.json"]) == 0
    subset = json.loads((run_out / "subset.json").read_text(encoding="utf-8"))
    assert subset["sections_checked"] == ["registry", "startup"]
    assert isinstance(subset["registry"], list)
    assert isinstance(subset["startup"], list)
    assert subset["tasks"] == []

    assert mod.main(["--output", "persistence.json"]) == 0
    full = json.loads((run_out / "persistence.json").read_text(encoding="utf-8"))
    assert full["sections_checked"] == ["registry", "tasks", "startup"]
    assert isinstance(full["tasks"], list)


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows host")
def test_persistence_checker_records_partial_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "persistence_checker"
    monkeypatch.setattr(mod, "ARTIFACTS_ROOT", artifacts_root)
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(run_out))

    def _deny_tasks(partial_errors: list[str]):
        partial_errors.append("tasks_schtasks: Access is denied")
        return []

    monkeypatch.setattr(mod, "inspect_scheduled_tasks", _deny_tasks)
    assert mod.main(["--sections", "tasks", "--output", "tasks_denied.json"]) == 0
    payload = json.loads((run_out / "tasks_denied.json").read_text(encoding="utf-8"))
    assert payload["partial_errors"] == ["tasks_schtasks: Access is denied"]


def test_persistence_checker_rejects_non_windows(monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    monkeypatch.setattr(mod.os, "name", "posix")
    assert mod.main([]) == 1


def test_persistence_checker_rejects_invalid_sections():
    mod = _load_main()
    assert mod.parse_sections("registry,startup,registry") == ["registry", "startup"]
    with pytest.raises(mod.ToolError):
        mod.parse_sections("registry,unknown")
    with pytest.raises(mod.ToolError):
        mod.parse_sections(" , ")


def test_persistence_checker_rejects_bad_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mod = _load_main()
    artifacts_root = tmp_path / "artifacts"
    run_out = artifacts_root / "persistence_checker"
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
