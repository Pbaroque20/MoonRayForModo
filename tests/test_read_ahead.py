# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a renderer's start on a scene reads from the disk, read into Windows' memory before it asks (read_ahead.py,
native-modo/read_ahead.cpp; the user, 2026-12-30: "yes start on reading textures ahead")."""
import ctypes
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cache_folder, opening, rdla, read_ahead, rows, scene_reading  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def until(done):
    for _ in range(500):
        if done():
            return True
        time.sleep(0.01)
    return False


class Kept(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.folder.name)
        cache_folder.forget()
        cache_folder._HELD.update(root=self.root / 'cache', scene=True)
        read_ahead._READ.clear()
        self.scene = self.root / 'hall.lxo'
        self.scene.write_bytes(b'FORM' * 5000)

    def tearDown(self):
        read_ahead.turn()
        cache_folder.forget()
        read_ahead._READ.clear()
        self.folder.cleanup()


class Named(Kept):
    def text(self, *paths, attribute='texture'):
        return ''.join('ImageMap("/modo/%d") {\n    ["%s"] = %s,\n    ["gamma"] = 1,\n}\n' % (k, attribute, rdla._string(str(path)))
                       for k, path in enumerate(paths))

    def test_each_once_in_the_texts_order(self):
        text = self.text('C:\\cache\\b.tx', 'C:/cache/a.srgb8.tx', 'C:\\cache\\b.tx')
        self.assertEqual(read_ahead.named(text), ['C:\\cache\\b.tx', 'C:/cache/a.srgb8.tx'])

    def test_as_the_text_writes_them(self):
        # A folder of numbers after a backslash, letters past ASCII, a share: as rdla writes each.
        odd = ['D:\\2026\\010\\wall.tx', 'C:\\Users\\J\u00fcrgen\\B\u00f6den\\\u6728.tx', '\\\\server\\share\\300.tx']
        self.assertEqual(read_ahead.named(self.text(*odd)), odd)

    def test_a_lights_picture_but_no_file_that_is_written(self):
        text = self.text('C:/sky.exr') + 'RenderOutput("/out") {\n    ["file_name"] = "C:/out/beauty.exr",\n}\n'
        self.assertEqual(read_ahead.named(text), ['C:/sky.exr'])

    def test_whatever_the_map_calls_it(self):
        text = self.text('C:/x.tx', attribute='positive_x_texture') + self.text('C:/y.exr', attribute='negative_y_texture') + self.text('C:/z.tx', attribute='file')
        self.assertEqual(read_ahead.named(text), ['C:/x.tx', 'C:/z.tx', 'C:/y.exr'])
        # A scene as the kit writes one: an image's file is an attribute's words.
        self.assertIn("attributes = {'texture':string(prepared)", (ROOT / 'kit/MoonRayForModo/python/moonray_modo/graph.py').read_text(encoding='utf-8'))

    def test_a_set_of_tiles(self):
        folder = self.root / 'set'
        folder.mkdir()
        for name in ('tile.1002.tx', 'tile.1001.tx', 'tile.1011.tx', 'tile.2001.tx', 'other.1001.tx'):
            (folder / name).write_bytes(b'x')
        found = read_ahead.named(self.text(folder / 'tile.<UDIM>.tx', self.root / 'none' / 'tile.<UDIM>.tx', 'C:/a.tx'))
        self.assertEqual([pathlib.Path(path).name for path in found], ['tile.1001.tx', 'tile.1002.tx', 'tile.1011.tx', 'a.tx'])

    def test_not_in_a_text_with_its_meshes_in_it(self):
        with patch.object(read_ahead, 'TEXT', 50):
            self.assertEqual(read_ahead.named(self.text('C:/a.tx')), [])


class Reader:
    """In place of the adapter's: what it is asked for, and so many bytes read of each file."""
    def __init__(self, bytes_=10, during=None):
        self.asked, self.bytes, self.during = [], bytes_, during

    def __call__(self, names, sides, most, hands, low, told):
        files = names.split('\n')
        assert files.pop() == ''
        held, told = (ctypes.c_int * (2 * len(files))).from_address(sides), (ctypes.c_int * 2).from_address(told)
        self.asked.append(([(file, held[2 * k], held[2 * k + 1]) for k, file in enumerate(files)], most, hands, low))
        told[1] = len(files)
        if self.during:
            self.during(told)
        return self.bytes * len(files)

    def names(self, turn=0):
        return [pathlib.Path(file).name for file, _, _ in self.asked[turn][0]]


