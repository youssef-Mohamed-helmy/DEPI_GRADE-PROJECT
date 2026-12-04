import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from process_manager import ProcessManager
from pydantic import BaseModel

from sandbox import ROOT, RUNS_DIR, ParamError

ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
TOOLS_DIR = Path(os.environ.get("RUNNER_TOOLS_DIR", ROOT / "tools"))
PLATFORMS = {"windows", "linux", "android"}
log = logging.getLogger("runner")

manager = ProcessManager(TOOLS_DIR)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    manager.cleanup_orphans()  # kill tools left behind by a Runner that crashed
    yield
    manager.shutdown()  # never leave tool processes running when the Runner stops


app = FastAPI(title="Tool Orchestrator Runner", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _manifest_problem(data, folder: str) -> str | None:
    """Only what the Runner needs in order not to crash; CI lint checks the rest."""
    if not isinstance(data, dict):
        return "manifest must be a JSON object"
    if data.get("id") != folder:
        return f"id must equal the folder name '{folder}'"
    if not isinstance(data.get("platforms"), list):
        return "platforms must be a list"
    if not isinstance(data.get("entrypoint"), str):
        return "entrypoint must be a string"
    params = data.get("params", [])
    if not isinstance(params, list) or not all(
        isinstance(p, dict) and isinstance(p.get("key"), str) for p in params
    ):
        return "params must be a list of objects that each have a string key"
    return None


def load_manifests():
    manifests = []
    for path in sorted(TOOLS_DIR.glob("*/tool.manifest.json")):
        if path.parent.name.startswith("_"):  # skip _template
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))  # also accepts a BOM
        except (OSError, ValueError) as exc:  # ValueError covers bad JSON and bad encoding
            log.warning("skipping %s: %s", path, exc)
            continue  # a broken manifest must not crash the Runner
        problem = _manifest_problem(data, path.parent.name)
        if problem:
            log.warning("skipping %s: %s", path, problem)
            continue
        manifests.append(data)
    return manifests


class ToolRequest(BaseModel):
    id: str
    params: dict = {}


class RunRequest(BaseModel):
    platform: str
    tools: list[ToolRequest]


def get_run_or_404(run_id: str):
    run = manager.runs.get(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/tools")
def list_tools(platform: str | None = None):
    tools = load_manifests()
    if platform:
        tools = [t for t in tools if platform in t.get("platforms", [])]
    return tools


@app.get("/runs")
def list_runs():
    return {"runs": manager.list_runs_newest_first()}


@app.post("/runs", status_code=201)
def create_run(req: RunRequest):
    if req.platform not in PLATFORMS:
        raise HTTPException(400, f"Unknown platform: {req.platform}")
    if not req.tools:
        raise HTTPException(400, "No tools selected")
    seen_ids: set[str] = set()
    known = {m["id"]: m for m in load_manifests()}
    for t in req.tools:
        if t.id in seen_ids:
            raise HTTPException(400, f"Duplicate tool in run: {t.id}")
        seen_ids.add(t.id)
        manifest = known.get(t.id)
        if manifest is None:
            raise HTTPException(400, f"Unknown tool: {t.id}")
        if req.platform not in manifest.get("platforms", []):
            raise HTTPException(400, f"{t.id} does not support {req.platform}")
    try:
        run = manager.start_run(req.platform, req.tools, known)
    except ParamError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"run_id": run.run_id}


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    return get_run_or_404(run_id).to_dict()


@app.post("/runs/{run_id}/stop")
def stop_run(run_id: str):
    get_run_or_404(run_id)
    stopped = manager.stop_run(run_id)
    if stopped is None:
        raise HTTPException(404, "Run not found")
    return stopped.to_dict()


@app.get("/runs/{run_id}/artifacts")
def list_artifacts(run_id: str):
    run = get_run_or_404(run_id)
    with run.lock:
        items = list(run.files.items())
    results = []
    for (tid, name), path in items:
        resolved = path.resolve()
        if resolved.is_file():
            results.append({"tool_id": tid, "name": name, "size": resolved.stat().st_size})
    return results


@app.get("/runs/{run_id}/artifacts/{tool_id}/{name:path}")
def download_artifact(run_id: str, tool_id: str, name: str):
    run = get_run_or_404(run_id)
    with run.lock:
        path = run.files.get((tool_id, name))
    expected_root = (RUNS_DIR / run_id / tool_id).resolve()
    if path is None:
        raise HTTPException(404, "Artifact not found")
    resolved = path.resolve()
    if not resolved.is_relative_to(expected_root) or not resolved.is_file():
        raise HTTPException(404, "Artifact not found")
    return FileResponse(resolved, filename=Path(name).name)


@app.websocket("/ws/runs/{run_id}")
async def run_events(ws: WebSocket, run_id: str):
    origin = ws.headers.get("origin")
    if origin and origin not in ALLOWED_ORIGINS:  # CORS does not cover WebSockets
        await ws.close(code=4403)
        return
    await ws.accept()
    run = manager.runs.get(run_id)
    if run is None:
        await ws.close(code=4404)
        return
    sent = 0
    try:
        while True:
            batch = run.get_events_since(sent)
            for event in batch:
                await ws.send_json(event)
            sent += len(batch)
            if run.finished.is_set() and sent >= len(run.events):
                break
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        return
    await ws.close()