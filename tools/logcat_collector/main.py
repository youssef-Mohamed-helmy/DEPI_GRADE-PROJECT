import argparse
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


def main():
    parser = argparse.ArgumentParser(description="Collect Android logcat output via ADB.")
    parser.add_argument("--lines", type=int, default=100, help="Number of recent log lines to dump")
    parser.add_argument("--tag", default="", help="Optional log tag filter (e.g., ActivityManager)")
    parser.add_argument("--output", default="logcat.txt", help="Path to output text file")
    args = parser.parse_args()

    adb = find_adb()
    print(f"[INFO] Collecting up to {args.lines} logcat lines using {adb}...", flush=True)

    cmd = [adb, "logcat", "-d", "-t", str(args.lines)]
    if args.tag:
        cmd.extend(["-s", f"{args.tag}:V"])

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        log_content = res.stdout if res.stdout else res.stderr
        if not log_content:
            log_content = "[INFO] No logcat output returned (check if emulator/device is connected).\n"
    except Exception as e:
        log_content = f"[ERROR] Failed to run adb logcat: {e}\n"
        print(log_content.strip(), file=sys.stderr)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, "w", encoding="utf-8") as f:
        f.write(log_content)

    print(f"[INFO] Logcat saved to {args.output}", flush=True)


if __name__ == "__main__":
    main()
