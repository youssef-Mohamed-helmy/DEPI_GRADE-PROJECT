# android_device_info

Gathers hardware/OS properties (model, brand, Android version, SDK level, CPU architecture) from a connected Android emulator/device via ADB.

## CLI Usage
python tools/android_device_info/main.py --output device_info.json

## Safety Notes
- Read-only property check via `adb shell getprop`.
- Does not modify device settings or upload data.
