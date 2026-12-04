# Runner REST API

Base URL: `http://127.0.0.1:8000` (localhost only, never `0.0.0.0`).
Allowed browser dev origins (REST and WebSocket): `http://localhost:3000` and `http://127.0.0.1:3000`.

All request and response bodies are JSON unless the endpoint is a WebSocket or a file download.
Do not rename or re-case any path or field. Shared names are frozen in `TEAM_INTEGRATION_CONTRACT_v1.md`.

## Conventions

**Errors** use `{"detail": "<message>"}` with:

| Status | Meaning |
|---|---|
| `400` | Invalid platform, tool, parameter or path |
| `404` | Unknown run or artifact |
| `409` | Valid resource in an invalid state. Reserved: the current Runner does not return it (stopping a run that already finished is idempotent and returns `200` with the final state) |

**Statuses** (run and tool): `queued`, `running`, `done`, `error`, `stopped`.
A run is `done` when every tool is `done`, `error` if any tool failed or timed out, and `stopped` if it was stopped.
`201` from `POST /runs` only means the run was accepted, not that the tools succeeded.

**Run IDs** are opaque strings: 32 lowercase hex characters (UUID4 without dashes). They are unique and never repeat after a Runner restart.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Runner liveness check |
| GET | `/tools` | List tool manifests (`?platform=windows\|linux\|android` optional filter) |
| POST | `/runs` | Start a run |
| GET | `/runs` | List the runs held by the current Runner process, newest first |
| GET | `/runs/{run_id}` | Run status and per-tool status |
| POST | `/runs/{run_id}/stop` | Stop all active processes in the run |
| GET | `/runs/{run_id}/artifacts` | List artifacts produced by the run |
| GET | `/runs/{run_id}/artifacts/{tool_id}/{name}` | Download one artifact (`name` may include a relative subpath) |
| WS | `/ws/runs/{run_id}` | Replay and stream run events |

### GET /health

`200` -> `{"status": "ok"}`

### GET /tools

Optional query `platform`: `windows`, `linux` or `android`.
`200` -> array of manifests, exactly as in `tools/<tool_id>/tool.manifest.json` (see `docs/tool-manifest.md`).
Manifests that are unreadable or invalid (not UTF-8 JSON, `id` different from the folder name, missing `platforms`/`entrypoint`, a param without `key`) are skipped and logged by the Runner. Folders starting with `_` are ignored.

### POST /runs

Request:

```json
{
  "platform": "windows",
  "tools": [
    {
      "id": "file_encryptor",
      "params": { "target_dir": "test_data/demo-encrypt", "key": "env:PERSON4_ENCRYPTOR_KEY", "ext": ".enc" }
    },
    { "id": "device_info_collector", "params": { "output_format": "json" } }
  ]
}
```

`201` -> `{"run_id": "5304dd0b265f4f98bc836188cf6df469"}`

Everything is validated before any process starts. `400` when:

- `platform` is not `windows`, `linux` or `android`
- `tools` is empty, a tool ID is unknown or repeated, or the tool does not support the platform
- a param is unknown, missing (required), has the wrong type, is not one of its `choices`, or is an invalid path (see **Parameters and paths**)

Limits: each tool ID may appear once per run, at most 4 tool processes run at the same time (others stay `queued`), and each tool has a 300 second timeout.

### GET /runs/{run_id}

`200`:

```json
{
  "run_id": "5304dd0b265f4f98bc836188cf6df469",
  "platform": "windows",
  "status": "running",
  "created_at": 1796342779,
  "tools": [
    {
      "id": "file_encryptor",
      "params": { "target_dir": "test_data/demo-encrypt", "key": "<REDACTED>" },
      "status": "running",
      "exit_code": null
    }
  ]
}
```

`params` echoes only what the client sent, with secrets redacted. `exit_code` is `null` until the tool process ends. `404` if the run does not exist.

### GET /runs

History for the Frontend. `200`:

```json
{
  "runs": [
    {
      "run_id": "5304dd0b265f4f98bc836188cf6df469",
      "platform": "windows",
      "status": "done",
      "created_at": 1796342779,
      "tools": [
        { "id": "file_encryptor", "status": "done", "exit_code": 0 },
        { "id": "device_info_collector", "status": "done", "exit_code": 0 }
      ]
    }
  ]
}
```

Newest first. No `params` and no secrets. History lives in the Runner's memory: it is empty after a Runner restart (files already written under `sandbox/runs/` stay on disk but are no longer listed). Persistent history would need a versioned contract extension.

### POST /runs/{run_id}/stop

Terminates every running tool in the run together with the processes they started. `200` -> same body as `GET /runs/{run_id}`, with run status `stopped`. Calling it again, or on a run that already finished, returns the current state without error. `404` if the run does not exist.

### GET /runs/{run_id}/artifacts

`200`:

