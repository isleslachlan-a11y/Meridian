"""Clean import boundary for the non-GUI parts of the hvac_psych engine.

hvac_psych is a standalone Tkinter/Matplotlib app (see calculators/hvac_psych/main.py)
whose internal modules (hvac_calcs.py, psychrometrics.py, solver.py, utils.py,
constants.py) import each other with bare ``from psychrometrics import ...``-style
statements rather than relative imports -- they were written to be run with
calculators/hvac_psych/ itself on sys.path, not as a package. pages/02_Calculators.py
works around this today with its own sys.path.insert() + importlib hack so it can
borrow a couple of functions without dragging in gui.py/chart.py/main.py (Tkinter
and Matplotlib, both unwanted in a Streamlit/FastAPI process).

This module re-exports the same handful of non-GUI names through one additive,
package-clean entry point (``from calculators.hvac_psych import ...``) by doing the
identical sys.path trick once, here, instead of every caller repeating it. It does
not modify a single line of hvac_calcs.py / psychrometrics.py / utils.py.
"""

from __future__ import annotations

import importlib.util as _importlib_util
import os
import sys

_HVAC_PSYCH_DIR = os.path.dirname(os.path.abspath(__file__))
if _HVAC_PSYCH_DIR not in sys.path:
    sys.path.insert(0, _HVAC_PSYCH_DIR)

from hvac_calcs import run_hvac_calculations, HVACResults  # noqa: E402
from psychrometrics import wet_bulb_from_w, rh_from_w  # noqa: E402

_utils_spec = _importlib_util.spec_from_file_location(
    "_hvac_psych_utils", os.path.join(_HVAC_PSYCH_DIR, "utils.py")
)
_hvac_utils_mod = _importlib_util.module_from_spec(_utils_spec)
_utils_spec.loader.exec_module(_hvac_utils_mod)
validate_inputs = _hvac_utils_mod.validate_inputs

__all__ = [
    "run_hvac_calculations",
    "HVACResults",
    "wet_bulb_from_w",
    "rh_from_w",
    "validate_inputs",
]
