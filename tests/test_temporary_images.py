# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What is erased of the pictures in the temporary folder, and what is not (temporary_images)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import temporary_images as images


class TemporaryImages(unittest.TestCase):
    def setUp(self):
        self.held = tempfile.TemporaryDirectory()
        self.addCleanup(self.held.cleanup)
        self.folder = Path(self.held.name)

    def made(self, name, size=1000, age=None):
        """A folder with one file in it, last written to age seconds ago."""
        path = self.folder / name
        path.mkdir(parents=True)
        (path / 'beauty.pfm').write_bytes(b'x' * size)
        if age is not None:
            os.utime(str(path), (time.time() - age,) * 2)
        return path

    def names(self, paths):
        return sorted(path.name for path in paths)

    def test_a_folder_that_names_no_modo_is_left_once_older_than_every_modo_that_runs(self):
        for name in ('MoonRayBuffers-0h6bohpv', 'MoonRaySession-_kwea7mn', 'MoonRayForModo-7xu650ka', 'MoonLightIPRSession-ab_12345'):
            self.made(name)
        now = time.time()
        self.assertEqual(len(images.left(self.folder, since=now + 60)), 4)
        self.assertEqual(images.left(self.folder, since=now - 60), [])

    def test_one_written_to_since_is_not(self):
        path = self.made('MoonRaySession-abcdefgh')
        os.utime(str(path), (time.time() + 120,) * 2)
        self.assertEqual(images.left(self.folder, since=time.time() + 60), [])

    def test_nothing_is_left_by_its_age_where_that_cannot_be_told(self):
        path = self.made('MoonRayBuffers-0h6bohpv', age=9e5)
        self.assertFalse(images._older(path, None))

    def test_nothing_else_is_touched(self):
        names = ['MoonRayForModo-0.6.5-kit', 'MoonRayForModo-0.6.5', 'MoonRayForModo', 'MoonRayBuffers-', 'MoonRayBuffers-short', 'MoonRaySession-ABCDEFGH',
                 'MyMoonRayBuffers-0h6bohpv', 'MoonRayBuffers-0h6bohpv-mine', 'moonray-export-abcdefgh', 'moonray-package-abcdefgh', 'holiday']
        for name in names:
            self.made(name)
        (self.folder / 'MoonRayBuffers-notafold').write_bytes(b'a file')
        self.assertEqual(images.left(self.folder, since=time.time() + 60), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows tells by a process id')
    def test_what_ended_modos_left_goes_and_what_running_ones_have_stays(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'], stdout=subprocess.DEVNULL)
        gone.wait()
        going = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        try:
            self.made('MoonRayTakes-%d-abcdefgh' % gone.pid, 5000)
            self.made('MoonRayBuffers-%d-abcdefgh' % gone.pid, 700)
            self.made('MoonRayTakes-%d-abcdefgh' % going.pid, 9000)
            self.made('MoonRayTakes-%d-abcdefgh' % os.getpid(), 300)
            self.made('MoonRayBuffers-%d-abcdefgh' % os.getpid(), 40)
            # (Made just now, so by a Modo that runs.)
            self.made('MoonRayBuffers-abcdefgh', 9000)
            self.assertEqual(images.room(self.folder), (340, 5700))
            images.erase(self.folder)
            self.assertEqual(images.room(self.folder), (340, 0))
            self.assertEqual(self.names(self.folder.iterdir()), sorted(
                ['MoonRayTakes-%d-abcdefgh' % going.pid, 'MoonRayTakes-%d-abcdefgh' % os.getpid(), 'MoonRayBuffers-%d-abcdefgh' % os.getpid(),
                 'MoonRayBuffers-abcdefgh']))
        finally:
            going.communicate()

    def test_what_display_filters_took_in_goes_with_age(self):
        folder = self.folder.joinpath(*images.INPUTS)
        folder.mkdir(parents=True)
        for name in ('0123456789abcdef.exr', 'notes.txt'):
            (folder / name).write_bytes(b'x' * 10)
        self.assertEqual(self.names(images.left(self.folder, since=time.time() + 60)), ['0123456789abcdef.exr'])
        self.assertEqual(images.left(self.folder, since=time.time() - 60), [])

    @unittest.skipUnless(os.name == 'nt', "Windows' list of programs")
    def test_the_oldest_modo_is_this_program_or_one_before_it(self):
        began = images.oldest()
        self.assertIsNotNone(began)
        self.assertLessEqual(began, time.time())
        self.assertGreater(began, time.time() - 400 * 86400)
        self.assertEqual(images.left(self.folder), [])

    def test_a_folder_that_is_not_there_holds_nothing(self):
        self.assertEqual(images.room(self.folder / 'none'), (0, 0))
        images.erase(self.folder / 'none')

    def test_room_is_said_in_plain_words(self):
        self.assertEqual([images.words(count) for count in (0, 10, 1024 ** 2, 139.4 * 1024 ** 2, 1.32 * 1024 ** 3)],
                         ['none', 'less than 1 MB', '1 MB', '139 MB', '1.3 GB'])


if __name__ == '__main__':
    unittest.main()
