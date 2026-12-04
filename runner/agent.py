"""ORBIT remote Agent: connect a trusted Windows/Linux host to the cloud broker.

The Agent makes an outbound WSS connection. Target-machine tools execute locally
on this machine; the public cloud service only routes requests and receives events
and bounded artifacts.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]
RUNNER_DIR = ROOT / "runner"
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

from process_manager import ProcessManager  # noqa: E402

HEARTBEAT_SECONDS = 20
MAX_ARTIFACT_BYTES = int(os.environ.get("ORBIT_MAX_ARTIFACT_BYTES", str(20 * 1024 * 1024)))


def load_manifests() -> dict[str, dict[str, Any]]:
    manifests: dict[str, dict[str, Any]] = {}
    for path in sorted((ROOT / "tools").glob("*/tool.manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("id") == path.parent.name:
            manifests[data["id"]] = data
    return manifests


def find_adb_device() -> bool:
    adb = os.environ.get("ADB") or shutil_which("adb")
    if not adb:
        sdk_root = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        if sdk_root:
            candidate = Path(sdk_root) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
            if candidate.is_file():
                adb = str(candidate)
    if not adb:
        return False
    try:
        result = subprocess.run(
            [adb, "devices"], capture_output=True, text=True, check=False, timeout=8
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        return False
    for line in result.stdout.splitlines()[1:]:
        fields = line.strip().split()
        if len(fields) >= 2 and fields[1] == "device":
            return True
    return False


def shutil_which(command: str) -> str | None:
    from shutil import which

    return which(command)


def discover_capabilities(manifests: dict[str, dict[str, Any]]) -> tuple[list[str], list[str]]:
    host_platform = "windows" if os.name == "nt" else "linux"
    platforms = [host_platform]
    tool_ids = {
        tool_id for tool_id, manifest in manifests.items()
        if host_platform in manifest.get("platforms", [])
    }
    # Encryption is intentionally unavailable until the trusted Agent host has
    # provisioned its local-only passphrase; the value never comes from the UI.
    if len(os.environ.get("PERSON4_ENCRYPTOR_KEY", "")) < 12:
        tool_ids.discard("file_encryptor")

    # APK parsing is static and can run on any supported Agent host.
    for tool_id in ("apk_info", "apk_permission_analyzer"):
        if tool_id in manifests:
            tool_ids.add(tool_id)
    if "apk_info" in tool_ids or "apk_permission_analyzer" in tool_ids:
        platforms.append("android")

    if find_adb_device():
        for tool_id in ("android_device_info", "logcat_collector"):
            if tool_id in manifests:
                tool_ids.add(tool_id)
        if "android" not in platforms:
            platforms.append("android")

    return platforms, sorted(tool_ids)


class RemoteAgent:
    def __init__(self, cloud_url: str, token: str):
        self.cloud_url = cloud_url.rstrip("/")
        self.token = token
        self.agent_id = os.environ.get("ORBIT_AGENT_ID") or f"{socket.gethostname().lower()[:70]}-{uuid.uuid4().hex[:10]}"
        self.manifests = load_manifests()
        self.platforms, self.tool_ids = discover_capabilities(self.manifests)
        self.manager = ProcessManager(ROOT / "tools")
        self.api_base = self.cloud_url
        self.ws_url = self.cloud_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/ws/agents"
        self.send_lock = asyncio.Lock()
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=20.0))

    async def send(self, ws: Any, payload: dict[str, Any]) -> None:
        async with self.send_lock:
            await ws.send(json.dumps(payload, separators=(",", ":")))

    async def heartbeat(self, ws: Any) -> None:
        while True:
            await self.send(ws, {"type": "heartbeat"})
            await asyncio.sleep(HEARTBEAT_SECONDS)

    async def upload_artifact(self, run_id: str, tool_id: str, name: str, path: Path) -> None:
        size = path.stat().st_size
        if size > MAX_ARTIFACT_BYTES:
            raise ValueError(f"artifact exceeds the {MAX_ARTIFACT_BYTES // (1024 * 1024)} MiB cloud transfer limit")
        url = (
            f"{self.api_base}/agent/runs/{quote(run_id, safe='')}/artifacts/"
            f"{quote(tool_id, safe='')}/{quote(name, safe='/')}"
        )
        content = path.read_bytes()
        response = await self.http.post(
            url,
            content=content,
            headers={
                "Authorization": f"Bearer {self.token}",
                "X-ORBIT-Agent-ID": self.agent_id,
                "Content-Type": "application/octet-stream",
            },
        )
        response.raise_for_status()

    async def monitor_run(self, ws: Any, run: Any) -> None:
        sent = 0
        while True:
            with run.lock:
                batch = list(run.events[sent:])
                finished = run.finished.is_set()
            for event in batch:
                if event.get("type") == "artifact" and event.get("tool_id"):
                    key = (event["tool_id"], event["message"])
                    with run.lock:
                        artifact_path = run.files.get(key)
                    if artifact_path is not None:
                        try:
                            await self.upload_artifact(
                                run.run_id, event["tool_id"], event["message"], artifact_path
                            )
                        except (OSError, httpx.HTTPError, ValueError) as exc:
                            await self.send(ws, {
                                "type": "event",
                                "event": {
                                    "run_id": run.run_id,
                                    "tool_id": event["tool_id"],
                                    "type": "error",
                                    "level": "warning",
                                    "message": f"Artifact upload skipped: {type(exc).__name__}: {exc}",
                                },
                            })
                            sent += 1
                            continue
                await self.send(ws, {"type": "event", "event": event})
                sent += 1
            if finished and sent >= len(run.events):
                break
            await asyncio.sleep(0.12)
        await self.send(ws, {"type": "run_complete", "summary": run.to_dict()})

    async def start_run(self, ws: Any, message: dict[str, Any], monitors: dict[str, asyncio.Task]) -> None:
        run_id = message.get("run_id")
        platform = message.get("platform")
        raw_tools = message.get("tools")
        if not isinstance(run_id, str) or not re.fullmatch(r"r_[a-f0-9]{32}", run_id):
            return
        if (
            not isinstance(platform, str)
            or platform not in self.platforms
            or not isinstance(raw_tools, list)
            or not raw_tools
            or len(raw_tools) > 12
        ):
            await self.send(ws, {
                "type": "run_complete",
                "summary": {"run_id": run_id, "status": "error", "tools": []},
            })
            return
        requests = []
        for item in raw_tools:
            if (
                not isinstance(item, dict)
                or item.get("id") not in self.tool_ids
                or item.get("id") not in self.manifests
                or not isinstance(item.get("params", {}), dict)
            ):
                await self.send(ws, {
                    "type": "run_complete",
                    "summary": {"run_id": run_id, "status": "error", "tools": []},
                })
                return
            requests.append(SimpleNamespace(id=item["id"], params=item.get("params", {})))
        try:
            run = self.manager.start_run(platform, requests, self.manifests, run_id=run_id)
        except Exception as exc:  # noqa: BLE001 - report launch failures to the broker.
            await self.send(ws, {
                "type": "event",
                "event": {
                    "run_id": run_id, "tool_id": None, "type": "error", "level": "error",
                    "message": f"Agent could not start run: {type(exc).__name__}: {exc}",
                },
            })
            await self.send(ws, {
                "type": "run_complete",
                "summary": {"run_id": run_id, "status": "error", "tools": []},
            })
            return
        monitors[run_id] = asyncio.create_task(self.monitor_run(ws, run))

    async def handle_connection(self, ws: Any) -> None:
        await self.send(ws, {
            "type": "authenticate",
            "token": self.token,
            "agent_id": self.agent_id,
            "hostname": socket.gethostname(),
            "platforms": self.platforms,
            "tool_ids": self.tool_ids,
        })
        raw_welcome = await asyncio.wait_for(ws.recv(), timeout=15)
        welcome = json.loads(raw_welcome)
        if not isinstance(welcome, dict) or welcome.get("type") != "authenticated":
            raise RuntimeError("Cloud broker rejected this Agent. Check ORBIT_AGENT_TOKEN.")

        monitors: dict[str, asyncio.Task] = {}
        for run in list(self.manager.runs.values()):
            if not run.finished.is_set():
                monitors[run.run_id] = asyncio.create_task(self.monitor_run(ws, run))
        heartbeat_task = asyncio.create_task(self.heartbeat(ws))
        try:
            async for raw_message in ws:
                try:
                    message = json.loads(raw_message)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(message, dict):
                    continue
                kind = message.get("type")
                if kind == "start_run":
                    await self.start_run(ws, message, monitors)
                elif kind == "stop_run":
                    run_id = message.get("run_id")
                    if isinstance(run_id, str):
                        await asyncio.to_thread(self.manager.stop_run, run_id)
        finally:
            heartbeat_task.cancel()
            for task in monitors.values():
                task.cancel()
            await asyncio.gather(heartbeat_task, *monitors.values(), return_exceptions=True)
            # If the broker connection is lost, terminate active child processes
            # rather than leave untracked executions running on the target host.
            for run in list(self.manager.runs.values()):
                if not run.finished.is_set():
                    await asyncio.to_thread(self.manager.stop_run, run.run_id)

    async def run_forever(self) -> None:
        while True:
            try:
                print(f"[ORBIT] Connecting to {self.cloud_url}", flush=True)
                async with websockets.connect(
                    self.ws_url,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=2 * 1024 * 1024,
                    open_timeout=20,
                    close_timeout=5,
                ) as ws:
                    print(
                        f"[ORBIT] Connected as {self.agent_id}; platforms={','.join(self.platforms)}; "
                        f"tools={len(self.tool_ids)}",
                        flush=True,
                    )
                    await self.handle_connection(ws)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect after transient network/service restarts.
                print(f"[ORBIT] Connection lost: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                await asyncio.sleep(5)

    async def close(self) -> None:
        # Stop active child processes cleanly when the trusted Agent is shut down.
        for run in list(self.manager.runs.values()):
            if not run.finished.is_set():
                await asyncio.to_thread(self.manager.stop_run, run.run_id)
        await self.http.aclose()


def main() -> int:
    cloud_url = os.environ.get("ORBIT_CLOUD_URL", "").strip()
    token = os.environ.get("ORBIT_AGENT_TOKEN", "").strip()
    if not cloud_url or not token:
        print("Set ORBIT_CLOUD_URL and ORBIT_AGENT_TOKEN before starting the Agent.", file=sys.stderr)
        return 2
    if not cloud_url.startswith(("https://", "http://")):
        print("ORBIT_CLOUD_URL must start with https:// or http://", file=sys.stderr)
        return 2
    agent = RemoteAgent(cloud_url, token)
    async def run() -> None:
        try:
            await agent.run_forever()
        finally:
            await agent.close()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("[ORBIT] Agent stopped.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
