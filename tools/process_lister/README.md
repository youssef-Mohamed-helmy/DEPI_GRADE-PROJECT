# process_lister

Read-only Windows running process inventory tool for Modular Tool Orchestrator.

## Parameters

| Key | CLI flag | Type | Required | Default |
|---|---|---|---|---|
| `hash` | `--hash` | `bool` | No | `false` |
| `output` | `--output` | `path` | No | `processes.json` |

## Usage

```powershell
python tools/process_lister/main.py --output processes.json
python tools/process_lister/main.py --hash --output processes.json
```

When run through the Runner, the report is written to `ORCHESTRATOR_ARTIFACTS_DIR` (or `sandbox/runs/<run_id>/process_lister/`). When run standalone, it falls back to `artifacts/process_lister/`.

## Collected Data

- Process `pid`, `name`, executable `path`, `cmdline`, `username`, and `status`
- Optional `sha256` digest of each accessible executable when `--hash` is enabled
- Summary counts (`total_processes`, `hashed_count`, `access_denied_count`) and `partial_errors`

## Design and Safety

- Strictly **read-only** process enumeration using `psutil` and `hashlib`.
- Does not terminate, suspend, inject into, or modify any running process.
- Gracefully handles `AccessDenied`, `NoSuchProcess`, and unreadable system binaries by recording `access_errors` / `partial_errors` instead of crashing.
- Rejects `--output` paths containing `..`, symlinks, or targets outside the artifact directory, and refuses to overwrite existing files.
