"""Validate every tool manifest against TEAM_INTEGRATION_CONTRACT_v1.1."""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ALLOWED_PLATFORMS = {"windows", "linux", "android"}
ALLOWED_PARAM_TYPES = {"path", "string", "number", "bool"}
ALLOWED_OUTPUTS = {"log_stream", "files"}
REQUIRED_TOP_LEVEL = {"id", "name", "platforms", "entrypoint", "runtime", "params", "outputs"}
REQUIRED_PARAM_FIELDS = {"key", "type", "required"}
SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def discover_manifests(root: Path | None = None) -> list[Path]:
    project_root = root or repo_root()
    return sorted(path for path in (project_root / "tools").glob("*/tool.manifest.json") if not path.parent.name.startswith("_"))


def _value_matches_type(value: Any, parameter_type: str) -> bool:
    if parameter_type in {"path", "string"}:
        return isinstance(value, str)
    if parameter_type == "number":
        return not isinstance(value, bool) and isinstance(value, (int, float)) and (not isinstance(value, float) or math.isfinite(value))
    if parameter_type == "bool":
        return isinstance(value, bool)
    return False


def _same_typed_value(left: Any, right: Any) -> bool:
    # Python considers True == 1; manifest metadata must compare both type and value.
    return type(left) is type(right) and left == right


def validate_manifest(manifest_path: Path) -> list[str]:
    errors: list[str] = []
    tool_dir_name = manifest_path.parent.name
    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"{manifest_path}: file is not valid UTF-8 ({exc})"]
    except OSError as exc:
        return [f"{manifest_path}: failed to read ({exc})"]

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return [f"{manifest_path}: invalid JSON ({exc})"]
    if not isinstance(data, dict):
        return [f"{manifest_path}: root must be a JSON object/dictionary"]

    missing = REQUIRED_TOP_LEVEL - data.keys()
    if missing:
        errors.append(f"{manifest_path}: missing top-level keys {sorted(missing)}")

    if not isinstance(data.get("id"), str) or data.get("id") != tool_dir_name:
        errors.append(f"{manifest_path}: id must be the string '{tool_dir_name}'")
    if not isinstance(data.get("name"), str) or not data.get("name", "").strip():
        errors.append(f"{manifest_path}: 'name' must be a non-empty string")

    platforms = data.get("platforms")
    if not isinstance(platforms, list) or not platforms:
        errors.append(f"{manifest_path}: 'platforms' must be a non-empty list")
    elif not all(isinstance(item, str) for item in platforms):
        errors.append(f"{manifest_path}: 'platforms' elements must be strings")
    else:
        invalid = sorted(set(platforms) - ALLOWED_PLATFORMS)
        if invalid:
            errors.append(f"{manifest_path}: invalid platforms {invalid}")
        if len(platforms) != len(set(platforms)):
            errors.append(f"{manifest_path}: 'platforms' contains duplicates")

    if data.get("entrypoint") != "main.py":
        errors.append(f"{manifest_path}: entrypoint must be 'main.py'")
    if data.get("runtime") != "python3":
        errors.append(f"{manifest_path}: runtime must be 'python3'")

    outputs = data.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        errors.append(f"{manifest_path}: 'outputs' must be a non-empty list")
    elif not all(isinstance(item, str) for item in outputs):
        errors.append(f"{manifest_path}: 'outputs' elements must be strings")
    else:
        invalid = sorted(set(outputs) - ALLOWED_OUTPUTS)
        if invalid:
            errors.append(f"{manifest_path}: invalid outputs {invalid}")
        if len(outputs) != len(set(outputs)):
            errors.append(f"{manifest_path}: 'outputs' contains duplicates")

    params = data.get("params")
    if not isinstance(params, list):
        errors.append(f"{manifest_path}: 'params' must be a list")
        params = []

    seen_keys: set[str] = set()
    for index, parameter in enumerate(params):
        if not isinstance(parameter, dict):
            errors.append(f"{manifest_path}: params[{index}] must be an object")
            continue
        missing_fields = REQUIRED_PARAM_FIELDS - parameter.keys()
        if missing_fields:
            errors.append(f"{manifest_path}: params[{index}] missing {sorted(missing_fields)}")
            continue

        key = parameter["key"]
        if not isinstance(key, str) or not key:
            errors.append(f"{manifest_path}: params[{index}].key must be a non-empty string")
            continue
        if not SNAKE_CASE.fullmatch(key):
            errors.append(f"{manifest_path}: param key '{key}' must use strict lowercase snake_case")
        if key in seen_keys:
            errors.append(f"{manifest_path}: duplicate param key '{key}'")
        seen_keys.add(key)

        parameter_type = parameter["type"]
        if not isinstance(parameter_type, str) or parameter_type not in ALLOWED_PARAM_TYPES:
            errors.append(f"{manifest_path}: param '{key}' has invalid type '{parameter_type}'")
            continue
        if not isinstance(parameter["required"], bool):
            errors.append(f"{manifest_path}: param '{key}' required must be boolean")

        choices = parameter.get("choices")
        if "choices" in parameter:
            if not isinstance(choices, list) or not choices:
                errors.append(f"{manifest_path}: param '{key}' choices must be a non-empty list")
            else:
                for choice in choices:
                    if not _value_matches_type(choice, parameter_type):
                        errors.append(f"{manifest_path}: param '{key}' choice {choice!r} does not match type {parameter_type}")
                for choice_index, choice in enumerate(choices):
                    if any(_same_typed_value(choice, prior) for prior in choices[:choice_index]):
                        errors.append(f"{manifest_path}: param '{key}' choices contains duplicate {choice!r}")

        if "default" in parameter:
            default = parameter["default"]
            if not _value_matches_type(default, parameter_type):
                errors.append(f"{manifest_path}: param '{key}' default {default!r} does not match type {parameter_type}")
            if isinstance(choices, list) and choices and not any(_same_typed_value(default, choice) for choice in choices):
                errors.append(f"{manifest_path}: param '{key}' default {default!r} is not in choices")

    return errors


def main() -> int:
    manifests = discover_manifests()
    if not manifests:
        print("No tool manifests found.")
        return 1
    all_errors: list[str] = []
    for path in manifests:
        errors = validate_manifest(path)
        if errors:
            all_errors.extend(errors)
        else:
            print(f"OK   {path.relative_to(repo_root())}")
    if all_errors:
        print("\nFAILED manifest validation:", file=sys.stderr)
        for error in all_errors:
            print(f" - {error}", file=sys.stderr)
        return 1
    print(f"\nAll {len(manifests)} manifests valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
