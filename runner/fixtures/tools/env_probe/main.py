import json
import os
from pathlib import Path

output_dir = Path(os.environ["ORCHESTRATOR_ARTIFACTS_DIR"])
output_dir.mkdir(parents=True, exist_ok=True)
data = {
    "pythonunbuffered": os.environ.get("PYTHONUNBUFFERED"),
    "pythonioencoding": os.environ.get("PYTHONIOENCODING"),
    "pythonutf8": os.environ.get("PYTHONUTF8"),
    "artifacts_dir": str(output_dir.resolve()),
    "secret_present": "PERSON4_ENCRYPTOR_KEY" in os.environ,
    "agent_token_present": "ORBIT_AGENT_TOKEN" in os.environ,
    "session_secret_present": "ORBIT_SESSION_SECRET" in os.environ,
    "access_password_present": "ORBIT_ACCESS_PASSWORD" in os.environ,
    "cloud_url_present": "ORBIT_CLOUD_URL" in os.environ,
}
(output_dir / "environment.json").write_text(json.dumps(data), encoding="utf-8")
print("environment probe complete", flush=True)
