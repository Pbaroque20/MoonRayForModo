# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the preview shows while things are dragged is what is chosen now. A drag's steps and its release are made from the
scene sent last (panel._kept_capture), which says the buffer and the display that were chosen as it was read. Choosing a
buffer or an exposure sends no scene: a film chosen with realtime on, or an AOV of MoonLightIPR's, gave way to the beauty at
the drag's first step, with the list still naming it."""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import camera_text, display, scene_settings, scene_setup  # noqa: E402

PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')


def settings(**display):
    held = scene_settings.complete({})
    held['display'] = dict(held['display'], view='srgb', **display)
    return held


class Submitted(unittest.TestCase):
    """panel._submit's own lines, over a scene read before."""

    @classmethod
    def setUpClass(cls):
        tree = next(node for node in ast.walk(ast.parse(PANEL)) if isinstance(node, ast.FunctionDef) and node.name == '_submit')
        block = next(node.body for node in ast.walk(tree) if isinstance(node, ast.If) and any(
            isinstance(line, ast.ImportFrom) and line.module == 'scene_setup' for line in node.body))
        cls.lines = [ast.unparse(line) for line in block]
        at = next(index for index, line in enumerate(cls.lines) if line == 'from .scene_setup import shown')
        cls.code = compile('\n'.join(cls.lines[at:at + 2]), 'panel.py', 'exec')
        cls.at = at

    def sent(self, scene, chosen, values):
        names = {'__package__': 'moonray_modo', 'scene': scene, 'values': values,
                 'self': SimpleNamespace(buffer=SimpleNamespace(currentData=lambda: chosen))}
        exec(self.code, names)
        return names['scene']

    def test_the_buffer_and_the_exposure_chosen_since(self):
        read = {'preview_buffer': 'beauty', 'display': scene_setup.shown(settings()), 'meshes': []}
        kept = dict(read)
        sent = self.sent(read, 'displayfilter_film1', settings(exposure=1.5))
        self.assertEqual((sent['preview_buffer'], sent['display']['exposure']), ('displayfilter_film1', 1.5))
        self.assertIs(sent['meshes'], read['meshes'])
        self.assertEqual(read, kept, 'the scene kept is as it was read')
        # Read just now: nothing of it is another.
        fresh = {'preview_buffer': 'normal', 'display': scene_setup.shown(settings(exposure=1.5)), 'compositor': {}}
        self.assertEqual(self.sent(fresh, 'normal', settings(exposure=1.5)), fresh)

    def test_the_graph_edited_since(self):
        # An edit of the compositor's graph has nothing read again: the next scene sent takes it along, for the buffers it asks for.
        graph = {'nodes': [{'id': 1, 'type': 'output'}]}
        read = {'preview_buffer': 'beauty', 'display': scene_setup.shown(settings()), 'compositor': {}}
        self.assertEqual(self.sent(read, 'beauty', dict(settings(), compositor=graph))['compositor'], graph)
        self.assertEqual(read['compositor'], {})

    def test_a_quick_look_has_the_beauty_alone(self):
        self.assertEqual(self.sent({'preview_buffer': 'beauty', '_ipr': True}, 'pbr_validity', settings())['preview_buffer'], 'beauty')

    def test_as_the_list_stands_once_it_is_settled(self):
        self.assertLess(self.lines.index('self._limit_buffers()'), self.at)
        body = PANEL[PANEL.index('    def _submit(self'):]
        self.assertLess(body.index('from .scene_setup import shown'), body.index('self.renderer.submit(scene'))


class Shown(unittest.TestCase):
    def test_by_the_display_settings(self):
        shown = scene_setup.shown(settings(exposure=-1))
        self.assertEqual(shown, display.values(dict(display.DEFAULTS, view='srgb', exposure=-1.0)))

    def test_in_the_working_space(self):
        held = settings()
        held['display']['view'] = 'ocio'
        self.assertEqual(scene_setup.shown(held)['source'], 'Linear Rec.709 (sRGB)')
        held['asset_settings'] = dict(held['asset_settings'], working_space='acescg')
        shown = scene_setup.shown(held)
        self.assertEqual((shown['working_space'], shown['source']), ('acescg', 'ACEScg'))
        # A source chosen by hand is kept.
        held['display']['source'] = 'Utility - Linear'
        self.assertEqual(scene_setup.shown(held)['source'], 'Utility - Linear')

    def test_a_move_of_the_camera_is_one_still(self):
        # How a picture is shown is not in the scene's text: it does not have the scene written whole for a camera moved.
        def scene(x, exposure):
            return {'camera': {'identity': 'cam', 'matrix': [x]}, 'display': {'exposure': exposure}, 'lights': []}
        self.assertTrue(camera_text.alone(scene(0, 0.0), scene(1, 2.0)))
        self.assertFalse(camera_text.alone(scene(0, 0.0), dict(scene(1, 0.0), lights=[{}])))


if __name__ == '__main__':
    unittest.main()
