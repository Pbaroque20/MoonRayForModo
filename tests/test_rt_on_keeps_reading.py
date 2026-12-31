# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime switched on again, and the Texture Manager opened, take the reading realtime kept where it still holds, with
only what was edited meanwhile read again, as an edit is followed (the user, 2026-12-15: "in moonlightIPR, why does it
read modo's scene graph several times? it should read it once"; the AC Cobra read whole, 3 s, at each). So does the first
render after RT (the user, 2026-12-31: "yes build it that way"); the one after that reads the scene anew."""
import ast
import contextlib
import sys
import types
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
TOOLS = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py'


def node(path, name):
    text = path.read_text(encoding='utf-8')
    found = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return found, ast.get_source_segment(text, found)


def constant(name):
    text = PANEL.read_text(encoding='utf-8')
    return next(ast.literal_eval(n.value) for n in ast.parse(text).body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) == name)


def methods(*names):
    namespace = {'__package__': 'moonray_modo', 'KEY_ENGINE': constant('KEY_ENGINE')}
    for name in names:
        exec(compile(ast.Module(body=[node(PANEL, name)[0]], type_ignores=[]), str(PANEL), 'exec'), namespace)
    return namespace


KEY_ENGINE = constant('KEY_ENGINE')


class Changes:
    """What Modo told of (changes.Changes.told)."""

    def __init__(self):
        self.registered, self.full, self.items, self.new, self.gone, self.seen, self.tree = True, False, set(), {}, {}, False, set()

    def told(self):
        return self.full or not self.registered, set(self.items) | set(self.new), dict(self.new), dict(self.gone), self.seen, set(self.tree)


class Stand(unittest.TestCase):
    def setUp(self):
        self.classified = []
        self.answer = True
        incremental = types.ModuleType('moonray_modo.incremental')

        def together(scene, items, cache):
            self.classified.append(set(items))
            return self.answer
        incremental.together = together

        def grown(scene, items, cache, new, gone, known=None, seen=False, tree=()):
            self.classified.append((set(items), new, gone, seen, set(tree)))
            return self.answer
        incremental.grown = grown
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        modo = types.ModuleType('modo')
        modo.Scene = lambda: SimpleNamespace(renderItem=SimpleNamespace(id='render'))
        self.kept = {name: sys.modules.get(name) for name in ('moonray_modo', 'moonray_modo.incremental', 'modo')}
        sys.modules.update({'moonray_modo': package, 'moonray_modo.incremental': incremental, 'modo': modo})
        self.space = methods('_read_alike', '_kept_in_step', '_followed_reading', '_scene_now')
        self.space['scene_settings'] = SimpleNamespace(render_alone=lambda now, then: now.get('surface') == (then or {}).get('surface'))
        self.reads = []
        self.files = True
        self.panel = SimpleNamespace(
            _following=True, _geometry_cache={'meshes': []}, _kept_followed=True, _scene_id='render', _read_key='key',
            _reading_key=lambda: 'key', changes=Changes(), _files_stand=lambda: self.files,
            _capture=lambda reuse=False, items=None: self.reads.append((reuse, items)) or {'read': reuse},
            _unchanged_scene=lambda: None, _scene_mark=lambda: 'render')
        for name in ('_read_alike', '_kept_in_step', '_followed_reading', '_scene_now'):
            setattr(self.panel, name, getattr(self, 'bound')(name))

    def bound(self, name):
        return lambda *a: self.space[name](self.panel, *a)

    def tearDown(self):
        for name, module in self.kept.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class FollowedReading(Stand):
    def test_nothing_told_keeps_every_mesh(self):
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        self.assertEqual(self.reads, [(True, None)])

    def test_a_camera_moved_while_off_is_read_alone(self):
        self.panel.changes.items = {'camera'}
        self.answer = 'transforms'
        self.panel._followed_reading()
        self.assertEqual(self.reads, [('transforms', {'camera'})])

    def test_a_drags_items_looked_at_again(self):
        self.panel._drag_moved = {'car'}
        self.answer = 'transforms'
        self.panel._followed_reading()
        self.assertEqual(self.classified, [{'car'}])

    def test_what_was_added_or_taken_away_while_off_is_read_alone(self):
        self.answer = {'dirty_meshes': {'cube'}}
        self.panel.changes.items, self.panel.changes.new, self.panel.changes.gone = {'cube place'}, {'cube': 'mesh'}, {'lamp': 'areaLight'}
        self.assertEqual(self.panel._followed_reading(), {'read': {'dirty_meshes': {'cube'}}})
        self.assertEqual(self.classified, [({'cube', 'cube place'}, {'cube': 'mesh'}, {'lamp': 'areaLight'}, False, set())])
        self.assertEqual(self.reads, [({'dirty_meshes': {'cube'}}, None)])
        self.panel.changes.new, self.panel.changes.gone, self.panel.changes.items, self.answer = {}, {}, set(), False
        self.panel.changes.seen = True
        self.assertIsNone(self.panel._followed_reading())
        self.assertEqual(self.classified[-1], (set(), {}, {}, True, set()))

    def test_what_needs_a_whole_reading_is_read_whole(self):
        self.panel.changes.items = {'mesh'}
        self.answer = False
        self.assertIsNone(self.panel._followed_reading())
        self.assertEqual(self.reads, [])

    def test_not_in_step_reads_whole(self):
        for change in ({'_kept_followed': False, '_following': False}, {'_read_key': None}, {'_geometry_cache': None},
                       {'_read_key': 'other settings, time or engine'}, {'_scene_id': 'another scene'}):
            with self.subTest(change=change):
                saved = {key: getattr(self.panel, key) for key in change}
                for key, value in change.items():
                    setattr(self.panel, key, value)
                self.assertFalse(self.panel._kept_in_step())
                self.assertIsNone(self.panel._followed_reading())
                for key, value in saved.items():
                    setattr(self.panel, key, value)
        self.panel.changes.full = True
        self.assertIsNone(self.panel._followed_reading())
        self.panel.changes.full, self.panel.changes.registered = False, False
        self.assertIsNone(self.panel._followed_reading())
        self.assertEqual(self.reads, [])

    def test_another_engine_takes_the_reading_as_it_is(self):
        """The DeLorean read whole for XPU2, 154 s, and again for MoonLightIPR, 89 s, with nothing edited (the user,
        2026-12-23: "there should only be one scene load")."""
        displaces, asked = [False], []

        @contextlib.contextmanager
        def by_engine(engine):
            asked.append(engine)
            yield
        self.space['host'] = SimpleNamespace(by_engine=by_engine, displaced_by_modo=lambda: displaces[0] and asked[-1] != 'moonlightipr')
        self.panel._read_key = ('settings', 0.0, 'scene', 'moonray', False, 'runtime')
        self.panel._read_settings, self.panel._settings_read = {'surface': 2}, lambda: {'surface': 0}
        now = ['settings', 0.0, 'scene', 'moonlightipr', False, 'runtime']
        self.panel._reading_key, self.panel._engine = lambda: tuple(now), lambda: now[KEY_ENGINE]
        self.panel._geometry_cache = {'_evaluated_data': {'_modo_displaced': False}}
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        # Meshes Modo displaced for XPU2: MoonLightIPR displaces them itself, and reads the scene for that.
        displaces[0] = True
        self.panel._geometry_cache = {'_evaluated_data': {'_modo_displaced': True}}
        self.assertIsNone(self.panel._followed_reading())
        now[KEY_ENGINE] = 'moonray_ls'
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        # A scene not read from Modo's render cache is the same for every engine.
        now[KEY_ENGINE] = 'moonlightipr'
        self.panel._geometry_cache = {'meshes': []}
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        # And anything else that differs is another reading, whatever the engine.
        for place in (0, 1, 2, 4, 5):
            other = list(self.panel._read_key)
            other[place] = 'other'
            with self.subTest(place=place):
                self.panel._reading_key = lambda other=tuple(other): other
                self.assertIsNone(self.panel._followed_reading())

    def test_the_render_s_own_settings_go_into_any_reading(self):
        self.panel._read_key = ('8 samples', 0.0, 'scene', 'moonray', False, 'runtime')
        self.panel._reading_key, self.panel._engine = lambda: ('64 samples',) + self.panel._read_key[1:], lambda: 'moonray'
        self.panel._read_settings, self.panel._settings_read = {'surface': 2, 'samples': 8}, lambda: {'surface': 2, 'samples': 64}
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        self.panel._settings_read = lambda: {'surface': 0, 'samples': 64}
        self.assertIsNone(self.panel._followed_reading())

    def test_the_key_names_the_engine_where_it_is_looked_for(self):
        returned = next(n for n in ast.walk(node(PANEL, '_capture_key')[0]) if isinstance(n, ast.Return)).value
        self.assertEqual(ast.unparse(returned.elts[KEY_ENGINE]), 'self._engine()')

    def test_what_was_told_stays_for_realtime(self):
        self.panel.changes.items = {'light'}
        self.panel._followed_reading()
        self.assertEqual(self.panel.changes.items, {'light'})


class RenderAfterRealtime(Stand):
    """RT switched off and Render pressed: what RT has read, with what was edited since."""

    def setUp(self):
        super().setUp()
        self.panel._following = False

    def test_the_first_goes_on_from_it(self):
        self.assertTrue(self.panel._kept_in_step())
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        self.panel.changes.items, self.answer = {'paint'}, 'materials'
        self.panel._followed_reading()
        self.assertEqual(self.reads, [(True, None), ('materials', {'paint'})])

    def test_the_next_reads_the_scene_anew(self):
        self.panel._kept_followed = False   # (_submit, of the first)
        self.assertFalse(self.panel._kept_in_step())
        self.assertIsNone(self.panel._followed_reading())

    def test_so_does_one_for_which_a_file_is_another_by_now(self):
        self.files = False
        self.assertIsNone(self.panel._followed_reading())
        # Realtime looks at them itself, once a second.
        self.panel._following = True
        self.assertEqual(self.panel._followed_reading(), {'read': True})

        def missing():
            raise OSError('gone')
        self.panel._following, self.panel._files_stand = False, missing
        self.assertIsNone(self.panel._followed_reading())

    def test_and_one_after_anything_only_a_whole_reading_takes_in(self):
        self.panel.changes.full = True
        self.assertIsNone(self.panel._followed_reading())

    def test_realtime_after_a_render_goes_on_from_the_render_s(self):
        self.panel._kept_followed, self.panel._following = False, True
        self.panel.changes.items, self.answer = {'lamp'}, True
        self.assertEqual(self.panel._followed_reading(), {'read': True})
        # But where the render read the scene by itself (at the shutter's ends).
        self.panel._read_key = None
        self.assertIsNone(self.panel._followed_reading())


class Files(unittest.TestCase):
    """Whether the files a scene names stand as they did when it was read (_files_stand)."""

    def setUp(self):
        self.disk = {'paint.png': 1, 'sky.exr': 5}
        package, assets, textures = types.ModuleType('moonray_modo'), types.ModuleType('moonray_modo.assets'), types.ModuleType('moonray_modo.textures')
        package.__path__ = []
        assets.signature = lambda scene, names=None: [(name, [self.disk[name]]) for name in names]
        assets.changed = lambda read, found: any(read[name] != files for name, files in found)
        textures.facts = lambda: {'paint.png': [1]}
        patch = unittest.mock.patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.assets': assets, 'moonray_modo.textures': textures})
        patch.start()
        self.addCleanup(patch.stop)
        self.scene = {}
        self.panel = SimpleNamespace(_asset_scene=self.scene, _asset_signature=[('paint.png', [1]), ('sky.exr', [5])], _asset_results=[])
        space = methods('_assets_found', '_files_stand')
        for name in ('_assets_found', '_files_stand'):
            setattr(self.panel, name, lambda name=name: space[name](self.panel))

    def test_as_they_stood(self):
        self.assertTrue(self.panel._files_stand())
        self.disk['sky.exr'] = 6
        self.assertFalse(self.panel._files_stand())

    def test_by_the_reading_s_own_word_until_they_were_looked_at(self):
        self.panel._asset_signature = None
        self.assertTrue(self.panel._files_stand())
        self.disk['paint.png'] = 2
        self.assertFalse(self.panel._files_stand())

    def test_what_the_thread_found_is_taken_up(self):
        self.panel._asset_signature = None
        self.panel._asset_results = [({}, True, [('of another scene', [1])]), (self.scene, True, [('sky.exr', [5])])]
        self.assertTrue(self.panel._files_stand())
        self.assertEqual(self.panel._asset_signature, [('sky.exr', [5])])
        self.panel._asset_results = [(self.scene, False, None)]     # (found another right after the reading: _assets_signed)
        self.assertFalse(self.panel._files_stand())
        self.panel._asset_results = [(self.scene, False, [('sky.exr', [5])])]
        self.assertTrue(self.panel._files_stand())


class SceneNow(Stand):
    def test_unchanged_reading_first(self):
        self.panel._unchanged_scene = lambda: {'kept': True}
        self.assertEqual(self.panel._scene_now(), {'kept': True})
        self.assertEqual(self.reads, [])

    def test_else_the_edits_alone(self):
        self.assertEqual(self.panel._scene_now(), {'read': True})

    def test_else_whole(self):
        self.panel._read_key = None
        self.assertEqual(self.panel._scene_now(), {'read': False})
        self.assertEqual(self.reads, [(False, None)])


class TextureDemand(unittest.TestCase):
    """On demand textures grown: the picture sent again, not Modo's scene read whole (the AC Cobra's 3 s each time the
    camera came closer: the user, 2026-12-15, "this happens when i rotate the car in a large rotation")."""

    def setUp(self):
        self.held = False
        self.dragging = False
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        interaction = types.ModuleType('moonray_modo.interaction')
        interaction.dragging = lambda: self.dragging
        render = types.ModuleType('moonray_modo.render')
        render.REFINE_KEEP = 2.0
        self.kept = {name: sys.modules.get(name) for name in ('moonray_modo', 'moonray_modo.interaction', 'moonray_modo.render')}
        sys.modules.update({'moonray_modo': package, 'moonray_modo.interaction': interaction, 'moonray_modo.render': render})
        self.space = methods('_texture_demand', '_configure_snapshot')
        self.sent = []
        self.panel = SimpleNamespace(
            disposed=False, _following=True, _engine=lambda: 'moonlightipr', preview_lock=SimpleNamespace(isChecked=lambda: False),
            _output_busy=lambda: False, _kept_capture={'meshes': [1]}, _kept_key='key', _capture_key=lambda: 'key',
            status=SimpleNamespace(setText=lambda text: None),
            renderer=SimpleNamespace(using_moonlightipr=True, moonlightipr_first_held=lambda: self.held),
            changes=SimpleNamespace(registered=True, full=False, items=set(),
                                    invalidate=lambda: self.fail('the scene was marked to be read whole')),
            _submit=lambda scene: self.sent.append((scene, self.panel._detail_kept)), _failed=lambda text: self.fail(text))

    def tearDown(self):
        for name, module in self.kept.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def demand(self):
        self.space['_texture_demand'](self.panel)

    def test_the_picture_on_screen_sent_again_with_its_cut(self):
        self.demand()
        self.assertEqual(self.sent, [({'meshes': [1], '_texture_grown': 1}, True)])
        self.demand()
        self.assertEqual(self.sent[-1][0]['_texture_grown'], 2)

    def test_a_refined_picture_goes_on_refining(self):
        self.demand()
        self.assertGreater(self.panel.renderer.moonlightipr_refine_until, 0)
        self.held = True
        del self.panel.renderer.moonlightipr_refine_until
        self.demand()
        self.assertFalse(hasattr(self.panel.renderer, 'moonlightipr_refine_until'))

    def test_an_edit_or_drag_under_way_carries_it(self):
        self.panel.changes.items = {'camera'}
        self.demand()
        self.panel.changes.items = set()
        self.panel.changes.full = True
        self.demand()
        self.panel.changes.full = False
        self.panel._capture_key = lambda: 'other settings'
        self.demand()
        self.panel._capture_key = lambda: 'key'
        self.dragging = True
        self.demand()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.panel._texture_grown, 4)

    def test_sent_whether_or_not_the_preview_counts_as_blurred(self):
        # MoonLightIPR's preview counts as blurred for its vectors, its reading kept without the shutter's ends.
        self.panel._unchanged_scene = lambda: None
        self.demand()
        self.assertEqual(len(self.sent), 1)

    def test_every_reading_carries_it(self):
        scene_setup = types.ModuleType('moonray_modo.scene_setup')
        scene_setup.configure = lambda scene, values: None
        sys.modules['moonray_modo.scene_setup'] = scene_setup
        try:
            panel = SimpleNamespace(_settings_values=lambda: {}, _set_notices=lambda warnings: None)
            self.assertNotIn('_texture_grown', self.space['_configure_snapshot'](panel, {'warnings': []}))
            panel._texture_grown = 3
            self.assertEqual(self.space['_configure_snapshot'](panel, {'warnings': []})['_texture_grown'], 3)
        finally:
            sys.modules.pop('moonray_modo.scene_setup', None)


class AnotherCameraChosen(unittest.TestCase):
    """The picture's scene shown again as it is, nothing edited since, only while it is seen through the camera the preview now
    looks through. With RT on in XPU2 or MoonRay XPU, another camera chosen in the preview's list showed the old view again
    (0.6.4 to 0.6.4.2; found 2026-12-24)."""
    def setUp(self):
        self.chosen, self.rendered, self.through = '', 'camera006', []
        modo = types.ModuleType('modo')
        modo.Scene = lambda: 'scene'
        before = sys.modules.get('modo')
        sys.modules['modo'] = modo
        self.addCleanup(lambda: sys.modules.__setitem__('modo', before) if before is not None else sys.modules.pop('modo', None))
        space = methods('_unchanged_scene')

        @contextlib.contextmanager
        def through(identity):
            self.through.append(identity)
            yield
        # host.rendered_camera names the camera chosen for the preview (host.through) before the scene's own.
        space['host'] = SimpleNamespace(through=through, rendered_camera=lambda scene: SimpleNamespace(id=self.through[-1] or self.rendered))
        self.scene = {'camera': {'identity': 'camera006'}}
        self.panel = SimpleNamespace(_kept_capture=self.scene, _following=True, changes=SimpleNamespace(registered=True, full=False, items=set()),
                                     _preview_blurred=lambda: False, _capture_key=lambda: 'key', _kept_key='key', _preview_camera=lambda: self.chosen)
        self.unchanged = lambda: space['_unchanged_scene'](self.panel)

    def test_shown_again_through_the_same_camera(self):
        self.assertIs(self.unchanged(), self.scene)
        self.chosen = 'camera006'  # the render camera, by its own name in the list
        self.assertIs(self.unchanged(), self.scene)

    def test_read_again_through_another(self):
        self.chosen = 'camera031'
        self.assertIsNone(self.unchanged())
        # Another camera made the scene's own.
        self.chosen, self.rendered = '', 'camera031'
        self.assertIsNone(self.unchanged())

    def test_read_again_where_it_cannot_be_told(self):
        self.scene['camera'] = None
        self.assertIsNone(self.unchanged())

    def test_the_meshes_read_are_kept(self):
        # The camera is no part of what the reading kept is held for: only the camera is read anew, not a car's meshes.
        self.assertNotIn('camera', node(PANEL, '_capture_key')[1].replace('(the engine at', ''))


class AsSaved(unittest.TestCase):
    """A render of a scene that is as its file has it: the reading still in memory in place of the one kept on the disk, where that is the same one."""

    def setUp(self):
        reading = types.ModuleType('moonray_modo.scene_reading')
        reading.key = lambda evaluated: ('scene', 'digest', evaluated) if self.saved else None
        reading.stands = lambda held_key: self.stands
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        self.kept = {name: sys.modules.get(name) for name in ('moonray_modo', 'moonray_modo.scene_reading')}
        sys.modules.update({'moonray_modo': package, 'moonray_modo.scene_reading': reading})
        self.saved = self.stands = True
        self.panel = SimpleNamespace(_geometry_cache={'meshes': [], '_held_key': ('scene', 'digest', True)}, _scene_id='render', _scene_mark=lambda: 'render',
                                     _settings_values=lambda: {'surface': 2}, _capture=lambda reuse=False, items=None: {'read': reuse},
                                     changes=SimpleNamespace(registered=True, full=False, items=set()))
        self.read = lambda: methods('_reading_as_saved')['_reading_as_saved'](self.panel)

    def tearDown(self):
        for name, module in self.kept.items():
            sys.modules.pop(name, None) if module is None else sys.modules.__setitem__(name, module)

    def test_taken(self):
        self.assertEqual(self.read(), {'read': True})

    def test_not_where_anything_may_be_other(self):
        for what, change in (('unsaved', lambda: setattr(self, 'saved', False)), ('a file or a preference', lambda: setattr(self, 'stands', False)),
                             ('told of an item', lambda: self.panel.changes.items.add('light')), ('told whole', lambda: setattr(self.panel.changes, 'full', True)),
                             ('not told', lambda: setattr(self.panel.changes, 'registered', False)), ('another scene', lambda: setattr(self.panel, '_scene_id', 'other')),
                             ('read otherwise', lambda: setattr(self.panel, '_settings_values', lambda: {'surface': 1})),
                             ('an edit in it', lambda: self.panel._geometry_cache.pop('_held_key')), ('none', lambda: setattr(self.panel, '_geometry_cache', None))):
            with self.subTest(what):
                self.tearDown(), self.setUp()
                change()
                self.assertIsNone(self.read())

    def test_only_a_whole_reading_is_known_by_it(self):
        read = node(PANEL, '_capture_read')[1]
        self.assertIn('held_key=scene_reading.key(evaluated) if not reuse else None', read)
        self.assertIn("if held_key is not None:self._geometry_cache['_held_key']=held_key", read)


class Wired(unittest.TestCase):
    def test_rt_on_reads_through_it(self):
        self.assertIn('scene=self._capture_preview(self._followed_reading() or self._reading_as_saved())', node(PANEL, 'render_once')[1])

    def test_kept_says_whether_realtime_made_it(self):
        submit = node(PANEL, '_submit')[1]
        self.assertIn('self._kept_followed=bool(self._following)', submit)
        self.assertIn('if self.draft.isChecked():self._read_key=None', submit)

    def test_every_reading_says_what_it_was_made_for(self):
        self.assertIn('self._read_settings=self._settings_read();self._read_key=self._reading_key(self._read_settings)', node(PANEL, '_capture')[1])
        self.assertIn('else:self._read_key=None', node(PANEL, '_capture_preview_read')[1])
        self.assertIn('with host.through(self._preview_camera()):return self._capture_key(settings)', node(PANEL, '_reading_key')[1])

    def test_realtime_looks_at_the_files_as_before(self):
        tick = node(PANEL, '_live_tick')[1]
        self.assertLess(tick.index('asset_changed=self._assets_found()'), tick.index('full=full or asset_changed'))

    def test_the_button_says_it(self):
        self.assertIn('press Render once more to have the scene read anew', constant('RENDER_TIP'))

    def test_reading_said_only_for_a_whole_reading(self):
        self.assertIn('if not (self._kept_in_step() or self._unchanged_scene() is not None):', node(PANEL, 'start_render')[1])

    def test_texture_manager_looks_at_the_kept_reading(self):
        body = node(TOOLS, '_texture_manager')[1]
        self.assertIn('scene = self._scene_now()', body)
        self.assertNotIn('scene = self._capture()', body)


if __name__ == '__main__':
    unittest.main()
