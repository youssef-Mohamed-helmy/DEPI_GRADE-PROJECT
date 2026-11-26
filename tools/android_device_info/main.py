import argparse
import json
import os
import shutil
import subprocess
import sys


def find_adb():
    adb_path = shutil.which("adb")
    if adb_path:
        return adb_path

    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if android_home:
        candidate = os.path.join(android_home, "platform-tools", "adb.exe" if os.name == "nt" else "adb")
        if os.path.isfile(candidate):
            return candidate

    return "adb"


def run_adb_shell(adb: str, prop: str) -> str:
    try:
        res = subprocess.run([adb, "shell", "getprop", prop], capture_output=True, text=True, timeout=5)
        return res.stdout.strip()
    except Exception:
        return ""


def main():
    parser = argparse.ArgumentParser(description="Collect basic Android device info via ADB.")
    parser.add_argument("--output", default="device_info.json", help="Path to output JSON file")
    args = parser.parse_args()

    adb = find_adb()
    print(f"[INFO] Using ADB binary: {adb}", flush=True)

    # Check connected devices
    try:
        devices_res = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=5)
        print(f"[INFO] ADB devices output:\n{devices_res.stdout.strip()}", flush=True)
    except Exception as e:
        print(f"[WARNING] Could not run 'adb devices': {e}", file=sys.stderr)

    model = run_adb_shell(adb, "ro.product.model")
    brand = run_adb_shell(adb, "ro.product.brand")
    android_ver = run_adb_shell(adb, "ro.build.version.release")
    sdk_ver = run_adb_shell(adb, "ro.build.version.sdk")
    fingerprint = run_adb_shell(adb, "ro.build.fingerprint")
    abi = run_adb_shell(adb, "ro.product.cpu.abi")

    info = {
        "connected": bool(model or android_ver),
        "model": model or "Unknown",
        "brand": brand or "Unknown",
        "android_version": android_ver or "Unknown",
        "sdk_version": sdk_ver or "Unknown",
        "cpu_abi": abi or "Unknown",
        "fingerprint": fingerprint or "Unknown",
    }

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)

    print(f"[INFO] Saved device info to {args.output}", flush=True)


if __name__ == "__main__":
    main()
