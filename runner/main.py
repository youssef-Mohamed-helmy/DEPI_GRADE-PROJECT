"""FastAPI API for local ORBIT runs or a remote-Agent cloud broker."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any, AsyncIterator

from cloud_manager import CloudManager
from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from process_manager import ProcessManager
from pydantic import BaseModel, ConfigDict, Field

from sandbox import ROOT, RUNS_DIR, ParamError

CLOUD_MODE = os.environ.get("ORBIT_CLOUD_MODE", "false").strip().lower() in {"1", "true", "yes"}
ALLOWED_ORIGINS = [
    value.strip().rstrip("/")
    for value in os.environ.get(
        "ORBIT_ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if value.strip()
]
TOOLS_DIR = Path(os.environ.get("RUNNER_TOOLS_DIR", ROOT / "tools")).resolve()
PLATFORMS = {"windows", "linux", "android"}
MAX_ARTIFACT_BYTES = int(os.environ.get("ORBIT_MAX_ARTIFACT_BYTES", str(20 * 1024 * 1024)))

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if CLOUD_MODE:
        required = ("ORBIT_ACCESS_PASSWORD", "ORBIT_SESSION_SECRET", "ORBIT_AGENT_TOKEN")
        missing = [name for name in required if not os.environ.get(name)]
        if missing:
            raise RuntimeError(f"Missing required cloud environment variables: {', '.join(missing)}")
        if len(os.environ["ORBIT_ACCESS_PASSWORD"]) < 12:
            raise RuntimeError("ORBIT_ACCESS_PASSWORD must be at least 12 characters")
        if len(os.environ["ORBIT_SESSION_SECRET"]) < 32 or len(os.environ["ORBIT_AGENT_TOKEN"]) < 32:
            raise RuntimeError("ORBIT_SESSION_SECRET and ORBIT_AGENT_TOKEN must be at least 32 characters")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title="ORBIT Modular Tool Orchestrator",
    version="1.2.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
manager = ProcessManager(TOOLS_DIR)
cloud = CloudManager(manager)


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    params: dict[str, Any] = Field(default_factory=dict)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str
    tools: list[ToolRequest] = Field(min_length=1)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=256)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_session_token() -> str:
    secret = os.environ.get("ORBIT_SESSION_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Cloud authentication is not configured")
    payload = _b64(f"{int(time.time()) + 12 * 60 * 60}.{secrets.token_urlsafe(18)}".encode())
    signature = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"


def valid_session_token(token: str) -> bool:
    secret = os.environ.get("ORBIT_SESSION_SECRET", "")
    if len(secret) < 32 or len(token) > 512:
        return False
    try:
        payload, signature = token.split(".", 1)
        expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            return False
        expiry_text, nonce = _unb64(payload).decode("utf-8").split(".", 1)
        return bool(nonce) and int(expiry_text) > int(time.time())
    except (ValueError, UnicodeDecodeError, TypeError):
        return False


def valid_agent_token(token: str) -> bool:
    expected = os.environ.get("ORBIT_AGENT_TOKEN", "")
    try:
        token_bytes = token.encode("ascii")
        expected_bytes = expected.encode("ascii")
    except (AttributeError, UnicodeEncodeError):
        return False
    return bool(expected_bytes) and len(token_bytes) <= 512 and hmac.compare_digest(token_bytes, expected_bytes)


def require_user(authorization: str | None = Header(default=None)) -> None:
    if not CLOUD_MODE:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    if not valid_session_token(authorization[7:].strip()):
        raise HTTPException(status_code=401, detail="Session expired or invalid")


def load_manifests() -> list[dict[str, Any]]:
    manifests = []
    for path in sorted(TOOLS_DIR.glob("*/tool.manifest.json")):
        if path.parent.name.startswith("_"):
            continue
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(manifest, dict) and manifest.get("id") == path.parent.name:
            manifests.append(manifest)
    return manifests


def get_run_or_404(run_id: str):
    with manager._runs_lock:
        run = manager.runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def _safe_artifact_target(run_id: str, tool_id: str, name: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"r_[a-f0-9]{32}", run_id):
        raise HTTPException(status_code=404, detail="Run not found")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", tool_id):
        raise HTTPException(status_code=400, detail="Invalid tool id")
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise HTTPException(status_code=400, detail="Invalid artifact path")
    root = RUNS_DIR / run_id / tool_id
    target = root.joinpath(*relative.parts)
    try:
        root_resolved = root.resolve()
        target_resolved = target.resolve(strict=False)
        if not target_resolved.is_relative_to(root_resolved):
            raise HTTPException(status_code=400, detail="Artifact path escaped the run directory")
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid artifact path") from exc
    return root, target


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/auth/status")
def auth_status() -> dict[str, bool]:
    return {"auth_required": CLOUD_MODE}


@app.post("/auth/login")
def login(req: LoginRequest) -> dict[str, Any]:
    if not CLOUD_MODE:
        raise HTTPException(status_code=404, detail="Authentication is disabled in local mode")
    expected = os.environ.get("ORBIT_ACCESS_PASSWORD", "")
    if not expected or not hmac.compare_digest(req.password.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Incorrect access password")
    return {"access_token": create_session_token(), "token_type": "bearer", "expires_in": 43200}


@app.get("/tools", dependencies=[Depends(require_user)])
def list_tools(platform: str | None = None) -> list[dict[str, Any]]:
    if platform is not None and platform not in PLATFORMS:
        raise HTTPException(status_code=400, detail=f"Unknown platform: {platform}")
    tools = load_manifests()
    if platform:
        tools = [tool for tool in tools if platform in tool.get("platforms", [])]
    if CLOUD_MODE and platform:
        supported = cloud.supported_tool_ids(platform)
        tools = [tool for tool in tools if tool["id"] in supported]
    return tools


@app.get("/agents", dependencies=[Depends(require_user)])
def list_agents() -> list[dict[str, Any]]:
    return cloud.list_agents() if CLOUD_MODE else []


@app.post("/runs", status_code=201, dependencies=[Depends(require_user)])
async def create_run(req: RunRequest) -> dict[str, str]:
    if req.platform not in PLATFORMS:
        raise HTTPException(status_code=400, detail=f"Unknown platform: {req.platform}")
    known = {manifest["id"]: manifest for manifest in load_manifests()}
    for tool_request in req.tools:
        manifest = known.get(tool_request.id)
        if manifest is None:
            raise HTTPException(status_code=400, detail=f"Unknown tool: {tool_request.id}")
        if req.platform not in manifest.get("platforms", []):
            raise HTTPException(status_code=400, detail=f"{tool_request.id} does not support {req.platform}")
    try:
        if CLOUD_MODE:
            run = await cloud.start_run(req.platform, req.tools, known)
        else:
            run = manager.start_run(req.platform, req.tools, known)
    except ParamError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"run_id": run.run_id}


@app.get("/runs", dependencies=[Depends(require_user)])
def list_runs() -> dict[str, list[dict[str, Any]]]:
    return {"runs": manager.list_runs()}


@app.get("/runs/{run_id}", dependencies=[Depends(require_user)])
def get_run(run_id: str) -> dict[str, Any]:
    return get_run_or_404(run_id).to_dict()


@app.post("/runs/{run_id}/stop", dependencies=[Depends(require_user)])
async def stop_run(run_id: str) -> dict[str, Any]:
    get_run_or_404(run_id)
    run = await cloud.stop_run(run_id) if CLOUD_MODE else manager.stop_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run.to_dict()


@app.get("/runs/{run_id}/artifacts", dependencies=[Depends(require_user)])
def list_artifacts(run_id: str) -> list[dict[str, Any]]:
    run = get_run_or_404(run_id)
    artifacts = []
    with run.lock:
        files = list(run.files.items())
    for (tool_id, name), path in files:
        try:
            allowed_root = (RUNS_DIR / run_id / tool_id).resolve()
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(allowed_root):
                artifacts.append({"tool_id": tool_id, "name": name, "size": path.stat().st_size})
        except (OSError, RuntimeError, ValueError):
            continue
    return artifacts


@app.get("/runs/{run_id}/artifacts/{tool_id}/{name:path}", dependencies=[Depends(require_user)])
def download_artifact(run_id: str, tool_id: str, name: str):
    run = get_run_or_404(run_id)
    with run.lock:
        path = run.files.get((tool_id, name))
    allowed_root = (RUNS_DIR / run_id / tool_id).resolve()
    if path is None or not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(allowed_root):
        raise HTTPException(status_code=404, detail="Artifact not found")
    return FileResponse(path, filename=Path(name).name)


@app.post("/agent/runs/{run_id}/artifacts/{tool_id}/{name:path}")
async def receive_agent_artifact(
    run_id: str,
    tool_id: str,
    name: str,
    request: Request,
    authorization: str | None = Header(default=None),
    agent_id: str | None = Header(default=None, alias="X-ORBIT-Agent-ID"),
):
    token = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else ""
    if not CLOUD_MODE or not valid_agent_token(token):
        raise HTTPException(status_code=401, detail="Agent authentication required")
    if not agent_id or not re.fullmatch(r"[A-Za-z0-9_.-]{3,100}", agent_id) or not cloud.owns_run(agent_id, run_id):
        raise HTTPException(status_code=403, detail="Agent is not assigned to this run")
    run = get_run_or_404(run_id)
    if tool_id not in {item["id"] for item in run.tools}:
        raise HTTPException(status_code=400, detail="Tool is not part of this run")
    declared_length = request.headers.get("content-length")
    if declared_length and declared_length.isdigit() and int(declared_length) > MAX_ARTIFACT_BYTES:
        raise HTTPException(status_code=413, detail=f"Artifact exceeds {MAX_ARTIFACT_BYTES // (1024 * 1024)} MiB limit")
    chunks: list[bytes] = []
    total_size = 0
    async for chunk in request.stream():
        total_size += len(chunk)
        if total_size > MAX_ARTIFACT_BYTES:
            raise HTTPException(status_code=413, detail=f"Artifact exceeds {MAX_ARTIFACT_BYTES // (1024 * 1024)} MiB limit")
        chunks.append(chunk)
    raw = b"".join(chunks)
    root, target = _safe_artifact_target(run_id, tool_id, name)
    try:
        root.mkdir(parents=True, exist_ok=True)
        if root.is_symlink() or target.is_symlink():
            raise HTTPException(status_code=400, detail="Artifact path cannot be a symlink")
        target.parent.mkdir(parents=True, exist_ok=True)
        resolved_root = root.resolve(strict=True)
        resolved_parent = target.parent.resolve(strict=True)
        if not resolved_parent.is_relative_to(resolved_root):
            raise HTTPException(status_code=400, detail="Artifact path escaped its tool directory")
        temporary = target.with_name(f".{target.name}.{secrets.token_hex(6)}.upload")
        temporary.write_bytes(raw)
        temporary.replace(target)
        with run.lock:
            run.files[(tool_id, name)] = target.resolve(strict=True)
    except HTTPException:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not store artifact: {type(exc).__name__}") from exc
    return {"status": "stored", "tool_id": tool_id, "name": name, "size": len(raw)}


@app.websocket("/ws/agents")
async def connect_agent(ws: WebSocket) -> None:
    await ws.accept()
    agent_id = ""
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=15)
        if not isinstance(first, dict) or first.get("type") != "authenticate":
            await ws.close(code=4401)
            return
        if not valid_agent_token(str(first.get("token", ""))):
            await ws.close(code=4401)
            return
        agent_id = str(first.get("agent_id", ""))
        hostname = str(first.get("hostname", "unknown"))
        platforms = first.get("platforms")
        tool_ids = first.get("tool_ids")
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]{3,100}", agent_id)
            or not isinstance(platforms, list)
            or not isinstance(tool_ids, list)
            or not platforms
            or len(platforms) > len(PLATFORMS)
            or len(tool_ids) > 100
            or any(not isinstance(platform, str) or platform not in PLATFORMS for platform in platforms)
            or any(not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", item) for item in tool_ids)
        ):
            await ws.close(code=4400)
            return
        cloud.register_agent(agent_id, hostname, platforms, tool_ids, ws)
        await ws.send_json({"type": "authenticated", "heartbeat_seconds": 20})
        while True:
            message = await ws.receive_json()
            if not isinstance(message, dict):
                continue
            if message.get("type") == "heartbeat":
                cloud.touch_agent(agent_id)
            elif message.get("type") == "event" and isinstance(message.get("event"), dict):
                cloud.receive_event(agent_id, message["event"])
            elif message.get("type") == "run_complete" and isinstance(message.get("summary"), dict):
                cloud.complete_run(agent_id, message["summary"])
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    finally:
        if agent_id:
            cloud.unregister_agent(agent_id, ws)


@app.websocket("/ws/runs/{run_id}")
async def run_events(ws: WebSocket, run_id: str) -> None:
    origin = ws.headers.get("origin", "").rstrip("/")
    if origin and origin not in ALLOWED_ORIGINS:
        await ws.close(code=4403)
        return
    await ws.accept()
    if CLOUD_MODE:
        try:
            auth_message = await asyncio.wait_for(ws.receive_json(), timeout=10)
        except (asyncio.TimeoutError, WebSocketDisconnect):
            await ws.close(code=4401)
            return
        token = auth_message.get("token", "") if isinstance(auth_message, dict) else ""
        if not isinstance(token, str) or not valid_session_token(token):
            await ws.close(code=4401)
            return
    with manager._runs_lock:
        run = manager.runs.get(run_id)
    if run is None:
        await ws.close(code=4404)
        return
    sent = 0
    try:
        while True:
            with run.lock:
                batch = list(run.events[sent:])
                finished = run.finished.is_set()
            for event in batch:
                await ws.send_json(event)
            sent += len(batch)
            if finished and sent >= len(run.events):
                break
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        return
    await ws.close(code=1000)
