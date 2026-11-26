# apk_info

Extracts metadata (package name, version, SDK levels, signature hashes, activities, permissions, and file SHA-256) from an Android APK file.

## CLI Usage
```bash
python tools/apk_info/main.py --apk path/to/app.apk --output apk_info.json

ls -la tools/apk_info/
cat << 'EOF' > tools/apk_info/README.md
# apk_info

Extracts metadata (package name, version, SDK levels, signature hashes, activities, permissions, and file SHA-256) from an Android APK file.

## CLI Usage
python tools/apk_info/main.py --apk path/to/app.apk --output apk_info.json

## Safety Notes
- Operates strictly locally on the provided APK file.
- Does not execute or install the APK on any device.
