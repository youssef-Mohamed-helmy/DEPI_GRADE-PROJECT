from __future__ import annotations

import importlib.util
import json
import socket
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def load_tool(tool_id: str):
    path = ROOT / "tools" / tool_id / "main.py"
    spec = importlib.util.spec_from_file_location(f"person4_{tool_id}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_file_encryptor_contract_and_original_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tool = load_tool("file_encryptor")
    sandbox = tmp_path / "sandbox" / "test_data"
    target = sandbox / "case1"
    target.mkdir(parents=True)
    original = target / "sample.txt"
    original.write_bytes(b"synthetic sample only\x00payload")
    artifacts = tmp_path / "artifacts"
    monkeypatch.setenv("ORCHESTRATOR_ARTIFACTS_DIR", str(artifacts / "runs" / "r1" / "file_encryptor"))
    outputs = tool.encrypt_directory(target, b"long-test-passphrase", ".enc", artifacts)
    assert len(outputs) == 1
    assert outputs[0].name == "sample.txt.enc"
    assert tool.decrypt_bytes(outputs[0].read_bytes(), b"long-test-passphrase") == original.read_bytes()
    assert original.read_bytes() == b"synthetic sample only\x00payload"
    assert (target / "NOTE.txt").is_file()


def test_file_encryptor_accepts_runner_absolute_path_but_rejects_escape(tmp_path: Path):
    tool = load_tool("file_encryptor")
    sandbox = tmp_path / "sandbox" / "test_data"
    target = sandbox / "case1"
    target.mkdir(parents=True)
    assert tool.resolve_test_dir(target, sandbox) == target.resolve()
    with pytest.raises(tool.EncryptorError):
        tool.resolve_test_dir("../outside", sandbox)
    with pytest.raises(tool.EncryptorError):
        tool.resolve_test_dir(tmp_path / "outside", sandbox)


def test_file_encryptor_rejects_bad_key_and_tampering():
    tool = load_tool("file_encryptor")
    with pytest.raises(tool.EncryptorError, match="12 characters"):
        tool.resolve_passphrase("short")
    blob = bytearray(tool.encrypt_bytes(b"test", b"long-test-passphrase"))
    blob[-1] ^= 0x01
    with pytest.raises(tool.EncryptorError, match="Wrong passphrase"):
        tool.decrypt_bytes(bytes(blob), b"long-test-passphrase")


def test_listener_udp_writes_connection_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tool = load_tool("python_listener")
    artifacts = tmp_path / "artifacts"
    monkeypatch.delenv("ORCHESTRATOR_ARTIFACTS_DIR", raising=False)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    result: dict[str, object] = {}

    def run_listener() -> None:
        result["path"] = tool.listen(port, "udp", 0.8, artifacts)

    thread = threading.Thread(target=run_listener, daemon=True)
    thread.start()
    time.sleep(0.15)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.sendto(b"local test datagram", ("127.0.0.1", port))
    thread.join(timeout=3)
    assert not thread.is_alive()
    payload = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
    assert payload["bind_address"] == "127.0.0.1"
    assert payload["protocol"] == "udp"
    assert payload["events"]
    assert payload["events"][0]["source_ip"] == "127.0.0.1"
    assert "source_port" in payload["events"][0]


def test_listener_tcp_records_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tool = load_tool("python_listener")
    artifacts = tmp_path / "artifacts"
    monkeypatch.delenv("ORCHESTRATOR_ARTIFACTS_DIR", raising=False)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    result: dict[str, object] = {}

    def run_listener() -> None:
        result["path"] = tool.listen(port, "tcp", 0.8, artifacts)

    thread = threading.Thread(target=run_listener, daemon=True)
    thread.start()
    time.sleep(0.15)
    with socket.create_connection(("127.0.0.1", port), timeout=1):
        pass
    thread.join(timeout=3)
    assert not thread.is_alive()
    payload = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
    assert payload["protocol"] == "tcp"
    assert payload["events"]
    assert payload["events"][0]["source_ip"] == "127.0.0.1"


def test_listener_validates_protocol_port_duration():
    tool = load_tool("python_listener")
    with pytest.raises(tool.ListenerError):
        tool.validate_options(80, "tcp", 1)
    with pytest.raises(tool.ListenerError):
        tool.validate_options(4444, "icmp", 1)
    with pytest.raises(tool.ListenerError):
        tool.validate_options(4444, "udp", 99999)


def test_device_collector_has_required_fields_and_writes_json_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tool = load_tool("device_info_collector")
    monkeypatch.setattr(tool, "ARTIFACTS_ROOT", tmp_path / "artifacts")
    monkeypatch.delenv("ORCHESTRATOR_ARTIFACTS_DIR", raising=False)
    data = tool.collect_info()
    expected = {
        "platform", "os_version", "hostname", "current_user", "cpu_model",
        "ram_total_bytes", "disks", "network_interfaces", "uptime_seconds",
    }
    assert expected <= data.keys()
    assert data["ram_total_bytes"] > 0
    json_path = tool.resolve_output_path("device_info.json", "json", tmp_path / "artifacts")
    tool.write_output(data, json_path, "json")
    assert json.loads(json_path.read_text(encoding="utf-8"))["hostname"] == data["hostname"]
    csv_path = tool.resolve_output_path("device_info.csv", "csv", tmp_path / "artifacts")
    tool.write_output(data, csv_path, "csv")
    assert csv_path.read_text(encoding="utf-8").startswith("field,value")
    with pytest.raises(tool.CollectorError):
        tool.resolve_output_path("../../outside.json", "json", tmp_path / "artifacts")


def test_zip_packager_bundles_directory_and_manifest(tmp_path: Path):
    tool = load_tool("zip_packager")
    sandbox = tmp_path / "sandbox" / "test_data"
    source = sandbox / "bundle"
    (source / "nested").mkdir(parents=True)
    (source / "one.txt").write_text("one", encoding="utf-8")
    (source / "nested" / "two.txt").write_text("two", encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    resolved = tool.resolve_source_dir("bundle", sandbox)
    output = tool.package_directory(resolved, "person4-demo", artifacts)
    assert output.name == "person4-demo.zip"
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == {"one.txt", "nested/two.txt", "package_manifest.json"}
        manifest = json.loads(archive.read("package_manifest.json"))
        assert len(manifest["files"]) == 2


def test_zip_packager_rejects_escape_and_secret_file(tmp_path: Path):
    tool = load_tool("zip_packager")
    sandbox = tmp_path / "sandbox" / "test_data"
    source = sandbox / "bundle"
    source.mkdir(parents=True)
    with pytest.raises(tool.PackagerError):
        tool.resolve_source_dir("../outside", sandbox)
    (source / "private.pem").write_text("not a real key", encoding="utf-8")
    with pytest.raises(tool.PackagerError, match="secret"):
        tool.package_directory(source, "unsafe", tmp_path / "artifacts")


def test_manifests_match_person4_plan_and_runner_discovers_tools():
    expected = {
        "file_encryptor": {"target_dir", "key", "ext"},
        "python_listener": {"port", "protocol", "duration"},
        "device_info_collector": {"output_format", "output"},
        "zip_packager": {"source_dir", "output_name"},
    }
    for tool_id, keys in expected.items():
        manifest = json.loads((ROOT / "tools" / tool_id / "tool.manifest.json").read_text(encoding="utf-8"))
        assert manifest["id"] == tool_id
        assert {param["key"] for param in manifest["params"]} == keys
        assert manifest["platforms"] == ["windows", "linux"]
        assert (ROOT / "tools" / tool_id / "main.py").is_file()
        assert (ROOT / "tools" / tool_id / "README.md").is_file()

    runner_file = ROOT / "runner" / "main.py"
    if runner_file.is_file():
        runner_source = runner_file.read_text(encoding="utf-8")
        assert 'TOOLS_DIR.glob("*/tool.manifest.json")' in runner_source
    discovered_manifests = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "tools").glob("*/tool.manifest.json"))
    ]
    discovered_ids = {manifest["id"] for manifest in discovered_manifests}
    assert set(expected) <= discovered_ids
