import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def find_sandbox_test_data() -> Path | None:
    for base in [Path.cwd(), *Path.cwd().parents]:
        candidate = base / "sandbox" / "test_data"
        if candidate.is_dir():
            return candidate.resolve()
    return None


def resolve_sandbox_apk(apk_arg: str) -> Path:
    test_data_root = find_sandbox_test_data()
    if test_data_root is None:
        raise RuntimeError("sandbox/test_data directory not found.")

    raw_path = Path(apk_arg)
    if raw_path.is_symlink():
        raise ValueError("Symlinked APK paths are not allowed.")

    candidate = raw_path if raw_path.is_absolute() else (Path.cwd() / raw_path)
    if candidate.is_symlink():
        raise ValueError("Symlinked APK paths are not allowed.")

    resolved = candidate.resolve()
    try:
        resolved.relative_to(test_data_root)
    except ValueError as exc:
        raise ValueError(f"APK path must resolve inside sandbox/test_data: {apk_arg}") from exc

    if not resolved.is_file():
        raise FileNotFoundError(f"APK file not found: {apk_arg}")

    if not zipfile.is_zipfile(resolved):
        raise ValueError(f"Invalid or corrupt APK archive: {apk_arg}")

    return resolved


def resolve_output_path(output_arg: str, default_name: str) -> Path:
    target_name = output_arg.strip() if output_arg else default_name
    artifacts_env = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR", "").strip()
    out_path = Path(target_name)

    if artifacts_env:
        artifacts_root = Path(artifacts_env).resolve()
        artifacts_root.mkdir(parents=True, exist_ok=True)
        resolved = out_path.resolve() if out_path.is_absolute() else (artifacts_root / out_path).resolve()
        try:
            resolved.relative_to(artifacts_root)
        except ValueError as exc:
            raise ValueError("Output path must stay inside ORCHESTRATOR_ARTIFACTS_DIR.") from exc
        resolved.parent.mkdir(parents=True, exist_ok=True)
        return resolved

    resolved = out_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def find_aapt() -> str | None:
    for tool_name in ("aapt2", "aapt"):
        found = shutil.which(tool_name)
        if found:
            return found

    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if android_home:
        build_tools = Path(android_home) / "build-tools"
        if build_tools.is_dir():
            for ver in sorted(build_tools.iterdir(), reverse=True):
                for exe in ("aapt2.exe", "aapt.exe", "aapt2", "aapt"):
                    candidate = ver / exe
                    if candidate.is_file():
                        return str(candidate)
    return None


def extract_cert_sha256_from_apk(apk_path: Path) -> list[str]:
    hashes: list[str] = []
    with zipfile.ZipFile(apk_path, "r") as zf:
        cert_entries = [
            name for name in zf.namelist()
            if name.upper().startswith("META-INF/") and (name.upper().endswith(".RSA") or name.upper().endswith(".DSA") or name.upper().endswith(".EC"))
        ]
        for entry in cert_entries:
            der_bytes = zf.read(entry)
            if der_bytes:
                digest = hashlib.sha256(der_bytes).hexdigest()
                if digest not in hashes:
                    hashes.append(digest)
    return hashes


def extract_with_androguard(apk_path: Path):
    try:
        from androguard.core.apk import APK
    except ImportError:
        try:
            from androguard.core.bytecodes.apk import APK
        except ImportError:
            return None

    apk = APK(str(apk_path))
    certs: list[str] = []
    for cert in apk.get_certificates():
        if hasattr(cert, "sha256") and cert.sha256:
            val = cert.sha256.hex() if isinstance(cert.sha256, (bytes, bytearray)) else str(cert.sha256)
            if val not in certs:
                certs.append(val)

    if not certs:
        certs = extract_cert_sha256_from_apk(apk_path)

    pkg = apk.get_package()
    ver_name = apk.get_androidversion_name()
    ver_code = apk.get_androidversion_code()
    target_sdk = apk.get_target_sdk_version()
    activities = apk.get_activities() or []
    permissions = apk.get_permissions() or []

    return {
        "package_name": pkg,
        "version_name": str(ver_name) if ver_name is not None else None,
        "version_code": str(ver_code) if ver_code is not None else None,
        "target_sdk": str(target_sdk) if target_sdk is not None else None,
        "min_sdk": str(apk.get_min_sdk_version()) if apk.get_min_sdk_version() is not None else None,
        "signature_sha256": certs,
        "activities": list(activities),
        "permissions": list(permissions),
    }


