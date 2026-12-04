import json
import os
from pathlib import Path

output_dir = Path(os.environ["ORCHESTRATOR_ARTIFACTS_DIR"])
output_dir.mkdir(parents=True, exist_ok=True)
secret = os.environ.get("PERSON4_ENCRYPTOR_KEY", "")
(output_dir / "secret-check.json").write_text(
    json.dumps({"secret_present": bool(secret), "secret_value": secret}),
    encoding="utf-8",
)
print(f"probe received secret: {secret}", flush=True)
