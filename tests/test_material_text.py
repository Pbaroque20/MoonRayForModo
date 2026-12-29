# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene written again and again (a followed preview's) works out the lines of the materials that changed alone (material_text),
and looks for the textures whose image changed alone (textures._ready): the text is what it would be written anew."""
import contextlib
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import coordinates, cryptomatte, graph, graph_bake, material_text, moonshine, native, serialization, textures, working_space  # noqa: E402

KIT = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'


def layer(**given):
    return dict({'effect': 'diffCol', 'kind': 'imageMap', 'path': 'a.png', 'opacity': 1.0, 'blend': 'normal', 'invert': False,
                 'coordinate_key': 'uv0'}, **given)


def paint(**given):
    return dict({'color': [.8, .1, .1], 'roughness': .3, 'layers': [layer()], 'textures': {}}, **given)


class Material(unittest.TestCase):
    def setUp(self):
        material_text._KEPT.clear()
        self.images = {}
        written = moonshine.emit_stack
        self.written = []

        def emit_stack(stack, tag, *rest):
            self.written.append(tag)
            return written(stack, tag, *rest)
        for patch in (mock.patch.object(moonshine, 'emit_stack', emit_stack),
                      mock.patch.object(textures, '_ready', lambda source, *rest: self.images.get(str(source), str(source) + '.tx')),
                      mock.patch.object(material_text, 'CHECK', False)):
            patch.start()
            self.addCleanup(patch.stop)

    def lines(self, *stack, tag='paint', index=0, followed=True, library=None):
        """The lines of a stack as a followed preview's scene has them written (or another's)."""
        found = []
        with serialization.revision('test') if followed else contextlib.nullcontext(), textures.noting_missing([]):
            material_text.emit_stack(list(stack), tag, index, found, library or {}, [0], material_text.circumstances())
        return found

    def times(self, *stack, **given):
        """How many times it was worked out in two writings."""
        self.written.clear()
        first = self.lines(*stack, **given)
        self.assertEqual(self.lines(*copy.deepcopy(stack), **given), first)
        return len(self.written)

    def test_the_same_one_is_not_worked_out_again(self):
        self.assertEqual(self.times(paint()), 1)
        self.assertEqual(self.times(paint(name='Under', color=[.1, .8, .1]), paint(name='Over', layer_opacity=.5)), 1)

    def test_a_changed_one_is(self):
        """As it is now: a colour, a layer's opacity, its place among the materials, its tag."""
        first = self.lines(paint())
        for stack, given in (([paint(color=[.1, .1, .8])], {}), ([paint(layers=[layer(opacity=.5)])], {}), ([paint()], {'index': 1}), ([paint()], {'tag': 'glass'})):
            self.written.clear()
            found = self.lines(*stack, **given)
            self.assertEqual(len(self.written), 1)
            self.assertNotEqual(found, first)
        self.written.clear()
        self.assertEqual(self.lines(paint()), first)
        self.assertEqual(self.written, [])

    def test_what_else_the_lines_are_made_from(self):
        """How the scene's colours are worked in, the layers read from the mesh's own UVs, the renderer's bump step, a final render's bakes."""
        first = self.lines(paint())

        def anew(expected=True):
            self.written.clear()
            found = self.lines(paint())
            self.assertEqual(len(self.written), 1)
            self.assertEqual(found != first, expected)
        with working_space.configuration({'working_space': 'acescg'}):
            anew()
        token = coordinates._ALIASED.set(frozenset({'uv0'}))
        try:
            anew()
        finally:
            coordinates._ALIASED.reset(token)
        with mock.patch.object(graph, 'BUMP_STEP', True):
            anew(False)
        with graph_bake.final(True):
            anew(False)
        with textures.configuration({'rules': [{'path': 'b.png', 'space': 'raw'}]}):
            anew(False)

    def test_an_image_changed_on_disk(self):
        """The same path, painted over: its texture is another."""
        first = self.lines(paint())
        self.images['a.png'] = 'later.tx'
        found = self.lines(paint())
        self.assertEqual(self.written, ['paint'] * 2)
        self.assertNotEqual(found, first)
        self.assertTrue(any('later.tx' in line for line in found))

    def test_an_image_that_went(self):
        """Looked for each time, and said each time (noting_missing)."""
        self.lines(paint())

        def gone(source, *rest):
            raise ValueError('gone')
        with mock.patch.object(textures, '_ready', gone):
            self.written.clear()
            with self.assertRaises(ValueError):
                self.lines(paint())
            self.assertEqual(self.written, ['paint'])

    def test_a_setting_the_lines_go_by(self):
        """Asked for as they are worked out: another value, and they are worked out again."""
        written, values = moonshine.emit_stack, {'gradients': 'true'}

        def emit_stack(*given):
            native._SETTINGS_ASKED.get()['gradients'] = native.setting_stored('gradients')
            return written(*given)
        with mock.patch.object(moonshine, 'emit_stack', emit_stack), mock.patch.object(native, 'setting_stored', values.get):
            self.assertEqual(self.times(paint()), 1)
            values['gradients'] = 'false'
            self.assertEqual(self.times(paint()), 1)
            self.assertEqual(self.times(paint()), 0)

    def test_not_kept(self):
        """One with MoonRay materials of its own takes in others and numbers on from them; and a scene written once keeps nothing."""
        self.assertEqual(self.times(paint(), followed=False), 2)
        self.assertEqual(material_text._KEPT, {})
        native_one = paint(native_shader='DwaMetalMaterial', native_parameters={}, layers=[])
        self.assertEqual(self.times(native_one), 2)
        self.assertEqual(material_text._KEPT, {})

    def test_its_displacement_is_noted_again(self):
        """What its layers displace by, which the scene's writing gathers as each material is written (graph.DISPLACEMENT)."""
        stack = paint(layers=[layer(effect='displace')])
        found = []
        for _ in range(2):
            with mock.patch.object(graph, 'DISPLACEMENT', []):
                self.lines(stack)
                found.append(list(graph.DISPLACEMENT))
        self.assertEqual(len(self.written), 1)
        self.assertTrue(found[0])
        self.assertEqual(found[0], found[1])
        self.lines(stack)   # not gathered: apart from one written while they are
        self.assertEqual(len(self.written), 2)

    def test_checked_against_one_worked_out(self):
        self.lines(paint())
        with mock.patch.object(material_text, 'CHECK', True):
            self.lines(paint())
            (key,) = material_text._KEPT
            held = material_text._KEPT[key]
            material_text._KEPT[key] = (held[0] + ['another'],) + held[1:]
            with self.assertRaises(AssertionError):
                self.lines(paint())

    def test_no_more_than_so_many(self):
        with mock.patch.object(material_text, 'MOST', 3):
            for value in range(6):
                self.lines(paint(roughness=value / 10))
        self.assertEqual(len(material_text._KEPT), 3)


