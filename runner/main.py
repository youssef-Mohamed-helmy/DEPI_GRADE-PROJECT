import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Tool Orchestrator Runner")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"


def load_manifests():
    manifests = []
    for path in sorted(TOOLS_DIR.glob("*/tool.manifest.json")):
        if path.parent.name.startswith("_"):  # skip _template
            continue
        try:
            manifests.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue  # a broken manifest must not crash the Runner
    return manifests


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/tools")
def list_tools(platform: str | None = None):
    tools = load_manifests()
    if platform:
        tools = [t for t in tools if platform in t.get("platforms", [])]
    return tools