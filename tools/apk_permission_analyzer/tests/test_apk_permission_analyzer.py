import pytest

from tools.apk_permission_analyzer.main import resolve_apk


def test_rejects_corrupt_apk_and_never_attempts_execution():
    from pathlib import Path

    corrupt = Path(__file__).resolve().parents[3] / "sandbox" / "test_data" / "corrupt.apk"
    with pytest.raises(ValueError, match="Invalid or corrupt APK"):
        resolve_apk(str(corrupt))
