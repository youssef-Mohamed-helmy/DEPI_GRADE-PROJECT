from pathlib import Path

import pytest

from tools.apk_info.main import resolve_sandbox_apk


def test_rejects_corrupt_apk_inside_project_test_data():
    corrupt = Path(__file__).resolve().parents[3] / "sandbox" / "test_data" / "corrupt.apk"
    with pytest.raises(ValueError, match="Invalid or corrupt APK"):
        resolve_sandbox_apk(str(corrupt))


def test_rejects_apk_outside_test_data(tmp_path):
    outside = tmp_path / "outside.apk"
    outside.write_bytes(b"not-an-apk")
    with pytest.raises(ValueError, match="inside sandbox/test_data"):
        resolve_sandbox_apk(str(outside))
