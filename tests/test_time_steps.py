# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The time pulled along Modo's timeline while realtime follows (incremental.at_time): a step of it is the scene sent last with everything where it then
stands, and what did not move is the very record it was."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import host, incremental, places, pose_steps  # noqa: E402

PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')


def at(x, y=0.0, z=0.0):
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, float(x), float(y), float(z), 1.0]


class Item:
    def __init__(self, identity, sun=False):
        self.id, self.sun = identity, sun

    def channel(self, name):
        return types.SimpleNamespace(get=lambda: self.sun and name == 'sunPos')


class Scene:
    """Items by name, each where the moment has it."""
    def __init__(self, where, suns=()):
        self.where, self.suns = where, suns

    def item(self, name):
        if name not in self.where:
            raise LookupError(name)
        return Item(name, name in self.suns)


def mesh(identity, x, **more):
    return dict({'identity': identity + '|True|map1', 'source_item': identity, 'vertices': [(0, 0, 0), (1, 0, 0), (0, 1, 0)], 'faces': [[0, 1, 2]], 'matrix': at(x)}, **more)


def scene_of(**more):
    return dict({'camera': {'identity': 'camera', 'matrix': at(0, 0, 8)}, 'meshes': [mesh('floor', 0), mesh('box', 1)],
                 'lights': [{'identity': 'lamp', 'kind': 'SphereLight', 'matrix': at(0, 3)}, {'identity': 'sun', 'kind': 'DistantLight', 'matrix': at(0, 9)}],
                 'entities': [{'identity': 'rain', 'kind': 'dwRainVolume', 'matrix': at(0)}], 'extra_geometry': []}, **more)


class Steps(unittest.TestCase):
    def setUp(self):
        self.where = {'camera': at(0, 0, 8), 'floor': at(0), 'box': at(1), 'lamp': at(0, 3), 'sun': at(0, 9), 'rain': at(0)}
        # (The modules as the kit finds them now: another test of the same process may have had them read anew since this one was loaded.)
        now = importlib.import_module('moonray_modo.host'), importlib.import_module('moonray_modo').places
        for target, name, value in ((now[0], 'world_matrix', lambda item: list(self.where[item.id])), (now[1], 'read', lambda scene, names: {})):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def step(self, scene, suns=(), **how):
        return incremental.at_time(Scene(self.where, suns), scene, **how)

    def test_nothing_moved_is_the_scene_it_was(self):
        scene = scene_of()
        step = self.step(scene)
        self.assertIs(step['camera'], scene['camera'])
        for kind in ('meshes', 'lights', 'entities'):
            self.assertTrue(all(a is b for a, b in zip(step[kind], scene[kind])), kind)

    def test_everything_stands_where_the_moment_has_it(self):
        scene = scene_of()
        self.where.update(camera=at(1, 0, 8), box=at(2), lamp=at(1, 3), rain=at(0, 1))
        step = self.step(scene)
        self.assertEqual((step['camera']['matrix'], step['meshes'][1]['matrix'], step['lights'][0]['matrix'], step['entities'][0]['matrix']), (at(1, 0, 8), at(2), at(1, 3), at(0, 1)))
        self.assertIs(step['meshes'][0], scene['meshes'][0])
        self.assertIs(step['lights'][1], scene['lights'][1])
        # (What was sent stays as it was sent.)
        self.assertEqual((scene['meshes'][1]['matrix'], scene['lights'][0]['matrix'], scene['camera']['matrix']), (at(1), at(0, 3), at(0, 0, 8)))

    def test_a_sun_placed_by_its_hour_waits(self):
        self.where['sun'] = at(5, 9)
        scene = scene_of()
        self.assertIs(self.step(scene, suns=('sun',))['lights'][1], scene['lights'][1])
        self.assertEqual(self.step(scene)['lights'][1]['matrix'], at(5, 9))

    def test_a_dicing_camera_that_moves_waits(self):
        scene = scene_of(dicing_camera={'identity': 'camera'})
        self.assertIsNotNone(self.step(scene))
        self.where['camera'] = at(1, 0, 8)
        self.assertIsNone(self.step(scene))
        self.assertEqual(incremental.REFUSED, ['dicing camera'])
        self.assertIsNone(self.step(scene_of(camera={})))

    def test_what_bends_has_its_points(self):
        scene, asked = scene_of(), []

        def posed(held, meshes, items, quick):
            self.assertTrue(quick)
            asked.append(set(items))
            return [dict(m, vertices=[(0, 0, 1)] * 3) if m['source_item'] in items else m for m in meshes]
        with mock.patch.object(pose_steps, 'posed', posed):
            step = self.step(scene, poses={'box'})
            self.assertEqual((asked, step['meshes'][1]['vertices']), ([{'box'}], [(0, 0, 1)] * 3))
            self.assertIs(step['meshes'][0], scene['meshes'][0])
        with mock.patch.object(pose_steps, 'posed', lambda *a: None):
            self.assertIsNone(self.step(scene, poses={'box'}))

    def test_one_gone_keeps_its_place(self):
        scene = scene_of()
        del self.where['lamp']
        self.assertIs(self.step(scene)['lights'][0], scene['lights'][0])


class Wired(unittest.TestCase):
    def test_the_panel_steps_in_time_while_the_mouse_is_down(self):
        tick = PANEL[PANEL.index('    def _live_tick('):]
        tick = tick[:tick.index('\n    def ', 10)]
        self.assertIn('and not (full or new or gone or seen or tree) and self._step_in_time(time,ipr):return', tick)
        self.assertIn('if held and (xdrag or ipr) and changed and time!=self._last_time', tick)
        # (The moment that was read last stays that one: the release finds another, and reads the scene whole.)
        step = PANEL[PANEL.index('    def _step_in_time('):]
        step = step[:step.index('\n    def ', 10)]
        self.assertNotIn('self._last_time=', step)
        self.assertIn('if not held:self._scrub_time=None', tick)


if __name__ == '__main__':
    unittest.main()
