#!/usr/bin/env python3
"""Read-only Windows system inventory collector outputting JSON."""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
DEFAULT_OUTPUT_NAME = "sysinfo.json"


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
        candidate = cwd if _is_inside(runs_root, cwd) else root / "sysinfo_windows"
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


def _read_reg_values(hive: int, subkey: str, value_names: tuple[str, ...]) -> dict[str, Any]:
    """Read a set of registry values in read-only mode."""
    import winreg

    result: dict[str, Any] = {}
    with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
        for name in value_names:
            try:
                value, _ = winreg.QueryValueEx(key, name)
                result[name] = value
            except OSError:
                continue
    return result


def _run_powershell_json(script: str, timeout: int = 8) -> Any:
    """Run a read-only PowerShell snippet returning JSON."""
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        raise OSError(completed.stderr.strip() or f"PowerShell exited with code {completed.returncode}")
    raw = completed.stdout.strip()
    if not raw:
        return None
    return json.loads(raw)


def _collect_os_info(partial_errors: list[str]) -> dict[str, Any]:
    info: dict[str, Any] = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "hostname": socket.gethostname(),
        "build": None,
        "product_name": None,
        "display_version": None,
    }
    try:
        winver = sys.getwindowsversion()  # type: ignore[attr-defined]
        info["build"] = str(winver.build)
    except AttributeError:
        pass
    try:
        import winreg

        reg_vals = _read_reg_values(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            ("ProductName", "DisplayVersion", "CurrentBuildNumber", "UBR"),
        )
        if reg_vals.get("ProductName"):
            info["product_name"] = str(reg_vals["ProductName"])
        if reg_vals.get("DisplayVersion"):
            info["display_version"] = str(reg_vals["DisplayVersion"])
        if reg_vals.get("CurrentBuildNumber"):
            ubr = reg_vals.get("UBR")
            build = str(reg_vals["CurrentBuildNumber"])
            info["build"] = f"{build}.{ubr}" if ubr is not None else build
    except (ImportError, OSError) as exc:
        partial_errors.append(f"os_registry: {exc}")
    return info


def _collect_cpu_info(partial_errors: list[str]) -> dict[str, Any]:
    model = platform.processor() or platform.uname().processor or "Unknown"
    try:
        import winreg

        reg_vals = _read_reg_values(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ("ProcessorNameString",),
        )
        if reg_vals.get("ProcessorNameString"):
            model = str(reg_vals["ProcessorNameString"]).strip()
    except (ImportError, OSError) as exc:
        partial_errors.append(f"cpu_registry: {exc}")
    return {
        "model": model,
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "architecture": platform.machine(),
    }


def _collect_disks(partial_errors: list[str]) -> dict[str, Any]:
    volumes: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        if part.mountpoint in seen_mounts:
            continue
        seen_mounts.add(part.mountpoint)
        try:
            usage = psutil.disk_usage(part.mountpoint)
            volumes.append(
                {
                    "device": part.device,
                    "mountpoint": part.mountpoint,
                    "filesystem": part.fstype,
                    "total_bytes": int(usage.total),
                    "used_bytes": int(usage.used),
                    "free_bytes": int(usage.free),
                    "percent_used": float(usage.percent),
                }
            )
        except (OSError, PermissionError) as exc:
            partial_errors.append(f"disk_usage({part.mountpoint}): {exc}")

    physical_drives: list[dict[str, Any]] = []
    try:
        data = _run_powershell_json(
            "Get-CimInstance Win32_DiskDrive | "
            "Select-Object Model,InterfaceType,MediaType,Size | ConvertTo-Json -Compress"
        )
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    physical_drives.append(
                        {
                            "model": item.get("Model"),
                            "interface_type": item.get("InterfaceType"),
                            "media_type": item.get("MediaType"),
                            "size_bytes": item.get("Size"),
                        }
                    )
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        partial_errors.append(f"physical_disks_cim: {exc}")

    return {"volumes": volumes, "physical_drives": physical_drives}