class Read(Kept):
    def read(self, reader, parts, told=None, free=None, **kwargs):
        with patch.object(read_ahead, '_reader', return_value=reader), patch('moonray_modo.fur_native.free_memory', return_value=free):
            return read_ahead.read(parts, told or read_ahead.turn(), **kwargs)

    def test_one_call_for_all_of_it(self):
        reader = Reader()
        parts = [('kept', read_ahead.WHOLE), ('a', read_ahead.ENDS), ('b', read_ahead.REST[0]), ('b', read_ahead.REST[1])]
        self.assertEqual(self.read(reader, parts), 40)
        self.assertEqual(reader.asked, [([('kept', 0, 0), ('a', 1024, 0), ('b', 2048, 1024), ('b', 0, 2048)], read_ahead.MOST, 1, 1)])
        # And the sizes of a texture's end are those XPU2 reads in realtime.
        self.assertIn('return v?unsigned(std::max(0,std::atoi(v))):1024u;', (ROOT / 'xpu2/interactive/host_texture.h').read_text(encoding='utf-8'))

    def test_what_somebody_waits_for(self):
        reader = Reader()
        self.read(reader, [('a', read_ahead.ENDS)], low=False)
        self.assertEqual(reader.asked[0][2:], (read_ahead.HANDS, 0))

    def test_no_more_than_a_third_of_the_memory_free(self):
        for k, (free, most) in enumerate(((300, 100), (100 * read_ahead.MOST, read_ahead.MOST), (None, read_ahead.MOST))):
            reader = Reader()
            self.read(reader, [('a%d' % k, read_ahead.WHOLE)], free=free)
            self.assertEqual(reader.asked[0][1], most)

    def test_not_once_another_reads(self):
        told, reader = read_ahead.turn(), Reader()
        read_ahead.turn()
        self.assertEqual(self.read(reader, [('a', read_ahead.WHOLE)], told), 0)
        self.assertEqual(reader.asked, [])

    def test_what_was_just_read_is_not_gone_over_again(self):
        parts = [(name, read_ahead.ENDS) for name in 'abcd'] + [('a', read_ahead.REST[0])]

        def leave(told):      # stopped by a renderer's start, two files read through
            read_ahead.turn()
            told[1] = 2
        self.read(Reader(during=leave), parts)
        reader = Reader()
        self.assertEqual(self.read(reader, parts, low=False), 30)
        self.assertEqual(reader.asked[0][0], [('c', 1024, 0), ('d', 1024, 0), ('a', 2048, 1024)])
        reader = Reader()
        self.assertEqual(self.read(reader, parts), 0)
        self.assertEqual(reader.asked, [])
        # Some time later Windows may have let go of them.
        with patch.object(read_ahead.time, 'monotonic', return_value=time.monotonic() + read_ahead.AGAIN + 1):
            self.read(reader, parts)
        self.assertEqual(len(reader.asked[0][0]), 5)

    def test_who_reads_before_leaves_first(self):
        # The one told to stop is still within the adapter: the next waits for it, and then knows what it read.
        began, order = threading.Event(), []

        def slow(told):
            began.set()
            until(lambda: told[0])
            order.append('left')
            told[1] = 1
        parts = [('a', read_ahead.ENDS), ('b', read_ahead.ENDS)]
        first, second, told = Reader(during=slow), Reader(during=lambda told: order.append('next')), read_ahead.turn()
        # (Each asks for the reader before it waits: one patch for the two, or one thread would put back what the other had put there.)
        with patch.object(read_ahead, '_reader', side_effect=[first, second]), patch('moonray_modo.fur_native.free_memory', return_value=None):
            thread = threading.Thread(target=read_ahead.read, args=(parts, told))
            thread.start()
            self.assertTrue(began.wait(5))
            read_ahead.read(parts, read_ahead.turn())
            thread.join()
        self.assertEqual(order, ['left', 'next'])
        self.assertEqual(second.names(), ['b'])

    def test_nothing_without_the_adapter_or_a_file(self):
        self.assertIsNone(self.read(None, [('a', read_ahead.WHOLE)]))
        reader = Reader()
        self.assertEqual(self.read(reader, [(None, read_ahead.WHOLE), ('', read_ahead.WHOLE)]), 0)
        self.assertEqual(reader.asked, [])

    def test_none_where_it_is_switched_off(self):
        with patch.object(rows, '_native', return_value=types.SimpleNamespace(MR_read_ahead=ctypes.CFUNCTYPE(ctypes.c_int)(lambda: 0))):
            with patch.dict(os.environ, {'MOONRAY_MODO_READ_AHEAD': '0'}):
                self.assertIsNone(read_ahead._reader())
            self.assertIsNotNone(read_ahead._reader())
        with patch.object(rows, '_native', return_value=types.SimpleNamespace()):    # an older adapter
            self.assertIsNone(read_ahead._reader())


