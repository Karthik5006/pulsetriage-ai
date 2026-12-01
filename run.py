#!/usr/bin/env python3
"""One-command launcher for PulseTriage AI (`python3 run.py`)."""
from __future__ import annotations

from pathlib import Path
import sys

SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pulsetriage.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["serve", "--seed-demo"]))
