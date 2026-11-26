import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_with_androguard(apk_path: str):
    try:
        from androguard.core.apk import APK  # type: ignore
    except ImportError:
        try:
            from androguard.core.bytecodes.apk import APK  # type: ignore
        except ImportError:
            return None

    apk = APK(apk_path)
    certs = []
    try:
        for cert in apk.get_certificates():
            certs.append(cert.sha256.hex() if hasattr(cert, "sha256") else str(cert))
    except Exception:
        pass

    return {
        "package_name": apk.get_package(),
        "version_name": apk.get_androidversion_name(),
        "version_code": str(apk.get_androidversion_code()),
        "target_sdk": str(apk.get_target_sdk_version()),
        "min_sdk": str(apk.get_min_sdk_version()),
        "signature_sha256": certs,
        "activities": apk.get_activities(),
        "permissions": apk.get_permissions(),
    }


def find_aapt():
    for tool_name in ("aapt2", "aapt"):
        found = shutil.which(tool_name)
        if found:
            return found

    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    candidates = []
    if android_home:
        build_tools = os.path.join(android_home, "build-tools")
        if os.path.isdir(build_tools):
            for ver in sorted(os.listdir(build_tools), reverse=True):
                candidates.append(os.path.join(build_tools, ver, "aapt2.exe"))
                candidates.append(os.path.join(build_tools, ver, "aapt.exe"))
                candidates.append(os.path.join(build_tools, ver, "aapt2"))
                candidates.append(os.path.join(build_tools, ver, "aapt"))

    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def extract_with_aapt(aapt_path: str, apk_path: str):
    res = subprocess.run([aapt_path, "dump", "badging", apk_path], capture_output=True, text=True)
    if res.returncode != 0:
        return None

    out = res.stdout
    pkg_match = re.search(r"package: name='([^']+)' versionCode='([^']*)' versionName='([^']*)'", out)
    sdk_match = re.search(r"targetSdkVersion:'([^']*)'", out)
    min_sdk_match = re.search(r"sdkVersion:'([^']*)'", out)
    act_match = re.search(r"launchable-activity: name='([^']*)'", out)

    permissions = re.findall(r"uses-permission: name='([^']+)'", out)
    activities = re.findall(r"activity: name='([^']+)'", out)
    if not activities and act_match:
        activities = [act_match.group(1)]

    return {
        "package_name": pkg_match.group(1) if pkg_match else None,
        "version_code": pkg_match.group(2) if pkg_match else None,
        "version_name": pkg_match.group(3) if pkg_match else None,
        "target_sdk": sdk_match.group(1) if sdk_match else None,
        "min_sdk": min_sdk_match.group(1) if min_sdk_match else None,
        "signature_sha256": [],
        "activities": activities,
        "permissions": permissions,
    }


def main():
    parser = argparse.ArgumentParser(description="Extract metadata from an APK file.")
    parser.add_argument("--apk", required=True, help="Path to the APK file")
    parser.add_argument("--output", default="apk_info.json", help="Path to output JSON file")
    args = parser.parse_args()

    if not os.path.isfile(args.apk):
        print(f"[ERROR] APK file not found: {args.apk}", file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] Analyzing APK: {args.apk}", flush=True)
    apk_sha256 = compute_sha256(args.apk)

    info = extract_with_androguard(args.apk)
    aapt_path = find_aapt() if info is None else None
    if info is None and aapt_path:
        info = extract_with_aapt(aapt_path, args.apk)

    if info is None:
        with zipfile.ZipFile(args.apk, "r") as zf:
            entries = zf.namelist()
        info = {
            "package_name": None,
            "version_name": None,
            "version_code": None,
            "target_sdk": None,
            "min_sdk": None,
            "signature_sha256": [],
            "activities": [],
            "permissions": [],
            "zip_entries_count": len(entries),
            "note": "Install 'androguard' or ensure 'aapt'/'aapt2' is in PATH for full manifest parsing.",
        }

    info["apk_file"] = os.path.basename(args.apk)
    info["file_size_bytes"] = os.path.getsize(args.apk)
    info["apk_sha256"] = apk_sha256

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)

    print(f"[INFO] Saved APK info to {args.output}", flush=True)


if __name__ == "__main__":
    main()