class Started(Kept):
    """A renderer's start (persistent._launch): the scene's textures noted, and what it waits for read beside it."""
    def start(self, reader, text='', own=False, **kwargs):
        notes = read_ahead.note(str(self.scene)), opening.files_note(str(self.scene))
        with patch.object(read_ahead, 'note', return_value=notes[0]), patch.object(opening, 'files_note', return_value=notes[1]), \
                patch.object(read_ahead, '_reader', return_value=reader):
            read_ahead.started(text, own=own, **kwargs)
            self.assertTrue(until(lambda: not any(t.name == 'MoonRay reads ahead' for t in threading.enumerate())))

    def noted(self):
        return read_ahead.lines(read_ahead.note(str(self.scene)))

    def test_noted_and_read(self):
        reader = Reader()
        self.start(reader, '["texture"] = "C:/b.tx",\n["texture"] = "C:/a.tx",\n')
        self.assertEqual(self.noted(), ['C:/b.tx', 'C:/a.tx'])
        # What realtime needs as something waited for; then what a render may want, behind the disk's other work.
        self.assertEqual([(asked[0], asked[3]) for asked in reader.asked], [
            ([('C:/b.tx', 1024, 0), ('C:/a.tx', 1024, 0)], 0),
            ([('C:/b.tx', 2048, 1024), ('C:/a.tx', 2048, 1024), ('C:/b.tx', 0, 2048), ('C:/a.tx', 0, 2048)], 1)])
        # Started again: a texture that is new alone.
        reader = Reader()
        self.start(reader, '["texture"] = "C:/b.tx",\n["texture"] = "C:/a.tx",\n["texture"] = "C:/new.tx",\n')
        self.assertEqual([asked[0] for asked in reader.asked], [[('C:/new.tx', 1024, 0)], [('C:/new.tx', 2048, 1024), ('C:/new.tx', 0, 2048)]])
        self.assertEqual(self.noted(), ['C:/b.tx', 'C:/a.tx', 'C:/new.tx'])

    def test_xpu2s_own_files_but_for_its_program(self):
        note = pathlib.Path(opening.files_note(str(self.scene)))
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text('C:/x/moonray_xpu2.exe\nC:/x/OpenImageIO.dll\nC:/x/a.PTX\nC:/x/m.x2g\nC:/x/sky.exr\nC:/x/optix7cache.db\n', encoding='utf-8')
        reader = Reader()
        self.start(reader, '["texture"] = "C:/a.tx",\n', own=True)
        self.assertEqual(reader.names(), ['optix7cache.db', 'a.tx', 'm.x2g', 'sky.exr'])
        read_ahead._READ.clear()
        reader = Reader()
        self.start(reader, '["texture"] = "C:/a.tx",\n')      # MoonRay's own renderers
        self.assertEqual(reader.names(), ['a.tx'])

    def test_a_scene_rendered_as_clay_keeps_its_note(self):
        self.start(Reader(), files=['C:/a.tx'])
        self.start(Reader(), 'Clay("/clay") {}\n')
        self.assertEqual(self.noted(), ['C:/a.tx'])

    def test_who_read_before_stops(self):
        before = read_ahead.turn()
        self.start(Reader(), files=['C:/a.tx'])
        self.assertEqual(before[0], 1)

    def test_every_start_of_moonray_and_xpu2(self):
        session = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        launch = session[session.index('    def _launch(self'):session.index('    def _dispatch')]
        started = launch.index("read_ahead.started(request['text'],own=self.xpu2_active)")
        self.assertLess(started, launch.index('self.process.start()'))
        self.assertLess(launch.index('self.xpu2_active=bool('), started)
        # But the editor's, which draws its nodes' pictures (node_previews): the open scene's note would be of one node's.
        self.assertLess(launch.index("if not getattr(self,'apart',False):"), started)
        self.assertIn('self.session.apart = True', (ROOT / 'kit/MoonRayForModo/python/moonray_modo/node_previews.py').read_text(encoding='utf-8'))


class Opened(Kept):
    """While Modo opens the scene (opening.ahead)."""
    def note(self, textures, own=()):
        read_ahead._keep(read_ahead.note(str(self.scene)), textures)
        read_ahead._keep(opening.files_note(str(self.scene)), own)

    def test_what_saves_most_first(self):
        self.note(['C:/a.tx', 'C:/b.tx'], ['C:/x/moonray_xpu2.exe', 'C:/x/m.x2g', 'C:/x/optix7cache.db'])
        key = ('scene', scene_reading.FORM, scene_reading._named(str(self.scene)), scene_reading.file_digest(str(self.scene)))
        cache_folder.keep('Scenes', key, 'held')
        scene_reading.noted('Scenes', key)
        reader = Reader()
        with patch.object(opening, 'read_through', side_effect=AssertionError('read from Python')), \
                patch.object(scene_reading, 'reading_code', return_value='code'), patch.object(read_ahead, '_reader', return_value=reader):
            self.assertTrue(opening.ahead(str(self.scene)))
            self.assertTrue(until(lambda: reader.asked))
        self.assertEqual(reader.names(), [cache_folder._file('Scenes', key).name, 'optix7cache.db', 'a.tx', 'b.tx', 'moonray_xpu2.exe', 'm.x2g',
                                          'a.tx', 'b.tx', 'a.tx', 'b.tx'])
        self.assertEqual([part[1:] for part in reader.asked[0][0]], [(0, 0)] * 2 + [(1024, 0)] * 2 + [(0, 0)] * 2 + [(2048, 1024)] * 2 + [(0, 2048)] * 2)
        self.assertEqual(reader.asked[0][2:], (1, 1))       # one at a time, behind everything else their disk is asked for

    def test_not_once_a_renderer_has_been_started(self):
        # Its start reads them itself, no longer behind everything else (started).
        self.note(['C:/a.tx'])
        reader, told = Reader(), read_ahead.turn()
        read_ahead.turn()
        with patch.object(read_ahead, '_reader', return_value=reader), patch.object(scene_reading, 'reading_code', return_value='code'), \
                patch.object(opening, 'read_through', side_effect=AssertionError('read from Python')):
            opening._work(str(self.scene), opening._opened[0], told)
        self.assertEqual(reader.asked, [])

    def test_without_the_adapter_as_before(self):
        self.note(['C:/a.tx'], [str(self.scene)])
        read = []
        with patch.object(read_ahead, '_reader', return_value=None), patch.object(scene_reading, 'reading_code', return_value='code'), \
                patch.object(opening, 'read_through', side_effect=lambda path, wanted: read.append(pathlib.Path(path).name) or 1):
            opening._work(str(self.scene), opening._opened[0], read_ahead.turn())
        self.assertEqual(read, ['hall.lxo'])

    def test_nothing_with_the_scene_cache_off(self):
        self.note(['C:/a.tx'])
        cache_folder._HELD['scene'] = False
        self.assertEqual(read_ahead.note(str(self.scene)), '')
        self.assertEqual(read_ahead.lines(''), [])