```json
[
  { "tool_id": "device_info_collector", "name": "device_info.json", "size": 2881 },
  { "tool_id": "file_encryptor", "name": "encrypted/sample.txt.enc", "size": 83 }
]
```

A tool's files are registered when that tool finishes, so the list grows during a run (an `artifact` event is sent for each file). `name` is relative to the tool's artifact folder and can contain `/`.

### GET /runs/{run_id}/artifacts/{tool_id}/{name}

Download one file listed above. Use the `tool_id` and `name` returned by the list, and URL-encode each path segment. `404` if the run, tool or file is unknown. Only files the Runner registered can be downloaded.

## Parameters and paths

- Param keys must match the manifest exactly. The Runner turns `target_dir` into the CLI flag `--target-dir`. A `bool` param set to `true` becomes a bare flag and `false` omits it.
- Types: `path` and `string` need a JSON string, `number` a JSON number (not a boolean, not `NaN`), `bool` a JSON boolean. If the manifest defines `choices`, the value must be one of them. Required params cannot be empty. Defaults are applied by the Runner when a param is omitted.
- **Input paths** (`path` params whose key does not start with `output`) are relative to `sandbox/`, for example `test_data/sample.apk`. Absolute paths (`/etc/passwd`, `C:\...`, `C:/...`, `\\server\share`), `..` traversal, empty values and null bytes are rejected with `400` on every OS, and symlinks that point outside `sandbox/` are rejected. A tool receives the resolved absolute path.
- **Output paths** (`path` params whose key starts with `output`) are relative to the tool's artifact folder `sandbox/runs/<run_id>/<tool_id>/` and cannot leave it.
- Non-path outputs such as `zip_packager.output_name` are validated by the tool itself.

## Secrets

- Params whose key contains `key`, `password`, `token` or `secret` are shown as `"<REDACTED>"` in `GET /runs/{run_id}`. History never includes params.
- The actual secret values are also removed from every log line and event. The real values of `PERSON4_ENCRYPTOR_KEY` and of any literal sensitive param are replaced with `<REDACTED>`.
- For `file_encryptor`, the client sends the reference `env:PERSON4_ENCRYPTOR_KEY` and the operator sets the real passphrase in the Runner's environment. The Runner gives it only to the `file_encryptor` process and removes it from every other tool's environment.

## Tool process environment

Each tool runs as a separate process (`shell=False`) with its working directory set to `sandbox/runs/<run_id>/<tool_id>/` and these variables:

| Variable | Value |
|---|---|
| `ORCHESTRATOR_ARTIFACTS_DIR` | Absolute path of the tool's artifact folder. Tools write all outputs here |
| `PYTHONUNBUFFERED` | `1` |
| `PYTHONIOENCODING` | `utf-8` |
| `PYTHONUTF8` | `1` |
| `PERSON4_ENCRYPTOR_KEY` | Only for `file_encryptor`, only when set on the Runner |

stdout lines become `log` events at level `info`, stderr lines at level `warning`. A tool that exits with a non-zero code gets status `error`.
When a run is stopped, a tool times out, or the Runner shuts down, the tool and every process it started are terminated. Processes left behind by a Runner that crashed are cleaned up the next time the Runner starts.

## WebSocket `/ws/runs/{run_id}`

`ws://127.0.0.1:8000/ws/runs/{run_id}`. The Runner sends every event of the run from the beginning (so late or reconnecting clients see the full history), keeps streaming live events, and closes the connection after the final `done` event. A close after completion is normal, not a failure.

Every event has exactly these fields:

```json
{
  "ts": 1796342779,
  "run_id": "5304dd0b265f4f98bc836188cf6df469",
  "tool_id": "device_info_collector",
  "type": "log",
  "level": "info",
  "message": "collecting"
}
```

| Field | Type | Rule |
|---|---|---|
| `ts` | integer | Unix time in seconds |
| `run_id` | string | The ID returned by `POST /runs` |
| `tool_id` | string or null | `null` only for the run-wide `done` event |
| `type` | string | `log`, `status`, `artifact`, `done`, `error` |
| `level` | string | `info`, `warning`, `error` |
| `message` | string | Text. For `status` the new state, for `artifact` the relative name, for `done` the final run status |

- `status`: a tool changed state (`running`, `done`, `error`, `stopped`).
- `log`: one stdout (`info`) or stderr (`warning`) line.
- `artifact`: a file was registered for the tool.
- `error`: a tool failed to start, exited with a non-zero code, or timed out (level `error`).
- `done`: the whole run finished. `tool_id` is `null` and `message` is `done`, `error` or `stopped`.

Typical order for one tool: `status running` -> `log`... -> `artifact`... -> `status done` -> `done`. With several tools the events interleave.

Rejected connections: an `Origin` that is not an allowed dev origin is refused during the handshake. An unknown `run_id` is accepted and then closed with code `4404`.
When reconnecting, use the same `run_id` and ignore events you already displayed.