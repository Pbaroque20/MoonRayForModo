# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation asks Overwrite or Cancel where a sequence of the same prefix already has frames in the folder (the
user, 2026-12-21: "we also need render animation to provide a dialogue if the same name is provided, asking the user to
overwrite or cancel"). Overwrite puts that sequence's files for the range away; another prefix's, and frames outside
the range, are left. No Modo."""
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import sequence_plan  # noqa: E402

TOOLS = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')


class Overwrite(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        names = ['shot.000001.exr', 'shot.denoised.000001.exr', 'shot.000002.exr', 'shot.000002.png', 'shot.composite.000002.exr',
                 'shot.000003.denoised.exr', 'shot.moonray-sequence.json', 'other.000001.exr', 'shot.000009.exr', 'shotter.000001.exr']
        for name in names:
            (self.folder / name).write_bytes(b'x')
        (self.folder / 'shot.000001.exr.postprocess').mkdir()
        (self.folder / 'shot.000001.exr.postprocess' / 'manifest.json').write_text('{}')

    def tearDown(self):
        import shutil
        shutil.rmtree(str(self.folder), ignore_errors=True)

    def test_finds_the_sequences_files_of_the_range(self):
        found = {p.name for p in sequence_plan.existing_outputs(self.folder, 'shot', 1, 3)}
        self.assertEqual(found, {'shot.000001.exr', 'shot.denoised.000001.exr', 'shot.000002.exr', 'shot.000002.png',
                                 'shot.composite.000002.exr', 'shot.000003.denoised.exr', 'shot.000001.exr.postprocess',
                                 'shot.moonray-sequence.json'})

    def test_a_step_and_nothing_there(self):
        found = {p.name for p in sequence_plan.existing_outputs(self.folder, 'shot', 1, 3, step=2)}
        self.assertNotIn('shot.000002.exr', found)
        self.assertIn('shot.000003.denoised.exr', found)
        self.assertEqual(sequence_plan.existing_outputs(self.folder, 'fresh', 1, 3), [])
        self.assertEqual(sequence_plan.existing_outputs(self.folder / 'missing', 'shot', 1, 3), [])

    def test_the_question(self):
        found = sequence_plan.existing_outputs(self.folder, 'shot', 1, 3)
        question, detail = sequence_plan.overwrite_question(self.folder, 'shot', found)
        self.assertEqual(question, 'A sequence named shot is already in this folder. Overwrite it?')
        self.assertIn('6 files of the frames to render will be replaced (with its record)', detail)
        self.assertIn('Render missing frames', detail)

    def test_put_away_leaves_the_rest(self):
        found = sequence_plan.existing_outputs(self.folder, 'shot', 1, 3)
        trashed, deleted = sequence_plan.put_away(found)
        self.assertEqual(trashed + deleted, len(found))
        left = {p.name for p in self.folder.iterdir()}
        self.assertEqual(left, {'other.000001.exr', 'shot.000009.exr', 'shotter.000001.exr'})

    def test_render_animation_asks_before_it_starts(self):
        start = TOOLS[TOOLS.index('    def render_animation(self):'):]
        asked = start.index('self._overwrite_asked(directory, dialog.prefix.text()')
        self.assertLess(asked, start.index("if dialog.engine.currentData() == 'moonlightipr':"))
        self.assertIn('if not dialog.missing.isChecked() and not self._overwrite_asked(', start)
        method = TOOLS[TOOLS.index('    def _overwrite_asked(self'):]
        self.assertIn("asked.addButton('Overwrite', QtWidgets.QMessageBox.DestructiveRole)", method)
        self.assertIn('asked.setDefaultButton(cancel)', method)


if __name__ == '__main__':
    unittest.main()
