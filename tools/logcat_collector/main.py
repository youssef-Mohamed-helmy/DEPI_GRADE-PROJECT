import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def resolve_out(out_arg: str, default_name: str) -> Path:
    name = out_arg.strip() if out_arg else default_name
    env_dir = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR", "").strip()
    p = Path(name)
    if env_dir:
        ar = Path(env_dir).resolve()
        ar.mkdir(parents=True, exist_ok=True)
        r = p.resolve() if p.is_absolute() else (ar / p).resolve()
        r.relative_to(ar)
        r.parent.mkdir(parents=True, exist_ok=True)
        return r
    r = p.resolve()
    r.parent.mkdir(parents=True, exist_ok=True)
    return r

def find_adb():
    w = shutil.which("adb")
    if w:
        return w
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if sdk:
        c = Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
        if c.is_file():
            return str(c)
    return None

def main():
    parser = argparse.ArgumentParser(description="Collect Android logcat output.")
    parser.add_argument("--lines", type=int, default=100)
    parser.add_argument("--tag", default="")
    parser.add_argument("--output", default="logcat.txt")
    args = parser.parse_args()
    try:
        if args.lines <= 0:
            raise ValueError("--lines must be a positive integer.")
        adb = find_adb()
        if not adb:
            raise RuntimeError("ADB binary not found in PATH or ANDROID_HOME/ANDROID_SDK_ROOT.")
        out_file = resolve_out(args.output, "logcat.txt")
        print(f"[INFO] Collecting up to {args.lines} logcat lines using {adb}...", flush=True)
        cmd = [adb, "logcat", "-d", "-t", str(args.lines)]
        if args.tag:
            cmd.extend(["-s", f"{args.tag}:V"])
        res = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            err = res.stderr.strip() or res.stdout.strip() or f"adb logcat exited with code {res.returncode}"
            raise RuntimeError(f"adb logcat failed: {err}")
        out_file.write_text(res.stdout, encoding="utf-8")
        print(f"[INFO] Logcat saved to {out_file}", flush=True)
    except Exception as exc:  # noqa: BLE001 - turn ADB and filesystem failures into a clear CLI error.
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
