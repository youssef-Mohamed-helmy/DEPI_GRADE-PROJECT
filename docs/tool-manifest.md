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
- `path`: the client sends **sandbox-relative** paths (for example `test_data/sample.apk`). Absolute paths (including Windows `C:\...` and UNC `\\server\share`), `..` traversal, empty values and symlinks that leave the allowed root are rejected with `400` on every OS. Input paths (key does not start with `output`) resolve inside `sandbox/` (file-based test inputs under `sandbox/test_data/`) and the tool receives the absolute resolved path. Parameters whose key starts with `output` resolve inside that tool's run artifact directory (`sandbox/runs/<run_id>/<tool_id>/`).
- `string`: passed as `--<flag> <value>`.
- `number`: integer or float (not boolean), passed as `--<flag> <value>`.
- `bool`: passed as `--<flag>` when `true`; omitted when `false`.
- `choices`: optional non-empty list of allowed values of the parameter's type (for UI selection and validation).
  - It must match exactly what the tool CLI accepts, for example the `choices=` of its `argparse` option.
  - If `default` is set, it must be one of the `choices`.
  - The Runner rejects any other value with `400` (`<key> must be one of [...]`) before starting a process. The Frontend validates the same list.
  - Use it only for single-valued parameters. A comma-separated list such as `persistence_checker.sections` must **not** declare `choices`: the tool validates each item itself and lists the allowed items in its README.
  - The manifest validator in `tests/` enforces these rules.
- Any `default` must match the CLI default.

## Value types and empty values

| Type | JSON value sent by the client |
|---|---|
| `path`, `string` | string |
| `number` | integer or float (not `true`/`false`, not `NaN`) |
| `bool` | `true` or `false` |

A wrong type is rejected with `400`. An empty string or `null` means "not provided": the parameter is skipped, and it is an error when the parameter is `required`. Defaults are applied by the Runner when a parameter is omitted, so the manifest default must equal the CLI default.

## Secrets

A parameter whose key contains `key`, `password`, `token` or `secret` is sensitive: it is shown as `<REDACTED>` in API responses, history, logs and events. Prefer sending a reference such as `env:PERSON4_ENCRYPTOR_KEY` over the real value, and never commit or print a secret.

## What the tool receives

- Working directory: `sandbox/runs/<run_id>/<tool_id>/`.
- Environment: `ORCHESTRATOR_ARTIFACTS_DIR` (absolute path of that folder; write all outputs there), `PYTHONUNBUFFERED=1`, `PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1`. When run manually, a tool may use its documented local artifacts fallback.
- stdout lines are shown as `info` logs and stderr lines as `warning` logs. Flush output so it streams live.
- Exit code `0` only on success and non-zero on any failure. Never save an error message as a successful result.
- Never write into another tool's folder or into the source test folder.

## Invalid manifests

The file must be valid **UTF-8** JSON. Do not create it with PowerShell `>` or `Out-File`, which write UTF-16; save it from your editor as UTF-8. The Runner skips (and logs) a manifest that is unreadable, whose `id` differs from its folder name, that has no `platforms` list or `entrypoint`, or that has a parameter without a `key`. The tool then does not appear in `GET /tools`. `entrypoint` must stay inside the tool folder.

## Checklist for every manifest

- [ ] Valid UTF-8 JSON, `id` equals the folder name
- [ ] `platforms` only `windows` / `linux` / `android`, `runtime` is `python3`, `entrypoint` is `main.py`
- [ ] Every parameter has `key` (snake_case), `type` and `required`
- [ ] Every `default` has the right type and equals the CLI default
- [ ] Every `choices` list equals what the CLI accepts and contains the `default`
- [ ] Keys match the CLI flags after `_` -> `-`