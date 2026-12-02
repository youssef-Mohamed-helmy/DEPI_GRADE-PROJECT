# Modular Tool Orchestrator
Local-first web platform for running code-built security tools.

## Setup and Run (Python 3.10+)

Install both `requirements.txt` and `runner/requirements.txt` into the same virtual environment:

### Windows (PowerShell)
```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r runner\requirements.txt
$env:PERSON4_ENCRYPTOR_KEY = "<local-test-passphrase>"
Push-Location .\runner
& "..\.venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8000