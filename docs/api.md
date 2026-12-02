# Runner REST API

Base URL: `http://127.0.0.1:8000` (localhost only, never `0.0.0.0`).
Allowed browser dev origins: `http://localhost:3000` and `http://127.0.0.1:3000`.

All request and response bodies are JSON unless the endpoint is a WebSocket or file download. Errors use `{"detail": "<message>"}` with HTTP status `400` (invalid platform/tool/parameters/path), `404` (unknown run or artifact), or `409` (invalid state where applicable).

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Runner liveness check (`{"status": "ok"}`) |
| GET | `/tools` | List tool manifests (`?platform=windows\|linux\|android` optional filter) |
| POST | `/runs` | Start a run (`201` -> `{"run_id": "<unique-run-id>"}`) |
| GET | `/runs` | List current Runner runs newest-first (`{"runs": [...]}`) |
| GET | `/runs/{run_id}` | Return run status and per-tool status (`<REDACTED>` secrets) |
| POST | `/runs/{run_id}/stop` | Stop active processes in the run |
| GET | `/runs/{run_id}/artifacts` | List generated artifacts for the run |
| GET | `/runs/{run_id}/artifacts/{tool_id}/{name}` | Download one artifact (`name` may include a relative subpath) |
| WS | `/ws/runs/{run_id}` | Replay/stream run events (`log`, `status`, `artifact`, `done`, `error`) |

## Run & Secret Handling Notes

- `run_id` is unique per run (UUID-based) and does not reset on Runner restart.
- Each `tool_id` may appear only once per run, and concurrent tool processes are capped at `4` with a default `300s` per-tool timeout.
- Sensitive parameter keys (`key`, `password`, `token`, `secret`) are redacted as `"<REDACTED>"` in status responses, history, logs, and events.
- `GET /runs` returns runs held in memory by the current Runner process (newest first) with `run_id`, `platform`, `status`, `created_at`, and per-tool `id`, `status`, and `exit_code` (no raw `params` or secrets).
- WebSocket `/ws/runs/{run_id}` replays buffered events from the start of the run, emits live events with `ts`, `run_id`, `tool_id`, `type`, `level`, and `message`, and closes after the final event.