def _collect_bios(partial_errors: list[str]) -> dict[str, Any]:
    bios: dict[str, Any] = {
        "manufacturer": None,
        "version": None,
        "release_date": None,
        "serial_number": None,
    }
    try:
        import winreg

        reg_vals = _read_reg_values(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\BIOS",
            ("SystemManufacturer", "BIOSVendor", "BIOSVersion", "BIOSReleaseDate"),
        )
        bios["manufacturer"] = reg_vals.get("BIOSVendor") or reg_vals.get("SystemManufacturer")
        bios["version"] = reg_vals.get("BIOSVersion")
        bios["release_date"] = reg_vals.get("BIOSReleaseDate")
    except (ImportError, OSError) as exc:
        partial_errors.append(f"bios_registry: {exc}")

    try:
        data = _run_powershell_json(
            "Get-CimInstance Win32_BIOS | "
            "Select-Object Manufacturer,SMBIOSBIOSVersion,SerialNumber,ReleaseDate | ConvertTo-Json -Compress"
        )
        if isinstance(data, dict):
            bios["manufacturer"] = data.get("Manufacturer") or bios["manufacturer"]
            bios["version"] = data.get("SMBIOSBIOSVersion") or bios["version"]
            bios["serial_number"] = data.get("SerialNumber")
            if data.get("ReleaseDate") and not bios["release_date"]:
                bios["release_date"] = str(data.get("ReleaseDate"))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        partial_errors.append(f"bios_cim: {exc}")
    return bios


def _collect_network_adapters(partial_errors: list[str]) -> list[dict[str, Any]]:
    adapters: list[dict[str, Any]] = []
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except (OSError, psutil.Error) as exc:
        partial_errors.append(f"network_adapters: {exc}")
        return adapters

    af_link = getattr(psutil, "AF_LINK", None)
    for name, entries in sorted(addrs.items()):
        mac_address: str | None = None
        ip_addresses: list[dict[str, str]] = []
        for entry in entries:
            if af_link is not None and entry.family == af_link:
                mac_address = entry.address
            elif entry.family == socket.AF_INET:
                ip_addresses.append({"family": "IPv4", "address": entry.address})
            elif entry.family == socket.AF_INET6:
                ip_addresses.append({"family": "IPv6", "address": entry.address})
        stat = stats.get(name)
        adapters.append(
            {
                "name": name,
                "is_up": bool(stat.isup) if stat else None,
                "speed_mbps": int(stat.speed) if stat else None,
                "mac_address": mac_address,
                "addresses": ip_addresses,
            }
        )
    return adapters


def _collect_logged_in_users(partial_errors: list[str]) -> list[dict[str, Any]]:
    users: list[dict[str, Any]] = []
    try:
        for user in psutil.users():
            users.append(
                {
                    "name": user.name,
                    "terminal": user.terminal,
                    "host": user.host,
                    "started_at": datetime.fromtimestamp(user.started, tz=timezone.utc).isoformat()
                    if user.started
                    else None,
                }
            )
    except (OSError, psutil.Error) as exc:
        partial_errors.append(f"logged_in_users: {exc}")
    return users


def collect_sysinfo() -> dict[str, Any]:
    """Collect read-only Windows host system inventory."""
    partial_errors: list[str] = []
    memory = psutil.virtual_memory()
    print("[INFO] Collecting OS, CPU, and memory inventory...", flush=True)
    os_info = _collect_os_info(partial_errors)
    cpu_info = _collect_cpu_info(partial_errors)

    print("[INFO] Collecting disks and BIOS metadata...", flush=True)
    disks_info = _collect_disks(partial_errors)
    bios_info = _collect_bios(partial_errors)

    print("[INFO] Collecting network adapters and logged-in users...", flush=True)
    adapters = _collect_network_adapters(partial_errors)
    users = _collect_logged_in_users(partial_errors)

    for err in partial_errors:
        print(f"[WARN] Partial access/collection issue: {err}", file=sys.stderr, flush=True)

    return {
        "os": os_info,
        "cpu": cpu_info,
        "memory": {
            "total_bytes": int(memory.total),
            "available_bytes": int(memory.available),
            "used_bytes": int(memory.used),
            "percent_used": float(memory.percent),
        },
        "disks": disks_info,
        "bios": bios_info,
        "network_adapters": adapters,
        "logged_in_users": users,
        "uptime_seconds": max(0, int(time.time() - psutil.boot_time())),
        "partial_errors": partial_errors,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def write_json_output(data: dict[str, Any], output: Path) -> None:
    """Write JSON report safely without overwriting existing files."""
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect read-only Windows system information")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_NAME,
        help="Output filename or Runner-resolved path inside the run artifact directory (default: sysinfo.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name != "nt":
        print("[ERROR] sysinfo_windows requires a Windows host", file=sys.stderr, flush=True)
        return 1
    try:
        output = resolve_output_path(args.output)
        report = collect_sysinfo()
        write_json_output(report, output)
        print(f"[INFO] Saved Windows system inventory to {output}", flush=True)
        return 0
    except (ToolError, OSError, psutil.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
