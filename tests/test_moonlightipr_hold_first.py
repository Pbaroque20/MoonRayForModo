# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's realtime held at its first samples, Alt-click to refine (Preview Preferences > Hold at first samples,
off by default; the user, 2026-12-15: "have RT behave as normal, but when let go the renderer doesn't continue
accumulating pixel samples, it freezes at its lowest pixel sample, but when the user alt-click, the renderer will start
accumulating"). The renderer's part with a stand-in session: held at its first frame, refined by Alt-click alone."""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py'
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
PREFERENCES = ROOT / 'kit/MoonRayForModo/python/moonray_modo/preferences.py'


def methods(*names):
    text = RENDER.read_text(encoding='utf-8')
    nodes = [n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name in names]
    namespace = {'DRAG_SAMPLES': 1}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(RENDER), 'exec'), namespace)
    return SimpleNamespace(**{name: namespace[name] for name in names})


class Session:
    def __init__(self):
        self.calls = []

    def hold(self):
        self.calls.append('hold')
        return True

    def resume(self):
        self.calls.append('resume')
        return True


def renderer(wanted=True, gathering=256, once=None, output=None):
    said = []
    r = SimpleNamespace(moonlightipr_hold_wanted=wanted, moonlightipr_serial=7, moonlightipr_gathering=gathering, moonlightipr_once=once,
                        active={'output': output}, moonlightipr=Session(), status=SimpleNamespace(emit=said.append), closed=False,
                        canceled=False, using_moonlightipr=True, backend_status='MoonLightIPR active')
    m = methods('_moonlightipr_hold_first', 'moonlightipr_refine', 'moonlightipr_first_held', 'moonlightipr_resume')
    for name in ('_moonlightipr_hold_first', 'moonlightipr_refine', 'moonlightipr_first_held', 'moonlightipr_resume'):
        setattr(r, name, getattr(m, name).__get__(r))
    return r, said


class HeldAtFirstSamples(unittest.TestCase):
    def test_held_at_its_first_frame_once(self):
        r, said = renderer()
        r._moonlightipr_hold_first(7)
        r._moonlightipr_hold_first(7)
        self.assertEqual(r.moonlightipr.calls, ['hold'])
        self.assertTrue(r.moonlightipr_first_held())
        self.assertIn('Alt-click', said[0])

    def test_not_held_where_not_wanted(self):
        for kwargs in ({'wanted': False}, {'gathering': 1}, {'once': 300}, {'output': 'x.exr'}):
            r, _ = renderer(**kwargs)
            r._moonlightipr_hold_first(7)
            self.assertEqual(r.moonlightipr.calls, [], kwargs)
        r, _ = renderer()
        r._moonlightipr_hold_first(6)      # an older picture than the one asked for
        self.assertEqual(r.moonlightipr.calls, [])

    def test_alt_click_refines_and_any_other_click_does_not(self):
        r, _ = renderer()
        r._moonlightipr_hold_first(7)
        self.assertFalse(r.moonlightipr_resume())          # a click elsewhere let go having moved nothing
        self.assertEqual(r.moonlightipr.calls, ['hold'])
        self.assertTrue(r.moonlightipr_refine())           # Alt-click
        self.assertEqual(r.moonlightipr.calls, ['hold', 'resume'])
        self.assertFalse(r.moonlightipr_first_held())
        self.assertFalse(r.moonlightipr_refine())          # once
        # Its next frames, refining, are not held again (a Cobra in a test Modo was, at 6 samples).
        r._moonlightipr_hold_first(7)
        self.assertEqual(r.moonlightipr.calls, ['hold', 'resume'])

    def test_a_newer_picture_is_not_refined_by_an_older_hold(self):
        r, _ = renderer()
        r._moonlightipr_hold_first(7)
        r.moonlightipr_serial = 8
        self.assertFalse(r.moonlightipr_first_held())
        self.assertFalse(r.moonlightipr_refine())


class Wiring(unittest.TestCase):
    def test_preference_off_by_default_and_shown(self):
        text = PREFERENCES.read_text(encoding='utf-8')
        self.assertIn("'moonlightipr/hold_first': (False, bool),", text)
        self.assertIn("check('moonlightipr/hold_first', 'Hold at first samples',", text)

    def test_the_panel_asks_and_alt_click_refines(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn("self.renderer.moonlightipr_hold_wanted=bool(self._following and not output and self.preferences.get('moonlightipr/hold_first'))", text)
        self.assertIn('event.modifiers()&QtCore.Qt.AltModifier', text)
        self.assertIn('self.renderer.moonlightipr_refine()', text)
        render = RENDER.read_text(encoding='utf-8')
        self.assertIn('self._moonlightipr_hold_first(packet[0])', render)


if __name__ == '__main__':
    unittest.main()
