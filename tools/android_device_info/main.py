import argparse
import json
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

def verify_device(adb: str) -> str:
    res = subprocess.run([adb, "devices"], check=False, capture_output=True, text=True, timeout=10)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to query ADB devices: {res.stderr.strip() or res.returncode}")
    print(f"[INFO] ADB devices output:\n{res.stdout.strip()}", flush=True)
    devs = []
    for line in res.stdout.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2:
            devs.append((parts[0], parts[1]))
    if not devs:
        raise RuntimeError("No ADB device or emulator connected.")
    for serial, state in devs:
        if state == "device":
            return serial
    raise RuntimeError("No authorized ADB device ready; found: " + ", ".join(f"{s} ({st})" for s, st in devs))

def sh(adb: str, serial: str, cmd: list[str]) -> str:
    res = subprocess.run([adb, "-s", serial, "shell", *cmd], check=False, capture_output=True, text=True, timeout=10)
    if res.returncode != 0:
        raise RuntimeError(f"ADB shell failed ({' '.join(cmd)}): {res.stderr.strip() or res.returncode}")
    return res.stdout.strip()

def get_cpu(adb: str, serial: str) -> dict:
    abi = sh(adb, serial, ["getprop", "ro.product.cpu.abi"])
    hw = sh(adb, serial, ["getprop", "ro.hardware"])
    raw = sh(adb, serial, ["cat", "/proc/cpuinfo"])
    cores = len([ln for ln in raw.splitlines() if ln.lower().startswith("processor")])
    names = [ln.split(":", 1)[1].strip() for ln in raw.splitlines() if "model name" in ln.lower() or "hardware" in ln.lower()]
    return {"abi": abi, "hardware": hw, "cores": cores or None, "processor_summary": names[0] if names else (hw or abi)}

def get_ram(adb: str, serial: str) -> dict:
    raw = sh(adb, serial, ["cat", "/proc/meminfo"])
    tot = avail = None
    for ln in raw.splitlines():
        parts = ln.split()
        if ln.startswith("MemTotal:") and len(parts) >= 2 and parts[1].isdigit():
            tot = int(parts[1])
        elif ln.startswith("MemAvailable:") and len(parts) >= 2 and parts[1].isdigit():
            avail = int(parts[1])
    if tot is None:
        raise RuntimeError("Unable to read RAM info.")
    used = (tot - avail) if avail is not None else None
    return {"total_mb": round(tot / 1024, 2), "available_mb": round(avail / 1024, 2) if avail is not None else None, "used_mb": round(used / 1024, 2) if used is not None else None}

def get_storage(adb: str, serial: str) -> dict:
    raw = sh(adb, serial, ["df", "-k", "/data"])
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if len(lines) < 2:
        raise RuntimeError("Unable to read /data storage.")
    parts = lines[-1].split()
    if len(parts) < 4 or not all(parts[i].isdigit() for i in (1, 2, 3)):
        raise RuntimeError(f"Unexpected df output: {lines[-1]}")
    tot, used, avail = int(parts[1]), int(parts[2]), int(parts[3])
    return {"mount": "/data", "total_mb": round(tot / 1024, 2), "used_mb": round(used / 1024, 2), "available_mb": round(avail / 1024, 2), "use_percent": parts[4] if len(parts) >= 5 else None}

def main():
    parser = argparse.ArgumentParser(description="Collect Android device info.")
    parser.add_argument("--output", default="device_info.json")
    args = parser.parse_args()
    try:
        adb = find_adb()
        if not adb:
            raise RuntimeError("ADB binary not found in PATH or ANDROID_HOME/ANDROID_SDK_ROOT.")
        print(f"[INFO] Using ADB binary: {adb}", flush=True)
        serial = verify_device(adb)
        out_file = resolve_out(args.output, "device_info.json")
        model = sh(adb, serial, ["getprop", "ro.product.model"])
        brand = sh(adb, serial, ["getprop", "ro.product.brand"])
        ver = sh(adb, serial, ["getprop", "ro.build.version.release"])
        sdk = sh(adb, serial, ["getprop", "ro.build.version.sdk"])
        fp = sh(adb, serial, ["getprop", "ro.build.fingerprint"])
        if not model or not ver or not fp:
            raise RuntimeError("Incomplete device properties retrieved.")
        info = {"connected": True, "serial": serial, "model": model, "brand": brand, "android_version": ver, "sdk_version": sdk, "build_fingerprint": fp, "cpu": get_cpu(adb, serial), "ram": get_ram(adb, serial), "storage": get_storage(adb, serial)}
        out_file.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[INFO] Saved device info to {out_file}", flush=True)
    except Exception as exc:  # noqa: BLE001 - report any ADB/parser/filesystem failure as a CLI error.
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
