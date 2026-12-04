#!/usr/bin/env python3
"""Non-destructive AES-GCM simulation over explicit files in sandbox/test_data."""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SANDBOX_TEST_ROOT = PROJECT_ROOT / "sandbox" / "test_data"
ARTIFACTS_ROOT = PROJECT_ROOT / "artifacts"
MAGIC = b"P4SIM1\n"
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILES = 100
EXT_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")


class EncryptorError(ValueError):
    """Expected validation or encryption error."""


def _inside(base: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(base)
        return True
    except ValueError:
        return False


def resolve_test_dir(raw_path: str | Path, sandbox_root: Path | None = None) -> Path:
    """Resolve a path beneath sandbox/test_data.

    Direct CLI users may pass a path relative to sandbox/test_data. The Runner
    resolves manifest path parameters first, so it may pass an absolute path;
    that absolute path is accepted only when it remains inside this same root.
    """
    root = (sandbox_root or SANDBOX_TEST_ROOT).resolve()
    raw = Path(raw_path)
    if not raw.is_absolute() and ".." in raw.parts:
        raise EncryptorError("--target-dir must stay inside sandbox/test_data")
    lexical = raw if raw.is_absolute() else root / raw
    try:
        lexical_relative = lexical.absolute().relative_to(root)
    except ValueError as exc:
        raise EncryptorError("--target-dir must stay inside sandbox/test_data") from exc
    current = root
    for part in lexical_relative.parts:
        current = current / part
        if current.is_symlink():
            raise EncryptorError("Symlinks are not allowed in sandbox paths")
    candidate = lexical.resolve(strict=True)
    if not _inside(root, candidate) or not candidate.is_dir():
        raise EncryptorError("--target-dir must point to a directory inside sandbox/test_data")
    return candidate


def get_artifacts_dir(tool_id: str, artifacts_root: Path | None = None) -> Path:
    """Return this tool's output folder, using the Runner's cwd for run artifacts."""
    root = (artifacts_root or ARTIFACTS_ROOT).resolve()
    runs_root = (PROJECT_ROOT / "sandbox" / "runs").resolve()
    configured = os.environ.get("ORCHESTRATOR_ARTIFACTS_DIR")
    if configured:
        candidate = Path(configured).resolve()
        if not (_inside(root, candidate) or _inside(runs_root, candidate)):
            raise EncryptorError("ORCHESTRATOR_ARTIFACTS_DIR must be inside artifacts/ or sandbox/runs/")
    else:
        cwd = Path.cwd().resolve()
        candidate = cwd if _inside(runs_root, cwd) else root / tool_id
    candidate.mkdir(parents=True, exist_ok=True)
    if candidate.is_symlink():
        raise EncryptorError("Artifact directory cannot be a symlink")
    return candidate


def resolve_passphrase(raw_key: str) -> bytes:
    """Accept a literal passphrase or env:VARIABLE to avoid putting secrets in argv."""
    value = raw_key
    if raw_key.startswith("env:"):
        env_name = raw_key[4:]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
            raise EncryptorError("Invalid environment variable reference for --key")
        value = os.environ.get(env_name, "")
    if len(value) < 12:
        raise EncryptorError("The encryption passphrase must be at least 12 characters")
    return value.encode("utf-8")


def _derive_key(passphrase: bytes, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(passphrase)


def encrypt_bytes(plaintext: bytes, passphrase: bytes) -> bytes:
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key(passphrase, salt)
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, plaintext, MAGIC)


def decrypt_bytes(blob: bytes, passphrase: bytes) -> bytes:
    """Test/helper recovery routine; the CLI deliberately only emits safe copies."""
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 16 + 12 + 16:
        raise EncryptorError("Not a supported P4SIM1 encrypted file")
    offset = len(MAGIC)
    salt = blob[offset:offset + 16]
    nonce = blob[offset + 16:offset + 28]
    ciphertext = blob[offset + 28:]
    try:
        return AESGCM(_derive_key(passphrase, salt)).decrypt(nonce, ciphertext, MAGIC)
    except Exception as exc:
        raise EncryptorError("Wrong passphrase or modified encrypted file") from exc


def _selected_files(target_dir: Path) -> list[Path]:
    files: list[Path] = []
    total = 0
    for item in sorted(target_dir.rglob("*")):
        if item.is_symlink():
            raise EncryptorError(f"Symlink found in test directory: {item}")
        if not item.is_file() or item.name in {"NOTE.txt", "README.md", ".gitkeep"} or item.name.endswith(".enc"):
            continue
        size = item.stat().st_size
        if size > MAX_FILE_BYTES:
            raise EncryptorError(f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit: {item.name}")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise EncryptorError("The selected test data exceeds the 64 MiB total limit")
        files.append(item)
        if len(files) > MAX_FILES:
            raise EncryptorError(f"At most {MAX_FILES} test files can be processed per run")
    if not files:
        raise EncryptorError("No eligible dummy files were found in --target-dir")
    return files


def encrypt_directory(target_dir: Path, passphrase: bytes, extension: str, artifacts_dir: Path | None = None) -> list[Path]:
    ext = extension.removeprefix(".")
    if not EXT_RE.fullmatch(ext):
        raise EncryptorError("--ext must be 1-10 letters or digits, for example enc")
    files = _selected_files(target_dir)
    output_root = get_artifacts_dir("file_encryptor", artifacts_dir) / "encrypted"
    outputs = [output_root / path.relative_to(target_dir).with_name(path.name + "." + ext) for path in files]
    note = target_dir / "NOTE.txt"
    if note.exists() or note.is_symlink():
        raise EncryptorError("NOTE.txt already exists; use a fresh disposable test folder")
    for output in outputs:
        if output.exists() or output.is_symlink():
            raise EncryptorError(f"Refusing to overwrite existing artifact: {output}")
    created: list[Path] = []
    try:
        for source, output in zip(files, outputs):
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as handle:
                handle.write(encrypt_bytes(source.read_bytes(), passphrase))
            created.append(output)
            print(f"[INFO] Encrypted test copy: {source.relative_to(target_dir)} -> {output.relative_to(output_root)}", flush=True)
        note_text = (
            "PERSON 4 - NON-DESTRUCTIVE ENCRYPTION TEST\n"
            "This is a local test artifact, not a ransom note.\n"
            "Original files were preserved and were not renamed or deleted.\n"
            f"Encrypted copies (.{ext}) are stored in this run's artifact directory.\n"
            "Use only disposable files in sandbox/test_data.\n"
        )
        with note.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(note_text)
    except Exception:
        for output in created:
            output.unlink(missing_ok=True)
        raise
    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Non-destructive AES-GCM test-file encryption")
    parser.add_argument("--target-dir", required=True, help="directory beneath sandbox/test_data; Runner may pass a resolved absolute path")
    parser.add_argument("--key", required=True, help="passphrase, or env:VARIABLE to read it from the environment")
    parser.add_argument("--ext", default="enc", help="encrypted artifact extension (default: enc)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        target = resolve_test_dir(args.target_dir)
        passphrase = resolve_passphrase(args.key)
        outputs = encrypt_directory(target, passphrase, args.ext)
        print(f"[INFO] Created {len(outputs)} encrypted test copy/copies; original files were preserved", flush=True)
        return 0
    except (EncryptorError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
