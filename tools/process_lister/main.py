#!/usr/bin/env python3
"""Read-only Windows running process inventory with optional SHA-256 executable hashing."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
DEFAULT_OUTPUT_NAME = "processes.json"
HASH_CHUNK_SIZE = 1024 * 1024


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
        candidate = cwd if _is_inside(runs_root, cwd) else root / "process_lister"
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


def _sha256_file(path_str: str, cache: dict[str, tuple[str | None, str | None]]) -> tuple[str | None, str | None]:
    """Compute SHA-256 of an executable path with per-path caching."""
    if path_str in cache:
        return cache[path_str]
    digest = hashlib.sha256()
    try:
        with Path(path_str).open("rb") as handle:
            while True:
                chunk = handle.read(HASH_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
        result = (digest.hexdigest(), None)
    except OSError as exc:
        result = (None, str(exc))
    cache[path_str] = result
    return result


def _inspect_process(
    proc: psutil.Process,
    include_hash: bool,
    hash_cache: dict[str, tuple[str | None, str | None]],
    partial_errors: list[str],
) -> dict[str, Any] | None:
    """Inspect a single process safely, returning None if it exited during enumeration."""
    pid = proc.pid
    entry: dict[str, Any] = {
        "pid": pid,
        "name": None,
        "path": None,
        "cmdline": None,
        "username": None,
        "status": None,
        "sha256": None,
        "access_errors": [],
    }

    for field, getter in (
        ("name", proc.name),
        ("path", proc.exe),
        ("cmdline", proc.cmdline),
        ("username", proc.username),
        ("status", proc.status),
    ):
        try:
            entry[field] = getter()
        except psutil.NoSuchProcess:
            return None
        except (psutil.AccessDenied, psutil.ZombieProcess, OSError) as exc:
            msg = f"pid {pid} {field}: {exc}"
            entry["access_errors"].append(msg)
            partial_errors.append(msg)

    if include_hash and entry["path"]:
        digest, hash_err = _sha256_file(str(entry["path"]), hash_cache)
        entry["sha256"] = digest
        if hash_err:
            msg = f"pid {pid} sha256({entry['path']}): {hash_err}"
            entry["access_errors"].append(msg)
            partial_errors.append(msg)

    return entry


def collect_processes(include_hash: bool = False) -> dict[str, Any]:
    """Enumerate running Windows processes with optional executable SHA-256 hashing."""
    print(f"[INFO] Enumerating running processes (hash={include_hash})...", flush=True)
    processes: list[dict[str, Any]] = []
    partial_errors: list[str] = []
    hash_cache: dict[str, tuple[str | None, str | None]] = {}

    for proc in psutil.process_iter():
        item = _inspect_process(proc, include_hash, hash_cache, partial_errors)
        if item is not None:
            processes.append(item)

    processes.sort(key=lambda p: int(p["pid"]))
    hashed_count = sum(1 for p in processes if p.get("sha256"))
    access_denied_count = sum(1 for p in processes if p["access_errors"])
    if partial_errors:
        print(
            f"[WARN] Encountered {len(partial_errors)} partial-access issues across {access_denied_count} processes",
            file=sys.stderr,
            flush=True,
        )

    return {
        "hash_enabled": include_hash,
        "total_processes": len(processes),
        "hashed_count": hashed_count,
        "access_denied_count": access_denied_count,
        "processes": processes,
        "partial_errors": partial_errors,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def write_json_output(data: dict[str, Any], output: Path) -> None:
    """Write JSON report safely without overwriting existing files."""
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="List running Windows processes (read-only)")
    parser.add_argument(
        "--hash",
        action="store_true",
        default=False,
        help="Compute SHA-256 hash of each accessible process executable",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_NAME,
        help="Output filename or Runner-resolved path inside the run artifact directory (default: processes.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.name != "nt":
        print("[ERROR] process_lister requires a Windows host", file=sys.stderr, flush=True)
        return 1
    try:
        output = resolve_output_path(args.output)
        report = collect_processes(include_hash=bool(args.hash))
        write_json_output(report, output)
        print(
            f"[INFO] Saved {report['total_processes']} processes to {output}",
            flush=True,
        )
        return 0
    except (ToolError, OSError, psutil.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
