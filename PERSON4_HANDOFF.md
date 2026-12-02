# Person 4 - tools handoff (Windows + Linux)

This patch contains the four Person 4 tools and their manifests/READMEs/tests. It is prepared for the current `main` snapshot, which now includes Mohamed's FastAPI Runner, ProcessManager, sandbox helper, REST endpoints, WebSocket route, and dummy-tool tests.

## Tools

- `file_encryptor`: `--target-dir`, `--key`, `--ext`; AES-256-GCM encrypted copies of bounded dummy files; original files are never changed or deleted.
- `python_listener`: `--port`, `--protocol tcp|udp`, `--duration`; listens only on `127.0.0.1`; writes connection metadata JSON.
- `device_info_collector`: `--output-format json|csv`, `--output`; collects local OS/CPU/RAM/disk/network-interface/uptime baseline.
- `zip_packager`: `--source-dir`, `--output-name`; packages a selected sandbox test directory into a ZIP with a SHA-256 manifest.

## Compatibility with the current Runner

The current Runner resolves `type: path` parameters to absolute paths before invoking the tool, sets the subprocess working directory to `sandbox/runs/<run_id>/<tool_id>`, and discovers artifacts under that same output directory.

This patch therefore:

- Accepts Runner-resolved absolute input paths only when they remain beneath `sandbox/test_data`.
- Uses the current working directory as the output folder when launched from `sandbox/runs/...`.
- Still uses `artifacts/<tool_id>/` when run manually from the repository root.
- Accepts the Runner-resolved absolute `device_info_collector --output` path only when it stays inside the process output folder.
- Uses `env:PERSON4_ENCRYPTOR_KEY` as the `file_encryptor --key` value so the passphrase itself need not appear in the command arguments. Set `PERSON4_ENCRYPTOR_KEY` in the Runner's environment before starting it.

For the Runner UI, use `test_data/<subfolder>` as the value of `target_dir` and `source_dir`, because the current Runner resolves path parameters relative to the top-level `sandbox/` directory. For direct CLI usage from the repository root, use `<subfolder>`.

## Manual tests

```powershell
$env:PERSON4_ENCRYPTOR_KEY = "replace-with-a-long-local-test-passphrase"
python tools/file_encryptor/main.py --target-dir demo-person4 --key env:PERSON4_ENCRYPTOR_KEY --ext .enc
python tools/python_listener/main.py --port 4444 --protocol udp --duration 5
python tools/device_info_collector/main.py --output-format json --output device_info.json
python tools/zip_packager/main.py --source-dir demo-person4 --output-name person4-bundle.zip
```

## Safety

All file inputs are limited to `sandbox/test_data`; artifacts are limited to the current run folder or the local `artifacts/` folder. The listener binds to loopback only. No C2, remote execution, exfiltration, stealth, persistence, destructive encryption, or source-file deletion is included.

## Integration note for Mohamed

Please set `ORCHESTRATOR_ARTIFACTS_DIR=str(out_dir)` in each subprocess environment. The tools also detect the Runner's per-run working directory as a fallback, but an explicit environment variable makes the integration contract deterministic. Also redact the `key` field from run status/history responses.
