# file_encryptor

Windows/Linux tool for simulating AES-256-GCM encryption behavior against disposable files only.

## CLI (matches Person 4 contract)

```bash
python tools/file_encryptor/main.py --target-dir . --key env:PERSON4_ENCRYPTOR_KEY --ext .enc
```

Set `PERSON4_ENCRYPTOR_KEY` to a passphrase of at least 12 characters before running. For a one-off test, the `--key` value may be a passphrase directly, but using `env:VARIABLE` avoids exposing it in the process argument list.

`--target-dir` is resolved only beneath `sandbox/test_data/`. Encrypted copies are written under `artifacts/file_encryptor/encrypted/` (or the Runner-provided `ORCHESTRATOR_ARTIFACTS_DIR`). `NOTE.txt` is written into the selected test folder.

## Design and safety

- AES-256-GCM; a per-file random salt and nonce; Scrypt derives the AES key from the passphrase.
- Only regular files under an explicit relative test folder are considered; symlinks, absolute paths, traversal, and files over the configured limits are rejected.
- **Original files are preserved.** Encrypted copies are emitted with the requested extension; nothing is deleted or renamed in place.
- No drive scanning, recursion outside the selected sandbox folder, startup behavior, remote requests, or ransom demand.
- `NOTE.txt` is a neutral test notice, not a ransom note.
