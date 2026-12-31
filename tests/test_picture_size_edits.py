# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Another size of the picture, or another setting of the render, leaves what was read of the scene as it is. Each had the whole of it
read again: 11 s of Modo's thread for a car of 20 million triangles, the processor and the graphics card idle (the user, 2026-12-30:
"at high resolutions, both cpu/gpu stalls for more than 30 seconds")."""
import hashlib
import importlib
import re
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
import moonray_modo  # noqa: E402
from moonray_modo import geometry_cache, incremental, scene_settings  # noqa: E402

RENDER = {'resX': 1920, 'resY': 1080, 'pAspect': 1.0, 'region': 0, 'regX0': 0.0, 'regX1': 1.0, 'regY0': 0.0, 'regY1': 1.0, 'first': 1, 'last': 120,
          'step': 1, 'mr_samples': 8, 'mr_max_depth': 5, 'subdAdapt': 0, 'subdRate': 10.0, 'dispRate': 1.0, 'globEnable': 1}


class RenderItem:
    """Modo's Render item, its channels as numbers, as the adapter's reader and as modo's own."""

    def __init__(self, **channels):
        self.id, self.type, self.values = 'polyRender010', 'polyRender', dict(RENDER, **channels)
        self.names = list(self.values)

    def ChannelCount(self): return len(self.names)
    def ChannelName(self, index): return self.names[index]
    def ChannelType(self, index): return 'f' if isinstance(self.values[self.names[index]], float) else 'i'
    def Integer(self, item, index): return self.values[self.names[index]]
    def Double(self, item, index): return self.values[self.names[index]]
    def Type(self): return 7
    def Ident(self): return self.id
    def channel(self, name): return SimpleNamespace(get=lambda: self.values[name]) if name in self.values else None


def with_modo(case, render):
    lx = types.ModuleType('lx')
    lx.symbol = SimpleNamespace(i_TYPE_INTEGER='i', i_TYPE_FLOAT='f', i_TYPE_STRING='s')
    lx.object = SimpleNamespace(Item=lambda item: item, Scene=lambda scene: SimpleNamespace(Channels=lambda *a: render))
    lx.service = SimpleNamespace(Scene=lambda: SimpleNamespace(ItemTypeLookup=lambda name: {'polyRender': 7}.get(name, 1), ItemTypeName=lambda kind: 'polyRender'))
    modo = types.ModuleType('modo')
    modo.Scene = lambda: SimpleNamespace(renderItem=render, iterItems=lambda: [])
    patch = mock.patch.dict(sys.modules, {'lx': lx, 'modo': modo})
    patch.start()
    case.addCleanup(patch.stop)
    return lx


class KeptUnder(unittest.TestCase):
    """What the kept geometry is looked up under (geometry_cache._settings)."""

    def under(self, displaced=False, **channels):
        with_modo(self, RenderItem(**channels))
        return geometry_cache._settings(0.0, displaced)

    def test_the_picture_and_the_render_s_settings_are_no_part_of_it(self):
        for change in ({'resX': 3840, 'resY': 2160}, {'pAspect': 2.0}, {'region': 1, 'regX0': 0.25}, {'last': 10}, {'mr_samples': 4, 'mr_max_depth': 9}):
            self.assertEqual(self.under(**change), self.under(), change)

    def test_what_modo_makes_its_meshes_by_is(self):
        for change in ({'subdRate': 5.0}, {'dispRate': 2.0}, {'globEnable': 0}):
            self.assertNotEqual(self.under(**change), self.under(), change)

    def test_where_the_meshes_are_cut_by_the_picture_s_pixels(self):
        # Modo's displacement, and its subdivision where that goes by the view.
        self.assertNotEqual(self.under(displaced=True, resX=3840), self.under(displaced=True))
        self.assertNotEqual(self.under(subdAdapt=1, resX=3840), self.under(subdAdapt=1))

    def test_a_scene_that_cannot_be_asked(self):
        self.assertTrue(geometry_cache.cut_by_view(SimpleNamespace(renderItem=SimpleNamespace(channel=lambda name: None))))


