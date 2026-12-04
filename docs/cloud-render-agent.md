# ORBIT cloud deployment on Render Free

This deployment uses a **cloud control plane + trusted local Agents**. Render does not execute Windows or Android host-inspection tools inside its Linux container. Instead, a Windows/Linux Agent makes an outbound secure WebSocket connection to Render and executes each accepted tool on the computer where that Agent is running.

## What runs where

- Frontend: Vercel (free Hobby) or another static frontend host.
- Cloud API / broker: Render Free Docker Web Service.
- Windows inventory, process, registry/startup, network and file tools: a connected Windows Agent.
- Linux-compatible local tools: a connected Linux Agent.
- APK static analysis: any connected Windows/Linux Agent with the project dependencies installed.
- Android device info and Logcat: an Agent with Android Platform Tools installed and an authorized ADB device connected.

The Agent connection is outbound `wss://`; no inbound port is opened on the target computer. Agents execute only the existing manifest-registered tools through the existing ProcessManager and sandbox.

## Render service setup

1. Push the reviewed code to a GitHub repository only after local QA is green.
2. In Render, choose **New → Blueprint** and connect that repository. Render reads `render.yaml` and creates `orbit-control-plane` as a Docker Web Service on the Free plan.
3. During setup, supply:
   - `ORBIT_ACCESS_PASSWORD`: a long random password shared only with intended project users.
   - `ORBIT_ALLOWED_ORIGINS`: the exact frontend origin, e.g. `https://your-orbit-ui.vercel.app`. Do not use `*`.
4. Render generates `ORBIT_SESSION_SECRET` and `ORBIT_AGENT_TOKEN`. Keep both private. The Agent token must be copied from the Render service environment to each trusted Agent host.
5. Wait for the service to deploy, then confirm `https://<service>.onrender.com/health` returns `{"status":"ok"}`.

The service listens on Render's `PORT`, binds to `0.0.0.0` inside the container as required by Render, and exposes only the FastAPI HTTP/WebSocket listener through Render's public web-service port.

## Frontend setup

Deploy the `frontend/` directory as a Vercel project.

Set these Vercel environment variables for the Production environment:

```text
NEXT_PUBLIC_RUNNER_URL=https://<service>.onrender.com
NEXT_PUBLIC_ORBIT_AUTH=true
```

Redeploy the frontend after setting them. Then copy the resulting exact Vercel origin into Render's `ORBIT_ALLOWED_ORIGINS` and redeploy the API service. If a preview deployment needs access, add that exact preview origin temporarily; do not allow arbitrary origins.

## Start a trusted Agent

Use Python 3.11 on each target computer. From a clean clone of the same ORBIT commit:

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt

$env:ORBIT_CLOUD_URL = "https://<service>.onrender.com"
$env:ORBIT_AGENT_TOKEN = "<value from Render>"
# Only required for file_encryptor; use at least 12 characters and keep it on the Agent host.
$env:PERSON4_ENCRYPTOR_KEY = "<a strong local passphrase>"

.\.venv\Scripts\python.exe -m runner.agent
```

### Linux / macOS

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-agent.txt

export ORBIT_CLOUD_URL='https://<service>.onrender.com'
export ORBIT_AGENT_TOKEN='<value from Render>'
# Only required for file_encryptor; use at least 12 characters and keep it on the Agent host.
export PERSON4_ENCRYPTOR_KEY='<a strong local passphrase>'
python -m runner.agent
```

The Agent reports which platforms and tools it can execute. A Windows Agent exposes Windows tools. A Linux Agent exposes Linux-compatible tools. APK static analyzers can run on either. The two live Android-device tools are advertised only when `adb devices` shows an authorized device. Install Android SDK Platform Tools, connect the device, accept its debugging authorization prompt, and restart the Agent after connecting it.

For tools that accept a `path` input, the path is resolved by the Agent against its local approved sandbox. Place test inputs under that Agent clone's `sandbox/test_data/` directory and enter a sandbox-relative path in the web UI. A browser path such as `C:\Users\...` is not a path on the remote Agent.

## Security model and current limits

- Cloud endpoints require a shared access password. Successful login returns a short-lived signed bearer session (12 hours); the browser stores it in `sessionStorage`.
- Agent registration and artifact upload require the separate `ORBIT_AGENT_TOKEN`; artifact uploads also identify the assigned Agent, and the broker rejects events or files from an Agent that does not own that Run. Use the token only on trusted target computers.
- Agents maintain an outbound WSS connection and send an inbound heartbeat every 20 seconds. The broker routes only to an Agent that advertises the requested platform and every requested tool ID. If the connection drops, the Agent terminates active child processes rather than continue untracked runs.
- The Runner remains responsible for parameter validation, shell-free subprocess launch, per-tool timeouts, stop handling, sandbox path validation, and secret redaction.
- `PERSON4_ENCRYPTOR_KEY` belongs on the Agent host, not in GitHub, the browser, or Render.
- The shared-password MVP is a **single trusted project workspace**, not a multi-tenant public SaaS. Anyone with the shared password can see project runs and connected Agents. Do not publish the password; use a unique password of at least 12 characters.
- Render Free has an ephemeral filesystem and can restart or spin down. Run history is in memory and cloud-copied artifacts are temporary; download important artifacts promptly. Each Agent also retains its own local `sandbox/runs/` artifacts.
- Cloud artifact transfer is capped at 20 MiB per file by default. Increase `ORBIT_MAX_ARTIFACT_BYTES` only after considering Render memory and bandwidth limits.
- The Free service is not guaranteed to stay awake forever. If neither a browser nor an Agent sends inbound traffic for 15 minutes, Render spins it down. The next HTTP request or WebSocket connection wakes it, typically with about a one-minute cold start. A running Agent heartbeat can keep it active, consuming the workspace's monthly free instance hours.
- This MVP keeps current run state in memory. A Render restart clears cloud history and active broker sessions; Agents reconnect automatically, but an interrupted cloud run may need to be started again.

## Local development stays supported

Leave `ORBIT_CLOUD_MODE` unset or `false`, and run the Runner as described in the main README. Local mode does not require cloud authentication or an Agent connection.