class Ready(unittest.TestCase):
    """A texture made before, for as long as its image is the same file."""

    def setUp(self):
        textures._READY.clear()
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        self.image = self.folder / 'wood.png'
        self.image.write_bytes(b'png')
        self.looked, self.eight = [], False

        def prepare(source, *rest):
            self.looked.append(str(source))
            made = self.folder / ('%d.tx' % len(self.looked))
            made.write_bytes(b'tx')
            return str(made)
        for patch in (mock.patch.object(textures, '_prepare', prepare), mock.patch.object(textures, 'cache_root', lambda: self.folder),
                      mock.patch.object(native, 'eight_bit_textures', lambda: self.eight)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_is_looked_for_once(self):
        first = textures.prepare(self.image)
        self.assertEqual([textures.prepare(self.image), textures.prepare(str(self.image))], [first] * 2)
        self.assertEqual(len(self.looked), 1)

    def test_an_image_painted_over(self):
        first = textures.prepare(self.image)
        self.image.write_bytes(b'another')
        self.assertNotEqual(textures.prepare(self.image), first)
        os.utime(self.image, ns=(1, 1))
        textures.prepare(self.image)
        self.assertEqual(len(self.looked), 3)

    def test_a_texture_cleared_away(self):
        """The cache emptied, or a texture not made yet: looked for in full."""
        Path(textures.prepare(self.image)).unlink()
        textures.prepare(self.image)
        self.assertEqual(len(self.looked), 2)
        Path(textures.prepare(self.image)).write_bytes(b'')
        textures.prepare(self.image)
        self.assertEqual(len(self.looked), 3)

    def test_what_is_asked_of_it(self):
        """In another colour space, without its smaller sizes, for a light, kept at 8 bits: each its own."""
        textures.prepare(self.image)
        for given in ({'srgb': True}, {'mipmaps': False}, {'light': True}, {'color_space': 'linear'}):
            textures.prepare(self.image, **given)
        self.assertEqual(len(self.looked), 5)
        textures.prepare(self.image, native8=True)
        self.assertEqual(len(self.looked), 5)   # the setting off: as without it
        self.eight = True
        textures.prepare(self.image, native8=True)
        self.assertEqual(len(self.looked), 6)
        with textures.configuration({'rules': [{'path': str(self.image), 'space': 'sRGB'}]}):
            textures.prepare(self.image)
        self.assertEqual(len(self.looked), 6)   # as asked for with srgb
        self.assertEqual(textures.prepare(self.image), str(self.folder / '1.tx'))

    def test_a_udim_set_is_always_gone_through(self):
        for _ in range(2):
            textures.prepare(str(self.folder / 'wood.<UDIM>.png'))
        self.assertEqual(len(self.looked), 2)

    def test_what_was_asked_and_given(self):
        with textures.asked() as found:
            given = textures.prepare(self.image, srgb=True)
        textures.prepare(self.image)
        self.assertEqual(found, [((self.image, True, True, '', False, False, ''), given)])


class Small(unittest.TestCase):
    """What was made anew at every writing."""

    def test_one_matte_s_number_is_the_same_list(self):
        """Its bytes and mark are kept by the list (rdlb.heavy)."""
        scene = {'cryptomatte': {}, 'production': {}}
        a, b, c = (cryptomatte.ids({'name': name, 'identity': name}, 'object', scene) for name in ('Door', 'Door', 'Wheel'))
        self.assertIs(a, b)
        self.assertNotEqual(a.tobytes(), c.tobytes())
        self.assertEqual(len(a), 1)

    def test_a_runtime_s_record_is_read_once(self):
        source = (KIT / 'render.py').read_text(encoding='utf-8')   # (it asks for Qt)
        start = source.index('def binary_sessions')
        held = {'Path': Path, '__package__': 'moonray_modo'}
        exec(source[start:source.index('\n\n\n', start)], held)
        binary_sessions = held['binary_sessions']
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / 'modo-session.json'
            self.assertFalse(binary_sessions(folder))
            record.write_text(json.dumps({'scene_files': True}), encoding='utf-8')
            with mock.patch.object(Path, 'read_text', autospec=True, side_effect=Path.read_text) as read:
                self.assertTrue(binary_sessions(folder) and binary_sessions(folder))
                self.assertEqual(read.call_count, 1)
            # Another one in its place (a runtime installed while Modo runs): found within seconds (disk_work.known).
            from moonray_modo import disk_work
            record.write_text(json.dumps({'scene_files': False, 'more': 1}), encoding='utf-8')
            with mock.patch.object(disk_work, 'FRESH', 0.0):
                self.assertTrue(binary_sessions(folder))
            self.assertTrue(disk_work.settled())
            self.assertFalse(binary_sessions(folder))
        self.assertFalse(binary_sessions(None))


if __name__ == '__main__':
    unittest.main()
