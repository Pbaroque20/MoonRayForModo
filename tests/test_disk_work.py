# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's own thread kept from waiting for the disk (disk_work, textures.known_files): what an edit, a dragged step and a
picture would look up there is taken as last found, and what only has to be done some time is done on a thread."""
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(KIT.parent))
from moonray_modo import assets, disk_work, textures  # noqa: E402


class Looks:
    """Counts what is asked of the disk about files, by this thread alone."""
    ASKED = ('stat', 'lstat', 'listdir', 'scandir')

    def __enter__(self):
        self.count, here, self.patches = 0, threading.get_ident(), []
        for name in self.ASKED:
            real = getattr(os, name)

            def counted(*args, _real=real, **more):
                if threading.get_ident() == here:
                    self.count += 1
                return _real(*args, **more)
            self.patches.append(mock.patch.object(os, name, counted))
        for name in ('is_file', 'is_dir', 'exists', 'stat', 'resolve', 'iterdir'):
            real = getattr(Path, name)

            def asked(path, *args, _real=real, **more):
                if threading.get_ident() == here:
                    self.count += 1
                return _real(path, *args, **more)
            self.patches.append(mock.patch.object(Path, name, asked))
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *how):
        for patch in self.patches:
            patch.stop()


class Known(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(str(self.folder), ignore_errors=True))

    def test_a_file_found_stands_and_is_looked_at_again_on_the_thread(self):
        there = self.folder / 'moonray.exe'
        self.assertFalse(disk_work.there(there))
        there.write_bytes(b'x')
        self.assertTrue(disk_work.there(there), 'not found before: looked for again')
        with Looks() as looks:
            for _ in range(20):
                self.assertTrue(disk_work.there(there))
        self.assertEqual(looks.count, 0)
        there.unlink()
        with mock.patch.object(disk_work, 'FRESH', 0.0), Looks() as looks:
            self.assertTrue(disk_work.there(there), 'as it was, until the thread has looked')
        self.assertEqual(looks.count, 0)
        self.assertTrue(disk_work.settled())
        self.assertFalse(disk_work.there(there))

    def test_one_look_at_a_time(self):
        asked = []
        find = lambda: asked.append(1) or True
        disk_work.known(('test', id(self)), find)
        with mock.patch.object(disk_work.time, 'monotonic', lambda: 1e12):
            for _ in range(5):
                self.assertTrue(disk_work.known(('test', id(self)), find))
        self.assertTrue(disk_work.settled())
        self.assertEqual(len(asked), 2)

    def test_a_look_that_fails_is_taken_as_not_there(self):
        found = [True]

        def find():
            if not found[0]:
                raise OSError('the drive is gone')
            return True
        self.assertTrue(disk_work.known(('test', id(self)), find))
        found[0] = False
        with mock.patch.object(disk_work, 'FRESH', 0.0):
            self.assertTrue(disk_work.known(('test', id(self)), find))
        self.assertTrue(disk_work.settled())
        with self.assertRaises(OSError):
            disk_work.known(('test', id(self)), find)

    def test_a_record(self):
        note = self.folder / 'modo-session.json'
        self.assertEqual(disk_work.record(note), {})
        for wrong in ('{', '[1]', '7'):
            note.write_text(wrong, encoding='utf-8')
            self.assertEqual(disk_work.record(note), {})
        note.write_text(json.dumps({'saves': True}), encoding='utf-8')
        self.assertEqual(disk_work.record(note), {'saves': True})
        with Looks() as looks:
            self.assertEqual(disk_work.record(note), {'saves': True})
        self.assertEqual(looks.count, 0)


class Later(unittest.TestCase):
    def test_in_order_on_one_thread_whatever_goes_wrong(self):
        done = []

        def fail():
            raise RuntimeError('let go of')
        for number in range(50):
            disk_work.later(lambda number=number: done.append((number, threading.current_thread().name)))
            if number == 20:
                disk_work.later(fail)
        self.assertTrue(disk_work.settled())
        self.assertEqual([number for number, _ in done], list(range(50)))
        self.assertEqual({name for _, name in done}, {'MoonRay disk work'})
        self.assertTrue(disk_work._worker.daemon, "Modo's end does not wait for it")

    def test_files_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('a.mls', 'b.mls', 'kept.mls')]
            for path in paths:
                path.write_bytes(b'x')
            disk_work.remove(paths[0], Path(folder) / 'not there', paths[1])
            self.assertTrue(disk_work.settled())
            self.assertEqual([path.exists() for path in paths], [False, False, True])


class Textures(unittest.TestCase):
    """An edit's reading takes the images as the last one found them; a scene read whole asks for each anew."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: __import__('shutil').rmtree(str(self.folder), ignore_errors=True))
        for name in ('_RESOLVED', '_ABSOLUTE', '_TILES', '_FACTS'):
            held = getattr(textures, name)
            before = dict(held)
            held.clear()
            self.addCleanup(lambda held=held, before=before: (held.clear(), held.update(before)))
        (self.folder / 'paint.png').write_bytes(b'paint')
        for tile in (1001, 1002):
            (self.folder / ('body.%d.png' % tile)).write_bytes(b'x' * tile)
        self.scene = str(self.folder / 'car.lxo')

    def read(self, name):
        path, _ = textures.resolve_scene_source(name, self.scene)
        return str(textures.asset_path(path)), textures.source_tiles(path), textures.tile_facts(path)

    def test_asked_of_the_disk_once(self):
        whole = [self.read(name) for name in ('paint.png', 'body.<UDIM>.png')]
        self.assertEqual([number for number, _, _ in whole[0][2]], [0])
        self.assertEqual([(number, size) for number, size, _ in whole[1][2]], [(1001, 1001), (1002, 1002)])
        with mock.patch.object(textures, 'RESOLVED_FRESH', 0.0), textures.known_files(), Looks() as looks:
            self.assertEqual([self.read(name) for name in ('paint.png', 'body.<UDIM>.png')], whole)
        self.assertEqual(looks.count, 0)

    def test_a_whole_reading_asks_anew(self):
        before = self.read('paint.png')
        (self.folder / 'paint.png').write_bytes(b'painted anew')
        with textures.known_files():
            self.assertEqual(self.read('paint.png'), before)
            with textures.known_files(False):
                after = self.read('paint.png')
            self.assertEqual(self.read('paint.png'), after, 'and what it found stands from then on')
        self.assertEqual(after[2][0][1], len(b'painted anew'))
        self.assertNotEqual(after, before)
        self.assertFalse(textures.files_known())

    def test_a_whole_reading_asks_for_each_file_once(self):
        with textures.known_files(False):
            found = [self.read(name) for name in ('paint.png', 'body.<UDIM>.png', 'gone.png')]
            self.assertFalse(textures.files_known(), 'what is made of the images is looked for')
            with Looks() as looks:
                for _ in range(4):
                    self.assertEqual([self.read(name) for name in ('paint.png', 'body.<UDIM>.png', 'gone.png')], found)
            self.assertEqual(looks.count, 0)
        # Not beyond that reading.
        (self.folder / 'gone.png').write_bytes(b'come back')
        with textures.known_files(False):
            self.assertEqual([size for _, size, _ in self.read('gone.png')[2]], [9])

    def test_outside_a_reading_the_disk_is_asked(self):
        self.read('paint.png')
        (self.folder / 'paint.png').unlink()
        self.assertEqual(textures.source_tiles(self.folder / 'paint.png'), {})

    def test_one_not_found_is_asked_for_again(self):
        self.assertEqual(self.read('late.png')[1:], ({}, []))
        with textures.known_files():
            self.assertEqual(self.read('late.png')[1:], ({}, []))
        (self.folder / 'late.png').write_bytes(b'late')
        with mock.patch.object(textures, 'RESOLVED_FRESH', 0.0), textures.known_files():
            self.assertEqual([size for _, size, _ in self.read('late.png')[2]], [4])

    def test_an_environment_laid_out_and_mirrored(self):
        from moonray_modo import cache_folder, environment_layout, environments
        made = self.folder / 'laid out.exr'
        made.write_bytes(b'x' * 8)
        entry = {'kind': 'image', 'path': str(self.folder / 'paint.png'), 'size': 5, 'mtime': 1}
        for held in (environment_layout.LAID_OUT, environments.MIRRORED):
            held.clear()
            self.addCleanup(held.clear)
        with mock.patch.object(environment_layout, 'image', return_value=made) as image, \
                mock.patch.object(environments, '_mirrored_image', return_value=made) as mirrored:
            with textures.known_files(False):
                whole = environment_layout.laid_out(entry), environments.mirrored_image(self.folder / 'paint.png')
            with textures.known_files(), Looks() as looks:
                self.assertEqual((environment_layout.laid_out(entry), environments.mirrored_image(self.folder / 'paint.png')), whole)
            self.assertEqual((looks.count, image.call_count, mirrored.call_count), (0, 1, 1))
            self.assertEqual((whole[0]['path'], whole[0]['size'], whole[0]['laid_out_from']), (str(made), 8, entry['path']))
            with textures.known_files():
                environment_layout.laid_out(dict(entry, size=6))
                self.assertEqual(image.call_count, 2, 'another picture')
                environments.mirrored_image(self.folder / 'paint.png', False, True)
                self.assertEqual(mirrored.call_count, 2)
            with textures.known_files(False):
                environment_layout.laid_out(entry), environments.mirrored_image(self.folder / 'paint.png')
            self.assertEqual((image.call_count, mirrored.call_count), (3, 3), 'a scene read whole looks for them')
            # Clear Cache takes the files away.
            with mock.patch.object(cache_folder, 'root', return_value=self.folder / 'cache'), mock.patch.object(cache_folder, 'rhea_flush'):
                cache_folder.clear()
            with textures.known_files():
                environment_layout.laid_out(entry), environments.mirrored_image(self.folder / 'paint.png')
            self.assertEqual((image.call_count, mirrored.call_count), (4, 4))

    def test_an_image_named_anew_is_looked_for(self):
        with textures.known_files():
            self.assertEqual([size for _, size, _ in self.read('paint.png')[2]], [5])

    def test_what_is_handed_out_is_not_what_is_kept(self):
        with textures.known_files():
            path = self.folder / 'body.<UDIM>.png'
            textures.source_tiles(path).clear()
            textures.tile_facts(path).clear()
            self.assertEqual((len(textures.source_tiles(path)), len(textures.tile_facts(path))), (2, 2))

    def test_the_reading_of_an_edit_and_the_whole_one(self):
        source = (KIT / 'host.py').read_text(encoding='utf-8')
        self.assertIn('with held_tree(), held_channels(), mesh_reader.threads(), known_files(reuse_geometry is not None):', source)
        step = source[source.index('def material_step(kept, cached, edited):'):]
        self.assertIn('with held_tree(), held_channels(), known_files():', step[:step.index('\ndef ')])


