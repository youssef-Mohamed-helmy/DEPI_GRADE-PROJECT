import time
from typing import Any

VALID_TYPES = {"log", "status", "artifact", "done", "error"}
VALID_LEVELS = {"info", "warning", "error"}

def make_event(*, run_id: str, tool_id: str | None, type: str, level: str = "info", message: str, ts: int | None = None) -> dict[str, Any]:
    if type not in VALID_TYPES:
        raise ValueError(f"invalid event type: {type}")
    if level not in VALID_LEVELS:
        raise ValueError(f"invalid event level: {level}")
    if type == "done" and tool_id is not None:
        raise ValueError("done events must have tool_id=None")
    return {
        "ts": int(ts if ts is not None else time.time()),
        "run_id": run_id,
        "tool_id": tool_id,
        "type": type,
        "level": level,
        "message": message,
    }

def scripted_run_events(run_id: str, tool_ids: list[str]) -> list[dict[str, Any]]:
    events = []
    for tid in tool_ids:
        events.append(make_event(run_id=run_id, tool_id=tid, type="status", message="running"))
        events.append(make_event(run_id=run_id, tool_id=tid, type="log", message=f"{tid} starting"))
        # التعديل هنا: شيلنا اسم الأداة من الرسالة عشان الـ Contract
        events.append(make_event(run_id=run_id, tool_id=tid, type="artifact", message="output.json"))
        events.append(make_event(run_id=run_id, tool_id=tid, type="status", message="done"))
    events.append(make_event(run_id=run_id, tool_id=None, type="done", message="done"))
    return events