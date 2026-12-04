## Setup

Python 3.10 or later. Install the root requirements and the Runner requirements in the same virtual environment.

**Windows (PowerShell)**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r runner\requirements.txt
```

**Linux / macOS**

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r runner/requirements.txt
```

## Run the Runner

To test `file_encryptor`, set the passphrase in the Runner's environment first:

```powershell
$env:PERSON4_ENCRYPTOR_KEY = "<local test passphrase>"   # Linux: export PERSON4_ENCRYPTOR_KEY='...'
```

```powershell
cd runner
..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Linux / macOS: `cd runner && python -m uvicorn main:app --host 127.0.0.1 --port 8000`.
Never bind to `0.0.0.0`.

## Tests

```bash
python -m pytest -q runner
python -m ruff check runner
```