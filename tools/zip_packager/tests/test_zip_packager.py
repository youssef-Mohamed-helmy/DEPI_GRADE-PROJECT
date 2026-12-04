import hashlib
import json
import zipfile

import pytest

from tools.zip_packager.main import PackagerError, package_directory, resolve_source_dir


def test_packages_files_with_sha256_manifest(tmp_path):
    source_root = tmp_path / "test_data"
    source = source_root / "demo"
    source.mkdir(parents=True)
    file_path = source / "hello.txt"
    file_path.write_text("hello orbit", encoding="utf-8")

    resolved = resolve_source_dir("demo", source_root)
    archive_path = package_directory(resolved, "ci-package", tmp_path / "artifacts")
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.read("hello.txt").decode() == "hello orbit"
        manifest = json.loads(archive.read("package_manifest.json"))
    entry = manifest["files"][0]
    assert entry["path"] == "hello.txt"
    assert entry["sha256"] == hashlib.sha256(b"hello orbit").hexdigest()


def test_rejects_traversal_and_sensitive_files(tmp_path):
    source_root = tmp_path / "test_data"
    source_root.mkdir()
    with pytest.raises(PackagerError):
        resolve_source_dir("../outside", source_root)

    source = source_root / "demo"
    source.mkdir()
    (source / ".env").write_text("do-not-package", encoding="utf-8")
    with pytest.raises(PackagerError):
        package_directory(source, "unsafe", tmp_path / "artifacts")
