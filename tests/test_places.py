# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where the items of a scene stand, asked at once for the steps of a drag (moonray_modo/places.py, native-modo/places.cpp): Modo was asked for them one by
one, 124 a step of the AC Cobra's wiper. The plug-in itself is held against Modo's own Python in Modo (tools/probe_cl_places.py)."""
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import incremental, places  # noqa: E402

HERE = [1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 2, 0, 0, 1]
THERE = HERE[:12] + [7.0, 0, 0, 1]
STANDS = {'body': HERE, 'door': THERE, 'größe': [float(k) / 7 for k in range(16)]}


def plug_in(answer=None, calls=None):
    """Modo, and the plug-in's call as a function that fills what it is given."""
    def call(held, time, names, count, where, there):
        names = names.decode('utf-8').split('\n')
        if calls is not None:
            calls.append(names)
        assert (held, time, len(names)) == (11, 2.5, count)
        for k, name in enumerate(names):
            if name in STANDS:
                where[128 * k:128 * k + 128] = struct.pack('<16d', *STANDS[name])
                there[k:k + 1] = b'\1'
        return answer if answer is not None else sum(name in STANDS for name in names)
    lx = types.ModuleType('lx')
    lx.object = types.SimpleNamespace(Scene=lambda scene: types.SimpleNamespace(__peekobj__=lambda: 11))
    lx.service = types.SimpleNamespace(Selection=lambda: types.SimpleNamespace(GetTime=lambda: 2.5))
    evaluated = types.ModuleType('moonray_modo.evaluated')
    evaluated._load = lambda: types.SimpleNamespace(**({'MR_item_places': call} if answer != 'older' else {}))
    return mock.patch.dict(sys.modules, {'lx': lx, 'moonray_modo.evaluated': evaluated})


class Asked(unittest.TestCase):
    def setUp(self):
        import moonray_modo
        self.addCleanup(setattr, moonray_modo, 'evaluated', moonray_modo.evaluated) if hasattr(moonray_modo, 'evaluated') else None
        vars(moonray_modo).pop('evaluated', None)

    def test_each_by_its_name_to_the_last_bit(self):
        with plug_in():
            self.assertEqual(places.read(object(), ['body', 'nobody', 'größe', 'door']), {name: STANDS[name] for name in ('body', 'größe', 'door')})

    def test_none_where_the_plug_in_does_not_say(self):
        for answer in (-1, 'older'):
            with plug_in(answer):
                self.assertEqual(places.read(object(), ['body']), {})
        with plug_in():
            self.assertEqual(places.read(object(), []), {})
            self.assertEqual(places.read(object(), ['bo\ndy', 'door']), {})
            with mock.patch.dict('os.environ', {'MOONRAY_MODO_PLACES': '0'}):
                self.assertEqual(places.read(object(), ['body']), {})


class Steps(unittest.TestCase):
    """A scene whose every mesh is asked at each step (incremental.transform_targets: None)."""
    def test_all_at_once_from_the_second_on(self):
        stands = {'body': [v + 1e-9 for v in HERE], 'door': HERE, 'wheel': HERE}
        asked, one = [], []
        host = types.ModuleType('moonray_modo.host')
        host.world_matrix = lambda item: one.append(item) or list(stands[item])
        scene = types.SimpleNamespace(item=lambda identity: identity if identity in stands else {}[identity])

        def read(scene, whom):
            asked.append(list(whom))
            return {name: list(stands[name]) for name in whom if name in stands}
        meshes = [{'identity': name + '|paint|0', 'source_item': name, 'matrix': HERE} for name in ('body', 'door', 'ghost')]
        meshes.append({'identity': 'wheel|rubber|0', 'source_item': 'wheel', 'matrix': HERE, 'instances': [HERE], 'instance_ids': ['wheel|0']})
        with mock.patch.dict(sys.modules, {'moonray_modo.host': host}), mock.patch.object(incremental, 'transform_targets', lambda *a: None), \
                mock.patch.object(places, 'read', read), mock.patch.dict(incremental._LAST, {'whom': (), 'took': {}}):
            before = None
            for step in range(4):
                stands['door'] = HERE[:12] + [3.0 + min(step, 2), 0, 0, 1]
                snapshot = {'meshes': [dict(mesh) for mesh in (before or {'meshes': meshes})['meshes']]}
                incremental.refresh_transforms(scene, snapshot, {'move'})
                body, door, ghost, wheel = snapshot['meshes']
                self.assertIs(body['matrix'], HERE, 'what stands keeps the place it was read with')
                self.assertIs(ghost['matrix'], HERE)
                self.assertIs(wheel['instances'][0], HERE)
                self.assertEqual(door['matrix'], stands['door'])
                if step == 3:
                    self.assertIs(door['matrix'], before['meshes'][1]['matrix'], 'and so does what has come to rest')
                before = snapshot
        self.assertEqual(one[:3], ['body', 'door', 'wheel'])
        self.assertEqual(len(one), 3, 'by itself once alone')
        self.assertEqual([sorted(whom) for whom in asked], [['body', 'door', 'ghost', 'wheel']] * 3)

    def test_it_is_built_and_held_against_modo(self):
        self.assertIn("str(root/'native-modo/places.cpp')", (ROOT / 'tools/build_modo_bridge.py').read_text(encoding='utf-8'))
        self.assertIn('MR_item_places', (ROOT / 'native-modo/places.cpp').read_text(encoding='utf-8'))
        self.assertTrue((ROOT / 'tools/probe_cl_places.py').is_file())


if __name__ == '__main__':
    unittest.main()
