# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the preview no longer does on Modo's own thread (2026-12-26, found while the film was tried with RT on): a folder made
and deleted on the disk for every picture that stays in memory (buffer_cache), and the whole scene read again for an exposure
changed (changes.nothing_to_render); and what the window says renders where Rhea has no view (a dwVintageCamera's glass)."""
import os
import shutil
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_filter_over_denoised import QT, functions  # noqa: E402
from test_hide_commands import stubs  # noqa: E402


class Folders(unittest.TestCase):
    NAMES = ('publish_memory', 'publish', 'keep', 'forget', '_held_bytes', '_on_disk', '_prune', '_remove')

    def cache(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cache = SimpleNamespace(closed=False, ready_shown=False, worker=None, held_memory=None, process=QT.QProcess(), root=Path(folder.name) / 'pictures',
                                key='beauty', serial=0, job=None, progressive_scene=None, progressive=None, progressive_frames={}, frame=None, displayed=None,
                                folders=set(), converted=False, making=lambda key: False, _request=lambda: None, takes=SimpleNamespace(folders=lambda: set()),
                                compositor=SimpleNamespace(again=lambda: None, end=lambda: None), films=SimpleNamespace(again=lambda: None))
        cache.root.mkdir()
        self.source = Path(folder.name) / 'beauty.exr'
        self.source.write_bytes(b'x' * 32)
        # Deleted on a thread, which here has done it as it is begun.
        self.threads = []

        def thread(target, name, daemon):
            self.threads.append(daemon)
            return SimpleNamespace(start=target, join=lambda wait: None)
        for name, function in functions('buffer_cache.py', *self.NAMES, uuid=uuid, shutil=shutil, os=os, Path=Path, QtCore=QT, threading=SimpleNamespace(Thread=thread)).items():
            if name in self.NAMES:
                setattr(cache, name, types.MethodType(function, cache))
        return cache

    def there(self, cache):
        return sorted(path.name for path in cache.root.iterdir())

    def test_a_picture_in_memory_has_none_on_the_disk(self):
        cache = self.cache()
        with mock.patch.object(Path, 'mkdir', side_effect=AssertionError('the disk')), mock.patch.object(Path, 'iterdir', side_effect=AssertionError('the disk')), \
                mock.patch.object(Path, 'glob', side_effect=AssertionError('the disk')):
            for _ in range(3):
                cache.publish_memory('beauty', 2, 1, b'x' * 24, 'runtime', {}, 'XPU2')
        self.assertEqual(self.there(cache), [])
        # One that a file must go into after all (the display converter's) has it then, and it goes with the picture.
        folder = cache.progressive['folder']
        self.assertEqual(cache._on_disk(folder), folder)
        cache._on_disk(folder)
        self.assertEqual(self.there(cache), [folder.name])
        cache._prune()
        self.assertEqual(self.there(cache), [folder.name], 'as long as the picture is held')
        cache.publish_memory('beauty', 2, 1, b'x' * 24, 'runtime', {}, 'XPU2')
        self.assertEqual((self.there(cache), cache.folders), ([], set()))

    def test_a_renders_files_have_one_until_the_next(self):
        cache = self.cache()
        for _ in range(2):
            cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
            self.assertEqual(self.there(cache), [cache.frame['folder'].name])
        self.assertTrue(cache.keep({'beauty': [(2, 1, b'x' * 24)]}, 'runtime', {}, 'XPU2'))
        self.assertEqual(self.there(cache), [cache.frame['folder'].name])
        self.assertTrue(cache.frame['files']['beauty'].is_file())
        cache.forget()
        self.assertEqual(self.there(cache), [])
        self.assertEqual(self.threads, [True] * 3, 'beside Modo, once for each')

    def test_a_takes_pictures_stay_until_it_goes(self):
        cache = self.cache()
        held = set()
        cache.takes = SimpleNamespace(folders=lambda: held)
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
        first = cache.frame['folder']
        held.add(first)
        for _ in range(2):
            cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
        self.assertEqual(self.there(cache), sorted([first.name, cache.frame['folder'].name]))
        held.clear()
        cache._prune()
        self.assertEqual(self.there(cache), [cache.frame['folder'].name])

    def test_the_readings_of_a_render_go_with_its_pictures(self):
        cache = self.cache()
        readings = self.source.with_name('render.readings.exr')
        readings.write_bytes(b'r' * 40)
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2', partial=True, readings={'file': str(readings), 'how': 'beside'})
        self.assertNotIn('readings', cache.progressive, 'a picture on its way has none yet')
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2', readings={'file': str(readings), 'how': 'beside'})
        kept = cache.frame['readings']
        self.assertEqual((kept['how'], kept['file'].parent, kept['file'].read_bytes()), ('beside', cache.frame['folder'], b'r' * 40))
        # The renderer lets go of its own; with no second name for a file to be had, it is copied.
        readings.unlink()
        self.assertTrue(kept['file'].is_file())
        readings.write_bytes(b's' * 40)
        with mock.patch.object(os, 'link', side_effect=OSError('another drive')):
            cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2', readings={'file': str(readings), 'how': 'resumable'})
        self.assertEqual(cache.frame['readings']['file'].read_bytes(), b's' * 40)
        readings.unlink()
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2', readings={'file': str(readings), 'how': 'beside'})
        self.assertNotIn('readings', cache.frame, 'none were written: the picture is shown all the same')
        # What XPU2 made of them itself goes before the file with them, which it leaves out; MoonRay in its place writes that alone.
        made = self.source.with_name('render.readings.dots')
        asked = {'file': str(readings), 'how': 'beside', 'dots': (str(made), 2)}
        for there, name, dots in (((made,), 'readings.dots', 2), ((made, readings), 'readings.dots', 2), ((readings,), 'readings.exr', None)):
            for path in there:
                path.write_bytes(path.name.encode())
            cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2', readings=asked)
            kept = cache.frame['readings']
            self.assertEqual((kept['file'].name, kept['dots'], kept['file'].read_bytes()), (name, dots, there[0].name.encode()))
            for path in there:
                path.unlink()

    def test_one_that_cannot_go_yet_goes_later(self):
        cache = self.cache()
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
        first = cache.frame['folder']
        with mock.patch.object(shutil, 'rmtree', side_effect=PermissionError('in use')):
            cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
        self.assertEqual(len(self.there(cache)), 2)
        cache._prune()
        self.assertEqual(self.there(cache), [cache.frame['folder'].name])
        # One gone by itself (the temporary folder cleaned) is not looked for again.
        gone = cache.frame['folder']
        shutil.rmtree(gone)
        cache.forget()
        self.assertEqual((cache.folders, first.exists()), (set(), False))

    def test_the_converters_views_are_bounded_where_it_wrote_any(self):
        cache = self.cache()
        cache.publish({'beauty': self.source}, 'runtime', {}, 'XPU2')
        for number in range(30):
            (cache.frame['folder'] / ('%d.png' % number)).write_bytes(b'x')
        views = lambda: len(list(cache.frame['folder'].glob('*.png')))
        cache._prune()
        self.assertEqual(views(), 30, 'none written since: not counted')
        cache.converted = True
        cache._prune()
        self.assertEqual((views(), cache.converted), (24, False))
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/buffer_cache.py').read_text(encoding='utf-8')
        self.assertLess(source.index("self._on_disk(frame['folder']);self.converted=frame['converted']=True"), source.index("args=conversion(kind,frame['files'][key],destination,display)"))


class Exposure(unittest.TestCase):
    def setUp(self):
        import importlib
        import moonray_modo
        held = {name: sys.modules.get(name) for name in ('lx', 'lxifc', 'moonray_modo.changes')}
        for name, module in stubs().items():
            sys.modules.setdefault(name, module)
        for kind in ('SceneItemListener', 'CmdSysListener'):
            if not hasattr(sys.modules['lxifc'], kind):
                setattr(sys.modules['lxifc'], kind, type(kind, (), {}))
        sys.modules.pop('moonray_modo.changes', None)
        self.changes = importlib.import_module('moonray_modo.changes')

        def back():
            # (The package keeps the module it was imported as, beside sys.modules.)
            if held['moonray_modo.changes'] is None:
                del moonray_modo.changes
            else:
                moonray_modo.changes = held['moonray_modo.changes']
            for name, module in held.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.addCleanup(back)

    def listeners(self, *full):
        held = [type('Listener', (), {'full': value, 'items': {'mesh'} if value else set(), 'channel_items': set(), '_told': value})() for value in full]
        for listener in held:
            self.changes._LIVE.add(listener)
        return held

    def test_what_was_noted_before_is_put_back(self):
        held = self.listeners(False, True)
        with self.changes.nothing_to_render():
            for listener in held:
                self.assertTrue(listener._told, 'the edit is not said (_hear)')
                listener.full = True
                listener.items.add('polyRender')
                listener.channel_items.add('polyRender')
        self.assertEqual([(listener.full, listener.items, listener.channel_items, listener._told) for listener in held],
                         [(False, set(), set(), False), (True, {'mesh'}, set(), True)])
        with self.assertRaises(RuntimeError):
            with self.changes.nothing_to_render():
                held[0].full = True
                raise RuntimeError('refused')
        self.assertFalse(held[0].full)

    def test_the_exposure_alone_is_written_so(self):
        import contextlib
        held, = self.listeners(False)
        written = []

        def wrote(command):
            # As Modo tells of the Render item's tag, and of its channel (render_channels), while the command runs.
            written.append(command)
            held.full = True
            held.items.add('polyRender')
        store = functions('panel_tools.py', '_store', contextlib=contextlib, lx=SimpleNamespace(eval=wrote),
                          properties=SimpleNamespace(scene_settings=lambda: {'samples': 4}, encode=lambda values: ','.join(sorted(values))))['_store']
        window = SimpleNamespace(status=SimpleNamespace(setText=lambda text: self.fail(text)))
        self.assertTrue(store(window, display={'exposure': 1.0}))
        self.assertEqual((written, held.full, held.items), (['moonray.sceneSettings display,samples'], False, set()))
        # The compositor's graph too (the user, 2026-12-26: "seems like it's an unnecessary scene read by Modo").
        for more in ({'compositor': {'nodes': {}}}, {'compositor': {}, 'display': {'exposure': 0.5}}):
            self.assertTrue(store(window, **more))
            self.assertEqual((held.full, held.items), (False, set()), more)
        # Anything else of the scene's settings may be rendered, and is looked at.
        for more in ({'display': {}, 'region_enabled': True}, {'denoising': {}}, {'custom_aovs': []}):
            held.full = False
            store(window, **more)
            self.assertTrue(held.full, more)


class Undone(Exposure):
    """What Modo itself changes, by its undo or in the Render item's form: told of like any edit, with nothing said before."""

    def setUp(self):
        super().setUp()
        import json

        class Item:
            """The Render item, and the scene it is in."""
            names = ['mr_exposure', 'mr_samples', 'mr_display_view', 'mr_region_enabled']

            def __init__(self, scene=100, **record): self.scene, self.record = scene, record
            def Type(self): return 7
            def Ident(self): return 'polyRender004'
            def Context(self): return self
            def __peekobj__(self): return self.scene
            def ChannelName(self, index): return self.names[index]
            def Get(self, tag): return json.dumps(self.record)
        self.item = Item(samples=4, display={'exposure': 0.0}, compositor={})
        self.kind = Item
        lx = self.changes.lx
        utils = types.ModuleType('lxu')
        utils.utils = SimpleNamespace(lxID4=lambda text: text)
        modo = types.ModuleType('modo')
        modo.Scene = lambda: SimpleNamespace(renderItem=self.item)
        scenes = SimpleNamespace(ItemTypeName=lambda kind: 'polyRender', ItemTypeLookup=lambda name: {'polyRender': 7}.get(name, 1))
        for patch in (mock.patch.dict(sys.modules, {'lxu': utils, 'modo': modo}),
                      mock.patch.object(lx, 'object', SimpleNamespace(Item=lambda item: item, StringTag=lambda item: item), create=True),
                      mock.patch.object(lx, 'service', SimpleNamespace(Scene=lambda: scenes), create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        held = self.held = self.changes.Changes.__new__(self.changes.Changes)
        held.full, held.items, held.channel_items, held.consumed_channels, held.registered = False, set(), set(), set(), True

    def test_a_graph_or_an_exposure_undone_reads_nothing_again(self):
        self.held.consume()         # the window's look, before anything is told of
        for change in ({'compositor': {'nodes': {'a': 1}}}, {'display': {'exposure': 2.0}}, {'compositor': {}, 'display': {'exposure': 0.0}}):
            self.item.record.update(change)
            self.held.tagged(self.item)
            self.assertEqual(self.held.consume(), (False, set()), change)

    def test_anything_else_of_the_record_is_looked_at(self):
        self.held.consume()
        self.item.record.update(surface=2, compositor={'nodes': {}})
        self.held.tagged(self.item)
        self.assertTrue(self.held.consume()[0])
        self.held.tagged(self.item)
        self.assertEqual(self.held.consume(), (False, set()), 'told of once more, the same')
        # Of the render alone: an edit of the Render item, which nothing of the scene is read again for (incremental.classify).
        self.item.record.update(samples=8)
        self.held.tagged(self.item)
        self.assertEqual(self.held.consume(), (False, {'polyRender004'}))
        # Another scene's record, though its item has the same name, is another record.
        other = self.kind(scene=200, samples=8)
        self.held.tagged(other)
        self.assertTrue(self.held.consume()[0])
        # One that cannot be read may say anything.
        other.Get = lambda tag: 1 / 0 if False else 'not a record'
        for _ in range(2):
            self.held.tagged(other)
            self.assertTrue(self.held.consume()[0])

    def test_the_exposure_changed_in_the_form_reads_nothing_again(self):
        self.held.consume()
        self.held.sil_ChannelValue(0, self.item, 0)
        self.assertEqual(self.held.consume(), (False, set()))
        self.held.sil_ChannelValue(0, self.item, 1)
        self.assertEqual(self.held.consume(), (False, {'polyRender004'}))
        from moonray_modo import render_channels
        self.assertIn('mr_exposure', [render_channels.channel(entry) for entry in render_channels.entries() if entry['path'][0] == 'display'])

    def test_a_light_s_or_a_film_s_own_exposure_is_an_edit(self):
        """Of the same name as the pictures' (every MoonRay light has one): held back too, it changed nothing in the preview."""
        from moonray_modo import entities, render_channels
        shown = {render_channels.channel(entry) for entry in render_channels.entries() if entry['path'][0] == 'display'}
        named = [name for name in entities.classes() if shown & {channel for _, channel, *_ in entities.channels(name)}]
        for name in ('RectLight', 'SphereLight', 'EnvLight', 'VintageFilter'):
            self.assertIn(name, named)
        self.held.consume()
        light = self.kind()
        light.Type, light.Ident = lambda: 8, lambda: 'moonray.RectLight001'
        self.held.sil_ChannelValue(0, light, 0)
        self.assertEqual(self.held.consume(), (False, {'moonray.RectLight001'}))
        self.assertEqual(self.held.consumed_channels, {'moonray.RectLight001'})


class Said(unittest.TestCase):
    def test_in_realtime_rhea_says_what_it_does_itself(self):
        """Through a dwVintageCamera's lens too, which it draws a view through (rhea/lens_view.h): nothing is asked of the camera."""
        words = functions('panel.py', '_sampling_words')['_sampling_words']
        window = SimpleNamespace(_following=True, renderer=SimpleNamespace(backend_status='XPU2 active (a card)'), _settings_values=lambda: {})
        native = types.ModuleType('moonray_modo.native')
        native.xpu2_rt_engine, native.says_rhea = lambda: 'rhea', lambda said: said.startswith('Rhea')
        sampling = types.ModuleType('moonray_modo.xpu2_sampling')
        sampling.active, sampling.words = lambda: True, lambda values, realtime: 'its sampling'
        import moonray_modo
        with mock.patch.dict(sys.modules, {'moonray_modo.native': native, 'moonray_modo.xpu2_sampling': sampling}), \
                mock.patch.object(moonray_modo, 'native', native, create=True), mock.patch.object(moonray_modo, 'xpu2_sampling', sampling, create=True):
            for following, said in ((True, 'Rhea'), (False, 'its sampling')):
                window._following = following
                self.assertEqual(words(window, 'moonray', {}, pixel_samples=16), said, following)
        for module in ('panel.py', 'render.py', 'takes_view.py'):
            text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo' / module).read_text(encoding='utf-8')
            self.assertNotIn('_through_glass', text)
            self.assertNotIn('traced_vintage', text)


class Steps(unittest.TestCase):
    """A drag that XPU2 draws itself (xpu2_session.cc): a step's first picture goes out before the next is taken up."""

    def test_the_command_waiting_is_looked_at_and_left(self):
        memory = (ROOT / 'native-port/modo_scene_memory.h').read_text(encoding='utf-8')
        peek = memory[memory.index(' bool step() const{'):memory.index(' std::string receive(){')]
        self.assertIn('"drag\\n",5)', peek)
        self.assertNotIn('ResetEvent', peek)
        self.assertNotIn('SetEvent', peek)
        self.assertEqual(peek.count('ReleaseMutex(lock)'), 1)

    def test_only_steps_wait_for_one_another(self):
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('const bool own = !rheaNow && scene.plan->realtime, ownStep = own && rheaDragStep;', session)
        at = session.index('if (ownStep && command.enabled()')
        rule = session[at:at + 700]
        self.assertIn('if (!waiting()) return false;', rule)
        self.assertIn('!command.step()', rule)
        self.assertLess(session.index('watch.stop = [&] { return pullHeard() || waiting(); };'), at)


if __name__ == '__main__':
    unittest.main()
