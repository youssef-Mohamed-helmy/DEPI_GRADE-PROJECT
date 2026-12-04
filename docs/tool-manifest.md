# Tool Manifest Specification

Every `tools/<id>/` directory contains `main.py`, `tool.manifest.json`, and `README.md`. Directories beginning with `_` are ignored by discovery.

## Top-level fields

| Field | Type | Required | Rule |
|---|---|---|---|
| `id` | string | Yes | Must exactly match the tool directory name |
| `name` | string | Yes | Non-empty human-readable display name |
| `platforms` | string array | Yes | Non-empty subset of `windows`, `linux`, `android` |
| `entrypoint` | string | Yes | `main.py` for this MVP |
| `runtime` | string | Yes | `python3` |
| `params` | object array | Yes | Parameter definitions described below |
| `outputs` | string array | Yes | Current values: `log_stream`, `files` |

## Parameter fields

Every parameter must contain `key`, `type`, and `required`. Optional metadata includes `default` and `choices`.

| Field | Type | Rule |
|---|---|---|
| `key` | string | Unique lowercase `snake_case` name; maps to CLI `--kebab-case` |
| `type` | string | One of `path`, `string`, `number`, `bool` |
| `required` | boolean | Whether the caller must supply a value if there is no default |
| `default` | type-dependent | Must match the parameter type and the CLI fallback |
| `choices` | array | Optional UI metadata; values must match the parameter type and the actual CLI accepted values |

`number` accepts integers or floats but never booleans. `bool=true` becomes a standalone CLI flag; `false` omits the flag. A `default` used by the Frontend must match the CLI behavior when the parameter is omitted, and when `choices` exists the default must be one of the choices.

## Path handling

The API accepts sandbox-relative paths, not arbitrary absolute machine paths. Input paths resolve inside `sandbox/` (file-based test inputs should remain inside `sandbox/test_data/`). Path parameters whose keys begin with `output` resolve inside that tool's `sandbox/runs/<run_id>/<tool_id>/` directory. Absolute paths, traversal, and symlink escapes are rejected. A directly invoked tool must enforce its own input/output boundaries too.

## Example

```json
{
  "id": "device_info_collector",
  "name": "Local Device Information Collector",
  "platforms": ["windows", "linux"],
  "entrypoint": "main.py",
  "runtime": "python3",
  "params": [
    {"key": "output_format", "type": "string", "required": false, "default": "json", "choices": ["json", "csv"]}
  ],
  "outputs": ["log_stream", "files"]
}
```
