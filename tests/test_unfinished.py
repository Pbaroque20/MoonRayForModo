# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A reading of meshes on several threads that Modo did not live to finish is borne in mind (unfinished): that scene is read the old
way from then on, and every scene after a second one, until the geometry adapter is another. A reading done with, or still under
way in another Modo, is not taken for one."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import unfinished  # noqa: E402

CAR, SHIP, HOUSE = 'C:/scenes/car.lxo', 'C:/scenes/ship.lxo', 'C:/scenes/house.lxo'


class Unfinished(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        held = {name: value for name, value in os.environ.items() if name != 'MOONRAY_MODO_STRAIGHT_MESHES'}
        environment = mock.patch.dict(os.environ, dict(held, LOCALAPPDATA=folder.name), clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.folder = pathlib.Path(folder.name) / 'MoonRayForModo'

    def left(self, process, text):
        """What a Modo of that process number, gone since, had written."""
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / (unfinished.MARKS % process)).write_text(text, encoding='utf-8')

    def files(self):
        return sorted(path.name for path in self.folder.glob('*')) if self.folder.is_dir() else []

    def test_nothing_noted(self):
        self.assertEqual(unfinished.refused('a', CAR), '')
        self.assertEqual(self.files(), [])

    def test_a_reading_finished_leaves_nothing(self):
        with unfinished.under_way('a', CAR):
            self.assertEqual(self.files(), [unfinished.MARKS % os.getpid()])
            # Asked meanwhile, as another reading in the same Modo asks: it is under way, not left.
            self.assertEqual(unfinished.refused('a', CAR), '')
            self.assertEqual(self.files(), [unfinished.MARKS % os.getpid()])
        self.assertEqual(self.files(), [])
        self.assertEqual(unfinished.refused('a', CAR), '')

    def test_modo_gone_in_the_middle(self):
        self.left(1234, json.dumps({'adapter': 'a', 'scene': unfinished._named(CAR)}))
        self.assertIn('did not finish reading this scene', unfinished.refused('a', CAR))
        self.assertEqual(self.files(), [unfinished.NOTES])
        # Asked again, and by the file's name spelled otherwise.
        self.assertIn('did not finish', unfinished.refused('a', CAR.upper().replace('/', '\\')))
        # Another scene is read as before, and so is this one by another adapter.
        self.assertEqual(unfinished.refused('a', SHIP), '')
        self.assertEqual(unfinished.refused('b', CAR), '')

    def test_a_real_process_that_dies_while_it_reads(self):
        code = ('import os, sys\nsys.path.insert(0, %r)\nfrom moonray_modo import unfinished\n'
                'with unfinished.under_way("a", %r):\n    os._exit(3)\n' % (str(ROOT / 'kit/MoonRayForModo/python'), CAR))
        self.assertEqual(subprocess.run([sys.executable, '-c', code], env=dict(os.environ)).returncode, 3)
        self.assertEqual(len(self.files()), 1)
        self.assertIn('did not finish reading this scene', unfinished.refused('a', CAR))

    def test_after_a_second_scene_every_scene(self):
        self.left(1, json.dumps({'adapter': 'a', 'scene': unfinished._named(CAR)}))
        self.assertEqual(unfinished.refused('a', HOUSE), '')
        self.left(2, json.dumps({'adapter': 'a', 'scene': unfinished._named(SHIP)}))
        self.assertIn('did not finish reading 2 scenes', unfinished.refused('a', HOUSE))
        self.assertEqual(sorted(unfinished.notes('a')), sorted(map(unfinished._named, (CAR, SHIP))))
        # The same scene twice is one scene.
        unfinished.note('b', CAR)
        unfinished.note('b', CAR)
        self.assertEqual(unfinished.refused('b', HOUSE), '')

    def test_one_emptied_was_finished(self):
        self.left(1234, '')
        self.assertEqual(unfinished.refused('a', CAR), '')
        self.assertEqual(self.files(), [])

    def test_a_scene_never_saved(self):
        self.left(1234, json.dumps({'adapter': 'a', 'scene': ''}))
        self.assertIn('did not finish', unfinished.refused('a', None))
        self.assertEqual(unfinished.refused('a', CAR), '')

    def test_modos_own_code_failing_is_noted_at_once(self):
        # As ctypes raises an access violation on the thread that called.
        with self.assertRaises(OSError):
            with unfinished.under_way('a', CAR):
                raise OSError('exception: access violation reading 0x0000000000000010')
        self.assertEqual(self.files(), [unfinished.NOTES])
        self.assertIn('did not finish', unfinished.refused('a', CAR))

    def test_another_error_is_not(self):
        with self.assertRaises(ValueError):
            with unfinished.under_way('a', CAR):
                raise ValueError('something of the kit')
        self.assertEqual(self.files(), [])
        self.assertEqual(unfinished.refused('a', CAR), '')

    def test_the_switch(self):
        # Noted where the kit has kept nothing on this computer yet: its folder is made.
        unfinished.note('a', CAR)
        self.assertIn('did not finish', unfinished.refused('a', CAR))
        with mock.patch.dict(os.environ, {'MOONRAY_MODO_STRAIGHT_MESHES': '1'}):
            self.assertEqual(unfinished.refused('a', CAR), '')
        with mock.patch.dict(os.environ, {'MOONRAY_MODO_STRAIGHT_MESHES': '0'}):
            self.assertIn('switched off', unfinished.refused('b', SHIP))

    def test_notes_that_cannot_be_read(self):
        self.folder.mkdir(parents=True)
        for text in ('', 'not json', '[]', '{"adapter": "a"}', '{"adapter": "a", "scenes": 3}'):
            (self.folder / unfinished.NOTES).write_text(text, encoding='utf-8')
            self.assertEqual(unfinished.refused('a', CAR), '', text)
        self.left(9, 'not json')
        self.assertEqual(unfinished.refused('a', CAR), '')

    def test_a_folder_that_cannot_be_written(self):
        # The meshes are read all the same; nothing is known of it afterwards.
        blocked = pathlib.Path(os.environ['LOCALAPPDATA']) / 'a file'
        blocked.write_text('', encoding='utf-8')
        with mock.patch.dict(os.environ, {'LOCALAPPDATA': str(blocked)}):
            read = []
            with unfinished.under_way('a', CAR):
                read.append(1)
            unfinished.note('a', CAR)
            self.assertEqual((read, unfinished.refused('a', CAR)), ([1], ''))


if __name__ == '__main__':
    unittest.main()
