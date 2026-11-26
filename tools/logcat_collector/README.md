# logcat_collector

Dumps recent Android system logs (`adb logcat -d -t <lines>`) with optional tag filtering and writes them to a text file.

## CLI Usage
python tools/logcat_collector/main.py --lines 100 --tag "" --output logcat.txt

## Safety Notes
- Read-only log dump via ADB; does not clear or modify device logs.
