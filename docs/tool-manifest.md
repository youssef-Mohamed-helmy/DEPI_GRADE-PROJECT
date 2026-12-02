# Tool Manifest Specification

Every tool folder under `tools/<id>/` contains a valid UTF-8 `tool.manifest.json` file (folders starting with `_` are ignored).

## Fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | `string` | Yes | Exact match with the tool folder name under `tools/` |
| `name` | `string` | Yes | Human-readable display name |
| `platforms` | `string[]` | Yes | Subset of `["windows", "linux", "android"]` |
| `entrypoint` | `string` | Yes | Path relative to the tool folder (e.g. `main.py`) |
| `runtime` | `string` | Yes | `"python3"` |
| `params` | `object[]` | Yes | Parameter definitions (`key`, `type`, `required`, optional `default`, optional `choices`) |
| `outputs` | `string[]` | Yes | Subset of `["log_stream", "files"]` |

## Parameter Rules & CLI Mapping

- Parameter keys use `snake_case` and map to CLI flags by replacing `_` with `-` (for example, `output_format` -> `--output-format`).
- `path`: input paths must resolve inside `sandbox/` (file-based test inputs under `sandbox/test_data/`); parameters whose key starts with `output` resolve inside that tool's run artifact directory (`sandbox/runs/<run_id>/<tool_id>/`). Cross-platform Windows paths and symlinks escaping the allowed root are rejected.
- `string`: passed as `--<flag> <value>`.
- `number`: integer or float (not boolean), passed as `--<flag> <value>`.
- `bool`: passed as `--<flag>` when `true`; omitted when `false`.
- `choices`: optional list of allowed values (for UI selection and validation); must match what the tool CLI accepts and align with manifest validation (`tests/`). Any `default` must match the CLI default.