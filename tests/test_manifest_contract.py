from tests.validate_manifests import discover_manifests, validate_manifest


def test_every_tool_has_a_manifest():
    manifests = discover_manifests()
    assert manifests, "No tool.manifest.json found under tools/*/"
    assert len(manifests) >= 12, f"Expected at least 12 tool manifests, found {len(manifests)}"

def test_all_manifests_are_valid():
    failures = {}
    for path in discover_manifests():
        errs = validate_manifest(path)
        if errs:
            failures[str(path)] = errs
    assert not failures, f"Manifest validation failed:\n{failures}"