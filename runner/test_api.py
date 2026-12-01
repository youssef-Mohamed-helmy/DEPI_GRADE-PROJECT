import os
import time
from pathlib import Path

os.environ["RUNNER_TOOLS_DIR"] = str(Path(__file__).parent / "fixtures" / "tools")

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def start(params=None, tool="dummy_echo", platform="linux"):
    body = {"platform": platform, "tools": [{"id": tool, "params": params or {}}]}
    return client.post("/runs", json=body)


def wait_finished(run_id, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        run = client.get(f"/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_health_and_tools():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/tools").json()[0]["id"] == "dummy_echo"


def test_run_completes_with_artifact():
    r = start({"count": 2, "delay": 0.01})
    assert r.status_code == 201
    run_id = r.json()["run_id"]
    assert wait_finished(run_id)["status"] == "done"
    arts = client.get(f"/runs/{run_id}/artifacts").json()
    assert arts[0]["name"] == "dummy.txt"
    dl = client.get(f"/runs/{run_id}/artifacts/dummy_echo/dummy.txt")
    assert dl.text.strip() == "ok"


def test_failing_tool_marks_run_error():
    run_id = start({"count": 1, "delay": 0.01, "fail": True}).json()["run_id"]
    assert wait_finished(run_id)["status"] == "error"


def test_stop_terminates_process():
    run_id = start({"count": 100, "delay": 0.5}).json()["run_id"]
    time.sleep(0.5)
    assert client.post(f"/runs/{run_id}/stop").json()["status"] == "stopped"


def test_websocket_streams_events_until_done():
    run_id = start({"count": 3, "delay": 0.05}).json()["run_id"]
    types = []
    with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
        while True:
            event = ws.receive_json()
            types.append(event["type"])
            if event["type"] == "done":
                break
    assert "log" in types and "artifact" in types


def test_rejects_bad_requests():
    assert start(platform="windows", tool="nope").status_code == 400
    assert start({"output": "../../evil.txt"}).status_code == 400  # escapes run folder
    assert start({"output": "C:/Windows/evil.txt"}).status_code == 400  # absolute path
    assert start({"bogus": 1}).status_code == 400  # unknown param
    assert client.get("/runs/r_999").status_code == 404