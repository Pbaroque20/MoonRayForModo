# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A finer version of an image in MoonLightIPR's realtime (the Texture Manager's On demand, or a size of its own) is made beside the preview,
which goes on with the one there is (conversions.BESIDE, moonlightipr_materials.Compiler.texture), and the scene is packed again once it is there
(moonlightipr_session._finer). The scene was packed only once it was made: a layer switched on again was seen 5.6 s later (2026-12-31)."""
import pathlib
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import conversions, moonlightipr_materials as materials  # noqa: E402


def session_module():
    """moonlightipr_session, with a stand-in for Qt where none is installed."""
    held = sys.modules.get('PySide2')
    if held is None:
        qt = types.ModuleType('PySide2')
        qt.QtCore = types.SimpleNamespace(QObject=object, QThread=object, Signal=lambda *a: None)
        sys.modules['PySide2'] = qt
    try:
        from moonray_modo import moonlightipr_session
        return moonlightipr_session
    finally:
        if held is None:
            # (Not left for another test to find, which may stand in for more of Qt.)
            del sys.modules['PySide2']
            sys.modules.pop('moonray_modo.moonlightipr_session', None)
            vars(sys.modules['moonray_modo']).pop('moonlightipr_session', None)


LAYER = {'effect': 'diffColor', 'color_space': 'sRGB'}


class Beside(unittest.TestCase):
    def test_nothing_waits_for_it(self):
        beside, go, ran = conversions.Beside(), threading.Event(), []
        self.assertTrue(beside.take(('a', True), lambda: (go.wait(5), ran.append(conversions.priority()))))
        self.assertTrue(beside.take(('a', True), lambda: ran.append('again')))
        self.assertTrue(beside.busy())
        self.assertEqual((beside.doing('a'), beside.doing('b')), (True, False))
        self.assertEqual((ran, beside.made()), ([], 0))
        go.set()
        self.wait(beside)
        # Once, its programs below the rest of the machine's work, which those the preview waits for are not.
        self.assertEqual((ran, beside.made(), beside.made()), ([0x4000], 1, 0))
        self.assertEqual(conversions.priority(), 0)

    def test_what_could_not_be_made_is_not_asked_for_again(self):
        beside = conversions.Beside()
        with mock.patch.object(sys, 'stderr'):
            self.assertTrue(beside.take(('a', True), lambda: 1 / 0))
            self.wait(beside)
        self.assertEqual(beside.made(), 0)
        # Who asks for it makes it then, and hears why it cannot be.
        self.assertFalse(beside.take(('a', True), lambda: None))

    def wait(self, beside):
        while beside.busy():
            threading.Event().wait(.01)


class Finer(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = pathlib.Path(held.name)
        self.image = self.folder / 'tyre.jpg'
        self.image.write_bytes(b'\xff\xd8' + bytes(64))
        self.beside, self.made, self.packed = conversions.Beside(), [], []

        def convert(compiler, source, target, hdr, resample=None, encode=False, side=None, ops=(), alpha=''):
            self.made.append(side)
            pathlib.Path(target).write_bytes(struct.pack('<I', side or 0))
        for patch in (mock.patch.object(materials, 'cache_folder', lambda: self.folder), mock.patch.object(materials.Compiler, 'convert', convert),
                      mock.patch.object(conversions, 'BESIDE', self.beside),
                      mock.patch.object(materials.Compiler, 'ready_for_the_card', lambda compiler, target, srgb: self.packed.append((self.read(target), srgb)))):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def read(path):
        return struct.unpack('<I', pathlib.Path(path).read_bytes()[:4])[0]

    def given(self, wanted, side=1024, **more):
        """The size of the file the session is given for the image, wanted at a side."""
        compiler = materials.Compiler(None, side, lambda path, relief=False: wanted)
        compiler.texture(dict(LAYER, path=str(self.image), **more))
        (record,) = compiler.textures
        return self.read(record[16:].decode('utf-8'))

    def test_the_scene_goes_on_with_the_one_there_is(self):
        self.assertEqual(self.given(1024), 1024)     # (the first time nothing is there: made at once)
        self.assertEqual((self.made, self.beside.made()), ([1024], 0))
        go = threading.Event()
        convert = materials.Compiler.convert
        with mock.patch.object(materials.Compiler, 'convert', lambda *a, **k: (go.wait(5), convert(*a, **k))):
            self.assertEqual(self.given(4096), 1024)
            self.assertEqual(self.given(4096), 1024)
            self.assertTrue(self.beside.busy())
            go.set()
            while self.beside.busy():
                threading.Event().wait(.01)
        # At the size asked for, and made ready for the card as well.
        self.assertEqual((self.made, self.packed, self.beside.made()), ([1024, 4096], [(4096, True)], 1))
        self.assertEqual(self.given(4096), 4096)
        self.assertEqual(self.made, [1024, 4096])

    def test_a_colour_here_and_a_height_there(self):
        # One file for both, made ready for the card in both ways, and taken once both are.
        self.given(1024)
        both, go, ready = threading.Event(), threading.Event(), materials.Compiler.ready_for_the_card
        with mock.patch.object(materials.Compiler, 'ready_for_the_card', lambda c, target, srgb: ((both if srgb else go).wait(5), ready(c, target, srgb))):
            self.assertEqual(self.given(4096), 1024)
            self.assertEqual(self.given(4096, color_space='raw'), 1024)
            both.set()
            while len(self.beside.jobs) > 1:
                threading.Event().wait(.01)
            self.assertEqual((self.packed, self.given(4096)), ([(4096, True)], 1024))
            go.set()
            while self.beside.busy():
                threading.Event().wait(.01)
        self.assertEqual((self.made, self.packed), ([1024, 4096], [(4096, True), (4096, False)]))
        self.assertEqual((self.given(4096), self.given(4096, color_space='raw')), (4096, 4096))

    def test_the_largest_there_is(self):
        self.given(1024), self.given(2048)
        while self.beside.busy():
            threading.Event().wait(.01)
        self.assertEqual(self.given(4096), 2048)
        self.assertEqual(self.given(1024), 1024)
        self.assertEqual(self.given(0), 4096 if 4096 in self.made else 2048)

    def test_a_render_waits_for_its_own(self):
        self.given(1024)
        self.assertEqual(self.given(0, side=0), 0)
        self.assertEqual((self.made, self.beside.busy()), ([1024, 0], False))

    def test_one_that_cannot_be_made_is_said(self):
        self.given(1024)
        self.beside.refused.update(str(path) for path in [self.folder / 'none'])
        with mock.patch.object(self.beside, 'take', lambda key, work: False), \
                mock.patch.object(materials.Compiler, 'convert', side_effect=ValueError('Texture conversion failed')):
            with self.assertRaisesRegex(ValueError, 'conversion failed'):
                self.given(4096)


class Session(unittest.TestCase):
    def test_packed_again_once_they_are_made(self):
        moonlightipr_session = session_module()
        told, polls = [], []
        session = types.SimpleNamespace(closed=False, finer_looks=0, finer_poll=types.SimpleNamespace(start=lambda: polls.append(1)),
                                        texture_demand=types.SimpleNamespace(emit=lambda: told.append(1)))
        beside = types.SimpleNamespace(jobs=1, ready=0, busy=lambda: bool(beside.jobs), made=lambda: (beside.ready, setattr(beside, 'ready', 0))[0])
        look = lambda: moonlightipr_session.Session._finer(session)
        with mock.patch.object(conversions, 'BESIDE', beside):
            look()
            self.assertEqual((told, polls), ([], [1]))
            beside.ready = 1
            look()                          # (the others are waited for a while)
            self.assertEqual((told, polls), ([], [1, 1]))
            for _ in range(14):
                look()
            self.assertEqual(told, [1])
            beside.jobs, beside.ready = 0, 2
            polls.clear()
            look()
            self.assertEqual((told, polls), ([1, 1], []))
            look()
            self.assertEqual(told, [1, 1])

    def test_the_program_makes_an_image_ready_by_itself(self):
        moonlightipr_session = session_module()
        ran = []

        def run(command, **more):
            ran.append((command[1:], more['creationflags']))
            return types.SimpleNamespace(returncode=0)
        with mock.patch.object(moonlightipr_session, 'directory', lambda runtime: pathlib.Path('C:/ipr')), mock.patch.object(subprocess, 'run', run):
            with mock.patch.object(moonlightipr_session, '_knows', lambda folder, word: word == b'--prepare <srgb>'):
                self.assertTrue(moonlightipr_session.prepare_image('C:/runtime', 'C:/a.tga', True))
            with mock.patch.object(moonlightipr_session, '_knows', lambda folder, word: False):
                self.assertFalse(moonlightipr_session.prepare_image('C:/runtime', 'C:/a.tga', False))
        self.assertEqual(ran, [(['--prepare', '1', 'C:/a.tga'], 0x08000000)])
        # The word is in how the program is used; and a preview's own loading makes them the same way (scene_loader.cpp).
        source = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
        self.assertIn('moonlightipr_session --prepare <srgb> <file> [...]', source)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertEqual(loader.count('readKept(file, srgb, prepared)'), 2)
        self.assertEqual(loader.count('keepPrepared(file, prepare'), 2)


if __name__ == '__main__':
    unittest.main()