class MoonLightIPR(Kept):
    def test_the_image_its_session_keeps_ready(self):
        for name in ('a.tga', 'a.tga.mlt', 'b.tga', 'c.pfm', 'c.pfm.mlt', 'd.tx', 'd.tx.mlt'):
            (self.root / name).write_bytes(b'x')
        found = read_ahead._needed([str(self.root / name) for name in ('a.tga', 'b.tga', 'c.pfm', 'd.tx')], [])
        self.assertEqual([(pathlib.Path(path).name, much) for path, much in found], [
            ('a.tga', read_ahead.HEAD), ('a.tga.mlt', read_ahead.WHOLE), ('b.tga', read_ahead.ENDS), ('c.pfm', read_ahead.HEAD),
            ('c.pfm.mlt', read_ahead.WHOLE), ('d.tx', read_ahead.ENDS)])
        # As the session names it; and it takes the image's size out of the image itself.
        session = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('return file + (second ? ".2.mlt" : ".mlt");', session)
        self.assertIn('ImageSize imageSize(const std::string& path)', session)

    def test_its_packer_tells_the_images_a_scene_names(self):
        from moonray_modo import moonlightipr_materials, textures
        found = []
        with textures.collect_files(found):
            compiler = moonlightipr_materials.Compiler(side=0)
            self.assertEqual([compiler.record('C:/a.tga', 1), compiler.record('C:/B\u00f6den.tga', 1), compiler.record('C:/a.tga', 1)], [0, 1, 0])
        self.assertEqual(list(dict.fromkeys(pathlib.Path(path).name for path in found)), ['a.tga', 'B\u00f6den.tga'])

    def test_the_first_scene_of_a_process(self):
        session = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py').read_text(encoding='utf-8')
        run = session[session.index('    def run(self):'):session.index('class Session')]
        self.assertIn('with WRITING, collect_files(self.files), noting(self.files):', run)
        launch = session[session.index('    def _launch(self):'):session.index('    def _quitting')]
        self.assertIn('self._begun = False', launch)
        packed = session[session.index('    def _packed(self):'):session.index('    def _drop_held')]
        first = packed[packed.index("if not self.__dict__.get('_begun'):"):]
        # With its kernels, in the driver's cache of them, ahead of the images.
        self.assertIn('read_ahead.started(files=dict.fromkeys([program_cache()] + worker.files))', first)
        self.assertLess(packed.index('if error:'), packed.index('read_ahead.started'))
        self.assertIn("return str(used_kernels_list().with_name('optix7cache.db'))", session)

    def test_its_files_first_where_it_was_started_last(self):
        own = ['C:/x/x.exe', 'C:/x/m.x2g', 'C:/x/optix7cache.db', 'C:/m.bin']
        found = read_ahead._needed(['C:/o/optix7cache.db', 'C:/a.tga', 'C:/m.bin'], own)
        self.assertEqual([path for path, _ in found[:4]], ['C:/o/optix7cache.db', 'C:/a.tga', 'C:/m.bin', 'C:/x/optix7cache.db'])
        self.assertEqual(read_ahead._besides(['C:/o/optix7cache.db', 'C:/a.tga', 'C:/m.bin', 'C:/b.TX']), [('C:/b.TX', (2048, 1024)), ('C:/b.TX', (0, 2048))])
        # XPU2's programs come before the textures where it was; and nothing is named twice.
        found = read_ahead._needed(['C:/a.tx', 'C:/a.tx'], own)
        self.assertEqual([path for path, _ in found], ['C:/x/optix7cache.db', 'C:/a.tx', 'C:/x/x.exe', 'C:/x/m.x2g', 'C:/m.bin'])

    def test_the_meshes_kept_packed_are_told_by_whatever_thread(self):
        files = []
        key = ('mesh', 1, 'digest')
        cache_folder.keep('MoonLightIPR/meshes', key, 'before')
        with cache_folder.noting(files):
            thread = threading.Thread(target=cache_folder.kept, args=('MoonLightIPR/meshes', key))
            thread.start()
            thread.join()
            cache_folder.keep('Simplified', key, 'made now')
            self.assertIsNone(cache_folder.kept('Simplified', ('mesh', 1, 'another')))      # not there: nothing to read
        cache_folder.kept('Simplified', key)
        self.assertEqual(files, [str(cache_folder._file(kind, key)) for kind in ('MoonLightIPR/meshes', 'Simplified')])
        self.assertEqual(cache_folder._NOTING, [])


