# sysinfo_windows

Read-only Windows system inventory collector for Modular Tool Orchestrator.

## Parameters

| Key | CLI flag | Type | Required | Default |
|---|---|---|---|---|
| `output` | `--output` | `path` | No | `sysinfo.json` |

## Usage

```powershell
python tools/sysinfo_windows/main.py --output sysinfo.json
```

When run through the Runner, the report is written to `ORCHESTRATOR_ARTIFACTS_DIR` (or `sandbox/runs/<run_id>/sysinfo_windows/`). When run standalone, it falls back to `artifacts/sysinfo_windows/`.

## Collected Data

- OS name, version, build, edition, architecture, and hostname
- CPU model, physical/logical core counts, and architecture
- RAM total, available, used, and usage percentage
- Disk volume usage and physical disk drive models
- BIOS manufacturer, version, release date, and serial number
- Network adapters (name, link state, speed, MAC, IPv4/IPv6 addresses)
- Logged-in user sessions and system uptime

## Design and Safety

- Strictly **read-only** local inspection using `psutil`, `winreg`, and read-only PowerShell `Get-CimInstance` queries.
- Never modifies registry entries, system settings, or host files outside the designated artifact directory.
- Permission or WMI/CIM lookup failures are recorded in `partial_errors` and logged as warnings rather than crashing the full inventory.
- Rejects `--output` paths containing `..`, symlinks, or targets outside the artifact directory, and refuses to overwrite existing files.