def extract_with_aapt(aapt_path: str, apk_path: Path):
    res = subprocess.run([aapt_path, "dump", "badging", str(apk_path)], check=False, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"aapt failed: {res.stderr.strip() or 'non-zero exit code'}")

    out = res.stdout
    pkg_match = re.search(r"package: name='([^']+)' versionCode='([^']*)' versionName='([^']*)'", out)
    sdk_match = re.search(r"targetSdkVersion:'([^']*)'", out)
    min_sdk_match = re.search(r"sdkVersion:'([^']*)'", out)
    act_match = re.search(r"launchable-activity: name='([^']*)'", out)

    permissions = list(dict.fromkeys(re.findall(r"uses-permission: name='([^']+)'", out)))
    activities = list(dict.fromkeys(re.findall(r"activity: name='([^']+)'", out)))
    if not activities and act_match and act_match.group(1):
        activities = [act_match.group(1)]

    certs = extract_cert_sha256_from_apk(apk_path)

    return {
        "package_name": pkg_match.group(1) if pkg_match else None,
        "version_code": pkg_match.group(2) if pkg_match else None,
        "version_name": pkg_match.group(3) if pkg_match else None,
        "target_sdk": sdk_match.group(1) if sdk_match else None,
        "min_sdk": min_sdk_match.group(1) if min_sdk_match else None,
        "signature_sha256": certs,
        "activities": activities,
        "permissions": permissions,
    }


def validate_complete_info(info: dict) -> None:
    required_non_empty_strings = ["package_name", "version_name", "version_code", "target_sdk"]
    for field in required_non_empty_strings:
        val = info.get(field)
        if not val or not str(val).strip():
            raise ValueError(f"Incomplete APK metadata: missing '{field}'.")

    if not isinstance(info.get("signature_sha256"), list) or len(info["signature_sha256"]) == 0:
        raise ValueError("Incomplete APK metadata: missing 'signature_sha256'.")

    if not isinstance(info.get("activities"), list) or len(info["activities"]) == 0:
        raise ValueError("Incomplete APK metadata: missing 'activities'.")

    if not isinstance(info.get("permissions"), list):
        raise TypeError("Incomplete APK metadata: invalid 'permissions' list.")


def main():
    parser = argparse.ArgumentParser(description="Extract metadata from an APK file.")
    parser.add_argument("--apk", required=True, help="Path to the APK file inside sandbox/test_data")
    parser.add_argument("--output", default="apk_info.json", help="Path to output JSON file")
    args = parser.parse_args()

    try:
        apk_path = resolve_sandbox_apk(args.apk)
        out_file = resolve_output_path(args.output, "apk_info.json")
        print(f"[INFO] Analyzing APK: {apk_path}", flush=True)

        info = extract_with_androguard(apk_path)
        if info is None:
            aapt_path = find_aapt()
            if not aapt_path:
                raise RuntimeError("Neither 'androguard' nor 'aapt'/'aapt2' is available for APK parsing.")
            info = extract_with_aapt(aapt_path, apk_path)

        validate_complete_info(info)

        info["apk_file"] = apk_path.name
        info["file_size_bytes"] = apk_path.stat().st_size
        info["apk_sha256"] = compute_sha256(apk_path)

        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2, ensure_ascii=False)

        print(f"[INFO] Saved APK info to {out_file}", flush=True)
    except Exception as exc:  # noqa: BLE001 - third-party APK parsers expose heterogeneous parse errors.
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
