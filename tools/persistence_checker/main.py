#!/usr/bin/env python3
"""Read-only Windows persistence location inspector (Registry Run keys, Scheduled Tasks, Startup folders)."""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
DEFAULT_OUTPUT_NAME = "persistence.json"
DEFAULT_SECTIONS = "registry,tasks,startup"
ALLOWED_SECTIONS = ("registry", "tasks", "startup")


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
        candidate = cwd if _is_inside(runs_root, cwd) else root / "persistence_checker"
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


def parse_sections(raw: str) -> list[str]:
    """Validate comma-separated --sections against registry,tasks,startup."""
    items = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if not items:
        raise ToolError("--sections must specify at least one of: registry, tasks, startup")
    invalid = [item for item in items if item not in ALLOWED_SECTIONS]
    if invalid:
        raise ToolError(f"Invalid --sections value(s): {', '.join(invalid)}. Allowed: registry, tasks, startup")
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return deduped


def inspect_registry_run_keys(partial_errors: list[str]) -> list[dict[str, Any]]:
    """Read HKLM/HKCU Run and RunOnce registry keys without modifying anything."""
    import winreg

    targets = (
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKCU", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKCU", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
    )
    entries: list[dict[str, Any]] = []
    for hive_name, hive, subkey in targets:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                index = 0
                while True:
                    try:
                        name, value, reg_type = winreg.EnumValue(key, index)
                        entries.append(
                            {
                                "hive": hive_name,
                                "key_path": f"{hive_name}\\{subkey}",
                                "name": name,
                                "value": str(value),
                                "value_type": reg_type,
                            }
                        )
                        index += 1
                    except OSError:
                        break
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            partial_errors.append(f"registry({hive_name}\\{subkey}): {exc}")
        except OSError as exc:
            partial_errors.append(f"registry({hive_name}\\{subkey}): {exc}")
    return entries


def inspect_scheduled_tasks(partial_errors: list[str]) -> list[dict[str, Any]]:
    """Read scheduled tasks in read-only mode via PowerShell with schtasks fallback."""
    ps_script = (
        "Get-ScheduledTask | ForEach-Object { "
        "[PSCustomObject]@{ "
        "name = $_.TaskName; "
        "path = $_.TaskPath; "
        "state = [string]$_.State; "
        "actions = @($_.Actions | ForEach-Object { ($_.Execute + ' ' + $_.Arguments).Trim() }) "
        "} } | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            parsed = json.loads(completed.stdout.strip())
            if isinstance(parsed, dict):
                parsed = [parsed]
            if isinstance(parsed, list):
                return [
                    {
                        "name": item.get("name"),
                        "path": item.get("path"),
                        "state": item.get("state"),
                        "actions": item.get("actions") or [],
                    }
                    for item in parsed
                    if isinstance(item, dict)
                ]
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        partial_errors.append(f"tasks_powershell: {exc}")

    try:
        completed = subprocess.run(
            ["schtasks", "/query", "/fo", "CSV", "/v"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        if completed.returncode != 0:
            partial_errors.append(
                f"tasks_schtasks: {completed.stderr.strip() or f'exit code {completed.returncode}'}"
            )
            return []
        reader = csv.DictReader(io.StringIO(completed.stdout))
        tasks: list[dict[str, Any]] = []
        for row in reader:
            task_name = row.get("TaskName")
            if not task_name or task_name == "TaskName":
                continue
            action = row.get("Task To Run")
            tasks.append(
                {
                    "name": Path(task_name).name,
                    "path": task_name,
                    "state": row.get("Status"),
                    "actions": [action] if action else [],
                }
            )
        return tasks
    except (OSError, subprocess.SubprocessError) as exc:
        partial_errors.append(f"tasks_schtasks: {exc}")
        return []


def inspect_startup_folders(partial_errors: list[str]) -> list[dict[str, Any]]:
    """List items in Windows user and machine Startup folders without modifying them."""
    candidates: list[tuple[str, Path]] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(
            ("current_user", Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup")
        )
    programdata = os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE")
    if programdata:
        candidates.append(
            ("all_users", Path(programdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup")
        )

    entries: list[dict[str, Any]] = []
    for scope, folder in candidates:
        if not folder.exists():
            continue
        try:
            for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                if item.name.lower() == "desktop.ini":
                    continue
                size_bytes: int | None = None
                modified_at: str | None = None
                try:
                    stat = item.lstat()
                    size_bytes = int(stat.st_size)
                    modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
                except OSError as exc:
                    partial_errors.append(f"startup_stat({item}): {exc}")
                entries.append(
                    {
                        "scope": scope,
                        "folder": str(folder),
                        "name": item.name,
                        "path": str(item),
                        "is_dir": item.is_dir(),
                        "is_symlink": item.is_symlink(),
                        "size_bytes": size_bytes,
                        "modified_at": modified_at,
                    }
                )
        except (OSError, PermissionError) as exc:
            partial_errors.append(f"startup_folder({folder}): {exc}")
    return entries


def collect_persistence(sections: list[str]) -> dict[str, Any]:
    """Run read-only persistence checks for the requested sections."""
    partial_errors: list[str] = []
    report: dict[str, Any] = {
        "sections_checked": sections,
        "registry": [],
        "tasks": [],
        "startup": [],
        "partial_errors": partial_errors,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }

    if "registry" in sections:
        print("[INFO] Checking HKLM/HKCU Run & RunOnce registry keys (read-only)...", flush=True)
        report["registry"] = inspect_registry_run_keys(partial_errors)
    if "tasks" in sections:
        print("[INFO] Checking Windows Scheduled Tasks (read-only)...", flush=True)
        report["tasks"] = inspect_scheduled_tasks(partial_errors)
    if "startup" in sections:
        print("[INFO] Checking Windows Startup folders (read-only)...", flush=True)
        report["startup"] = inspect_startup_folders(partial_errors)

    for err in partial_errors:
        print(f"[WARN] Partial access/collection issue: {err}", file=sys.stderr, flush=True)
    return report


def write_json_output(data: dict[str, Any], output: Path) -> None:
    """Write JSON report safely without overwriting existing files."""
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect Windows persistence locations (read-only)")
    parser.add_argument(
        "--sections",
        default=DEFAULT_SECTIONS,
        help="Comma-separated subset of registry,tasks,startup (default: registry,tasks,startup)",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_NAME,
        help="Output filename or Runner-resolved path inside the run artifact directory (default: persistence.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name != "nt":
        print("[ERROR] persistence_checker requires a Windows host", file=sys.stderr, flush=True)
        return 1
    try:
        sections = parse_sections(args.sections)
        output = resolve_output_path(args.output)
        report = collect_persistence(sections)
        write_json_output(report, output)
        print(
            f"[INFO] Saved persistence report (registry={len(report['registry'])}, "
            f"tasks={len(report['tasks'])}, startup={len(report['startup'])}) to {output}",
            flush=True,
        )
        return 0
    except (ToolError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
