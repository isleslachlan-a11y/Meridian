"""Test wrapper for scripts/check_no_literal_models.py's source-tree scan.

Run: venv/Scripts/python.exe -m unittest tests.test_no_literal_models -v
(from meridian/). Stdlib unittest only -- see tests/test_models.py's own
docstring for why. This is a thin assertion over the same check()
`scripts/check_no_literal_models.py` runs standalone in CI/manually -- one
implementation, two ways to invoke it (a plain script exit code, and a test
assertion with a readable failure message).
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from check_no_literal_models import check


class TestNoLiteralModels(unittest.TestCase):
    def test_no_literal_claude_model_id_outside_registry(self):
        violations = check()
        self.assertEqual(
            violations,
            [],
            "Literal Claude model ID string(s) found outside models.py -- "
            "resolve via resolve_model()/resolve_model_key() instead:\n"
            + "\n".join(violations),
        )


if __name__ == "__main__":
    unittest.main()
