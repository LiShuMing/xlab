#!/usr/bin/env python3
"""Fail if Python unittest discovery silently finds no tests."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
if suite.countTestCases() == 0:
    sys.exit("ERROR: no optimizer tests discovered")
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
