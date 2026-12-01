# Tool Manifest Specification

Every tool folder under `tools/<id>/` contains a `tool.manifest.json` file (folders starting with `_` are ignored).

## Fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | `string` | Yes | Matches the folder name under `tools/` |
| `name` | `string` | Yes | Display name in the UI |
| `platforms` | `string[]` | Yes | Subset of `["windows", "linux", "android"]` |
| `entrypoint` | `string` | Yes | Script filename relative to `tools/<id>/` (e.g. `main.py`) |
| `runtime` | `string` | Yes | `"python3"` |
| `params` | `object[]` | Yes | Parameter definitions (`key`, `type`, `required`, `default`) |
| `outputs` | `string[]` | Yes | Subset of `["log_stream", "files"]` |

## Parameter Types

- `path`: input paths must stay inside `sandbox/`; `output*` paths must stay inside the run output folder.
- `string`: passed as `--<flag> <value>`.
- `number`: integer or float (not boolean), passed as `--<flag> <value>`.
- `bool`: passed as `--<flag>` when true.