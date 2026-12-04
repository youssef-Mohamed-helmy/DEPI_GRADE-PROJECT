from types import SimpleNamespace

import pytest

from tools.android_device_info import main as android_info


def test_verify_device_rejects_empty_device_list(monkeypatch):
    monkeypatch.setattr(android_info.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="List of devices attached\n", stderr=""))
    with pytest.raises(RuntimeError, match="No ADB device"):
        android_info.verify_device("adb")


def test_verify_device_rejects_unauthorized_device(monkeypatch):
    output = "List of devices attached\nABC123 unauthorized\n"
    monkeypatch.setattr(android_info.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=output, stderr=""))
    with pytest.raises(RuntimeError, match="No authorized ADB device"):
        android_info.verify_device("adb")


def test_verify_device_selects_authorized_device(monkeypatch):
    output = "List of devices attached\nABC123 unauthorized\nXYZ789 device\n"
    monkeypatch.setattr(android_info.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=output, stderr=""))
    assert android_info.verify_device("adb") == "XYZ789"


def test_find_adb_returns_none_when_not_installed(monkeypatch):
    monkeypatch.setattr(android_info.shutil, "which", lambda _name: None)
    monkeypatch.delenv("ANDROID_HOME", raising=False)
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    assert android_info.find_adb() is None
