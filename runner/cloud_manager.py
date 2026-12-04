"""In-memory cloud broker for authenticated remote Runner agents.

The cloud service never executes target-machine tools itself. It routes jobs to a
connected, authenticated Agent that executes them on its own host.
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from process_manager import ProcessManager, Run
from starlette.websockets import WebSocketDisconnect


@dataclass
class AgentConnection:
    agent_id: str
    hostname: str
    platforms: set[str]
    tool_ids: set[str]
    websocket: WebSocket
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, payload: dict[str, Any]) -> None:
        async with self.send_lock:
            await self.websocket.send_json(payload)


class CloudManager:
    """Routes Run requests to Agents and mirrors their events/artifacts."""

    def __init__(self, process_manager: ProcessManager):
        self.process_manager = process_manager
        self._agents: dict[str, AgentConnection] = {}
        self._run_agents: dict[str, str] = {}
        self._lock = threading.RLock()

    def register_agent(
        self,
        agent_id: str,
        hostname: str,
        platforms: list[str],
        tool_ids: list[str],
        websocket: WebSocket,
    ) -> AgentConnection:
        connection = AgentConnection(
            agent_id=agent_id,
            hostname=hostname[:128],
            platforms=set(platforms),
            tool_ids=set(tool_ids),
            websocket=websocket,
        )
        with self._lock:
            self._agents[agent_id] = connection
        return connection

    def touch_agent(self, agent_id: str) -> None:
        with self._lock:
            agent = self._agents.get(agent_id)
            if agent:
                agent.last_seen = time.time()

    def owns_run(self, agent_id: str, run_id: str) -> bool:
        with self._lock:
            return self._run_agents.get(run_id) == agent_id

    def unregister_agent(self, agent_id: str, websocket: WebSocket) -> None:
        with self._lock:
            current = self._agents.get(agent_id)
            if current is not None and current.websocket is websocket:
                self._agents.pop(agent_id, None)
                affected = [run_id for run_id, owner in self._run_agents.items() if owner == agent_id]
            else:
                affected = []
        for run_id in affected:
            with self.process_manager._runs_lock:
                run = self.process_manager.runs.get(run_id)
            with self._lock:
                self._run_agents.pop(run_id, None)
            if run is None:
                continue
            with run.lock:
                if run.finished.is_set():
                    continue
                run.status = "error"
                run.emit("error", None, "Agent disconnected; execution status is unknown", "error")
                run.emit("done", None, "error", "error")
                run.finished.set()

    def list_agents(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            agents = list(self._agents.values())
        return [
            {
                "agent_id": agent.agent_id,
                "hostname": agent.hostname,
                "platforms": sorted(agent.platforms),
                "tool_count": len(agent.tool_ids),
                "connected": now - agent.last_seen < 75,
                "last_seen": int(agent.last_seen),
            }
            for agent in sorted(agents, key=lambda item: item.hostname.lower())
        ]

    def supported_tool_ids(self, platform: str) -> set[str]:
        now = time.time()
        with self._lock:
            agents = list(self._agents.values())
        supported: set[str] = set()
        for agent in agents:
            if platform in agent.platforms and now - agent.last_seen < 75:
                supported.update(agent.tool_ids)
        return supported

    def _select_agent(self, platform: str, tool_ids: set[str]) -> AgentConnection | None:
        now = time.time()
        with self._lock:
            candidates = [
                agent for agent in self._agents.values()
                if platform in agent.platforms
                and tool_ids.issubset(agent.tool_ids)
                and now - agent.last_seen < 75
            ]
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.last_seen)

    async def start_run(
        self,
        platform: str,
        requests: list[Any],
        manifests: dict[str, dict[str, Any]],
    ) -> Run:
        requested_ids = {request.id for request in requests}
        agent = self._select_agent(platform, requested_ids)
        if agent is None:
            raise RuntimeError(
                f"No connected Agent supports {platform} and all selected tools. "
                "Start the ORBIT Agent on the target computer and connect an authorized Android device when needed."
            )

        run_id = f"r_{uuid.uuid4().hex}"
        run = Run(run_id, platform, requests)
        with self.process_manager._runs_lock:
            self.process_manager.runs[run_id] = run
        with self._lock:
            self._run_agents[run_id] = agent.agent_id

        payload = {
            "type": "start_run",
            "run_id": run_id,
            "platform": platform,
            "tools": [
                {"id": request.id, "params": request.params}
                for request in requests
            ],
        }
        try:
            await agent.send(payload)
        except Exception as exc:  # noqa: BLE001 - network failures are converted to a run status.
            with run.lock:
                run.status = "error"
                run.emit("error", None, f"Could not contact Agent: {type(exc).__name__}", "error")
                run.emit("done", None, "error", "error")
                run.finished.set()
            with self._lock:
                self._run_agents.pop(run_id, None)
            with self.process_manager._runs_lock:
                self.process_manager.runs.pop(run_id, None)
            raise RuntimeError("The selected Agent disconnected before the run started") from exc
        return run

    async def stop_run(self, run_id: str) -> Run | None:
        with self.process_manager._runs_lock:
            run = self.process_manager.runs.get(run_id)
        if run is None:
            return None
        with run.lock:
            if run.finished.is_set():
                return run
            run.stop_requested = True
        with self._lock:
            agent_id = self._run_agents.get(run_id)
            agent = self._agents.get(agent_id) if agent_id else None
        if agent is None:
            with run.lock:
                run.status = "error"
                run.emit("error", None, "The Agent is no longer connected; stop could not be confirmed", "error")
                run.emit("done", None, "error", "error")
                run.finished.set()
            with self._lock:
                self._run_agents.pop(run_id, None)
            return run
        try:
            await agent.send({"type": "stop_run", "run_id": run_id})
        except (OSError, RuntimeError, WebSocketDisconnect):
            with run.lock:
                run.emit("error", None, "Could not deliver stop request to Agent", "error")
        return run

    def receive_event(self, agent_id: str, event: dict[str, Any]) -> None:
        self.touch_agent(agent_id)
        run_id = event.get("run_id")
        if not isinstance(run_id, str):
            return
        with self._lock:
            if self._run_agents.get(run_id) != agent_id:
                return
        with self.process_manager._runs_lock:
            run = self.process_manager.runs.get(run_id)
        if run is None or run.finished.is_set():
            return
        event_type = event.get("type")
        tool_id = event.get("tool_id")
        message = event.get("message")
        level = event.get("level", "info")
        allowed_types = {"log", "status", "artifact", "error", "done"}
        known_tools = {tool["id"] for tool in run.tools}
        if not isinstance(event_type, str) or event_type not in allowed_types:
            return
        if not isinstance(message, str) or len(message) > 12000:
            return
        if tool_id is not None and (not isinstance(tool_id, str) or tool_id not in known_tools):
            return
        if not isinstance(level, str) or level not in {"info", "warning", "error"}:
            level = "info"
        if event_type == "status" and tool_id and message not in {"queued", "running", "done", "error", "stopped"}:
            return
        with run.lock:
            if event_type == "status" and tool_id:
                for tool in run.tools:
                    if tool["id"] == tool_id:
                        tool["status"] = message
                        break
            run.emit(event_type, tool_id, message, level)

    def complete_run(self, agent_id: str, summary: dict[str, Any]) -> None:
        self.touch_agent(agent_id)
        run_id = summary.get("run_id")
        if not isinstance(run_id, str):
            return
        with self._lock:
            if self._run_agents.get(run_id) != agent_id:
                return
        with self.process_manager._runs_lock:
            run = self.process_manager.runs.get(run_id)
        if run is None or run.finished.is_set():
            return
        final_tools = summary.get("tools") if isinstance(summary.get("tools"), list) else []
        by_id = {
            item.get("id"): item for item in final_tools
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        status = summary.get("status")
        if not isinstance(status, str) or status not in {"done", "error", "stopped"}:
            status = "error"
        with run.lock:
            for tool in run.tools:
                final = by_id.get(tool["id"], {})
                default_tool_status = "error" if status == "error" else "stopped" if status == "stopped" else tool["status"]
                tool_status = final.get("status", default_tool_status)
                tool["status"] = (
                    tool_status
                    if isinstance(tool_status, str)
                    and tool_status in {"queued", "running", "done", "error", "stopped"}
                    else "error"
                )
                code = final.get("exit_code")
                tool["exit_code"] = code if isinstance(code, int) and not isinstance(code, bool) else None
            run.status = status
            if not run.events or run.events[-1].get("type") != "done":
                run.emit("done", None, status, "error" if status == "error" else "info")
            run.finished.set()
        with self._lock:
            self._run_agents.pop(run_id, None)
