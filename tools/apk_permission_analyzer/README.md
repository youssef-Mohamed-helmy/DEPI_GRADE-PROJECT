# apk_permission_analyzer

Parses Android APK permissions, flags sensitive/dangerous ones (SMS, Contacts, Camera, Location, Overlays), and assigns a risk severity rating.

## CLI Usage
python tools/apk_permission_analyzer/main.py --apk path/to/app.apk --output permission_analysis.json

## Safety Notes
- Static inspection of permissions listed inside the APK.
- Does not modify permissions or execute the application.
