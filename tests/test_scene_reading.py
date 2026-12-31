# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The scene's whole reading kept by the Scene cache for the next cold start (scene_reading): none kept or taken where
Modo cannot say the scene is unchanged; a kept one taken back as it was read; and refused where a file it names has
changed since."""
import pathlib
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cache_folder, native, scene_reading  # noqa: E402


def stand_in_settings(stored):
    """The preview's settings answered from stored ({name: value}), and nothing of the real ones kept or left behind."""
    import contextlib
    import types

    class Settings:
        def __init__(self, *_):
            pass

        def value(self, key, default=None):
            return stored.get(key, default)

    @contextlib.contextmanager
    def held():
        native.settings_forget()
        with patch.dict(sys.modules, {'PySide2': types.SimpleNamespace(QtCore=types.SimpleNamespace(QSettings=Settings))}):
            try:
                yield
            finally:
                native.settings_forget()
    return held()


class SceneReading(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        cache_folder.forget()
        cache_folder._HELD.update(root=pathlib.Path(self.folder.name), scene=True)

    def tearDown(self):
        cache_folder.forget()
        self.folder.cleanup()

    def test_no_key_where_modo_cannot_be_asked(self):
        self.assertIsNone(scene_reading.key(True))

    def keep_and_wait(self, held_key, scene):
        scene_reading.keep(held_key, scene_reading.freeze(scene), scene)
        self.wait()

    def wait(self):
        for _ in range(200):
            if list((pathlib.Path(self.folder.name) / 'Scenes').glob('*.bin')):
                return
            time.sleep(0.01)

    def test_whether_it_still_stands(self):
        # Asked of a reading that is still in memory (panel._reading_as_saved): the same as taking it back from the disk would look at.
        picture = pathlib.Path(self.folder.name) / 'paint.png'
        picture.write_bytes(b'paint')
        scene, stored = {'materials': {'paint': {'textures': {'diffCol': str(picture)}}}}, {}
        with stand_in_settings(stored):
            scene_reading.keep(('scene', 1, 'x'), scene_reading.freeze(scene), scene, {'working_space': native.setting_stored('working_space')})
            self.assertTrue(scene_reading.stands(('scene', 1, 'x')))
            self.assertFalse(scene_reading.stands(('scene', 1, 'y')))
            self.assertFalse(scene_reading.stands(None))
            self.wait()
            scene_reading._LAST[:] = None, None, {}
            self.assertEqual(scene_reading.load(('scene', 1, 'x')), scene)
            self.assertTrue(scene_reading.stands(('scene', 1, 'x')))
        with stand_in_settings({'working_space': 'other'}):
            self.assertFalse(scene_reading.stands(('scene', 1, 'x')))
        with stand_in_settings(stored):
            picture.write_bytes(b'painted anew')
            self.assertFalse(scene_reading.stands(('scene', 1, 'x')))
            picture.unlink()
            self.assertFalse(scene_reading.stands(('scene', 1, 'x')))

    def test_a_kept_reading_comes_back_while_its_files_stand(self):
        scene = {'meshes': [{'name': 'car', 'vertices': [[0, 0, 0]]}], 'camera': {'focal_mm': 50}}
        with patch.object(scene_reading, 'files', return_value=[('a.png', [(0, 10, 1)])]):
            self.keep_and_wait(('scene', 1, 'x'), scene)
            self.assertEqual(scene_reading.load(('scene', 1, 'x')), scene)
            self.assertIsNone(scene_reading.load(('scene', 1, 'y')))

    def test_its_rows_can_be_hashed(self):
        # Modo's rows in a reading taken from the cache are hashed as they are when read from Modo: the hook that knows
        # them is loaded with the reading ("unmarshallable object" in a cold start that took one).
        # A fresh interpreter, where nothing has loaded evaluated yet, as at a cold start.
        import subprocess
        code = '''
import sys, pathlib, tempfile
sys.path.insert(0, %r)
from array import array
from moonray_modo import cache_folder, runs, scene_reading
from moonray_modo.rows import Rows
cache_folder._HELD.update(root=pathlib.Path(tempfile.mkdtemp()), scene=True)
scene_reading.files = lambda scene: []
rows = Rows(array('f', [0.0, 1.0, 2.0]), 3, 'row:test')
cache_folder.keep('Scenes', ('k',), (runs.freeze({'meshes': [{'vertices': rows}]}), [], {}))
held = scene_reading.load(('k',))
from moonray_modo.scene_digest import content
print(content(held['meshes'][0]['vertices']))
''' % str(ROOT / 'kit/MoonRayForModo/python')
        done = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])

    def test_refused_where_a_file_it_names_changed(self):
        scene = {'meshes': []}
        with patch.object(scene_reading, 'files', return_value=[('a.png', [(0, 10, 1)])]):
            self.keep_and_wait(('scene', 1, 'x'), scene)
        with patch.object(scene_reading, 'files', return_value=[('a.png', [(0, 11, 2)])]):
            self.assertIsNone(scene_reading.load(('scene', 1, 'x')))

    def test_refused_where_a_preference_it_asked_for_answers_otherwise(self):
        # The environment's lighting is one of the preview's preferences, no channel of the scene: a reading made with one
        # came back with another chosen (0.6.4.1).
        stored = {'environment_lighting': 'importance', 'panel_width': '640'}
        scene = {'meshes': [], 'environment': {'lighting': 'importance'}}

        def make():
            native.settings_value('environment_lighting', 'uniform')
            native.settings_value('working_space', 'acescg')  # never stored: its default holds
            return scene
        with stand_in_settings(stored), patch.object(scene_reading, 'files', return_value=[]):
            native.settings_value('panel_width', 0)  # asked, but not for the reading
            self.assertIs(scene_reading.read(('scene', 1, 'x'), make), scene)
            self.wait()
            self.assertEqual(scene_reading.load(('scene', 1, 'x')), scene)
            for name, value, again in (('panel_width', '800', True), ('environment_lighting', 'uniform', False), ('environment_lighting', 'importance', True),
                                       ('working_space', 'srgb', False)):
                stored[name] = value
                native.settings_forget()
                self.assertEqual(scene_reading.load(('scene', 1, 'x')), scene if again else None, (name, value))

    def test_what_another_thread_asks_is_not_the_readings(self):
        import threading
        with stand_in_settings({'a': '1', 'b': '2', 'c': '3'}):
            with native.settings_asked() as asked:
                native.settings_value('a')
                other = threading.Thread(target=native.settings_value, args=('b',))
                other.start()
                other.join()
                with native.settings_asked() as inner:
                    native.settings_value('c')
            native.settings_value('b')
        self.assertEqual((asked, inner), ({'a': '1', 'c': '3'}, {'c': '3'}))
        self.assertIsNone(native._SETTINGS_ASKED.get())

    def test_what_a_program_is_started_with_is_not_the_readings(self):
        # The kit's installation and its housekeeping (a Preferences being made), and MoonRay's switches as a tool is started
        # with them: a kit installed again, or a switch of the renderer's, leaves what was read as it is.
        with stand_in_settings({'environment_lighting': 'modo'}):
            with native.settings_asked() as asked:
                with native.settings_unasked():
                    native.settings_value('toon_terminator')
                native.settings_value('environment_lighting')
        self.assertEqual(asked, {'environment_lighting': 'modo'})
        self.assertTrue(hasattr(native.environment, '__wrapped__'))
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/preferences.py').read_text(encoding='utf-8')
        self.assertRegex(source, r'class Preferences:\n    @native\.settings_unasked\(\).*\n    def __init__\(self\):')

    def test_a_reading_kept_nowhere_is_made_as_it_is(self):
        self.assertEqual(scene_reading.read(None, lambda: {'meshes': []}), {'meshes': []})
        self.assertFalse((pathlib.Path(self.folder.name) / 'Scenes').exists())


