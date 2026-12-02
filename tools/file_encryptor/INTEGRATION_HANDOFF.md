# Person 4 integration contract for current Runner

The current Runner's `build_args()` resolves all `type: path` input parameters under `sandbox/` to absolute paths, resolves parameters whose key starts with `output` under the per-tool run folder, and runs each process with `cwd=sandbox/runs/<run_id>/<tool_id>`.

| Tool ID | CLI arguments | Runner parameter value | Expected artifact location |
|---|---|---|---|
| `file_encryptor` | `--target-dir --key --ext` | `target_dir = test_data/<folder>`; `key = env:PERSON4_ENCRYPTOR_KEY` | Runner's per-tool cwd, with encrypted copies under `encrypted/` |
| `python_listener` | `--port --protocol --duration` | scalar values | `connection_log.json` in Runner's per-tool cwd |
| `device_info_collector` | `--output-format --output` | `output` may be omitted or Runner-resolved under per-tool cwd | JSON/CSV in Runner's per-tool cwd |
| `zip_packager` | `--source-dir --output-name` | `source_dir = test_data/<folder>` | ZIP in Runner's per-tool cwd |

Each tool also supports direct local CLI execution. When not launched from `sandbox/runs/...`, default outputs go under `artifacts/<tool_id>/`.

For `file_encryptor`, set the passphrase in the Runner process environment as `PERSON4_ENCRYPTOR_KEY` and pass only `env:PERSON4_ENCRYPTOR_KEY` in the tool parameter. Do not pass a literal passphrase through the API or store it in run history.
