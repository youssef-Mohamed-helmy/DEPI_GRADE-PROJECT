#!/usr/bin/env python3
"""Read-only Windows active network connection inspector."""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
DEFAULT_OUTPUT_NAME = "connections.json"
DEFAULT_PROTOCOL = "all"
PROTOCOL_KIND_MAP = {
    "tcp": "tcp",
    "udp": "udp",
    "all": "inet",
}


class ToolError(ValueError):
    """Expected validation, environment, or output path error."""


def _is_inside(base: Path, candidate: Path) -> bool:
    return candidate == base or base in candidate.parents


def _has_symlink_component(root: Path, target: Path) -> bool:
    current = target
    while True:
        if current.exists() and current.is_symlink():
            return True
        if current == root or current.parent == current:
            return False
        current = current.parent


def get_artifacts_dir(artifacts_root: Path | None = None) -> Path:
    """Resolve and validate the canonical output directory for this tool."""
    root = (artifacts_root or ARTIFACTS_ROOT).resolve()
    runs_root = (PROJECT_ROOT / "sandbox" / "runs").resolve()
    configured = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR")
    if configured:
        candidate = Path(configured).resolve()
        if not (_is_inside(root, candidate) or _is_inside(runs_root, candidate)):
            raise ToolError("ORCHESTRATOR_ARTIFACTS_DIR must be inside artifacts/ or sandbox/runs/")
    else:
        cwd = Path.cwd().resolve()
        candidate = cwd if _is_inside(runs_root, cwd) else root / "network_conn_checker"
    candidate.mkdir(parents=True, exist_ok=True)
    if candidate.is_symlink():
        raise ToolError("Artifact directory cannot be a symlink")
    return candidate


def resolve_output_path(raw: str | None, artifacts_dir: Path | None = None) -> Path:
    """Resolve --output safely inside the allowed artifacts directory without overwriting."""
    output_dir = get_artifacts_dir(artifacts_dir).resolve()
    supplied = Path(raw) if raw else Path(DEFAULT_OUTPUT_NAME)
    if supplied.is_absolute():
        if _has_symlink_component(output_dir, supplied):
            raise ToolError("--output cannot traverse symlinks")
        output = supplied.resolve()
        if not _is_inside(output_dir, output):
            raise ToolError("Absolute --output must remain inside the run artifact directory")
    else:
        if ".." in supplied.parts:
            raise ToolError("--output must not contain '..' path traversal")
        candidate = output_dir / supplied
        if _has_symlink_component(output_dir, candidate):
            raise ToolError("--output cannot traverse symlinks")
        output = candidate.resolve()
        if not _is_inside(output_dir, output):
            raise ToolError("--output must remain inside the artifacts directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise ToolError(f"Refusing to overwrite existing output: {output}")
    return output


def _resolve_process_name(
    pid: int | None,
    cache: dict[int, tuple[str | None, str | None]],
    partial_errors: list[str],
) -> str | None:
    if pid is None or pid <= 0:
        return None
    if pid in cache:
        return cache[pid][0]
    try:
        name = psutil.Process(pid).name()
        cache[pid] = (name, None)
        return name
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError) as exc:
        err = f"pid {pid} process_name: {exc}"
        cache[pid] = (None, err)
        partial_errors.append(err)
        return None


def _format_addr(addr: Any) -> tuple[str | None, int | None]:
    if not addr:
        return None, None
    ip = getattr(addr, "ip", None)
    port = getattr(addr, "port", None)
    if ip is None and isinstance(addr, tuple) and len(addr) >= 2:
        ip, port = addr[0], addr[1]
    return (str(ip) if ip is not None else None, int(port) if port is not None else None)


def _protocol_label(conn_type: int) -> str:
    if conn_type == socket.SOCK_STREAM:
        return "tcp"
    if conn_type == socket.SOCK_DGRAM:
        return "udp"
    return str(conn_type)


def _family_label(family: int) -> str:
    if family == socket.AF_INET:
        return "IPv4"
    if family == socket.AF_INET6:
        return "IPv6"
    return str(family)


def collect_connections(protocol: str = DEFAULT_PROTOCOL) -> dict[str, Any]:
    """Enumerate active network connections filtered by protocol (tcp/udp/all)."""
    if protocol not in PROTOCOL_KIND_MAP:
        raise ToolError(f"Unsupported protocol '{protocol}'. Allowed: tcp, udp, all")
    kind = PROTOCOL_KIND_MAP[protocol]
    print(f"[INFO] Collecting active network connections (protocol={protocol})...", flush=True)

    partial_errors: list[str] = []
    proc_cache: dict[int, tuple[str | None, str | None]] = {}
    connections: list[dict[str, Any]] = []

    raw_conns = psutil.net_connections(kind=kind)
    for conn in raw_conns:
        local_ip, local_port = _format_addr(conn.laddr)
        remote_ip, remote_port = _format_addr(conn.raddr)
        pid = int(conn.pid) if conn.pid is not None else None
        process_name = _resolve_process_name(pid, proc_cache, partial_errors)
        connections.append(
            {
                "protocol": _protocol_label(conn.type),
                "family": _family_label(conn.family),
                "local_address": local_ip,
                "local_port": local_port,
                "remote_address": remote_ip,
                "remote_port": remote_port,
                "status": conn.status,
                "pid": pid,
                "process_name": process_name,
            }
        )

    connections.sort(
        key=lambda c: (
            c["protocol"],
            c["local_port"] if c["local_port"] is not None else -1,
            c["pid"] if c["pid"] is not None else -1,
        )
    )
    for err in partial_errors:
        print(f"[WARN] Partial access issue: {err}", file=sys.stderr, flush=True)

    return {
        "protocol_filter": protocol,
        "total_connections": len(connections),
        "connections": connections,
        "partial_errors": partial_errors,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def write_json_output(data: dict[str, Any], output: Path) -> None:
    """Write JSON report safely without overwriting existing files."""
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect active Windows network connections (read-only)")
    parser.add_argument(
        "--protocol",
        choices=("tcp", "udp", "all"),
        default=DEFAULT_PROTOCOL,
        help="Protocol filter: tcp, udp, or all (default: all)",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_NAME,
        help="Output filename or Runner-resolved path inside the run artifact directory (default: connections.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name != "nt":
        print("[ERROR] network_conn_checker requires a Windows host", file=sys.stderr, flush=True)
        return 1
    try:
        output = resolve_output_path(args.output)
        report = collect_connections(protocol=args.protocol)
        write_json_output(report, output)
        print(
            f"[INFO] Saved {report['total_connections']} connections to {output}",
            flush=True,
        )
        return 0
    except (ToolError, OSError, psutil.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
