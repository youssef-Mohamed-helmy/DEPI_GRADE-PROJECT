"""Small event factory used to validate the documented WebSocket envelope."""

from __future__ import annotations

import time
from typing import Any

VALID_TYPES = {"log", "status", "artifact", "done", "error"}
VALID_LEVELS = {"info", "warning", "error"}
REQUIRED_FIELDS = {"ts", "run_id", "tool_id", "type", "level", "message"}


def make_event(
    *,
    run_id: str,
    tool_id: str | None,
    type: str,
    level: str = "info",
    message: str,
    ts: int | None = None,
) -> dict[str, Any]:
    if type not in VALID_TYPES:
        raise ValueError(f"invalid event type: {type}")
    if level not in VALID_LEVELS:
        raise ValueError(f"invalid event level: {level}")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id must be a non-empty string")
    if type == "done" and tool_id is not None:
        raise ValueError("done events must have tool_id=None")
    if type != "done" and tool_id is None:
        raise ValueError("tool events must have a tool_id")
    if type == "artifact":
        if not isinstance(message, str) or not message or message.startswith(("/", "\\")) or ".." in message.split("/"):
            raise ValueError("artifact messages must be safe relative paths")
    elif not isinstance(message, str):
        raise ValueError("message must be a string")
    return {
        "ts": int(ts if ts is not None else time.time()),
        "run_id": run_id,
        "tool_id": tool_id,
        "type": type,
        "level": level,
        "message": message,
    }


def scripted_run_events(run_id: str, tool_ids: list[str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for tool_id in tool_ids:
        events.append(make_event(run_id=run_id, tool_id=tool_id, type="status", message="running"))
        events.append(make_event(run_id=run_id, tool_id=tool_id, type="log", message=f"{tool_id} starting"))
        events.append(make_event(run_id=run_id, tool_id=tool_id, type="artifact", message="output.json"))
        events.append(make_event(run_id=run_id, tool_id=tool_id, type="status", message="done"))
    events.append(make_event(run_id=run_id, tool_id=None, type="done", message="done"))
    return events