class Quiet(unittest.TestCase):
    """When the reading held in memory is taken as it is, nothing asked of the scene (geometry_cache._Heard): what Modo told of since."""

    def setUp(self):
        self.render = RenderItem()
        with_modo(self, self.render)
        lxifc = types.ModuleType('lxifc')
        lxifc.SceneItemListener = object
        patches = (mock.patch.dict(sys.modules, {'lxifc': lxifc}), mock.patch('moonray_modo.quit_release.listen', lambda made: 'com'),
                   mock.patch.dict(geometry_cache._SESSION, {'scene': {'edited': set(), 'everything': False, 'displaced': False}}, clear=True))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.heard, self.held = geometry_cache._Heard(), geometry_cache._SESSION['scene']
        self.heard.start()
        self.listener = self.heard.listener[0]

    def set(self, name): self.listener.sil_ChannelValue(0, self.render, self.render.names.index(name))

    def test_another_size_or_setting_of_the_render_is_quiet(self):
        self.assertTrue(self.heard.quiet(self.held))
        for name in ('resX', 'resY', 'region', 'mr_samples'):
            self.set(name)
        self.listener.sil_ItemTag(self.render)
        self.assertTrue(self.heard.quiet(self.held))

    def test_not_where_meshes_are_cut_by_pixels(self):
        self.set('resX')
        self.held['displaced'] = True
        self.assertFalse(self.heard.quiet(self.held))
        self.held['displaced'] = False
        self.render.values['subdAdapt'] = 1
        self.assertFalse(self.heard.quiet(self.held))

    def test_what_modo_makes_its_meshes_by_is_an_edit(self):
        # Nothing of the Render item is compared where a reading is taken as quiet: another subdivision rate would have been missed.
        self.set('resX')
        self.set('subdRate')
        self.assertFalse(self.heard.quiet(self.held))

    def test_any_other_item_is(self):
        mesh = SimpleNamespace(Type=lambda: 3, Ident=lambda: 'mesh001', ChannelName=lambda index: 'resX')
        self.listener.sil_ChannelValue(0, mesh, 0)
        self.assertFalse(self.heard.quiet(self.held))
        self.assertEqual(self.heard.heard(self.held), {'mesh001'})
        self.assertTrue(self.heard.quiet(self.held))

    def test_whoever_asks_what_was_edited_is_told_of_it_all(self):
        # (The estimate of Modo's displaced cut goes by the picture's size: host.modo_cut_refused.)
        self.set('resX')
        self.assertEqual(self.heard.heard(self.held), {'polyRender010'})
        self.assertEqual(self.heard.heard(self.held), set())
        self.listener.sil_ItemRemove(self.render)
        self.assertFalse(self.heard.quiet(self.held))


class Judged(unittest.TestCase):
    """What an edit of the Render item has read again (incremental.classify), of which Modo told the picture's or the render's channels."""

    def judged(self, *names, cache=None, render=None, **kinds):
        items = {name: SimpleNamespace(id=name, type=kind, itemGraph=lambda graph: SimpleNamespace(forward=lambda: [])) for name, kind in kinds.items()}
        items['render'] = render or RenderItem()
        scene = SimpleNamespace(item=lambda identity: items[identity], items=lambda *a, **k: [], renderItem=items['render'])
        return incremental.classify(scene, set(names), dict({'meshes': [], 'materials': {}}, **(cache or {})))

    def test_nothing_of_the_meshes_or_materials(self):
        self.assertIs(self.judged('render'), True)
        self.assertIs(self.judged('render', 'sun', sun='sunLight'), True)
        self.assertEqual(self.judged('render', 'paint', paint='advancedMaterial'), 'materials')
        self.assertIs(self.judged('render', 'group', group='groupLocator'), False)

    def test_all_of_it_where_the_meshes_were_read_for_that_size(self):
        self.assertIs(self.judged('render', render=RenderItem(subdAdapt=1)), False)
        self.assertIs(self.judged('render', cache={'_evaluated_data': {'_modo_displaced': True}}), False)
        self.assertIs(self.judged('render', cache={'_evaluated_data': {'_modo_displaced': False}}), True)
        for projection, expected in (('front', False), ('cubic', True), ('uv', True)):
            with mock.patch('moonray_modo.coordinates.descriptors', lambda materials: {'k': {'projection': projection}}):
                self.assertIs(self.judged('render', cache={'materials': {'paint': {}}}), expected, projection)


