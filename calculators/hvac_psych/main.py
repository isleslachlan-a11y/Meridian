"""
main.py
=======
Entry point for the HVAC Psychrometric Chart application.

Usage
-----
    python main.py

Starts the Tkinter GUI window.  All calculation logic is in the supporting
modules; this file only wires the application together and handles
top-level exception reporting.
"""

from __future__ import annotations
import sys
import os

# Ensure project root is on the Python path so relative imports resolve
sys.path.insert(0, os.path.dirname(__file__))

try:
    import tkinter as tk
except ImportError:
    print("ERROR: tkinter is not available.  Please install the python3-tk "
          "package for your operating system.", file=sys.stderr)
    sys.exit(1)

try:
    import matplotlib
    import numpy
    import scipy
except ImportError as exc:
    print(f"ERROR: Missing required library — {exc}\n"
          "Install with:  pip install matplotlib numpy scipy",
          file=sys.stderr)
    sys.exit(1)


def main() -> None:
    """Launch the HVAC Psychrometric Chart application."""
    from gui import HVACApp

    app = HVACApp()
    app.mainloop()


if __name__ == "__main__":
    main()
