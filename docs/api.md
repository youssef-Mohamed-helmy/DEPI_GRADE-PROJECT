# Runner REST API

Base URL: `http://127.0.0.1:8000` (localhost only, never `0.0.0.0`).

All bodies are JSON. Errors use `{"detail": "<message>"}` with status `400` (bad input), `404` (unknown id), or `409` (wrong state).

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/tools` | List tool manifests (`?platform=` filters) |
| POST | `/runs` | Start a run (`{"platform": "...", "tools": [...]}` -> `{"run_id": "..."}`) |
| GET | `/runs/{id}` | Run status and per-tool state |
| POST | `/runs/{id}/stop` | Stop running processes in the run |
| GET | `/runs/{id}/artifacts` | List generated artifacts |
| GET | `/runs/{id}/artifacts/{tool_id}/{name}` | Download one artifact |
| WS | `/ws/runs/{id}` | Live event stream (`log`, `status`, `artifact`, `done`, `error`) |