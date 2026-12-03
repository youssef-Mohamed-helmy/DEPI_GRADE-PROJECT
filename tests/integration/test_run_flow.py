import os

import httpx
import pytest

BASE = os.environ.get("RUNNER_BASE_URL", "http://127.0.0.1:8000")
IS_CI = os.environ.get("CI") == "true" or os.environ.get("GITHUB_ACTIONS") == "true"

def _runner_available():
    try:
        return httpx.get(f"{BASE}/health", timeout=1.0).status_code == 200
    except Exception:  # noqa: BLE001
        return False

# في الـ CI، الاختبارات يجب أن تعمل (لن يتم تخطيها حتى لو فشل الاتصال مبدئياً، لتظهر الأخطاء)
# محلياً، إذا لم يكن الـ Runner يعمل، سيتم التخطي.
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _runner_available() and not IS_CI, reason="Runner not running locally"),
]

def test_tools_endpoint_returns_manifests():
    r = httpx.get(f"{BASE}/tools", timeout=5.0)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list) and data

def test_history_endpoint_shape():
    r = httpx.get(f"{BASE}/runs", timeout=5.0)
    assert r.status_code == 200
    body = r.json()
    assert "runs" in body and isinstance(body["runs"], list)
    for run in body["runs"]:
        assert {"run_id", "platform", "status", "created_at", "tools"} <= set(run)
        assert "params" not in run