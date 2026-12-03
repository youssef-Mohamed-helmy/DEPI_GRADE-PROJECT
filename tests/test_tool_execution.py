import subprocess
import sys
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

def run_tool(tool_id: str, args: list[str]):
    """Helper function to run a tool's main.py directly."""
    main_py = REPO_ROOT / "tools" / tool_id / "main.py"
    return subprocess.run(
        [sys.executable, str(main_py)] + args,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT
    )

def test_zip_packager_exit_codes():
    # 1. Test Failure (Missing required arguments) -> Should exit with non-zero
    res_fail = run_tool("zip_packager", [])
    assert res_fail.returncode != 0, "Expected non-zero exit code for missing args"
    
    # 2. Test Failure (Invalid path) -> Should exit with non-zero
    res_bad_path = run_tool("zip_packager", ["--source-dir", "sandbox/test_data/non_existent_folder", "--output-name", "test.zip"])
    assert res_bad_path.returncode != 0, "Expected non-zero exit code for invalid path"

def test_file_encryptor_exit_codes():
    # 1. Test Failure (Missing args) -> Should exit with non-zero
    res_fail = run_tool("file_encryptor", [])
    assert res_fail.returncode != 0

def test_sysinfo_windows_exit_codes():
    # Skip this test if not running on Windows (Abbas's tools are Windows-only)
    if sys.platform != "win32":
        pytest.skip("sysinfo_windows is a Windows-only tool")
        
    # 1. Test Success (Should run and produce output) -> Exit 0
    # (Assuming --output is optional or provided correctly)
    res_success = run_tool("sysinfo_windows", ["--output", "sysinfo_test.json"])
    assert res_success.returncode == 0, f"Tool failed: {res_success.stderr}"