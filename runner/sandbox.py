"""Manifest-driven parameter validation and sandbox path handling."""

from __future__ import annotations

import math
from pathlib import Path, PureWindowsPath
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = (ROOT / "sandbox").resolve()
if not SANDBOX.is_relative_to(ROOT.resolve()):
    raise RuntimeError("sandbox directory must remain inside the project root")
RUNS_DIR = SANDBOX / "runs"
if RUNS_DIR.is_symlink():
    raise RuntimeError("sandbox/runs must not be a symlink")
RUNS_DIR.mkdir(parents=True, exist_ok=True)
if not RUNS_DIR.resolve().is_relative_to(SANDBOX):
    raise RuntimeError("sandbox/runs must remain inside sandbox/")
(RUNS_DIR / ".gitignore").write_text("*\n", encoding="utf-8")


class ParamError(ValueError):
    """A run parameter is missing, malformed or outside the sandbox."""


def _is_absolute_any_platform(value: str) -> bool:
    """Recognize POSIX, drive-letter, and UNC absolute paths on every host OS."""
    windows_path = PureWindowsPath(value)
    return Path(value).is_absolute() or windows_path.is_absolute() or bool(windows_path.drive)


def resolve_in(base: Path, value: Any, root: Path) -> Path:
    """Resolve a user-supplied relative path and ensure it stays within ``root``.

    API/manifest path values are always relative. Rejecting absolute paths before
    host-specific resolution also prevents Windows paths from being treated as
    harmless relative strings on Linux CI.
    """
    if not isinstance(value, str) or not value.strip():
        raise ParamError("path values must be non-empty strings")
    raw = value.strip()
    if _is_absolute_any_platform(raw):
        raise ParamError(f"absolute paths are not allowed: {value}")
    if ".." in Path(raw).parts or ".." in PureWindowsPath(raw).parts:
        raise ParamError(f"path traversal is not allowed: {value}")

    root_resolved = root.resolve()
    candidate = (base / raw).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ParamError(f"path outside allowed folder: {value}") from exc
    return candidate


def _validate_value(key: str, spec: dict[str, Any], value: Any) -> Any:
    ptype = spec.get("type", "string")
    if ptype == "bool":
        if not isinstance(value, bool):
            raise ParamError(f"{key} must be a boolean")
    elif ptype == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ParamError(f"{key} must be a number")
        if isinstance(value, float) and not math.isfinite(value):
            raise ParamError(f"{key} must be a finite number")
    elif ptype == "string":
        if not isinstance(value, str):
            raise ParamError(f"{key} must be a string")
        if spec.get("required") and not value.strip():
            raise ParamError(f"{key} must not be empty")
    elif ptype == "path":
        if not isinstance(value, str) or not value.strip():
            raise ParamError(f"{key} must be a non-empty path string")
    else:
        raise ParamError(f"unsupported parameter type for {key}: {ptype}")

    choices = spec.get("choices")
    if choices is not None:
        if not isinstance(choices, list):
            raise ParamError(f"invalid choices definition for {key}")
        if value not in choices:
            raise ParamError(f"{key} must be one of: {', '.join(map(str, choices))}")
    return value


def build_args(manifest: dict[str, Any], supplied: dict[str, Any], out_dir: Path) -> list[str]:
    """Validate params against the manifest and turn them into CLI args."""
    if not isinstance(supplied, dict):
        raise ParamError("params must be an object")
    if (
        manifest.get("id") == "file_encryptor"
        and "key" in supplied
        and supplied["key"] != "env:PERSON4_ENCRYPTOR_KEY"
    ):
        raise ParamError("file_encryptor.key must be env:PERSON4_ENCRYPTOR_KEY; configure the actual secret in the Runner environment")

    params = manifest.get("params", [])
    if not isinstance(params, list):
        raise ParamError("manifest params must be a list")
    specs: dict[str, dict[str, Any]] = {}
    for item in params:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            raise ParamError("manifest contains an invalid parameter definition")
        specs[item["key"]] = item

    unknown = set(supplied) - set(specs)
    if unknown:
        raise ParamError(f"unknown params: {sorted(unknown)}")

    args: list[str] = []
    for key, spec in specs.items():
        if key in supplied:
            value = supplied[key]
        elif "default" in spec:
            value = spec["default"]
        elif spec.get("required") is True:
            raise ParamError(f"missing required param: {key}")
        else:
            continue

        value = _validate_value(key, spec, value)
        flag = "--" + key.replace("_", "-")
        if spec["type"] == "bool":
            if value:
                args.append(flag)
            continue
        if spec["type"] == "path":
            if key.startswith("output"):
                value = resolve_in(out_dir, value, out_dir)
            else:
                value = resolve_in(SANDBOX, value, SANDBOX)
        args.extend([flag, str(value)])
    return args
