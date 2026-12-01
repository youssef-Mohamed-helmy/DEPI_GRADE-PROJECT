from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = (ROOT / "sandbox").resolve()
RUNS_DIR = SANDBOX / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)
(RUNS_DIR / ".gitignore").write_text("*\n")  # run output never gets committed


class ParamError(ValueError):
    """A run parameter is missing, malformed or outside the sandbox."""


def resolve_in(base: Path, value, root: Path) -> Path:
    path = Path(str(value))
    if not path.is_absolute():
        path = base / path
    path = path.resolve()
    if not path.is_relative_to(root):
        raise ParamError(f"path outside allowed folder: {value}")
    return path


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
        if value in ("", None):
            continue

        ptype = spec.get("type", "string")
        flag = "--" + key.replace("_", "-")
        if ptype == "bool":
            if value:
                args.append(flag)
            continue
        if ptype == "path":
            if key.startswith("output"):  # outputs must stay in the run folder
                value = resolve_in(out_dir, value, out_dir)
            else:  # inputs must stay in the sandbox
                value = resolve_in(SANDBOX, value, SANDBOX)
        elif ptype == "number" and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ParamError(f"{key} must be a number")
        args += [flag, str(value)]
    return args