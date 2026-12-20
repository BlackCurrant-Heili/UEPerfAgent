#!/usr/bin/env python3
"""Run every read-only test suite (non-package layout, no editor required).

The Tests/ tree is NOT a Python package (no __init__.py), so `unittest
discover` cannot recurse into it. This runner walks the tree, imports each
test_*.py module, and runs its TestCases.  Exit 0 = all green.
"""
import glob
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(ROOT, "ueperfagent")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "stage21_2"))

loader = unittest.TestLoader()
suite = unittest.TestSuite()
count = 0
for path in sorted(glob.glob(os.path.join(TOOLS, "Tests", "**", "test_*.py"),
                             recursive=True)):
    name = "ueperfagent_test_" + os.path.basename(path)[:-3]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    suite.addTests(loader.loadTestsFromModule(mod))
    count += 1

print("Loaded %d test module(s)" % count)
runner = unittest.TextTestRunner(verbosity=2)
result = runner.run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
