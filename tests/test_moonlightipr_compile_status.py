# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's compile notice holds the status line while its GPU program compiles (the user's video, 2026-12-12: the
compile line and "Rendering \u00b7 MoonLightIPR active" took turns)."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class CompileStatus(unittest.TestCase):
    def test_a_render_begun_while_compiling_keeps_the_compile_line(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py').read_text(encoding='utf-8')
        begin = text[text.index('def _begin_moonlightipr('):text.index('def _moonlightipr_compiling(')]
        self.assertIn("if getattr(self,'moonlightipr_compile',None) is not None:self._moonlightipr_compile_status()", begin)
        self.assertIn("else:self.status.emit('Rendering \u00b7 '+self.backend_status)", begin)
        # Its one other "Rendering": when the compile is done.
        done = text[text.index('def _moonlightipr_compiling('):text.index('def _moonlightipr_compile_status(')]
        self.assertIn("self.moonlightipr_compile=None;self.moonlightipr_compile_tick.stop()", done)


if __name__ == '__main__':
    unittest.main()
