# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Save Checkpoints (recovery): what a render's checkpoint belongs to, known again in another session of Modo, and that nothing of
one stays once the picture is written. tools/probe_gui_checkpoint.py does it in Modo, the render cut short."""
import ast
import json
import math
import os
import re
import struct
import sys
import tempfile
import textwrap
import types
import unittest
from array import array
from hashlib import blake2b
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import recovery, scene_digest  # noqa: E402
from moonray_modo.rows import Faces, Rows  # noqa: E402

RENDER = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py').read_text(encoding='utf-8')


def four(value):
    """A value as Modo writes it to its file: in four bytes."""
    return struct.unpack('f', struct.pack('f', value))[0]


def turned(degrees, place=(0.0, 0.0, 0.0), size=1.0, held=float):
    """The matrix of an item turned about Y, from the angle held in eight bytes or read back from a file (four)."""
    angle = held(math.radians(degrees))
    c, s = math.cos(angle) * size, math.sin(angle) * size
    return [c, 0.0, -s, 0.0, 0.0, size, 0.0, 0.0, s, 0.0, c, 0.0] + [held(at) for at in place] + [1.0]


def scene(x=1.0, focal=50.0, held=float, degrees=90.0):
    """A scene as Modo's geometry adapter gives it: the mesh's points and faces runs of numbers, not lists."""
    points = array('f', [0, 0, 0, x, 0, 0, 0, 1, 0])
    corners, counts = array('i', [0, 1, 2]), array('i', [3])
    return {'camera': {'focal_mm': held(focal / 1000) * 1000, 'matrix': turned(5.0, (0.0, 1.3, 4.0), held=held)},
            'materials': {'Default': {'color': [held(.6), held(.61), held(.1)], 'smoothing': math.degrees(held(math.radians(40.0))), 'seed': 7}},
            'meshes': [{'name': 'Box', 'matrix': turned(degrees, (12.1, 0.0, -3.3), 2.5, held),
                        'vertices': Rows(points, 3, blake2b(points.tobytes(), digest_size=16).hexdigest()),
                        'faces': Faces(corners, counts, blake2b(corners.tobytes(), digest_size=16).hexdigest())}],
            'recovery': {'enabled': True, 'resume': True, 'minutes': 1.0}, '_denoise_guides': {'albedo': 'elsewhere.exr'},
            'warnings': ['said once'], 'preview_buffer': 'beauty', '_materials_read': 'a mark of this session', 'execution_mode': 'auto'}


class Recovery(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        (self.folder / 'moonray.exe').write_bytes(b'program')
        self.output = self.folder / 'shot.exr'
        self.kept = self.folder / 'shot.exr.recovery'

    def prepare(self, held, samples=8):
        return recovery.prepare(held, self.output, 640, 480, samples, 'none', self.folder)

    def saved(self, *names):
        """What a render leaves when it is interrupted: a checkpoint of its picture and of each guide."""
        for name in names or ('frame.exr', 'guide-albedo.exr'):
            (self.kept / name).write_bytes(b'\x76\x2f\x31\x01' + bytes(64))

    def test_a_mesh_as_modo_gives_it(self):
        """Runs of numbers (rows.Rows): json cannot write them, and every render with checkpoints ended there."""
        with self.assertRaises(TypeError):
            json.dumps(scene()['meshes'][0]['vertices'])
        made = self.prepare(scene())
        self.assertFalse(made['resume'])
        self.assertTrue(made['file'].endswith('frame.exr'))
        self.assertEqual(list(made['guides']), ['albedo'])

    def test_taken_up_again(self):
        """The same scene read again: other lists, the same numbers. What is only looked at, or said, does not count, nor a mark of
        the reading, nor whether the graphics card or, that failing, the processor renders."""
        self.prepare(scene())
        self.saved()
        again = scene()
        again.update(warnings=['said again', 'and more'], preview_buffer='normal', display={'exposure': 2.0}, _materials_read='another',
                     execution_mode='vectorized')
        self.assertTrue(self.prepare(again)['resume'])

    def test_taken_up_in_another_session(self):
        """Its values set in the session that rendered it, eight bytes each, then opened from the file, which holds four."""
        self.prepare(scene())
        self.saved()
        again = scene(held=four)
        self.assertNotEqual(again['meshes'][0]['matrix'], scene()['meshes'][0]['matrix'])
        self.assertNotEqual(again['materials'], scene()['materials'])
        self.assertTrue(self.prepare(again)['resume'])

    def test_another_scene_is_refused_and_says_what_differs(self):
        self.prepare(scene())
        self.saved()
        for other, named in ((scene(x=1.5), 'meshes'), (scene(focal=35.0), 'camera'), (scene(focal=50.001), 'camera'),
                             (scene(degrees=90.01), 'meshes')):
            with self.assertRaisesRegex(ValueError, r'different scene/settings/assets \(%s\)\. Choose another' % named):
                self.prepare(other)
        with self.assertRaisesRegex(ValueError, r'\(samples\)'):
            self.prepare(scene(), samples=16)
        seed, more = scene(), scene()
        seed['materials']['Default']['seed'] = 8
        more['fps'] = 24.0
        with self.assertRaisesRegex(ValueError, r'\(materials\)'):
            self.prepare(seed)
        with self.assertRaisesRegex(ValueError, r'\(fps\)'):
            self.prepare(more)
        self.assertTrue(self.prepare(scene())['resume'])

    def test_a_changed_picture_is_refused(self):
        picture = self.folder / 'wood.png'
        picture.write_bytes(b'one')
        held = scene()
        held['materials']['Default']['image'] = str(picture)
        self.prepare(held)
        self.saved()
        self.assertTrue(self.prepare(held)['resume'])
        picture.write_bytes(b'another')
        with self.assertRaisesRegex(ValueError, r'\(files\)'):
            self.prepare(held)

    def test_one_of_an_earlier_version(self):
        self.prepare(scene())
        self.saved()
        (self.kept / 'manifest.json').write_text(json.dumps({'signature': 'of another version'}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, r'assets\. Choose another'):
            self.prepare(scene())

    def test_stopped_before_anything_was_saved(self):
        """Its manifest alone holds nothing up; and what is saved next belongs to the scene rendered then."""
        self.prepare(scene())
        self.assertFalse(self.prepare(scene(focal=35.0))['resume'])
        self.saved()
        self.assertTrue(self.prepare(scene(focal=35.0))['resume'])
        with self.assertRaisesRegex(ValueError, r'\(camera\)'):
            self.prepare(scene())

    def test_nothing_stays_of_a_finished_one(self):
        made = self.prepare(scene())
        self.saved('frame.exr', 'guide-albedo.exr', 'filter-inputs.exr')
        # Another picture's, finished meanwhile, is not this one's to let go of.
        recovery.done(made, self.folder / 'other.exr')
        recovery.done(None, self.output)
        self.assertEqual(len(list(self.kept.iterdir())), 4)
        recovery.done(made, self.output)
        self.assertFalse(self.kept.exists())
        self.assertFalse(self.prepare(scene(focal=35.0))['resume'])
        # Something else in the folder stays, and the folder with it.
        (self.kept / 'mine.txt').write_text('a note', encoding='utf-8')
        recovery.done(made, self.output)
        self.assertEqual([path.name for path in self.kept.iterdir()], ['mine.txt'])

    def test_a_faces_tags_name_no_files(self):
        """The tag of each face, millions of them, is not looked for on disk."""
        held, asked = scene(), []
        held['meshes'][0]['face_materials'] = ['C:/not/a/file %d' % index for index in range(50)]
        real, recovery.Path = recovery.Path, lambda value: asked.append(str(value)) or real(value)
        try:
            self.prepare(held)
        finally:
            recovery.Path = real
        self.assertFalse([path for path in asked if 'not/a/file' in path.replace('\\', '/')])

    def test_off_by_default(self):
        held = scene()
        held.pop('recovery')
        self.assertIsNone(self.prepare(held))
        self.assertFalse(self.kept.exists())


class Numbers(unittest.TestCase):
    def test_last_digits(self):
        self.assertTrue(recovery.same(40.0, 39.99999883637168))
        self.assertTrue(recovery.same([6.1e-17, 0, -1.0], [-4.37e-8, 0, -1.0]))
        self.assertTrue(recovery.same(3, 3.0))
        self.assertFalse(recovery.same(40.0, 40.001))
        self.assertFalse(recovery.same(0.0, 1e-4))

    def test_whole_numbers_and_the_rest_exactly(self):
        self.assertFalse(recovery.same(1000001, 1000002))
        self.assertFalse(recovery.same([1000001, 5, 6], [1000001, 5, 7]))
        self.assertFalse(recovery.same(True, 1))
        self.assertFalse(recovery.same('a', 'b'))
        self.assertFalse(recovery.same([1.0], [1.0, 2.0]))
        self.assertFalse(recovery.same({'a': 1}, {'b': 1}))
        self.assertTrue(recovery.same(None, None))

    def test_a_far_item_is_not_loose(self):
        """A matrix's rows each by themselves: an item ten kilometres away that turns by half a degree is another scene. And of a row
        of settings, each number by itself."""
        far = (10000.0, 0.0, 10000.0)
        self.assertFalse(recovery.same(turned(30.0, far), turned(30.5, far)))
        self.assertTrue(recovery.same(turned(30.0, far), turned(30.0, far, held=four)))
        self.assertFalse(recovery.same([1e6, .001, 1.0, 2.0, 3.0], [1e6, .5, 1.0, 2.0, 3.0]))

    def test_without_end(self):
        self.assertTrue(recovery.same(math.inf, math.inf))
        self.assertFalse(recovery.same([math.inf, 1.0, 2.0], [math.inf, 5.0, 2.0]))


class Brief(unittest.TestCase):
    def test_large_lists_by_their_digests(self):
        held = {'a': list(range(100)), 'b': [1, 2], 'c': {'d': scene()['meshes'][0]['vertices']}, 'e': (1.5, 'x')}
        made = scene_digest.brief(held)
        json.dumps(made)
        self.assertEqual((made['b'], made['e']), ([1, 2], [1.5, 'x']))
        self.assertIsInstance(made['a'], str)
        self.assertIsInstance(made['c']['d'], str)
        self.assertEqual(made, scene_digest.brief(dict(held)))
        # Of a long list that cannot be hashed whole (runs of numbers within it), each entry by itself.
        nested = [{'points': scene()['meshes'][0]['vertices']} for _ in range(80)]
        self.assertEqual(len(scene_digest.brief(nested)), 80)

    def test_nothing_is_remembered(self):
        """One look at a scene does not put out what the next preview is told apart by."""
        before = dict(scene_digest._remembered)
        scene_digest.brief(scene())
        self.assertEqual(scene_digest._remembered, before)


class Finished(unittest.TestCase):
    """The renderer lets go of a finished render's checkpoints, and of no other's."""
    def method(self, name):
        for node in ast.walk(ast.parse(RENDER)):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return ast.get_source_segment(RENDER, node)
        raise AssertionError(name)

    def test_let_go_of_before_it_is_said_to_be_finished(self):
        told = re.findall(r'\n(.*)\n *self\.finished\.emit\(str\(destination\)\)', RENDER)
        self.assertEqual([line.strip() for line in told], ['self._recovery_done(destination)'] * 2)
        said, space = [], {'__package__': 'moonray_modo', '__name__': 'moonray_modo.render'}
        exec(textwrap.dedent(self.method('_recovery_done')), space)
        real, recovery.done = recovery.done, lambda *held: said.append(held)
        try:
            space['_recovery_done'](types.SimpleNamespace(recovery={'file': 'a'}), 'shot.exr')
            space['_recovery_done'](types.SimpleNamespace(recovery=None), 'shot.exr')
            space['_recovery_done'](types.SimpleNamespace(), 'shot.exr')
        finally:
            recovery.done = real
        self.assertEqual(said, [({'file': 'a'}, 'shot.exr')])

    def test_each_render_begins_without_one(self):
        begin = self.method('_begin_pass')
        self.assertLess(begin.index('self.recovery=None'), begin.index("self.recovery=snapshot['_recovery']=prepare_recovery("))


if __name__ == '__main__':
    unittest.main()