class Watched(unittest.TestCase):
    """What an edit's reading did not ask for, the thread watching the files finds (panel._assets_signed)."""

    def setUp(self):
        Textures.setUp(self)
        self.names = [str(self.folder / name) for name in ('paint.png', 'body.<UDIM>.png')]
        for name in self.names:
            textures.tile_facts(name)

    def found(self):
        with mock.patch.object(assets, 'paths', lambda scene: self.names):
            return assets.signature({})

    def test_the_files_it_was_read_with(self):
        self.assertFalse(assets.changed(textures.facts(), self.found()))
        self.assertFalse(assets.changed({}, self.found()), 'nothing to compare with')

    def test_a_file_that_is_another_now(self):
        for name in ('paint.png', 'body.1002.png'):
            read = textures.facts()
            (self.folder / name).write_bytes(b'saved anew' * 7)
            self.assertTrue(assets.changed(read, self.found()))
            with textures.known_files():
                self.assertEqual([textures.tile_facts(n) for n in self.names], [read[str(textures.asset_path(n))] for n in self.names], 'an edit keeps to them')
            with textures.known_files(False):
                for held in self.names:
                    textures.tile_facts(held)
            self.assertFalse(assets.changed(textures.facts(), self.found()), 'read whole: not again')

    def test_a_tile_more_or_a_file_gone(self):
        read = textures.facts()
        (self.folder / 'body.1003.png').write_bytes(b'x')
        self.assertTrue(assets.changed(read, self.found()))
        (self.folder / 'body.1003.png').unlink()
        self.assertFalse(assets.changed(read, self.found()))
        (self.folder / 'paint.png').unlink()
        self.assertTrue(assets.changed(read, self.found()))

    def test_a_whole_reading_forgets_what_it_does_not_name(self):
        # A file of an image layer taken away, its clip still in the scene, and saved anew: held on to, it would have the scene
        # read whole again and again.
        with textures.known_files(False):
            textures.tile_facts(self.names[1])
        self.assertEqual(list(textures.facts()), [str(textures.asset_path(self.names[1]))])

    def test_said_as_a_look_that_finds_a_change(self):
        source = (KIT / 'panel.py').read_text(encoding='utf-8')
        start = source.index('    def _assets_signed(self,scene,baseline):')
        space = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel_part', 'ASSETS_AFTER': 0.02}
        exec('class Panel:\n' + source[start:source.index('\n    def ', start + 10)], space)
        panel, scene = space['Panel'](), {'materials': {}}
        panel._asset_scene = scene

        def looked(baseline, wanted):
            import time
            with mock.patch.object(assets, 'paths', lambda scene: self.names):
                panel._assets_signed(scene, baseline)
                end = time.time() + 10
                while time.time() < end and (len(panel._asset_results) < wanted or panel.__dict__.get('_asset_busy')):
                    time.sleep(0.005)
                time.sleep(0.05)
            results = panel._asset_results[:]
            panel._asset_results[:] = []
            return [(found_scene is scene, of_reading, found is None) for found_scene, of_reading, found in results]
        self.assertEqual(looked(True, 1), [(True, True, False)])
        self.assertEqual(looked(False, 1), [(True, False, False)])
        (self.folder / 'paint.png').write_bytes(b'saved anew' * 9)
        self.assertEqual(looked(True, 2), [(True, True, False), (True, False, True)])
        # Which files a scene names is asked once: a walk through all of it, every second while realtime rested.
        with textures.known_files(False):
            for held in self.names:
                textures.tile_facts(held)
        with mock.patch.object(assets, 'paths', side_effect=lambda scene: self.names) as walked:
            panel._assets_signed(scene, True)
            while not panel._asset_results:
                __import__('time').sleep(0.005)
            panel._asset_signature = panel._asset_results.pop()[2]
            panel._assets_signed(scene, False)
            while not panel._asset_results:
                __import__('time').sleep(0.005)
            self.assertEqual((panel._asset_results.pop()[2], walked.call_count), (panel._asset_signature, 1))
        # After the scene has gone to the renderer, and not of one read again since.
        self.assertLess(0.3, float(source[source.index('\nASSETS_AFTER=') + 14:].split('\n')[0]))
        with mock.patch.object(assets, 'paths', lambda scene: self.names):
            panel._assets_signed(scene, True)
            panel._asset_scene = {}
            __import__('time').sleep(0.15)
        self.assertEqual(panel._asset_results, [])
        # The live tick takes the first for how the files stand and the second for a change (_assets_found; tests/test_rt_on_keeps_reading.py).
        self.assertIn('asset_changed=self._assets_found()', source[source.index('    def _live_tick(self):'):])
        found = source[source.index('    def _assets_found(self):'):source.index('    def _files_stand(self):')]
        self.assertIn('if baseline:self._asset_signature=found\n', found)
        self.assertIn('elif self._asset_signature is not None and found!=self._asset_signature:other=True', found)


