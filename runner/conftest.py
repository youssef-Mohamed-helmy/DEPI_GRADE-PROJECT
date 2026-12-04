"""Test configuration for the isolated dummy tool runner."""

import os
from pathlib import Path

os.environ["RUNNER_TOOLS_DIR"] = str(Path(__file__).parent / "fixtures" / "tools")
