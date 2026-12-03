import pytest

from tests.fake_events import make_event, scripted_run_events

REQUIRED_FIELDS = {"ts", "run_id", "tool_id", "type", "level", "message"}

def test_event_has_exact_fields():
    ev = make_event(run_id="r_1", tool_id="file_encryptor", type="log", message="hello")
    assert set(ev.keys()) == REQUIRED_FIELDS

def test_done_must_have_null_tool_id():
    with pytest.raises(ValueError):
        make_event(run_id="r_1", tool_id="file_encryptor", type="done", message="done")

def test_scripted_stream_shape():
    events = scripted_run_events("r_x", ["file_encryptor"])
    assert events[-1]["type"] == "done"
    assert events[-1]["tool_id"] is None