class Told(unittest.TestCase):
    """native.told: what the renderer can do, asked at every pass of a render, each step of a drag among them."""

    def test_asked_once(self):
        from moonray_modo import native
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(str(folder), ignore_errors=True))
        (folder / 'modo-session.json').write_text('{"bump_step": true, "pixel_filters": true}', encoding='utf-8')
        (folder / 'VintageFilter.so').write_bytes(b'x')
        said = {'_crypto_categories': False, '_bump_step': True, '_pixel_filters': True, '_display_filter_classes': ['VintageFilter']}
        first = native.told({}, folder)
        self.assertEqual(first, said)
        first['_display_filter_classes'].clear()
        paired = native.pairs_instance_motion(folder)
        with Looks() as looks:
            for _ in range(5):
                self.assertEqual(native.told({}, folder), said)
                self.assertIs(native.pairs_instance_motion(folder), paired)
        self.assertEqual(looks.count, 0)
        # Another by now: found within seconds, on the thread.
        (folder / 'modo-session.json').write_text('{}', encoding='utf-8')
        with mock.patch.object(native, 'RECENT_SECONDS', 0.0):
            self.assertEqual(native.told({}, folder), said)
        self.assertTrue(disk_work.settled())
        self.assertEqual(native.told({}, folder)['_bump_step'], False)


