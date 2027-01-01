# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What MoonRay is at while Modo waits for a scene to be read, said in the MoonRay Terminal (scene_steps.py; the user, 2027-01-01: "it's better to have those
box indications in the terminal")."""
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import scene_steps, terminal


def read(name):
    return (KIT / name).read_text(encoding='utf-8')


class Said(unittest.TestCase):
    def setUp(self):
        held = terminal.entries()
        self.start = held[-1][0] if held else 0
        self.now = 100.0
        self.addCleanup(scene_steps._UNDER_WAY.clear)

    def lines(self, source='Scene'):
        return [text for _, _, kind, said, text in terminal.entries(self.start) if said == source and kind == 'note']

    def test_each_step_as_it_begins_and_how_long_it_all_took(self):
        with scene_steps.reading(clock=lambda: self.now):
            scene_steps.step('Materials')
            self.now += .1
            scene_steps.step('Looking the meshes over', ': 118')
            self.assertEqual(self.lines(), ['Materials', 'Looking the meshes over: 118'])       # (there before the work is done)
            self.now += 1.6
            scene_steps.step('Reading the meshes', ': 113, 3.9 million polygons')
            scene_steps.further('Reading the meshes: 60 of 113')
            self.now += 1.8
            scene_steps.step('Fur, curves and particles')
            self.now += .1
        self.assertEqual(self.lines()[2:], ['Reading the meshes: 113, 3.9 million polygons', 'Reading the meshes: 60 of 113', 'Fur, curves and particles',
                                            'Scene read in 3.6 s (looking the meshes over 1.6 s, reading the meshes 1.8 s)'])
        self.assertIn('Scene', terminal.sources)        # (one of those that the window can show alone)

    def test_a_small_scene(self):
        with scene_steps.reading(clock=lambda: self.now):
            scene_steps.step('Materials')
            self.now += .04
        self.assertEqual(self.lines(), ['Materials', 'Scene read in 0.0 s'])

    def test_an_edit_says_nothing(self):
        with scene_steps.reading(False):
            scene_steps.step('Materials')
            scene_steps.further('1 of 2')
        scene_steps.step('Materials')
        self.assertEqual(self.lines(), [])

    def test_one_within_another_is_a_part_of_it(self):
        """A scene read again undisplaced in the middle of its reading."""
        with scene_steps.reading(clock=lambda: self.now):
            with scene_steps.reading(clock=lambda: self.now):
                scene_steps.step('Materials')
            scene_steps.step('Lights')
        self.assertEqual(self.lines(), ['Materials', 'Lights', 'Scene read in 0.0 s'])

    def test_a_reading_that_fails(self):
        with self.assertRaises(ValueError):
            with scene_steps.reading(clock=lambda: self.now):
                scene_steps.step('Materials')
                self.now += 2
                raise ValueError('The scene needs a render camera.')
        self.assertEqual(self.lines(), ['Materials', 'Not read to its end, after 2.0 s'])
        with scene_steps.reading(clock=lambda: self.now):
            pass
        self.assertEqual(self.lines()[-1], 'Scene read in 0.0 s')

    def test_what_is_compressed_and_kept(self):
        from moonray_modo import cache_folder
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'kept.bin'

            def write():
                self.assertEqual(self.lines('Scene cache'), ['Compressing the scene, for a quicker start the next time'])
                path.write_bytes(bytes(2500000))
                return path
            with mock.patch.object(cache_folder, 'scene_cache', lambda: True):
                scene_steps.kept('the scene', write)
                self.assertRegex(self.lines('Scene cache')[-1], r'^The scene: 2 MB kept, \d+\.\d s$')
                scene_steps.kept("the scene's meshes", lambda: None)
                self.assertEqual(self.lines('Scene cache')[-1], "The scene's meshes could not be kept")
            # With the Scene cache off nothing is kept (cache_folder.keep), and nothing is said of it.
            count, asked = len(self.lines('Scene cache')), []
            with mock.patch.object(cache_folder, 'scene_cache', lambda: False):
                scene_steps.kept('the scene', lambda: asked.append(True))
            self.assertEqual((len(self.lines('Scene cache')), asked), (count, [True]))

    def test_sizes(self):
        self.assertEqual([scene_steps.size(n) for n in (900, 40000, 247e6, 1.85e9)], ['1 KB', '40 KB', '247 MB', '1.9 GB'])


class Drawn(unittest.TestCase):
    """The window with the newest lines, from the middle of a long piece of work on Modo's thread."""

    def window(self, visible=True, gone=False):
        drawn = []

        def see():
            if gone:
                raise RuntimeError('Internal C++ object already deleted.')
            return visible
        patched = mock.patch.object(terminal, '_window', types.SimpleNamespace(isVisible=see, drawn_now=lambda: drawn.append(terminal.entries()[-1][4])))
        patched.start()
        self.addCleanup(patched.stop)
        return drawn

    def test_where_it_is_open(self):
        drawn = self.window()
        scene_steps.say('Materials')
        self.assertEqual(drawn, ['Materials'])

    def test_not_where_it_is_closed_or_gone_or_from_another_thread(self):
        for case in (dict(visible=False), dict(gone=True)):
            drawn = self.window(**case)
            scene_steps.say('Materials')
            self.assertEqual(drawn, [])
        drawn = self.window()
        beside = threading.Thread(target=lambda: scene_steps.say('Compressing'))
        beside.start()
        beside.join()
        self.assertEqual(drawn, [])

    def test_the_window_paints_before_it_returns(self):
        window = read('terminal_window.py')
        now = window[window.index('    def drawn_now(self):'):window.index('    def _blink(self):')]
        self.assertLess(now.index('self.refresh()'), now.index('self.text.viewport().repaint()'))
        self.assertNotIn('processEvents', now)          # (nothing of Modo's may run in the middle of a reading)


class Wired(unittest.TestCase):
    def test_where_the_steps_are(self):
        host = read('host.py')
        self.assertIn('with scene_steps.reading(reuse_geometry is None):\n            with held_tree(), held_channels()', host)
        for step in ('Materials', 'Materials on the meshes', 'Reading the meshes', 'Fur, curves and particles', 'Render Booleans and volumes'):
            self.assertIn("scene_steps.step('%s')" % step, host)
        self.assertIn("scene_steps.step('Looking the meshes over', ': %d' % len(meshes))", read('geometry_cache.py'))
        self.assertIn("scene_steps.step('Reading the meshes', ': %d, %s polygons'", read('scene_meshes.py'))

    def test_what_goes_on_beside_modo(self):
        self.assertIn("scene_steps.kept('the scene', lambda: cache_folder.keep('Scenes',", read('scene_reading.py'))
        self.assertIn('scene_steps.kept("the scene\'s meshes", lambda: cache_folder.keep(KIND,', read('geometry_cache.py'))
        self.assertIn("'Read ahead: %s in %.1f s'", read('opening.py'))

    def test_polygons(self):
        from moonray_modo import scene_meshes
        self.assertEqual([scene_meshes.counted(n) for n in (812, 45210, 3900000)], ['812', '45,210', '3.9 million'])


if __name__ == '__main__':
    unittest.main()
