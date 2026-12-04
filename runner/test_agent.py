"""Capability discovery tests for the trusted ORBIT Agent."""
from __future__ import annotations

import agent


def test_windows_agent_hides_encryptor_until_local_secret_is_configured(monkeypatch):
    manifests = {
        "file_encryptor": {"platforms": ["windows", "linux"]},
        "sysinfo_windows": {"platforms": ["windows"]},
        "apk_info": {"platforms": ["android"]},
        "apk_permission_analyzer": {"platforms": ["android"]},
        "android_device_info": {"platforms": ["android"]},
        "logcat_collector": {"platforms": ["android"]},
    }
    monkeypatch.setattr(agent.os, "name", "nt")
    monkeypatch.setattr(agent, "find_adb_device", lambda: False)
    monkeypatch.delenv("PERSON4_ENCRYPTOR_KEY", raising=False)

    platforms, tools = agent.discover_capabilities(manifests)
    assert "windows" in platforms and "android" in platforms
    assert "sysinfo_windows" in tools
    assert "apk_info" in tools and "apk_permission_analyzer" in tools
    assert "android_device_info" not in tools and "logcat_collector" not in tools
    assert "file_encryptor" not in tools

    monkeypatch.setenv("PERSON4_ENCRYPTOR_KEY", "a-local-test-secret")
    _, tools_with_secret = agent.discover_capabilities(manifests)
    assert "file_encryptor" in tools_with_secret


def test_android_device_tools_are_advertised_only_with_authorized_adb(monkeypatch):
    manifests = {
        "apk_info": {"platforms": ["android"]},
        "apk_permission_analyzer": {"platforms": ["android"]},
        "android_device_info": {"platforms": ["android"]},
        "logcat_collector": {"platforms": ["android"]},
    }
    monkeypatch.setattr(agent.os, "name", "nt")
    monkeypatch.setattr(agent, "find_adb_device", lambda: False)
    _, without_device = agent.discover_capabilities(manifests)
    assert set(without_device) == {"apk_info", "apk_permission_analyzer"}

    monkeypatch.setattr(agent, "find_adb_device", lambda: True)
    _, with_device = agent.discover_capabilities(manifests)
    assert set(with_device) == {
        "apk_info", "apk_permission_analyzer", "android_device_info", "logcat_collector"
    }


def test_adb_discovery_uses_android_sdk_fallback_and_requires_authorized_device(monkeypatch, tmp_path):
    from types import SimpleNamespace

    sdk_root = tmp_path / "android-sdk"
    platform_tools = sdk_root / "platform-tools"
    platform_tools.mkdir(parents=True)
    adb = platform_tools / ("adb.exe" if agent.os.name == "nt" else "adb")
    adb.write_text("test binary placeholder", encoding="utf-8")
    monkeypatch.setenv("ANDROID_HOME", str(sdk_root))
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    monkeypatch.delenv("ADB", raising=False)
    monkeypatch.setattr(agent, "shutil_which", lambda _command: None)
    monkeypatch.setattr(
        agent.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout="List of devices attached\nserial-123\tdevice\n"
        ),
    )
    assert agent.find_adb_device() is True

    monkeypatch.setattr(
        agent.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout="List of devices attached\nserial-123\tunauthorized\n"
        ),
    )
    assert agent.find_adb_device() is False
