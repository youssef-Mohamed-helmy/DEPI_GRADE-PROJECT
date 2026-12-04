import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RUNNER_DIR = Path(__file__).resolve().parent.parent
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

import main as runner_main

GOOD = {
    "id": "good", "name": "Good", "platforms": ["linux"], "entrypoint": "main.py",
    "runtime": "python3", "params": [], "outputs": ["log_stream", "files"],
}


def _manifest(tools_dir: Path, folder: str, *, text=None, raw=None) -> None:
    tool_dir = tools_dir / folder
    tool_dir.mkdir()
    path = tool_dir / "tool.manifest.json"
    if raw is not None:
        path.write_bytes(raw)
    else:
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(runner_main, "TOOLS_DIR", tmp_path)
    return TestClient(runner_main.app, raise_server_exceptions=False)


def test_one_broken_manifest_never_breaks_tools_or_runs(client, tmp_path: Path):
    _manifest(tmp_path, "good", text=json.dumps(GOOD))
    _manifest(tmp_path, "utf16", raw=json.dumps({**GOOD, "id": "utf16"}).encode("utf-16"))
    _manifest(tmp_path, "mismatch", text=json.dumps({**GOOD, "id": "other_name"}))
    _manifest(tmp_path, "noid", text=json.dumps({k: v for k, v in GOOD.items() if k != "id"}))
    _manifest(tmp_path, "notdict", text="[1, 2, 3]")
    _manifest(tmp_path, "badparam", text=json.dumps({**GOOD, "id": "badparam", "params": [{"type": "string"}]}))
    _manifest(tmp_path, "_template", text=json.dumps({**GOOD, "id": "_template"}))

    tools = client.get("/tools")
    assert tools.status_code == 200
    assert [t["id"] for t in tools.json()] == ["good"]
    body = {"platform": "linux", "tools": [{"id": "good"}]}
    assert client.post("/runs", json=body).status_code == 201


def test_manifest_with_utf8_bom_is_accepted(client, tmp_path: Path):
    _manifest(tmp_path, "bom", raw=b"\xef\xbb\xbf" + json.dumps({**GOOD, "id": "bom"}).encode())
    assert [t["id"] for t in client.get("/tools").json()] == ["bom"]


def test_lifespan_cleans_orphans_on_start_and_shuts_down(monkeypatch: pytest.MonkeyPatch):
    class Spy:
        def __init__(self):
            self.calls = []

        def cleanup_orphans(self):
            self.calls.append("cleanup_orphans")

        def shutdown(self):
            self.calls.append("shutdown")

    spy = Spy()
    monkeypatch.setattr(runner_main, "manager", spy)
    with TestClient(runner_main.app):
        assert spy.calls == ["cleanup_orphans"]
    assert spy.calls == ["cleanup_orphans", "shutdown"]