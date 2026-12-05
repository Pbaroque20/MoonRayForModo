# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 reads XPU2 RT's engine as it starts: another choice starts the session again. Rhea chosen after XPU2 RT once left
the session on XPU2's frames while the kit said Rhea (the user, 2026-12-04)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from moonray_modo import native  # noqa: E402


class EngineRestart(unittest.TestCase):
    def test_engine_change_restarts(self):
        with mock.patch.object(native, 'xpu2_rt_engine', return_value='rhea'):
            rhea = native.source_switches()
        with mock.patch.object(native, 'xpu2_rt_engine', return_value='xpu2'):
            xpu2 = native.source_switches()
        self.assertNotEqual(rhea, xpu2)


if __name__ == '__main__':
    unittest.main()
