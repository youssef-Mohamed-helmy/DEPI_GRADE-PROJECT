# WebSocket Event Contract

Source of truth: `TEAM_INTEGRATION_CONTRACT_v1.1`, Section 7.

## Endpoint

`ws://127.0.0.1:8000/ws/runs/{run_id}`

The Runner accepts only the configured local Frontend origins. Events are replayed from the run's in-memory buffer when a client connects after execution has started. After the final event is sent, the Runner closes the WebSocket normally. A normal close after completion is not a failed run. A reconnect uses the same `run_id` and may replay earlier events, so clients should de-duplicate events before displaying them again.

## Event envelope

Every event uses exactly these fields:

| Field | Type | Rule |
|---|---|---|
| `ts` | integer | Unix timestamp in seconds |
| `run_id` | string | Exact run ID returned by `POST /runs` |
| `tool_id` | string or null | Tool ID for tool events; null for run-wide completion events |
| `type` | string | `log`, `status`, `artifact`, `done`, or `error` |
| `level` | string | `info`, `warning`, or `error` |
| `message` | string | Human-readable text; for artifact events, the artifact-relative name |

## Event meanings

- `status`: a tool state changed. `message` is `queued`, `running`, `done`, `error`, or `stopped`.
- `log`: one stdout/stderr line from a tool. Stderr normally uses `warning` or `error` level.
- `artifact`: a file was registered for the run. `message` is its relative path under that tool's artifact directory (for example `encrypted/sample.txt.enc`), not an absolute path and not a prefixed tool ID.
- `error`: a tool failed, timed out, could not start, or was stopped due to an error. Never include secrets.
- `done`: the overall run finished. `tool_id` must be null and `message` is the overall run status (`done`, `error`, or `stopped`).

## Example

```json
{
  "ts": 1796167615,
  "run_id": "r_123",
  "tool_id": "file_encryptor",
  "type": "log",
  "level": "info",
  "message": "Created one encrypted test copy"
}
```

## Client behavior

1. Start a run with `POST /runs` and retain the returned `run_id`.
2. Connect to `/ws/runs/{run_id}` and render the event time, tool, level, and message.
3. Treat a normal WebSocket close after `done` as successful stream completion.
4. Reconnect to the same run ID when needed and de-duplicate replayed events. A practical event identity is `(run_id, ts, tool_id, type, message)` with a client-side occurrence counter if identical log lines can occur in the same second.
5. Read authoritative current status from `GET /runs/{run_id}`; an HTTP `201` from `POST /runs` only means the run was accepted, not that its tools succeeded.
