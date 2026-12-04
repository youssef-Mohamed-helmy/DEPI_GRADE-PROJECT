import math
import re
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = (ROOT / "sandbox").resolve()
RUNS_DIR = SANDBOX / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)
(RUNS_DIR / ".gitignore").write_text("*\n", encoding="utf-8")

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")


class ParamError(ValueError):
    """A run parameter is missing, malformed or outside the sandbox."""


def _looks_like_windows_path(raw: str) -> bool:
    if _WINDOWS_DRIVE_RE.match(raw):
        return True
    if raw.startswith(("\\\\", "//", "\\")):
        return True
    win = PureWindowsPath(raw)
    return bool(win.drive or win.root)


def resolve_in(base: Path, value, root: Path) -> Path:
    if not isinstance(value, str):
        raise ParamError("path must be a string")
    if "\x00" in value or not value.strip():
        raise ParamError("path is empty or contains invalid characters")
    if _looks_like_windows_path(value):
        raise ParamError(f"windows or non-portable path not allowed: {value}")

    # a backslash must mean the same thing on every OS (never a filename on Linux)
    path = Path(value.strip().replace("\\", "/"))
    if not path.is_absolute():
        path = base / path
    resolved_root = root.resolve()
    resolved_path = path.resolve()  # follows symlinks, so links cannot escape
    if not resolved_path.is_relative_to(resolved_root):
        raise ParamError(f"path outside allowed folder: {value}")
    return resolved_path


def _validate_choices(key: str, value, spec: dict) -> None:
    choices = spec.get("choices")
    if choices is None:
        return
    if not isinstance(choices, (list, tuple, set)):
        raise ParamError(f"invalid choices definition for param: {key}")
    if value not in choices:
        raise ParamError(f"{key} must be one of {list(choices)}")


def build_args(manifest: dict, supplied: dict, out_dir: Path) -> list[str]:
    """Validate params against the manifest and turn them into CLI args."""
    specs = {p["key"]: p for p in manifest.get("params", [])}
    unknown = set(supplied) - set(specs)
    if unknown:
        raise ParamError(f"unknown params: {sorted(unknown)}")

    args: list[str] = []
    for key, spec in specs.items():
        if key in supplied:
            value = supplied[key]
        elif "default" in spec:
            value = spec["default"]
        elif spec.get("required"):
            raise ParamError(f"missing required param: {key}")
        else:
            continue
        if value is None or value == "":
            if key in supplied and spec.get("required"):
                raise ParamError(f"{key} must not be empty")
            continue

        ptype = spec.get("type", "string")
        flag = "--" + key.replace("_", "-")
        if ptype == "bool":
            if not isinstance(value, bool):
                raise ParamError(f"{key} must be a boolean")
            _validate_choices(key, value, spec)
            if value:
                args.append(flag)
            continue
        if ptype == "path":
            _validate_choices(key, value, spec)
            if key.startswith("output"):  # outputs must stay in the run folder
                value = resolve_in(out_dir, value, out_dir)
            else:  # inputs must stay in the sandbox
                value = resolve_in(SANDBOX, value, SANDBOX)
        elif ptype == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
            if not ok or not math.isfinite(value):
                raise ParamError(f"{key} must be a number")
            _validate_choices(key, value, spec)
        else:
            if not isinstance(value, str):
                raise ParamError(f"{key} must be a string")
            _validate_choices(key, value, spec)
        args += [flag, str(value)]
    return args