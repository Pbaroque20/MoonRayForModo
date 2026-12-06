# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime in MoonLightIPR with motion blur off reads the shutter's ends for its motion vectors alone: not where no
motion vector output is on screen (panel._shutter_for_vectors_only). Read whole twice more at each edit, a user's
mosquito scene held Modo 12 to 15 s at each drag's release (the user, 2026-12-05). Blur on, the motion buffer shown, or
another engine: read as before; a final Render keeps its vectors."""
import ast
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


def method(name):
    tree = ast.parse(PANEL.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            namespace = {}
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(PANEL), 'exec'), namespace)
            return namespace[name]
    raise AssertionError(name + ' not found')


def panel(engine='moonlightipr', blur=False, buffer='beauty', aovs=()):
    combo = SimpleNamespace(currentData=lambda: buffer)
    return SimpleNamespace(_engine=lambda: engine, _moonlightipr_blur=lambda: blur, buffer=combo,
                           _kept_capture={'custom_aovs': list(aovs)})


class VectorsOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        cls.only = staticmethod(method('_shutter_for_vectors_only'))
        # The method imports outputs relatively: give it a package to import from.
        import moonray_modo.outputs as outputs  # noqa: F401
        cls.globals_package = 'moonray_modo'

    def call(self, fake):
        fn = self.only
        fn.__globals__['__package__'] = self.globals_package
        return fn(fake)

    def test_blur_off_beauty_shown_skips_the_shutter(self):
        self.assertTrue(self.call(panel()))

    def test_blur_on_reads_it(self):
        self.assertFalse(self.call(panel(blur=True)))

    def test_motion_buffer_shown_reads_it(self):
        self.assertFalse(self.call(panel(buffer='motion')))
        self.assertFalse(self.call(panel(buffer='mv', aovs=[{'name': 'mv', 'kind': 'motion'}])))

    def test_other_engines_read_it(self):
        self.assertFalse(self.call(panel(engine='moonray')))

    def test_both_places_ask_it(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn('if blurred and moving is not False and camera_place is None and not self._shutter_for_vectors_only():', text)
        self.assertIn('if not still and self._following and self._shutter_for_vectors_only():return frame', text)


if __name__ == '__main__':
    unittest.main()
