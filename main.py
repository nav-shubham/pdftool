"""Root launcher entry point for pdftool."""

import sys
from pathlib import Path

# Ensure src is on sys.path for direct script execution
src_path = Path(__file__).resolve().parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

from pdftool.cli import main

if __name__ == "__main__":
    sys.exit(main())
