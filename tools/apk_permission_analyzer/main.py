import argparse
import json
import os
import re
import sys
import zipfile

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


def extract_permissions(apk_path: str):
    try:
        from androguard.core.apk import APK  # type: ignore
        apk = APK(apk_path)
        return apk.get_permissions()
    except Exception:
        pass

    permissions = []
    try:
        with zipfile.ZipFile(apk_path, "r") as zf:
            if "AndroidManifest.xml" in zf.namelist():
                content = zf.read("AndroidManifest.xml").decode("latin-1", errors="ignore")
                matches = re.findall(r"android\.permission\.[A-Za-z0-9_]+", content)
                permissions = list(set(matches))
    except Exception:
        pass
    return permissions


def main():
    parser = argparse.ArgumentParser(description="Analyze APK permissions for security risks.")
    parser.add_argument("--apk", required=True, help="Path to APK file")
    parser.add_argument("--output", default="permission_analysis.json", help="Path to output JSON")
    args = parser.parse_args()

    if not os.path.isfile(args.apk):
        print(f"[ERROR] APK file not found: {args.apk}", file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] Analyzing permissions for: {args.apk}", flush=True)
    raw_permissions = extract_permissions(args.apk)

    flagged_risks = []
    for perm in raw_permissions:
        if perm in DANGEROUS_PERMISSIONS:
            flagged_risks.append({
                "permission": perm,
                "severity": "HIGH" if "SMS" in perm or "CONTACTS" in perm or "ALERT" in perm else "MEDIUM",
                "reason": DANGEROUS_PERMISSIONS[perm]
            })

    result = {
        "apk_file": os.path.basename(args.apk),
        "total_permissions_found": len(raw_permissions),
        "risky_permissions_count": len(flagged_risks),
        "risk_level": "HIGH" if any(r["severity"] == "HIGH" for r in flagged_risks) else ("MEDIUM" if flagged_risks else "LOW"),
        "all_permissions": raw_permissions,
        "risky_permissions": flagged_risks,
    }

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"[INFO] Analysis complete. Risk Level: {result['risk_level']}. Output saved to {args.output}", flush=True)


if __name__ == "__main__":
    main()