class Noted(Kept):
    def test_beside_the_scenes_other_notes(self):
        held = pathlib.Path(read_ahead.note(str(self.scene)))
        self.assertEqual(held.with_suffix('.files'), pathlib.Path(opening.files_note(str(self.scene))))
        self.assertEqual(read_ahead.lines(read_ahead.note(str(self.scene))), [])
        read_ahead._keep(str(held), ['C:/J\u00fcrgen/a.tx', 'C:/b.tx'])
        self.assertEqual(read_ahead.lines(read_ahead.note(str(self.scene))), ['C:/J\u00fcrgen/a.tx', 'C:/b.tx'])

    def test_not_written_again_where_it_says_the_same(self):
        held = read_ahead.note(str(self.scene))
        read_ahead._keep(held, ['C:/a.tx'])
        with patch.object(pathlib.Path, 'write_bytes', side_effect=AssertionError('written again')):
            read_ahead._keep(held, ['C:/a.tx'])

    def test_a_scene_saved_under_another_name_takes_them_along(self):
        new = str(self.root / 'hall_v2.lxo')
        read_ahead._keep(read_ahead.note(str(self.scene)), ['C:/a.tx'])
        pathlib.Path(opening.files_note(str(self.scene))).write_text('C:/x.dll\n', encoding='utf-8')
        read_ahead.carry(str(self.scene), new)
        self.assertEqual(read_ahead.lines(read_ahead.note(new)), ['C:/a.tx'])
        self.assertEqual(pathlib.Path(opening.files_note(new)).read_text(encoding='utf-8'), 'C:/x.dll\n')
        # But over nothing noted for that file already.
        read_ahead._keep(read_ahead.note(str(self.scene)), ['C:/b.tx'])
        read_ahead.carry(str(self.scene), new)
        self.assertEqual(read_ahead.lines(read_ahead.note(new)), ['C:/a.tx'])
        read_ahead.carry(str(self.scene), str(self.root / 'other.lxo'))
        self.assertEqual(read_ahead.lines(read_ahead.note(str(self.root / 'other.lxo'))), ['C:/b.tx'])
        read_ahead.carry(str(self.root / 'never.lxo'), str(self.root / 'nor.lxo'))      # nothing noted: nothing to take

    def test_modo_tells_of_the_scenes_new_name(self):
        # As Modo's listener hears it (scene_watch): told as a scene is opened, at its first edit, and as it is saved.
        import importlib
        import moonray_modo
        lx, lxifc = types.ModuleType('lx'), types.ModuleType('lxifc')
        lx.object, lxifc.SceneItemListener = types.SimpleNamespace(Scene=lambda scene: scene), object
        before = moonray_modo.__dict__.get('scene_watch')
        self.addCleanup(lambda: moonray_modo.__dict__.pop('scene_watch', None) if before is None else setattr(moonray_modo, 'scene_watch', before))
        taken, names = [], [str(self.scene)] * 2 + [str(self.root / 'hall_v2.lxo')] * 2 + ['', str(self.root / 'hall_v3.lxo')]
        with patch.dict(sys.modules, {'lx': lx, 'lxifc': lxifc}), patch('moonray_modo.disk_work.later', side_effect=lambda *asked: taken.append(asked)):
            sys.modules.pop('moonray_modo.scene_watch', None)
            watch = importlib.import_module('moonray_modo.scene_watch')
            listener, scene = watch._Listener(), types.SimpleNamespace(__peekobj__=lambda: 100, Filename=lambda: names[0])
            while names:
                listener.sil_SceneFilename(scene)
                names.pop(0)
            other = types.SimpleNamespace(__peekobj__=lambda: 200, Filename=lambda: 'C:/other.lxo')
            listener.sil_SceneFilename(other)
            listener.sil_SceneDestroy(scene)
            self.assertEqual(watch._files, {200: 'C:/other.lxo'})
            sys.modules.pop('moonray_modo.scene_watch', None)
        self.assertEqual(taken, [(read_ahead.carry, str(self.scene), str(self.root / 'hall_v2.lxo'))])

    def test_clearing_the_caches_takes_them(self):
        read_ahead._keep(read_ahead.note(str(self.scene)), ['C:/a.tx'])
        cache_folder.clear()
        self.assertEqual(read_ahead.lines(read_ahead.note(str(self.scene))), [])