def scene_key(path='c:/scenes/car.lxo', digest='d1', moment=0.0, version=(1690, 1), code='code', adapter='1:2', rule='', camera='camera1'):
    return ('scene', scene_reading.FORM, path, digest, moment, True, version, code, adapter, rule, 'shown', camera)


def meshes_key(path='c:/scenes/car.lxo', settings='s1', code='code'):
    from moonray_modo import geometry_cache
    return ('geometry', geometry_cache.FORM, path, False, (1690, 1), '1:2', code, settings, ('moment', 0.0))


class Newest(unittest.TestCase):
    """Only the newest version of each scene stays (the user, 2026-12-31): a car left 1.8 GB for each save of its scene, until 10 GB were full."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        cache_folder.forget()
        cache_folder._HELD.update(root=self.root, scene=True)
        self.addCleanup(cache_folder.forget)
        scene_reading._LOOKED_OVER.clear()
        self.addCleanup(scene_reading._LOOKED_OVER.clear)
        self.clock = time.time() - 1000

    def keep(self, held_key, kind='Scenes', note=True):
        cache_folder.keep(kind, held_key, ('a reading of', held_key))
        self.clock += 1
        import os
        os.utime(cache_folder._file(kind, held_key), (self.clock, self.clock))      # (each a second after the one before)
        if note:
            scene_reading.noted(kind, held_key)

    def there(self, kind, *keys):
        return [cache_folder._file(kind, held_key).is_file() for held_key in keys]

    def test_a_scene_saved_anew_takes_the_place_of_what_it_was(self):
        other = scene_key(path='c:/scenes/boat.lxo')
        self.keep(other)
        for kind, make in (('Scenes', lambda n: scene_key(digest='d%d' % n)), ('Geometry', lambda n: meshes_key(code='c%d' % n))):
            with self.subTest(kind):
                for number in (1, 2, 3):
                    self.keep(make(number), kind)
                self.assertEqual(self.there(kind, make(1), make(2), make(3)), [False, False, True])
                self.assertEqual(cache_folder.kept(kind, make(3)), ('a reading of', make(3)))
        self.assertEqual(self.there('Scenes', other), [True])
        # So does one that another kit, adapter or Modo reads.
        for changed in ({'code': 'newer'}, {'code': 'newer', 'adapter': '3:4'}, {'code': 'newer', 'adapter': '3:4', 'version': (1710, 9)}):
            before = [path.name for path in (self.root / 'Scenes').glob('*.bin')]
            self.keep(scene_key(digest='d3', **changed))
            self.assertEqual(len(before), len(list((self.root / 'Scenes').glob('*.bin'))))
        self.assertEqual(self.there('Scenes', scene_key(digest='d3', **changed), other), [True, True])

    def test_two_readings_of_one_version_stay_by_when_they_were_used(self):
        # For another engine, or through another camera: switched between, neither is read anew each time.
        one, two, three = scene_key(), scene_key(rule='ipr'), scene_key(camera='camera2')
        self.keep(one)
        self.keep(two)
        self.assertEqual(self.there('Scenes', one, two), [True, True])
        self.assertIsNotNone(cache_folder.kept('Scenes', one))          # (used again: now the latest)
        self.keep(three)
        self.assertEqual(self.there('Scenes', one, two, three), [True, False, True])

    def test_nothing_goes_for_one_that_is_not_there(self):
        self.keep(scene_key())
        with patch.object(cache_folder, 'keep'):
            scene_reading.noted('Scenes', scene_key(digest='d2'))       # (it could not be written: the disk is full)
        self.assertEqual(self.there('Scenes', scene_key()), [True])

    def test_those_kept_before_notes_of_them_were_made_are_known_by_their_own_words(self):
        old, other = scene_key(digest='d0'), scene_key(path='c:/scenes/boat.lxo')
        self.keep(old, note=False)
        self.keep(other, note=False)
        (self.root / 'Scenes' / 'something else.bin').write_bytes(b'not one of these')
        self.keep(scene_key())
        self.assertEqual(self.there('Scenes', old, other, scene_key()), [False, True, True])
        self.assertTrue((self.root / 'Scenes' / 'something else.bin').is_file())

    def test_one_that_is_being_read_goes_the_next_time(self):
        self.keep(scene_key())
        with cache_folder._file('Scenes', scene_key()).open('rb'):
            self.keep(scene_key(digest='d2'))
            held = self.there('Scenes', scene_key(), scene_key(digest='d2'))
        self.assertTrue(held[1])
        self.keep(scene_key(digest='d3'))
        self.assertEqual(self.there('Scenes', scene_key(), scene_key(digest='d2'), scene_key(digest='d3')), [False, False, True])

    def test_the_note_still_says_what_opening_asks_of_it(self):
        self.keep(scene_key())
        self.keep(meshes_key(), 'Geometry')
        with patch.object(scene_reading, '_named', lambda path: path):
            pass
        self.assertEqual(scene_reading.last('c:/scenes/car.lxo', 'd1'), str(cache_folder._file('Scenes', scene_key())))
        self.assertEqual(scene_reading.last('c:/scenes/car.lxo', 'd2'), str(cache_folder._file('Geometry', meshes_key())))


class ReadingCode(unittest.TestCase):
    """A reading is kept by the code that makes it (host.py and what it imports), not the kit's installation: a kit
    installed again, or changed elsewhere, finds what it kept; one whose reading changed reads anew."""

    def digest(self, files):
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            package = pathlib.Path(folder) / 'moonray_modo'
            package.mkdir()
            for name, text in files.items():
                (package / name).write_text(text, encoding='utf-8')
            shutil.copyfile(scene_reading.__file__, package / 'scene_reading.py')
            namespace = {'__file__': str(package / 'scene_reading.py'), '__name__': 'scene_reading_copy'}
            exec(compile((package / 'scene_reading.py').read_text(encoding='utf-8'), str(package / 'scene_reading.py'), 'exec'), namespace)
            return namespace['reading_code']()

    def test_the_same_code_keeps_its_key(self):
        files = {'host.py': 'from .layers import x\n', 'layers.py': 'x = 1\n', 'panel.py': 'p = 1\n'}
        self.assertEqual(self.digest(files), self.digest(dict(files)))

    def test_a_change_outside_reading_keeps_it(self):
        files = {'host.py': 'from .layers import x\n', 'layers.py': 'x = 1\n', 'panel.py': 'p = 1\n'}
        self.assertEqual(self.digest(files), self.digest(dict(files, **{'panel.py': 'p = 2\n'})))

    def test_a_change_to_reading_changes_it(self):
        files = {'host.py': 'from . import layers, rows\n', 'layers.py': 'x = 1\n', 'rows.py': 'r = 1\n', 'panel.py': 'p = 1\n'}
        self.assertNotEqual(self.digest(files), self.digest(dict(files, **{'rows.py': 'r = 2\n'})))


class AdapterMark(unittest.TestCase):
    """A reading is kept by the geometry adapter that made it too (scene_reading.adapter_mark): a reading kept by the
    adapter before 0.5.5.1 was taken by 0.5.5.1's, the kit's code being the same, and showed a Group mask's material on
    every surface."""

    def mark(self, adapter=None, moment=None):
        """adapter_mark of a kit laid out as installed (MoonRayForModo/python/moonray_modo and MoonRayForModo/bin), its
        adapter of these bytes (none where None), modified at moment."""
        import os
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            kit = pathlib.Path(folder) / 'MoonRayForModo'
            package = kit / 'python' / 'moonray_modo'
            package.mkdir(parents=True)
            shutil.copyfile(scene_reading.__file__, package / 'scene_reading.py')
            if adapter is not None:
                (kit / 'bin').mkdir()
                (kit / 'bin' / 'MoonRayGeometry.lx').write_bytes(adapter)
                if moment is not None:
                    os.utime(kit / 'bin' / 'MoonRayGeometry.lx', ns=(moment, moment))
            namespace = {'__file__': str(package / 'scene_reading.py'), '__name__': 'scene_reading_copy'}
            exec(compile((package / 'scene_reading.py').read_text(encoding='utf-8'), str(package / 'scene_reading.py'), 'exec'), namespace)
            return namespace['adapter_mark']()

    def test_the_same_adapter_keeps_its_mark(self):
        self.assertEqual(self.mark(b'adapter', 10 ** 18), self.mark(b'adapter', 10 ** 18))

    def test_another_adapter_has_another_mark(self):
        self.assertNotEqual(self.mark(b'adapter', 10 ** 18), self.mark(b'adapter, rebuilt', 10 ** 18))
        # Built again, the same size: a second later (Windows keeps file times to a tenth of a microsecond).
        self.assertNotEqual(self.mark(b'adapter', 10 ** 18), self.mark(b'adapter', 10 ** 18 + 10 ** 9))

    def test_no_adapter_is_a_mark_of_its_own(self):
        self.assertEqual(self.mark(), '-')
        self.assertNotEqual(self.mark(b'adapter', 10 ** 18), '-')

    def test_a_reading_is_kept_by_its_adapter(self):
        import types
        cache_folder.forget()
        cache_folder._HELD.update(root=pathlib.Path(tempfile.gettempdir()), scene=True)
        self.addCleanup(cache_folder.forget)
        with tempfile.TemporaryDirectory() as folder:
            scene = pathlib.Path(folder) / 'scene.lxo'
            scene.write_bytes(b'a scene')
            answers = {'query sceneservice scene.changed ? current': 0, 'query sceneservice scene.file ? current': str(scene)}
            lx = types.SimpleNamespace(eval1=answers.get, service=types.SimpleNamespace(
                Platform=lambda: types.SimpleNamespace(AppVersion=lambda: 1610, AppBuild=lambda: 9),
                Selection=lambda: types.SimpleNamespace(GetTime=lambda: 0.0)))
            rule, shown, hiding, opened, camera = [(False, None)], ['all'], [False], [False], ['camera006']
            stands = {'lx': lx, 'modo': types.SimpleNamespace(Scene=lambda: 'the open scene'),
                      'moonray_modo.host': types.SimpleNamespace(reading_rule=lambda: rule[0],
                                                                 rendered_camera=lambda scene: camera[0] and types.SimpleNamespace(id=camera[0])),
                      'moonray_modo.geometry_cache': types.SimpleNamespace(shown=lambda: shown[0], may_be_hidden=lambda: hiding[0]),
                      'moonray_modo.scene_watch': types.SimpleNamespace(as_opened=lambda: opened[0])}
            keys = []
            import moonray_modo
            missing = object()
            for name in ('scene_watch',):
                held = moonray_modo.__dict__.get(name, missing)
                self.addCleanup(lambda name=name, held=held: moonray_modo.__dict__.pop(name, None) if held is missing
                                else setattr(moonray_modo, name, held))
                setattr(moonray_modo, name, stands['moonray_modo.' + name])
            with patch.dict(sys.modules, stands):
                for mark in ('one adapter', 'one adapter', 'another'):
                    with patch.object(scene_reading, 'adapter_mark', return_value=mark):
                        keys.append(scene_reading.key(True))
                with patch.object(scene_reading, 'adapter_mark', return_value='one adapter'):
                    # Meshes Modo displaced, or a sea made for one engine: another reading. So is one with a mesh hidden,
                    # which Modo does not count as a change.
                    rule[0] = (True, None)
                    displaced = scene_reading.key(True)
                    rule[0], shown[0] = (False, None), 'all but one'
                    hidden = scene_reading.key(True)
                    shown[0] = 'all'
                    # Something hidden by one of Modo's hide commands, which it does not save: kept under nothing.
                    hiding[0] = True
                    self.assertIsNone(scene_reading.key(True))
                    hiding[0] = False
                    # The preview seen through another camera of the scene, or a scene without one.
                    camera[0] = 'camera031'
                    through_another = scene_reading.key(True)
                    camera[0] = None
                    through_none = scene_reading.key(True)
                    camera[0] = 'camera006'
                    # Changes counted: none, but where the scene stands as it was opened, Modo's own while opening it.
                    answers['query sceneservice scene.changed ? current'] = 2
                    edited = scene_reading.key(True)
                    opened[0] = True
                    as_opened = scene_reading.key(True)
        self.assertIsNotNone(keys[0])
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])
        self.assertNotEqual(keys[0], displaced)
        self.assertNotEqual(keys[0], hidden)
        self.assertEqual(len({keys[0], through_another, through_none}), 3)
        self.assertIsNone(edited)
        self.assertEqual(as_opened, keys[0])


if __name__ == '__main__':
    unittest.main()
