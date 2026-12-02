#!/usr/bin/env python3
"""Package one explicit sandbox/test_data directory into a safe ZIP artifact."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SANDBOX_TEST_ROOT = PROJECT_ROOT / "sandbox" / "test_data"
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
MAX_PACKAGE_BYTES = 100 * 1024 * 1024
MAX_FILES = 5000
BLOCKED_NAMES = {".env", ".env.local", ".env.production", "private.pem", "public.pem", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
BLOCKED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".p7b", ".sqlite", ".sqlite3", ".db"}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


class PackagerError(ValueError):
    """Expected packager validation or I/O error."""


def resolve_source_dir(raw_path: str | Path, sandbox_root: Path | None = None) -> Path:
    """Accept CLI-relative paths or Runner-resolved absolute paths under test_data."""
    root = (sandbox_root or SANDBOX_TEST_ROOT).resolve()
    raw = Path(raw_path)
    if not raw.is_absolute() and ".." in raw.parts:
        raise PackagerError("--source-dir must stay inside sandbox/test_data")
    lexical = raw if raw.is_absolute() else root / raw
    try:
        lexical_relative = lexical.absolute().relative_to(root)
    except ValueError as exc:
        raise PackagerError("--source-dir must remain inside sandbox/test_data") from exc
    current = root
    for part in lexical_relative.parts:
        current = current / part
        if current.is_symlink():
            raise PackagerError("Symlinks are not allowed in sandbox paths")
    candidate = lexical.resolve(strict=True)
    if candidate != root and root not in candidate.parents:
        raise PackagerError("--source-dir must remain inside sandbox/test_data")
    if not candidate.is_dir():
        raise PackagerError("--source-dir must point to a directory")
    return candidate


def _inside(base: Path, candidate: Path) -> bool:
    return candidate == base or base in candidate.parents


def get_artifacts_dir(artifacts_root: Path | None = None) -> Path:
    root = (artifacts_root or ARTIFACTS_ROOT).resolve()
    runs_root = (PROJECT_ROOT / "sandbox" / "runs").resolve()
    configured = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR")
    if configured:
        candidate = Path(configured).resolve()
        if not (_inside(root, candidate) or _inside(runs_root, candidate)):
            raise PackagerError("ORCHESTRATOR_ARTIFACTS_DIR must be inside artifacts/ or sandbox/runs/")
    else:
        cwd = Path.cwd().resolve()
        candidate = cwd if _inside(runs_root, cwd) else root / "zip_packager"
    candidate.mkdir(parents=True, exist_ok=True)
    if candidate.is_symlink():
        raise PackagerError("Artifact directory cannot be a symlink")
    return candidate


def _is_sensitive(path: Path) -> bool:
    name = path.name.lower()
    return name in BLOCKED_NAMES or name.startswith(".env.") or path.suffix.lower() in BLOCKED_SUFFIXES


def package_directory(source_dir: Path, output_name: str, artifacts_dir: Path | None = None) -> Path:
    name = output_name if output_name.lower().endswith(".zip") else output_name + ".zip"
    stem = name[:-4]
    if not NAME_RE.fullmatch(stem):
        raise PackagerError("--output-name must be a simple file name (letters, numbers, dot, underscore, hyphen)")
    output_dir = get_artifacts_dir(artifacts_dir)
    output = output_dir / name
    if output.exists() or output.is_symlink():
        raise PackagerError(f"Refusing to overwrite existing archive: {output}")

    files: list[Path] = []
    total_size = 0
    for item in sorted(source_dir.rglob("*")):
        if item.is_symlink():
            raise PackagerError(f"Symlinks are not allowed: {item.relative_to(source_dir)}")
        if not item.is_file():
            continue
        if _is_sensitive(item):
            raise PackagerError(f"Refusing to package a likely secret file: {item.name}")
        if item.name == "package_manifest.json":
            raise PackagerError("The source directory already contains reserved package_manifest.json")
        total_size += item.stat().st_size
        if total_size > MAX_PACKAGE_BYTES:
            raise PackagerError("Source directory exceeds the 100 MiB package limit")
        files.append(item)
        if len(files) > MAX_FILES:
            raise PackagerError(f"Source directory exceeds the {MAX_FILES}-file limit")
    if not files:
        raise PackagerError("No regular files found in --source-dir")

    manifest_items = []
    for path in files:
        relative = PurePosixPath(path.relative_to(source_dir).as_posix())
        if relative.is_absolute() or ".." in relative.parts:
            raise PackagerError("Unsafe archive path")
        manifest_items.append({
            "path": relative.as_posix(),
            "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })

    try:
        with zipfile.ZipFile(output, mode="x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in files:
                archive.write(path, arcname=path.relative_to(source_dir).as_posix())
            archive.writestr("package_manifest.json", json.dumps({"format": "person4-package-v2", "files": manifest_items}, indent=2))
    except Exception:
        output.unlink(missing_ok=True)
        raise
    print(f"[INFO] Packaged {len(files)} file(s) into {output}", flush=True)
    return output


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Package a sandbox/test_data directory into artifacts/")
    parser.add_argument("--source-dir", required=True, help="relative directory beneath sandbox/test_data")
    parser.add_argument("--output-name", required=True, help="ZIP file name, with or without .zip")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        source = resolve_source_dir(args.source_dir)
        package_directory(source, args.output_name)
        return 0
    except (PackagerError, OSError, zipfile.BadZipFile) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
