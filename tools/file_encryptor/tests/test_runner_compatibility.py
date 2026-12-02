from __future__ import annotations

import itertools
import json
import socket
import sys
import time
import uuid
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


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_all_person4_tools_run_and_publish_artifacts_through_current_runner(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PERSON4_ENCRYPTOR_KEY", "runner-integration-passphrase-2026")
    unique = uuid.uuid4().hex[:10]
    encrypt_dir = ROOT / "sandbox" / "test_data" / f"p4-encrypt-{unique}"
    zip_dir = ROOT / "sandbox" / "test_data" / f"p4-zip-{unique}"
    encrypt_dir.mkdir(parents=True)
    zip_dir.mkdir(parents=True)
    (encrypt_dir / "sample.txt").write_text("synthetic test file", encoding="utf-8")
    (zip_dir / "bundle.txt").write_text("synthetic bundle", encoding="utf-8")

    tool_ids = ["file_encryptor", "python_listener", "device_info_collector", "zip_packager"]
    manifests = {tool_id: _manifest(tool_id) for tool_id in tool_ids}
    requests = [
        SimpleNamespace(id="file_encryptor", params={
            "target_dir": f"test_data/{encrypt_dir.name}",
            "key": "env:PERSON4_ENCRYPTOR_KEY",
            "ext": ".enc",
        }),
        SimpleNamespace(id="python_listener", params={
            "port": _free_udp_port(), "protocol": "udp", "duration": 0.4,
        }),
        SimpleNamespace(id="device_info_collector", params={
            "output_format": "json",
        }),
        SimpleNamespace(id="zip_packager", params={
            "source_dir": f"test_data/{zip_dir.name}",
            "output_name": f"p4-bundle-{unique}.zip",
        }),
    ]

    manager = ProcessManager(ROOT / "tools")
    manager._counter = itertools.count(int(time.time() * 1000) % 1_000_000_000)
    run = manager.start_run("linux", requests, manifests)
    assert run.finished.wait(timeout=20), "Person 4 tools did not finish through Runner ProcessManager"

    try:
        assert run.status == "done", run.to_dict()
        artifact_pairs = set(run.files)
        assert any(tid == "file_encryptor" and name.endswith("sample.txt.enc") for tid, name in artifact_pairs)
        assert ("python_listener", "connection_log.json") in artifact_pairs
        assert ("device_info_collector", "device_info.json") in artifact_pairs
        assert any(tid == "zip_packager" and name.endswith(".zip") for tid, name in artifact_pairs)
        assert (encrypt_dir / "sample.txt").read_text(encoding="utf-8") == "synthetic test file"
    finally:
        import shutil
        shutil.rmtree(RUNS_DIR / run.run_id, ignore_errors=True)
        shutil.rmtree(encrypt_dir, ignore_errors=True)
        shutil.rmtree(zip_dir, ignore_errors=True)
