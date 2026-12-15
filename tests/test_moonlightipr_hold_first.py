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
    import time
    namespace = {'DRAG_SAMPLES': 1, 'REFINE_KEEP': 2.0, 'time': time}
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

    def test_a_picture_begun_just_after_an_alt_click_refines(self):
        # "sometimes alt + click gets stuck, it tries to start but reverts back to hold at first sample" (2026-12-15): the
        # detail pass, or the click taken for a move, began another picture, which was held again.
        from unittest import mock
        clock = [100.0]
        with mock.patch('time.monotonic', lambda: clock[0]):
            r, _ = renderer()
            r._moonlightipr_hold_first(7)
            self.assertTrue(r.moonlightipr_refine())
            r.moonlightipr_serial = 8                     # the detail pass's picture, 1 s later
            clock[0] += 1.0
            r._moonlightipr_hold_first(8)
            self.assertEqual(r.moonlightipr.calls, ['hold', 'resume'])
            self.assertFalse(r.moonlightipr_first_held())
            r.moonlightipr_serial = 9                     # an edit well after: held again
            clock[0] += 5.0
            r._moonlightipr_hold_first(9)
            self.assertEqual(r.moonlightipr.calls, ['hold', 'resume', 'hold'])

    def test_a_newer_picture_is_not_refined_by_an_older_hold(self):
        r, _ = renderer()
        r._moonlightipr_hold_first(7)
        r.moonlightipr_serial = 8
        self.assertFalse(r.moonlightipr_first_held())
        self.assertFalse(r.moonlightipr_refine())


class AltClickAnywhere(unittest.TestCase):
    """Alt+click in Modo's 3D view as on the picture (the user, 2026-12-15: "in preview window and modo's 3d view"):
    read from the mouse and keyboard as Windows has them, every 16 ms while a picture is held."""

    def run_clicks(self, states, held=True, start=(100, 100), end=(101, 100), seconds=0.1):
        import types
        from unittest import mock
        text = PANEL.read_text(encoding='utf-8')
        tree = ast.parse(text)
        panel_class = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Panel')
        method = next(n for n in panel_class.body if isinstance(n, ast.FunctionDef) and n.name == '_poll_alt_click')
        cursor = {'pos': start}

        class Point:
            def __init__(self, x, y):
                self.x, self.y = x, y

            def __sub__(self, other):
                return Point(self.x - other.x, self.y - other.y)

            def manhattanLength(self):
                return abs(self.x) + abs(self.y)
        qtgui = types.SimpleNamespace(QCursor=types.SimpleNamespace(pos=lambda: Point(*cursor['pos'])))
        sequence = iter(states)
        interaction = types.ModuleType('moonray_modo.interaction')
        interaction.left_and_alt = lambda: next(sequence)
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        namespace = {'QtGui': qtgui, '__package__': 'moonray_modo'}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(PANEL), 'exec'), namespace)
        refined = []
        renderer = types.SimpleNamespace(moonlightipr_first_held=lambda: held, moonlightipr_refine=lambda: refined.append(1))
        panel = types.SimpleNamespace(disposed=False, renderer=renderer, ALT_CLICK_SECONDS=0.6, ALT_CLICK_PIXELS=6)
        clock = [100.0]
        with mock.patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.interaction': interaction}), \
                mock.patch('time.monotonic', lambda: clock[0]):
            for index in range(len(states)):
                if index == len(states) - 1:
                    cursor['pos'] = end
                    clock[0] += seconds
                namespace['_poll_alt_click'](panel)
        return len(refined)

    def test_an_alt_click_refines(self):
        self.assertEqual(self.run_clicks([(True, True), (True, True), (False, True)]), 1)
        self.assertEqual(self.run_clicks([(True, True), (False, False)]), 1)   # Alt let go with the button

    def test_not_a_click_without_alt_or_moved_or_long(self):
        self.assertEqual(self.run_clicks([(True, False), (False, True)]), 0)                  # Alt pressed after
        self.assertEqual(self.run_clicks([(True, True), (False, True)], end=(160, 100)), 0)   # an orbit
        self.assertEqual(self.run_clicks([(True, True), (False, True)], seconds=2.0), 0)      # held long
        self.assertEqual(self.run_clicks([(True, True), (False, True)], held=False), 0)       # nothing held

    def test_polled_from_the_start(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn('self.alt_click_timer=QtCore.QTimer(self);self.alt_click_timer.setInterval(16)', text)
        self.assertIn('self.alt_click_timer.timeout.connect(self._poll_alt_click);self.alt_click_timer.start()', text)
        interaction = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/interaction.py').read_text(encoding='utf-8')
        self.assertIn('return bool(_key_state(1)&0x8000),bool(_key_state(0x12)&0x8000)', interaction)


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
