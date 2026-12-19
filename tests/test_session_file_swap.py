# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The session's small files (view, draft, drain, hold, important, command) put in place with a retry: Windows refuses
the swap while the session reads the file, and a tester's XPU2 RT preview stopped on "[WinError 5] Access is denied:
view.tmp -> view.txt" (2026-12-16). session_files.swap_in tries again for a moment; the view is written only on a change."""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import session_files as persistent  # noqa: E402


class SwapIn(unittest.TestCase):
    def test_tries_again_while_the_file_is_held(self):
        with tempfile.TemporaryDirectory() as folder:
            staged, target = pathlib.Path(folder) / 'view.tmp', pathlib.Path(folder) / 'view.txt'
            staged.write_text('beauty')
            real = pathlib.Path.replace
            refusals = [PermissionError(13, 'Access is denied')] * 3
            def flaky(self, other):
                if refusals:
                    raise refusals.pop()
                return real(self, other)
            with mock.patch.object(pathlib.Path, 'replace', flaky), mock.patch('time.sleep'):
                persistent.swap_in(staged, target)
            self.assertEqual(target.read_text(), 'beauty')

    def test_gives_up_in_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            staged = pathlib.Path(folder) / 'view.tmp'
            staged.write_text('beauty')
            def refuse(self, other):
                raise PermissionError(13, 'Access is denied')
            with mock.patch.object(pathlib.Path, 'replace', refuse), mock.patch('time.sleep'):
                with self.assertRaises(PermissionError):
                    persistent.swap_in(staged, pathlib.Path(folder) / 'view.txt', tries=3)

    def test_every_session_file_goes_through_it(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        self.assertNotIn('staged.replace(', source)
        # important.txt and draft.txt through _write_small, which swaps them in the same way (only where they change).
        self.assertGreaterEqual(source.count('swap_in(staged,'), 6)
        self.assertIn('    swap_in(staged, target)\n', source)
        self.assertEqual(source.count("_write_small(self.root,'important.txt'") + source.count("_write_small(root,'draft.txt'"), 2)


if __name__ == '__main__':
    unittest.main()