def texture(path, sides, big=False, after=(), tile=64, order='<'):
    """A TIFF as the converter lays a texture out: each size's directory with its lists of tiles, then its tiles; for the sizes in
    after the directory behind them. Where each size begins."""
    word, kind = ('Q', 16) if big else ('I', 4)
    data = bytearray((b'II' if order == '<' else b'MM') + (struct.pack(order + 'HHHQ', 43, 8, 0, 0) if big else struct.pack(order + 'HI', 42, 0)))
    link, begins = 8 if big else 4, []

    def put(at, value):
        data[at:at + struct.calcsize(word)] = struct.pack(order + word, value)
    for side in sides:
        tiles = max(1, -(-side // tile)) ** 2
        begin = len(data)
        pixels = bytes(tiles * 50)
        if side in after:
            first = len(data)
            data += pixels
        here = len(data)
        put(link, here)
        fields = [(256, 3, 1, side), (257, 3, 1, side), (322, 3, 1, tile), (323, 3, 1, tile), (324, kind, tiles, None), (325, 4, tiles, None)]
        head = struct.pack(order + ('Q' if big else 'H'), len(fields))
        size = len(head) + len(fields) * (20 if big else 12) + struct.calcsize(word)
        lists = here + size
        if side not in after:
            first = lists + tiles * (struct.calcsize(word) + 4)
        where, place = [first + 50 * k for k in range(tiles)], lists
        for tag, form, count, value in fields:
            head += struct.pack(order + ('HHQ' if big else 'HHI'), tag, form, count)
            if value is not None:
                head += struct.pack(order + 'H', value).ljust(struct.calcsize(word), b'\0')
            elif count == 1:
                head += struct.pack(order + (word if tag == 324 else 'I'), where[0] if tag == 324 else 50).ljust(struct.calcsize(word), b'\0')
            else:
                head += struct.pack(order + word, place)
                place += count * (struct.calcsize(word) if tag == 324 else 4)
        link = here + len(head)
        data += head + bytes(struct.calcsize(word)) + struct.pack(order + word * tiles, *where) + struct.pack(order + 'I' * tiles, *[50] * tiles)
        if side not in after:
            data += pixels
        begins.append(begin)
    path.write_bytes(bytes(data))
    return begins


@unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'Requires the toolchain')
class Files(unittest.TestCase):
    """The adapter's reader by itself: how much of each file it reads is told by the bytes it counts."""
    SIZES = [4096, 2048, 1024, 512, 256, 128, 64, 32, 16, 8, 4, 2, 1]

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = pathlib.Path(cls.folder.name)
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
        made = subprocess.run([str(COMPILER), '-std=c++17', '-shared', '-O1', '-Wall', '-Wextra', '-Werror', '-static', '-o', str(cls.root / 'ahead.dll'),
                               str(ROOT / 'native-modo/read_ahead.cpp')], env=env, capture_output=True, text=True)
        if made.returncode:
            raise AssertionError(made.stderr)
        cls.library = ctypes.CDLL(str(cls.root / 'ahead.dll'))
        with patch.object(rows, '_native', return_value=cls.library):
            cls.work = staticmethod(read_ahead._reader())

    @classmethod
    def tearDownClass(cls):
        ctypes.windll.kernel32.FreeLibrary(ctypes.c_void_p(cls.library._handle))
        del cls.library, cls.work
        cls.folder.cleanup()

    def bytes(self, files, side, past=0, most=1 << 40, hands=1, low=0, stop=0):
        return self.parts([(file, side, past) for file in files], most, hands, low, stop)

    def parts(self, parts, most=1 << 40, hands=1, low=0, stop=0):
        self.told, sides = (ctypes.c_int * 2)(stop, -1), (ctypes.c_int * max(1, 2 * len(parts)))(*[v for _, side, past in parts for v in (side, past)])
        return self.work(''.join(str(file) + '\n' for file, _, _ in parts), ctypes.addressof(sides), most, hands, low, ctypes.addressof(self.told))

    def test_from_the_size_asked_for_to_the_end(self):
        for name, options in (('plain', {}), ('big', {'big': True}), ('after', {'after': (4096,)}), ('all after', {'after': self.SIZES}),
                              ('big after', {'big': True, 'after': (4096, 1024)})):
            path = self.root / (name + '.tx')
            begins = texture(path, self.SIZES, **options)
            size = path.stat().st_size
            for low in (0, 1):
                self.assertEqual(self.bytes([path], 1024, low=low), size - begins[2], name)
                self.assertEqual(self.bytes([path], 2048, 1024, low=low), begins[2] - begins[1], name)
                self.assertEqual(self.bytes([path], 0, 2048, low=low), begins[1], name)
                self.assertEqual(self.bytes([path], 0, low=low), size, name)
            self.assertEqual(self.bytes([path], 3), size - begins[11], name)

    def test_a_small_picture_is_read_once(self):
        path = self.root / 'small.tx'
        begins = texture(path, self.SIZES[3:])
        self.assertEqual(self.bytes([path], 1024), path.stat().st_size - begins[0])
        self.assertEqual(self.bytes([path], 2048, 1024), 0)
        self.assertEqual(self.bytes([path], 0, 2048), begins[0])        # the file's own head

    def test_a_picture_of_one_size_alone(self):
        path = self.root / 'one.tx'
        begins = texture(path, [4096])
        self.assertEqual(self.bytes([path], 1024), path.stat().st_size - begins[0])
        self.assertEqual(self.bytes([path], 2048, 1024), 0)

    def test_another_kind_of_file_is_read_whole_and_once(self):
        path = self.root / 'sky.exr'
        path.write_bytes(b'\x76\x2f\x31\x01' + bytes(3000000))
        other = self.root / 'other.tx'
        texture(other, self.SIZES, order='>')
        short = self.root / 'short.tx'
        short.write_bytes(b'II*\0' + b'\xff' * 60)
        for file in (path, other, short):
            self.assertEqual(self.bytes([file], 1024), file.stat().st_size, file.name)
            self.assertEqual(self.bytes([file], 2048, 1024), 0)
            self.assertEqual(self.bytes([file], 0, 2048), 0)

    def test_files_that_are_not_there_and_empty_ones(self):
        path = self.root / 'a.tx'
        begins = texture(path, self.SIZES)
        empty = self.root / 'empty.tx'
        empty.write_bytes(b'')
        self.assertEqual(self.bytes([self.root / 'none.tx', empty, path, self.root / 'gone' / 'b.tx'], 1024), path.stat().st_size - begins[2])
        self.assertEqual(self.bytes([], 1024), 0)

    def test_a_name_past_ascii(self):
        path = self.root / 'B\u00f6den \u6728.tx'
        begins = texture(path, self.SIZES)
        self.assertEqual(self.bytes([path], 1024), path.stat().st_size - begins[2])

    def test_not_past_the_most(self):
        path = self.root / 'most.tx'
        begins = texture(path, self.SIZES)
        end = path.stat().st_size - begins[2]
        small = self.root / 'tiny.exr'
        small.write_bytes(bytes(100))
        self.assertEqual(self.bytes([path, path, path, small], 1024, most=2 * end + 100), 2 * end + 100)
        self.assertEqual(self.bytes([path], 1024, most=end - 1), 0)

    def test_stopped(self):
        path = self.root / 'stopped.tx'
        texture(path, self.SIZES)
        self.assertEqual(self.bytes([path], 0, stop=1), 0)
        self.assertEqual(self.told[1], 0)

    def test_how_far_it_came(self):
        big, small = self.root / 'far.bin', self.root / 'near.bin'
        with open(big, 'wb') as held:
            held.truncate(64 << 20)
        small.write_bytes(bytes(1000))
        self.assertEqual(self.parts([(small, 0, 0), (self.root / 'none', 0, 0), (small, 0, 0)], hands=2), 2000)
        self.assertEqual(self.told[1], 3)       # one that is not there need not be looked for again
        self.assertEqual(self.parts([(small, 0, 0), (big, 0, 0), (small, 0, 0)], most=5000), 2000)
        self.assertEqual(self.told[1], 3)       # nor one there is no room for
        # Told to stop in the middle of a file.
        sides, self.told = (ctypes.c_int * 80)(), (ctypes.c_int * 2)(0, -1)
        done = []
        thread = threading.Thread(target=lambda: done.append(self.work(str(small) + '\n' + (str(big) + '\n') * 39, ctypes.addressof(sides), 1 << 40, 1, 0, ctypes.addressof(self.told))))
        thread.start()
        time.sleep(.05)
        self.told[0] = 1
        thread.join()
        self.assertLess(self.told[1], 40)
        self.assertGreaterEqual(done[0], max(0, self.told[1] - 1) * (64 << 20))
        self.assertLess(done[0], (self.told[1] + 1) * (64 << 20) + 1001)

    def test_several_at_once(self):
        files = []
        for k in range(40):
            files.append(self.root / ('many-%d.exr' % k))
            files[-1].write_bytes(bytes(1000 + k))
        self.assertEqual(self.bytes(files, 1024, hands=4), sum(1000 + k for k in range(40)))

    def test_a_files_first_bytes(self):
        path, small = self.root / 'head.tga', self.root / 'head.pfm'
        path.write_bytes(bytes(300000))
        small.write_bytes(bytes(70))
        self.assertEqual(self.bytes([path, small], -1), 65536 + 70)

    def test_each_as_it_is_asked_for(self):
        path, other = self.root / 'each.tx', self.root / 'each.x2g'
        begins, size = texture(path, self.SIZES), 0
        other.write_bytes(bytes(12345))
        size = path.stat().st_size
        self.assertEqual(self.parts([(other, 0, 0), (path, 1024, 0), (self.root / 'none', 0, 0), (path, 0, 2048)]),
                         12345 + size - begins[2] + begins[1])

    def cache(self, name, programs, page=65536):
        """The driver's program cache as it lays it out: [(key, bytes, days since it was used)]."""
        import sqlite3
        path = self.root / name
        held = sqlite3.connect(str(path))
        held.execute('PRAGMA page_size = %d' % page)
        held.execute('PRAGMA journal_mode = WAL')
        held.execute('PRAGMA synchronous = OFF')
        held.execute('CREATE TABLE cache_info (key VARCHAR(1024) UNIQUE ON CONFLICT REPLACE, optix_version VARCHAR(32), driver_version VARCHAR(32), size INTEGER, timestamp INTEGER)')
        held.execute('CREATE TABLE cache_data (key VARCHAR(1024) UNIQUE ON CONFLICT REPLACE, value BLOB)')
        held.execute('CREATE TABLE globals (key VARCHAR(256) UNIQUE ON CONFLICT REPLACE, value TEXT)')
        held.execute('CREATE INDEX cache_data_key ON cache_data(key)')
        for key, size, days in programs:
            held.execute('INSERT INTO cache_info VALUES (?, ?, ?, ?, ?)', (key, '9.1.0', '591.74', size, 1798000000 - int(days * 86400)))
            held.execute('INSERT INTO cache_data VALUES (?, ?)', (key, bytes(size)))
        held.commit()
        held.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        held.close()
        return path

    def test_of_the_drivers_cache_the_programs_used_lately(self):
        key = 'ptx-3760861-key719b727bb4836a9547236636b3285818-sm_86-rtc1-drv591.74-%d'
        old = [(key % k, 3000000 + 1000 * k, 2 + k) for k in range(12)]
        new = [(key % (100 + k), size, days) for k, (size, days) in enumerate(((5000000, 0), (900000, .5), (70000, .9), (400, 0), (2500000, .2)))]
        for page in (65536, 4096):
            path = self.cache('cache-%d.db' % page, old[:6] + new[:3] + old[6:] + new[3:], page)
            used, size = sum(size for _, size, _ in new), path.stat().st_size
            for side in (0, 1024):
                got = self.bytes([path], side)
                self.assertGreaterEqual(got, used * .99, page)
                self.assertLess(got, used + 6000000, page)      # (and the tables themselves, and each program's last megabyte)
                self.assertLess(got, size / 2)
            self.assertEqual(self.bytes([path], 2048, 1024), 0)     # read before
        # A thousand programs, whose rows take a tree of pages.
        path = self.cache('many.db', [(key % k, 20000, 0 if k == 700 else 30) for k in range(1000)], 4096)
        got = self.bytes([path], 0)
        self.assertGreaterEqual(got, 20000)
        self.assertLess(got, path.stat().st_size / 2)

    def test_another_file_of_the_same_kind_whole(self):
        import sqlite3
        path = self.root / 'other.db'
        held = sqlite3.connect(str(path))
        held.execute('CREATE TABLE things (a TEXT)')
        held.execute("INSERT INTO things VALUES ('x')")
        held.commit()
        held.close()
        self.assertGreaterEqual(self.bytes([path], 0), path.stat().st_size)

    def test_a_spoiled_cache(self):
        import random
        chance = random.Random(11)
        whole = self.cache('sound.db', [('key-%d' % k, 3000 * (k % 5 + 1), k % 3) for k in range(25)], 4096).read_bytes()
        path = self.root / 'spoiled.db'
        for turn in range(150):
            held = bytearray(whole[:chance.randrange(200, len(whole))] if turn % 3 == 2 else whole)
            for _ in range(chance.randrange(1, 40)):
                at = chance.randrange(len(held) // 4096 + 1) * 4096 + chance.randrange(60 if turn % 2 else 4096)
                if 100 <= at < len(held):
                    held[at] = chance.choice((0, 5, 13, 255, chance.randrange(256)))
            path.write_bytes(bytes(held))
            # Whatever it says, it comes to an end: no page read more often than there are pages, for each program there is.
            self.assertLess(self.bytes([path], 0), 200 << 20)

    def test_any_bytes_at_all(self):
        # A file cut short or spoiled anywhere: read or passed over, never past its end.
        import random
        chance, path = random.Random(7), self.root / 'spoiled.tx'
        texture(path, self.SIZES[4:])
        whole = path.read_bytes()
        for turn in range(400):
            held = bytearray(whole[:chance.randrange(1, len(whole))] if turn % 2 else whole)
            for _ in range(chance.randrange(1, 12)):
                held[chance.randrange(min(len(held), 600) if turn % 3 else len(held))] = chance.choice((0, 1, 255, chance.randrange(256)))
            path.write_bytes(bytes(held))
            for side, past in ((1024, 0), (128, 0), (2048, 1024), (0, 2048)):
                self.assertLessEqual(self.bytes([path], side, past), len(held))

    def test_the_plug_in_has_it(self):
        self.assertIn("'native-modo/read_ahead.cpp'", (ROOT / 'tools/build_modo_bridge.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
