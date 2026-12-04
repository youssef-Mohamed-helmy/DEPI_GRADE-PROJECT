import sys

import pytest

from tools.logcat_collector import main as logcat


def test_logcat_rejects_missing_adb(monkeypatch, capsys):
    monkeypatch.setattr(logcat, "find_adb", lambda: None)
    monkeypatch.setattr(sys, "argv", ["logcat_collector", "--lines", "10"])
    with pytest.raises(SystemExit) as exc:
        logcat.main()
    assert exc.value.code == 1
    assert "ADB binary not found" in capsys.readouterr().err


def test_logcat_rejects_non_positive_line_count(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["logcat_collector", "--lines", "0"])
    with pytest.raises(SystemExit) as exc:
        logcat.main()
    assert exc.value.code == 1
    assert "positive integer" in capsys.readouterr().err
