import json
from pathlib import Path

from tests.validate_manifests import discover_manifests, validate_manifest


def test_every_tool_has_a_manifest():
    manifests = discover_manifests()
    assert len(manifests) >= 12, f"Expected at least 12 tool manifests, found {len(manifests)}"
    for path in manifests:
        assert (path.parent / "main.py").is_file(), f"Missing main.py for {path.parent.name}"
        assert (path.parent / "README.md").is_file(), f"Missing README.md for {path.parent.name}"


def test_all_manifests_are_valid():
    failures = {str(path): validate_manifest(path) for path in discover_manifests()}
    failures = {path: errors for path, errors in failures.items() if errors}
    assert not failures, f"Manifest validation failed:\n{failures}"


def test_validator_rejects_non_object_root(tmp_path: Path):
    manifest = tmp_path / "tool.manifest.json"
    manifest.write_text("[]", encoding="utf-8")
    assert "root must be a JSON object" in validate_manifest(manifest)[0]


def test_validator_rejects_bad_choice_and_default_types(tmp_path: Path):
    folder = tmp_path / "example_tool"
    folder.mkdir()
    manifest = folder / "tool.manifest.json"
    manifest.write_text(
        json.dumps({
            "id": "example_tool", "name": "Example", "platforms": ["linux"],
            "entrypoint": "main.py", "runtime": "python3", "outputs": ["files"],
            "params": [{"key": "count", "type": "number", "required": False, "default": True, "choices": [1, "two"]}],
        }),
        encoding="utf-8",
    )
    errors = validate_manifest(manifest)
    assert any("choice" in error for error in errors)
    assert any("default" in error for error in errors)


def test_validator_rejects_invalid_utf8(tmp_path: Path):
    folder = tmp_path / "example_tool"
    folder.mkdir()
    manifest = folder / "tool.manifest.json"
    manifest.write_bytes(b"\xff\xfe\xfa")
    assert "not valid UTF-8" in validate_manifest(manifest)[0]
