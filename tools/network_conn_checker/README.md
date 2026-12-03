# network_conn_checker

Read-only Windows active network connection inspector for Modular Tool Orchestrator.

## Parameters

| Key | CLI flag | Type | Required | Default | Choices |
|---|---|---|---|---|---|
| `protocol` | `--protocol` | `string` | No | `all` | `tcp`, `udp`, `all` |
| `output` | `--output` | `path` | No | `connections.json` | — |

## Usage

```powershell
python tools/network_conn_checker/main.py --protocol all --output connections.json
python tools/network_conn_checker/main.py --protocol tcp --output tcp_connections.json
```

When run through the Runner, the report is written to `ORCHESTRATOR_ARTIFACTS_DIR` (or `sandbox/runs/<run_id>/network_conn_checker/`). When run standalone, it falls back to `artifacts/network_conn_checker/`.

## Collected Data

- Protocol (`tcp` / `udp`) and address family (`IPv4` / `IPv6`)
- Local and remote IP addresses and ports
- Socket state (`LISTEN`, `ESTABLISHED`, `NONE`, etc.)
- Owning process `pid` and `process_name`

## Design and Safety

- Strictly **read-only** socket and process lookup using `psutil.net_connections`.
- Never opens sockets, transmits traffic, terminates connections, or modifies firewall rules.
- Gracefully handles permission-denied owning processes by recording `partial_errors` while keeping the connection entry.
- Rejects `--output` paths containing `..`, symlinks, or targets outside the artifact directory, and refuses to overwrite existing files.
