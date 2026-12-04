# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Every tool of Parameter Soak Testing (tools/soak, and the probes it runs in Modo) parses: a broken helper stopped a
test Modo on its first line, behind a dialog no one was there to close (the processing suite, 2026-12-02)."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SoakToolsParse(unittest.TestCase):
    def test_each_parses(self):
        files = sorted((ROOT / 'tools/soak').glob('*.py')) + sorted((ROOT / 'tools').glob('probe_*.py'))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path.name):
                # As Modo's Python 3.9 reads it: no newer grammar either.
                ast.parse(path.read_text(encoding='utf-8'), filename=str(path), feature_version=(3, 9))


if __name__ == '__main__':
    unittest.main()
