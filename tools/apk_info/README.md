# apk_info

Extracts metadata (package name, version name/code, signature SHA-256, target SDK, activities, permissions, and file SHA-256) statically from an Android APK inside sandbox/test_data/.

## CLI Usage
python tools/apk_info/main.py --apk test_data/sample.apk --output apk_info.json

## Safety Notes
- Operates strictly statically on the provided APK inside sandbox/test_data/.
- Does not install or execute the APK on any device.
- Writes output to ORCHESTRATOR_ARTIFACTS_DIR when set or to the specified/default output path.
- Exits with a non-zero status code on missing required tools, invalid/corrupt APKs, or incomplete metadata.
