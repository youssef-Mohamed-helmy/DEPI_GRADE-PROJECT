#!/usr/bin/env python3
"""Local Windows/Linux host baseline collector with JSON and CSV output."""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import platform
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"


class CollectorError(ValueError):
    """Expected output path or collection error."""


def _inside(base: Path, candidate: Path) -> bool:
    return candidate == base or base in candidate.parents


def get_artifacts_dir(artifacts_root: Path | None = None) -> Path:
    root = (artifacts_root or ARTIFACTS_ROOT).resolve()
    runs_root = (PROJECT_ROOT / "sandbox" / "runs").resolve()
    configured = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR")
    if configured:
        candidate = Path(configured).resolve()
        if not (_inside(root, candidate) or _inside(runs_root, candidate)):
            raise CollectorError("ORCHESTRATOR_ARTIFACTS_DIR must be inside artifacts/ or sandbox/runs/")
    else:
        cwd = Path.cwd().resolve()
        candidate = cwd if _inside(runs_root, cwd) else root / "device_info_collector"
    candidate.mkdir(parents=True, exist_ok=True)
    if candidate.is_symlink():
        raise CollectorError("Artifact directory cannot be a symlink")
    return candidate


def _cpu_model() -> str:
    value = platform.processor() or platform.uname().processor
    if value:
        return value
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith(("model name", "hardware")) and ":" in line:
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except (ImportError, OSError):
            pass
    return "Unknown"


def collect_info() -> dict[str, Any]:
    memory = psutil.virtual_memory()
    disks: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    for partition in psutil.disk_partitions(all=False):
        if partition.mountpoint in seen_mounts:
            continue
        seen_mounts.add(partition.mountpoint)
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            disks.append({
                "device": partition.device,
                "mountpoint": partition.mountpoint,
                "filesystem": partition.fstype,
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
            })
        except (OSError, PermissionError):
            continue

    interfaces: list[dict[str, Any]] = []
    addresses = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    for name, values in sorted(addresses.items()):
        address_list = []
        for item in values:
            if item.family in (socket.AF_INET, socket.AF_INET6):
                address_list.append({"family": "IPv4" if item.family == socket.AF_INET else "IPv6", "address": item.address})
        interfaces.append({"name": name, "is_up": bool(stats[name].isup) if name in stats else None, "addresses": address_list})

    return {
        "platform": platform.system(),
        "os_version": platform.platform(),
        "hostname": socket.gethostname(),
        "current_user": getpass.getuser(),
        "cpu_model": _cpu_model(),
        "logical_cpu_count": psutil.cpu_count(logical=True),
        "physical_cpu_count": psutil.cpu_count(logical=False),
        "ram_total_bytes": int(memory.total),
        "ram_available_bytes": int(memory.available),
        "disks": disks,
        "network_interfaces": interfaces,
        "uptime_seconds": max(0, int(time.time() - psutil.boot_time())),
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def resolve_output_path(raw: str | None, output_format: str, artifacts_dir: Path | None = None) -> Path:
    default_name = "device_info.json" if output_format == "json" else "device_info.csv"
    output_dir = get_artifacts_dir(artifacts_dir).resolve()
    supplied = Path(raw) if raw else Path(default_name)
    if supplied.is_absolute():
        output = supplied.resolve()
        if not _inside(output_dir, output):
            raise CollectorError("absolute --output must remain inside the Runner's per-run output directory")
    else:
        if ".." in supplied.parts:
            raise CollectorError("--output must remain inside the artifacts directory")
        output = (output_dir / supplied).resolve()
        if not _inside(output_dir, output):
            raise CollectorError("--output must remain inside the artifacts directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise CollectorError(f"Refusing to overwrite existing output: {output}")
    return output


def write_output(data: dict[str, Any], output: Path, output_format: str) -> None:
    if output_format == "json":
        with output.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        return
    with output.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["field", "value"])
        for key, value in data.items():
            rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
            writer.writerow([key, rendered])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect local Windows/Linux baseline information")
    parser.add_argument("--output-format", choices=("json", "csv"), default="json")
    parser.add_argument("--output", default=None, help="output file name, or Runner-resolved absolute path inside this run's output folder")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        output = resolve_output_path(args.output, args.output_format)
        data = collect_info()
        write_output(data, output, args.output_format)
        print(f"[INFO] Saved local baseline inventory to {output}", flush=True)
        return 0
    except (CollectorError, OSError, psutil.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
