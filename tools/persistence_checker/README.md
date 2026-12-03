# persistence_checker

Read-only Windows persistence location inspector for Modular Tool Orchestrator.

## Parameters

| Key | CLI flag | Type | Required | Default |
|---|---|---|---|---|
| `sections` | `--sections` | `string` | No | `registry,tasks,startup` |
| `output` | `--output` | `path` | No | `persistence.json` |

`--sections` accepts any comma-separated subset of `registry`, `tasks`, and `startup`.

## Usage

```powershell
python tools/persistence_checker/main.py --sections registry,tasks,startup --output persistence.json
python tools/persistence_checker/main.py --sections registry,startup --output persistence.json
```

When run through the Runner, the report is written to `ORCHESTRATOR_ARTIFACTS_DIR` (or `sandbox/runs/<run_id>/persistence_checker/`). When run standalone, it falls back to `artifacts/persistence_checker/`.

## Inspected Locations

- **Registry:** `HKLM` and `HKCU` `Software\Microsoft\Windows\CurrentVersion\Run` and `RunOnce` (including `WOW6432Node`)
- **Scheduled Tasks:** Read-only task enumeration via PowerShell `Get-ScheduledTask` (with `schtasks /query` fallback)
- **Startup Folders:** Current user (`%APPDATA%\...\Startup`) and All Users (`%ProgramData%\...\Startup`)

## Design and Safety

- Strictly **read-only**: never creates, modifies, enables, disables, or deletes Registry entries, Scheduled Tasks, or Startup items.
- Gracefully records permission-denied sources in `partial_errors` instead of crashing.
- Rejects invalid `--sections` values, `--output` paths containing `..` or symlinks, and refuses to overwrite existing files.
