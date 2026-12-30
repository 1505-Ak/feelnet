"""Compatibility entry point for the original local setup command."""

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
        cwd=root,
        check=True,
    )
    subprocess.run([sys.executable, "test_installation.py"], cwd=root, check=True)
