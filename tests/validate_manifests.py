import json
import re
import sys
from pathlib import Path

ALLOWED_PLATFORMS = {"windows", "linux", "android"}
ALLOWED_PARAM_TYPES = {"path", "string", "number", "bool"}
ALLOWED_OUTPUTS = {"log_stream", "files"}
REQUIRED_TOP_LEVEL = {"id", "name", "platforms", "entrypoint", "runtime", "params", "outputs"}
REQUIRED_PARAM_FIELDS = {"key", "type", "required"}

def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]

def discover_manifests(root: Path | None = None) -> list[Path]:
    root = root or repo_root()
    return sorted((root / "tools").glob("*/tool.manifest.json"))

def validate_manifest(manifest_path: Path) -> list[str]:
    errors: list[str] = []
    tool_dir_name = manifest_path.parent.name
    try:
        raw = manifest_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return [f"{manifest_path}: invalid JSON ({exc})"]
    except OSError as e:
        return [f"{manifest_path}: failed to read ({e})"]

    if not isinstance(data, dict):
        return [f"{manifest_path}: root must be a JSON object/dictionary"]

    missing = REQUIRED_TOP_LEVEL - data.keys()
    if missing:
        errors.append(f"{manifest_path}: missing top-level keys {sorted(missing)}")

    if data.get("id") != tool_dir_name:
        errors.append(f"{manifest_path}: id '{data.get('id')}' != folder '{tool_dir_name}'")
        
    if not isinstance(data.get("name"), str) or not data.get("name", "").strip():
        errors.append(f"{manifest_path}: 'name' must be a non-empty string")

    platforms = data.get("platforms")
    if not isinstance(platforms, list) or not platforms:
        errors.append(f"{manifest_path}: 'platforms' must be a non-empty list")
    elif not all(isinstance(p, str) for p in platforms):
        errors.append(f"{manifest_path}: 'platforms' elements must be strings")
    else:
        bad = set(platforms) - ALLOWED_PLATFORMS
        if bad:
            errors.append(f"{manifest_path}: invalid platforms {sorted(bad)}")

    if data.get("entrypoint") != "main.py":
        errors.append(f"{manifest_path}: entrypoint must be 'main.py'")
    if data.get("runtime") != "python3":
        errors.append(f"{manifest_path}: runtime must be 'python3'")

    outputs = data.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        errors.append(f"{manifest_path}: 'outputs' must be a non-empty list")
    elif not all(isinstance(o, str) for o in outputs):
        errors.append(f"{manifest_path}: 'outputs' elements must be strings")
    else:
        bad_outputs = set(outputs) - ALLOWED_OUTPUTS
        if bad_outputs:
            errors.append(f"{manifest_path}: invalid outputs {sorted(bad_outputs)}")

    params = data.get("params")
    if not isinstance(params, list):
        errors.append(f"{manifest_path}: 'params' must be a list")
        params = []

    seen_keys: set[str] = set()
    for idx, param in enumerate(params):
        if not isinstance(param, dict):
            errors.append(f"{manifest_path}: params[{idx}] must be an object")
            continue
            
        missing_p = REQUIRED_PARAM_FIELDS - param.keys()
        if missing_p:
            errors.append(f"{manifest_path}: params[{idx}] missing {sorted(missing_p)}")
            continue
            
        key = param["key"]
        if not isinstance(key, str) or not key:
            errors.append(f"{manifest_path}: params[{idx}].key must be a non-empty string")
            continue
            
        # فحص snake_case صارم
        if not re.match(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$", key):
            errors.append(f"{manifest_path}: params[{idx}].key '{key}' must be strict snake_case (lowercase letters, numbers, single underscores)")
            
        if key in seen_keys:
            errors.append(f"{manifest_path}: duplicate param key '{key}'")
        seen_keys.add(key)

        ptype = param["type"]
        if not isinstance(ptype, str) or ptype not in ALLOWED_PARAM_TYPES:
            errors.append(f"{manifest_path}: param '{key}' has invalid type '{ptype}'")
            continue
            
        if not isinstance(param["required"], bool):
            errors.append(f"{manifest_path}: param '{key}' required must be boolean")
            
        if "choices" in param:
            choices = param["choices"]
            if not isinstance(choices, list):
                errors.append(f"{manifest_path}: param '{key}' choices must be a list")
            else:
                # التأكد إن الـ choices متوافقة مع النوع
                for c in choices:
                    if ptype == "string" and not isinstance(c, str):
                        errors.append(f"{manifest_path}: param '{key}' choice '{c}' must be a string")
                    elif ptype == "number" and (isinstance(c, bool) or not isinstance(c, (int, float))):
                        errors.append(f"{manifest_path}: param '{key}' choice '{c}' must be a number")
                    elif ptype == "bool" and not isinstance(c, bool):
                        errors.append(f"{manifest_path}: param '{key}' choice '{c}' must be a boolean")

        if "default" in param:
            default = param["default"]
            if ptype in ("string", "path"):
                if not isinstance(default, str):
                    errors.append(f"{manifest_path}: {ptype} param '{key}' default must be a string")
            elif ptype == "number":
                if isinstance(default, bool) or not isinstance(default, (int, float)):
                    errors.append(f"{manifest_path}: number param '{key}' default must be int/float (not bool)")
            elif ptype == "bool" and not isinstance(default, bool):
                errors.append(f"{manifest_path}: bool param '{key}' default must be bool")

            # التأكد إن الـ default موجود ضمن الـ choices (تم دمج الشروط لحل مشكلة SIM102)
            if "choices" in param and isinstance(param["choices"], list) and default not in param["choices"]:
                errors.append(f"{manifest_path}: param '{key}' default '{default}' is not in choices")

    return errors

def main() -> int:
    manifests = discover_manifests()
    if not manifests:
        print("No tool manifests found.")
        return 1
    all_errors = []
    for path in manifests:
        errs = validate_manifest(path)
        if errs:
            all_errors.extend(errs)
        else:
            print(f"OK   {path.relative_to(repo_root())}")
    if all_errors:
        print("\nFAILED manifest validation:", file=sys.stderr)
        for e in all_errors:
            print(f" - {e}", file=sys.stderr)
        return 1
    print(f"\nAll {len(manifests)} manifests valid.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())