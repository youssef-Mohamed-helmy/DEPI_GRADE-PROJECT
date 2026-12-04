# ORBIT — Modular Tool Orchestrator

A secure tool orchestration workspace for Windows, Linux, and Android. ORBIT supports two modes: a local FastAPI Runner for single-machine development, and a cloud control plane that routes requests to authenticated Windows/Linux Agents over outbound secure WebSockets. Tools still execute as isolated local subprocesses on the Agent host, not on the public cloud container.

## What ORBIT helps you do

ORBIT turns a small set of local diagnostic tools into guided, visible workflows. It helps students learn how host and Android evidence is collected, and helps technicians create repeatable first-pass snapshots for troubleshooting and support handoffs. The operator chooses the platform and modules, reviews the inputs, starts the run, and inspects the logs and output files.

The interface includes guided workflows for a Windows endpoint baseline, Windows startup review, Linux device snapshot, safe file-handling lab, Android APK review, and authorized Android device snapshot. Choosing a workflow only preselects modules; it never runs them automatically.

**Scope boundary:** ORBIT is not an EDR, antivirus, malware detector, continuous monitor, vulnerability scanner, remote fleet manager, or automated remediation product. It reports local inventory and analysis outputs for a human to review. See [Product Purpose and Positioning](docs/PRODUCT_POSITIONING.md) for intended users, limitations, and commercial-readiness gaps.

## Requirements

- Python 3.11 recommended (the current CI matrix uses 3.11).
- Node.js 20 or later and npm for the Frontend.
- Android SDK Platform Tools (`adb`) and an authorized emulator/device for Android device commands. APK parsing uses Androguard; `aapt`/`aapt2` can be used where configured.

## Backend setup — Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r runner\requirements.txt

# Optional: configure the local-only passphrase for file_encryptor. Never commit it.
$env:PERSON4_ENCRYPTOR_KEY = "<local passphrase>"

Push-Location .\runner
..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
Pop-Location
```

## Backend setup — Linux/macOS

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r runner/requirements.txt

# Optional: configure the local-only passphrase for file_encryptor. Never commit it.
export PERSON4_ENCRYPTOR_KEY='<local passphrase>'
cd runner
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The local Runner binds to loopback only at `http://127.0.0.1:8000`. Keep it running while using the Frontend. For cloud execution on Render, deploy the broker and start a trusted Agent on the target machine; see [Cloud deployment on Render](docs/cloud-render-agent.md).

## Frontend setup

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. By default the UI connects to `http://127.0.0.1:8000`. To use another Runner URL, set `NEXT_PUBLIC_RUNNER_URL` before starting/building the Frontend. Cloud deployments also set `NEXT_PUBLIC_ORBIT_AUTH=true` to enable the shared-password login screen.

## Remote Agent

Run a trusted Agent on a target computer after installing its runtime-only dependencies and setting `ORBIT_CLOUD_URL` plus `ORBIT_AGENT_TOKEN`:

```bash
python -m pip install -r requirements-agent.txt
python -m runner.agent
```

Set `PERSON4_ENCRYPTOR_KEY` (at least 12 characters) in the Agent host environment to enable the non-destructive File Encryptor. The secret is never submitted by the browser or stored in Render.

A Windows Agent exposes Windows modules, a Linux Agent exposes Linux-compatible modules, APK static-analysis modules can run on either host, and Android device modules require an authorized ADB device connected to the Agent host. The browser refreshes its available tool list when Agent capabilities change. For all Render Free limitations, security settings, and deployment steps, see [docs/cloud-render-agent.md](docs/cloud-render-agent.md).

## Validation

```bash
python tests/validate_manifests.py
python -m ruff check .
python -m pytest -q
```

The integration tests use the real local Runner at `127.0.0.1:8000`; they skip locally when it is not running, but CI starts the Runner and treats a failed health check as a job failure. Windows-only tool tests require Windows. Android device integration requires an authorized emulator/device and is not simulated by the Linux/Windows CI matrix.

## Repository ownership

- `runner/`, `docs/api.md`, `docs/tool-manifest.md`: Runner, cloud broker, and Agent protocol (Mohamed Ashraf).
- `.github/`, `tests/`, `docs/events.md`: QA and CI (Mostafa Mamdouh).
- `frontend/`: Next.js dashboard (Mostafa Abu Shawq).
- `tools/file_encryptor/`, `tools/python_listener/`, `tools/device_info_collector/`, `tools/zip_packager/`: Person 4.
- `tools/apk_info/`, `tools/android_device_info/`, `tools/apk_permission_analyzer/`, `tools/logcat_collector/`: Person 5.
- `tools/sysinfo_windows/`, `tools/process_lister/`, `tools/persistence_checker/`, `tools/network_conn_checker/`: Person 6.

## Safety boundaries

In local mode, the Runner binds to loopback. In Render cloud mode, the public broker binds to Render's assigned port and requires authenticated browser sessions plus an authenticated Agent token. Target-machine execution remains on a trusted Windows/Linux Agent. Tool inputs remain in the Agent's approved `sandbox/test_data/`, outputs remain in `sandbox/runs/<run_id>/<tool_id>/`, and original test files are preserved. Windows persistence inspection is read-only. Android APK tools analyze files statically; device operations require an explicitly connected and authorized ADB target.
