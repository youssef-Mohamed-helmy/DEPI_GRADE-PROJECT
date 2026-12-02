# device_info_collector

Collects a local Windows/Linux baseline inventory in JSON or CSV format.

## CLI (matches Person 4 contract)

```bash
python tools/device_info_collector/main.py --output-format json --output device_info.json
python tools/device_info_collector/main.py --output-format csv --output device_info.csv
```

The output is written under `artifacts/device_info_collector/` (or the Runner-provided `ORCHESTRATOR_ARTIFACTS_DIR`). The inventory includes OS version, hostname, current user, CPU model/counts, RAM, disk volumes, network interface names/status/IP addresses, uptime, and collection timestamp.

## Design and safety

- Read-only local inspection using `platform`, `psutil`, and `socket`.
- No network requests, uploads, Android ID, device serial, location, process command lines, or file-system crawling.
- The user and hostname/network details can be identifying; keep generated reports local and share them only when authorized.
- Output paths must be relative to the artifacts directory; existing files are never overwritten.
