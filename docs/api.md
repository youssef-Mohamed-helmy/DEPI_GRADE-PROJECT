# Runner REST API

Base URL: `http://127.0.0.1:8000` (loopback only; never bind to `0.0.0.0`). All request and response bodies are JSON unless an endpoint is a WebSocket or file download. Error responses use `{"detail":"clear error description"}`.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Runner liveness |
| GET | `/tools` | List tool manifests; optional `?platform=windows`, `?platform=linux`, or `?platform=android` filter |
| POST | `/runs` | Start a run and return `{"run_id":"..."}` with HTTP 201 |
| GET | `/runs` | List in-memory run history, newest first; does not include raw params or secrets |
| GET | `/runs/{run_id}` | Run status and per-tool state; sensitive parameter values are redacted |
| POST | `/runs/{run_id}/stop` | Stop active processes in the run |
| GET | `/runs/{run_id}/artifacts` | List registered generated artifacts |
| GET | `/runs/{run_id}/artifacts/{tool_id}/{name}` | Download one registered artifact; `name` may include a relative subpath |
| WS | `/ws/runs/{run_id}` | Replay and stream `log`, `status`, `artifact`, `done`, and `error` events |

## Run request

```json
{
  "platform": "linux",
  "tools": [
    {
      "id": "device_info_collector",
      "params": {"output_format": "json"}
    }
  ]
}
```

Platforms are exactly `windows`, `linux`, and `android`. Every selected tool must advertise the platform in its manifest. A tool ID may appear only once in a run. Parameter keys must exactly match the manifest. Unknown keys and missing required values are rejected before processes start. The current Runner caps concurrent child processes at four.

## History response

`GET /runs` returns runs held by the current Runner process, newest first:

```json
{
  "runs": [
    {
      "run_id": "r_example",
      "platform": "linux",
      "status": "done",
      "created_at": 1796167615,
      "tools": [
        {"id": "device_info_collector", "status": "done", "exit_code": 0}
      ]
    }
  ]
}
```

History is in memory and is not persisted across Runner restarts in this MVP.

## Status and errors

Run/tool statuses are `queued`, `running`, `done`, `error`, or `stopped`. HTTP 400 is used for invalid platform/tool/parameters/paths, 404 for unknown runs or artifacts, and 409 for valid resources in invalid states where applicable. A `201` response only confirms run acceptance; inspect status/events for tool completion.

Secrets such as keys, passwords, tokens, and secret values must never appear unredacted in API responses, history, WebSocket events, or logs. Artifact listing and downloads expose only files registered inside the run's per-tool artifact directory.
