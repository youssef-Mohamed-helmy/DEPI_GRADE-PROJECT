import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

DANGEROUS_PERMISSIONS = {
    "android.permission.READ_CONTACTS": "Can read user contacts and personal info.",
    "android.permission.WRITE_CONTACTS": "Can modify or delete user contacts.",
    "android.permission.READ_SMS": "Can read SMS messages (often used for OTP interception).",
    "android.permission.SEND_SMS": "Can send SMS messages (financial/toll fraud risk).",
    "android.permission.RECEIVE_SMS": "Can monitor incoming SMS messages.",
    "android.permission.RECORD_AUDIO": "Can record ambient audio via microphone.",
    "android.permission.CAMERA": "Can capture photos/videos via camera.",
    "android.permission.ACCESS_FINE_LOCATION": "Can track precise GPS location.",
    "android.permission.ACCESS_COARSE_LOCATION": "Can track approximate network location.",
    "android.permission.READ_CALL_LOG": "Can view phone call history.",
    "android.permission.SYSTEM_ALERT_WINDOW": "Can draw overlays over other apps (phishing/overlay risk).",
    "android.permission.REQUEST_INSTALL_PACKAGES": "Can silently trigger installation of other APKs.",
    "android.permission.READ_EXTERNAL_STORAGE": "Can read files from shared storage.",
    "android.permission.WRITE_EXTERNAL_STORAGE": "Can write/delete files in shared storage.",
}

def find_sandbox_test_data():
    for base in [Path.cwd(), *Path.cwd().parents]:
        cand = base / "sandbox" / "test_data"
        if cand.is_dir():
            return cand.resolve()
    return None

def resolve_apk(apk_arg: str) -> Path:
    root = find_sandbox_test_data()
    if not root:
        raise RuntimeError("sandbox/test_data directory not found.")
    raw = Path(apk_arg)
    if raw.is_symlink():
        raise ValueError("Symlinked APK paths are not allowed.")
    cand = raw if raw.is_absolute() else (Path.cwd() / raw)
    if cand.is_symlink():
        raise ValueError("Symlinked APK paths are not allowed.")
    res = cand.resolve()
    try:
        res.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"APK must be inside sandbox/test_data: {apk_arg}") from exc
    if not res.is_file():
        raise FileNotFoundError(f"APK file not found: {apk_arg}")
    if not zipfile.is_zipfile(res):
        raise ValueError(f"Invalid or corrupt APK archive: {apk_arg}")
    return res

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

def find_aapt():
    for t in ("aapt2", "aapt"):
        w = shutil.which(t)
        if w:
            return w
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if sdk:
        bt = Path(sdk) / "build-tools"
        if bt.is_dir():
            for ver in sorted(bt.iterdir(), reverse=True):
                for exe in ("aapt2.exe", "aapt.exe", "aapt2", "aapt"):
                    c = ver / exe
                    if c.is_file():
                        return str(c)
    return None

def extract_perms(apk_path: Path) -> list[str]:
    try:
        from androguard.core.apk import APK
        perms = APK(str(apk_path)).get_permissions()
        if perms is None:
            raise RuntimeError("Failed to parse AndroidManifest.xml with Androguard.")
        return list(dict.fromkeys(perms))
    except ImportError:
        pass
    aapt = find_aapt()
    if not aapt:
        raise RuntimeError("Neither androguard nor aapt/aapt2 is available.")
    res = subprocess.run([aapt, "dump", "permissions", str(apk_path)], check=False, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"aapt dump permissions failed: {res.stderr.strip() or res.returncode}")
    out = []
    for line in res.stdout.splitlines():
        m = re.search(r"name='([^']+)'", line)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out

def main():
    parser = argparse.ArgumentParser(description="Analyze APK permissions.")
    parser.add_argument("--apk", required=True)
    parser.add_argument("--output", default="permission_analysis.json")
    args = parser.parse_args()
    try:
        apk_path = resolve_apk(args.apk)
        out_file = resolve_out(args.output, "permission_analysis.json")
        print(f"[INFO] Analyzing permissions for: {apk_path}", flush=True)
        perms = extract_perms(apk_path)
        risks = []
        for p in perms:
            if p in DANGEROUS_PERMISSIONS:
                risks.append({"permission": p, "severity": "HIGH" if any(k in p for k in ("SMS", "CONTACTS", "ALERT", "INSTALL")) else "MEDIUM", "reason": DANGEROUS_PERMISSIONS[p]})
        data = {"apk_file": apk_path.name, "total_permissions_found": len(perms), "risky_permissions_count": len(risks), "risk_level": "HIGH" if any(x["severity"] == "HIGH" for x in risks) else ("MEDIUM" if risks else "LOW"), "all_permissions": perms, "risky_permissions": risks}
        out_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[INFO] Analysis complete. Risk Level: {data['risk_level']}. Output saved to {out_file}", flush=True)
    except Exception as exc:  # noqa: BLE001 - report parser, ADB-tooling, and filesystem failures to the CLI.
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
