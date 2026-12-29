#!/usr/bin/env python3
"""Entry shim used by the MCPB bundle (`uv run --directory <bundle> server.py`)."""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from godot_mcp.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
