# zip_packager

Packages one explicit directory of test data into a ZIP artifact.

## CLI (matches Person 4 contract)

```bash
python tools/zip_packager/main.py --source-dir . --output-name person4-test-bundle.zip
```

`--source-dir` must be a relative directory beneath `sandbox/test_data/`. The archive is written under `artifacts/zip_packager/` (or the Runner-provided `ORCHESTRATOR_ARTIFACTS_DIR`).

## Design and safety

- Recursively packages regular files inside the selected sandbox directory only.
- Rejects absolute paths, traversal, symlinks, likely private-key/credential/database files, and archives over 100 MiB.
- Does not execute included files or contact a remote service.
- Adds `package_manifest.json` with each included relative path, byte size, and SHA-256 digest.
- Refuses to overwrite an existing archive.
