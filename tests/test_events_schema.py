import pytest

from tests.fake_events import REQUIRED_FIELDS, make_event, scripted_run_events


def test_event_has_exact_fields():
    event = make_event(run_id="r_1", tool_id="file_encryptor", type="log", message="hello", ts=1)
    assert set(event) == REQUIRED_FIELDS
    assert isinstance(event["ts"], int)


def test_done_must_have_null_tool_id():
    with pytest.raises(ValueError):
        make_event(run_id="r_1", tool_id="file_encryptor", type="done", message="done")


def test_tool_event_must_have_tool_id():
    with pytest.raises(ValueError):
        make_event(run_id="r_1", tool_id=None, type="log", message="log")


def test_artifact_event_requires_safe_relative_path():
    with pytest.raises(ValueError):
        make_event(run_id="r_1", tool_id="file_encryptor", type="artifact", message="../secret.txt")


def test_scripted_stream_shape_and_order():
    events = scripted_run_events("r_x", ["file_encryptor"])
    assert [event["type"] for event in events] == ["status", "log", "artifact", "status", "done"]
    assert events[2]["message"] == "output.json"
    assert events[-1]["tool_id"] is None