class Told(unittest.TestCase):
    """What Modo tells of the Render item, noted (changes.Changes)."""

    def setUp(self):
        self.render = RenderItem()
        lx = with_modo(self, self.render)
        lxifc = types.ModuleType('lxifc')
        lxifc.SceneItemListener = object
        patch = mock.patch.dict(sys.modules, {'lxifc': lxifc})
        patch.start()
        self.addCleanup(patch.stop)
        # (Made anew over this Modo: `from moonray_modo import changes` gives the package's own where another test has had it made.)
        held, own = sys.modules.pop('moonray_modo.changes', None), vars(moonray_modo).pop('changes', None)

        def back():
            for names, name, was in ((sys.modules, 'moonray_modo.changes', held), (vars(moonray_modo), 'changes', own)):
                names.pop(name, None)
                if was is not None:
                    names[name] = was
        self.addCleanup(back)
        changes = importlib.import_module('moonray_modo.changes')
        self.held = changes.Changes.__new__(changes.Changes)
        self.held.full, self.held.items, self.held.channel_items, self.held.registered, self.held._records = False, set(), set(), True, {'a': 'record'}

    def told(self, name):
        self.held.sil_ChannelValue(0, self.render, self.render.names.index(name))
        return self.held.consume()

    def test_each_channel(self):
        for name in RENDER:
            if geometry_cache.of_the_picture(name):
                self.assertEqual(self.told(name), (False, {'polyRender010'}), name)
            else:
                self.assertTrue(self.told(name)[0], name)
        self.assertEqual(sum(map(geometry_cache.of_the_picture, RENDER)), len(RENDER) - 4)


class Settings(unittest.TestCase):
    def test_the_render_s_alone(self):
        then = {'samples': 4, 'surface': 0, 'render': {'max_depth': 5, 'displacement_tessellation': 1}, 'denoising': {'engine': 'off'}, 'region': [0, 0, 1, 1]}
        for change in ({'samples': 8}, {'render': {'max_depth': 2, 'displacement_tessellation': 1}}, {'denoising': {'engine': 'oidn'}}, {'region': [0, 0, .5, 1]},
                       {'xpu2_generations': {'samples': 4}}, {'exr': {'compression': 2}}):
            self.assertTrue(scene_settings.render_alone(dict(then, **change), then), change)
        for change in ({'surface': 2}, {'render': {'max_depth': 5, 'displacement_tessellation': 2}}, {'custom_aovs': []}, {'production': {'objects': {}}},
                       {'asset_settings': {'working_space': 'acescg'}}, {'dicing_camera': 'camera2'}, {'samples': 8, 'surface': 2}):
            self.assertFalse(scene_settings.render_alone(dict(then, **change), then), change)
        self.assertFalse(scene_settings.render_alone(then, None))

    def test_no_reading_asks_for_them(self):
        # Which settings host.snapshot asks the scene's record for, by name.
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        asked = set(re.findall(r"(?:stored|rendering|scene_settings\(\))\.get\('(\w+)'", source))
        self.assertLessEqual({'dicing_camera', 'displacement_tessellation', 'production', 'custom_aovs'}, asked)
        self.assertEqual(asked & {path[-1] for path in scene_settings._OF_THE_RENDER}, set())

    def test_realtime_takes_them_into_the_reading_there_is(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn('scene_settings.render_alone(settings,self._live_settings)', source)
        self.assertIn('reuse=not full and (not changed or render_alone) and bool(items or gone or seen or tree or settling or released or render_alone) and self._geometry_cache is not None', source)


if __name__ == '__main__':
    unittest.main()
