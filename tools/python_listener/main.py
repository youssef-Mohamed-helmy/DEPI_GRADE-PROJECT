#!/usr/bin/env python3
"""Loopback-only TCP/UDP connection-event listener for local detection tests."""
from __future__ import annotations

import argparse
import json
import os
import selectors
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"


class ListenerError(ValueError):
    """Expected listener validation or runtime error."""


def _inside(base: Path, candidate: Path) -> bool:
    return candidate == base or base in candidate.parents


def get_artifacts_dir(artifacts_root: Path | None = None) -> Path:
    root = (artifacts_root or ARTIFACTS_ROOT).resolve()
    runs_root = (PROJECT_ROOT / "sandbox" / "runs").resolve()
    configured = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR")
    if configured:
        candidate = Path(configured).resolve()
        if not (_inside(root, candidate) or _inside(runs_root, candidate)):
            raise ListenerError("ORCHESTRATOR_ARTIFACTS_DIR must be inside artifacts/ or sandbox/runs/")
    else:
        cwd = Path.cwd().resolve()
        candidate = cwd if _inside(runs_root, cwd) else root / "python_listener"
    candidate.mkdir(parents=True, exist_ok=True)
    if candidate.is_symlink():
        raise ListenerError("Artifact directory cannot be a symlink")
    return candidate


def validate_options(port: int, protocol: str, duration: float) -> None:
    if not 1024 <= port <= 65535:
        raise ListenerError("--port must be between 1024 and 65535")
    if protocol not in {"tcp", "udp"}:
        raise ListenerError("--protocol must be tcp or udp")
    if not 0.1 <= duration <= 3600:
        raise ListenerError("--duration must be between 0.1 and 3600 seconds")


def listen(port: int, protocol: str, duration: float, artifacts_dir: Path | None = None) -> Path:
    validate_options(port, protocol, duration)
    out_dir = get_artifacts_dir(artifacts_dir)
    output = out_dir / "connection_log.json"
    if output.exists() or output.is_symlink():
        raise ListenerError("connection_log.json already exists; use a new per-run artifacts directory")

    sock_type = socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM
    server = socket.socket(socket.AF_INET, sock_type)
    selector = selectors.DefaultSelector()
    events: list[dict[str, object]] = []
    try:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", port))
        if protocol == "tcp":
            server.listen(32)
        server.setblocking(False)
        selector.register(server, selectors.EVENT_READ)
        print(f"[INFO] Listening locally on 127.0.0.1:{port}/{protocol} for {duration:g}s", flush=True)
        end_time = time.monotonic() + duration
        while time.monotonic() < end_time:
            timeout = min(0.25, max(0.0, end_time - time.monotonic()))
            for key, _ in selector.select(timeout):
                if protocol == "tcp":
                    conn, address = key.fileobj.accept()
                    try:
                        _record_event(events, protocol, address, conn.getsockname())
                    finally:
                        conn.close()
                else:
                    _payload, address = key.fileobj.recvfrom(2048)
                    _record_event(events, protocol, address, key.fileobj.getsockname())
    finally:
        selector.close()
        server.close()

    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump({"protocol": protocol, "bind_address": "127.0.0.1", "port": port, "duration_seconds": duration, "events": events}, handle, indent=2)
        handle.write("\n")
    print(f"[INFO] Recorded {len(events)} local event(s) in {output}", flush=True)
    return output


def _record_event(events: list[dict[str, object]], protocol: str, source: tuple, local: tuple) -> None:
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "protocol": protocol,
        "source_ip": str(source[0]),
        "source_port": int(source[1]),
        "local_ip": str(local[0]),
        "local_port": int(local[1]),
    }
    events.append(event)
    print(f"[INFO] {protocol.upper()} from {event['source_ip']}:{event['source_port']} at {event['timestamp']}", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local-only TCP/UDP connection listener")
    parser.add_argument("--port", type=int, default=4444)
    parser.add_argument("--protocol", choices=("tcp", "udp"), default="tcp")
    parser.add_argument("--duration", type=float, default=30.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        listen(args.port, args.protocol, args.duration)
        return 0
    except (ListenerError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
