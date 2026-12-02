# python_listener

Local-only TCP/UDP listener for network-detection testing on Windows and Linux.

## CLI (matches Person 4 contract)

```bash
python tools/python_listener/main.py --port 4444 --protocol tcp --duration 30
# UDP variant
python tools/python_listener/main.py --port 4444 --protocol udp --duration 30
```

The listener binds to `127.0.0.1` only, accepts local connections/datagrams for the requested duration, and records timestamps plus source IP/port in `artifacts/python_listener/connection_log.json` when run manually, or the Runner per-tool run folder.

## Design and safety

- Protocol is limited to TCP or UDP; port range is 1024-65535; duration is capped at one hour.
- No public-interface binding, outbound control channel, payload capture, file upload, command handling, or automatic tunnel.
- The JSON artifact contains connection metadata only. It does not store received packet contents.