class Session(unittest.TestCase):
    """persistent: the small files the session reads, and the scenes it has read."""

    def setUp(self):
        from test_bucket_settings import persistent_session
        self.found = persistent_session().__init__.__globals__
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(str(self.folder), ignore_errors=True))

    def test_a_small_file_is_written_once_and_again_in_a_folder_emptied(self):
        write, target = self.found['_write_small'], self.folder / 'draft.txt'
        write(self.folder, 'draft.txt', 'on live')
        self.assertEqual(target.read_text(), 'on live')
        with Looks() as looks:
            write(self.folder, 'draft.txt', 'on live')
        self.assertEqual(looks.count, 0)
        target.unlink()
        self.found['_none_written'](self.folder)
        write(self.folder, 'draft.txt', 'on live')
        self.assertEqual(target.read_text(), 'on live')
        write(self.folder, 'draft.txt', 'off vanilla')
        self.assertEqual(target.read_text(), 'off vanilla')

    def test_a_session_begun_is_told_the_choices(self):
        """Its folder is emptied as it starts, after they had been written there: the first frame was drawn in Rhea's default
        style whatever was chosen."""
        say = self.found['say_choices']
        say(None, True)     # no folder yet
        with mock.patch.object(self.found['native'], 'xpu2_rhea_outlines', lambda: False), \
                mock.patch.object(self.found['native'], 'xpu2_rhea_style', lambda: 'hybrid'):
            say(self.folder, True)
            for path in list(self.folder.iterdir()):
                path.unlink()
            self.found['_none_written'](self.folder)
            say(self.folder, True)
            self.assertEqual({path.name: path.read_text() for path in self.folder.iterdir()}, {'important.txt': '1', 'draft.txt': 'off hybrid'})
            with Looks() as looks:
                say(self.folder, True)
            self.assertEqual(looks.count, 0)

    def test_only_scenes_of_requests_before_go(self):
        for name in ('7.full.rdla', '8.delta.rdla', '9.full.rdla', '10.full.rdla', 'notes.rdla', '7.full.rdlb'):
            (self.folder / name).write_bytes(b'x')
        self.found['_clear_scenes'](self.folder, 9)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ['10.full.rdla', '7.full.rdlb', '9.full.rdla', 'notes.rdla'])


if __name__ == '__main__':
    unittest.main()
