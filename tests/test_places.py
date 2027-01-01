# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where the items of a scene stand, asked at once for the steps of a drag (moonray_modo/places.py, native-modo/places.cpp): Modo was asked for them one by
one, 124 a step of the AC Cobra's wiper. The plug-in itself is held against Modo's own Python in Modo (tools/probe_cl_places.py)."""
import struct
import sys
import textwrap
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
    def test_all_at_once_from_the_first_on(self):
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
        # (Up to 2026-12-31 each by itself at the first step, for none had been asked for yet: 14 ms of a car's.)
        self.assertEqual(one, [], 'none by itself')
        self.assertEqual([sorted(whom) for whom in asked], [['body', 'door', 'ghost', 'wheel']] * 4)

    def test_of_what_a_move_carries_those_in_the_scene_alone(self):
        """A joint of a dragon's head carries sixty more, none of which the scene has: each step asked for all of them, 0.8 ms (2027-01-01)."""
        asked, walked = [], []
        host = types.ModuleType('moonray_modo.host')
        host.world_matrix = lambda item: self.fail('asked by itself: %s' % item)
        joints = {'joint %d' % k for k in range(60)}
        meshes = [{'identity': name + '|True', 'source_item': name, 'matrix': HERE} for name in ('body', 'eye', 'tooth')]
        standing = incremental._standing
        known = {}
        with mock.patch.dict(sys.modules, {'moonray_modo.host': host}), mock.patch.object(places, 'read', lambda scene, whom: asked.append(whom) or {name: THERE for name in whom}), \
                mock.patch.object(incremental, '_standing', lambda *a: walked.append(1) or standing(*a)), mock.patch.dict(incremental._LAST, {'whom': (), 'took': {}}):
            for _ in range(3):
                snapshot = {'meshes': [dict(mesh) for mesh in meshes]}
                incremental.refresh_transforms(object(), snapshot, {'turn'}, found=({'turn'}, set(), joints | {'eye', 'tooth'}), known=known)
                self.assertEqual([mesh['matrix'] for mesh in snapshot['meshes']], [HERE, THERE, THERE])
            self.assertEqual((asked, len(walked)), ([['eye', 'tooth']] * 3, 1), 'and the scene gone through once in a drag')
            # A joint that carries nothing of the scene but what it bends: nobody is asked.
            asked.clear()
            snapshot = {'meshes': [dict(mesh) for mesh in meshes]}
            incremental.refresh_transforms(object(), snapshot, {'turn'}, found=({'turn'}, set(), joints), known={})
            self.assertEqual((asked, [mesh['matrix'] for mesh in snapshot['meshes']]), ([], [HERE] * 3))

    def test_found_out_while_nothing_is_pulled(self):
        """The first pull of a session had Modo wait while its items were asked one by one, the plug-in and three modules were loaded and the scene's names
        were gathered (2027-01-01)."""
        asked, walked = [], []
        meshes = [{'identity': name + '|paint|0', 'source_item': name, 'matrix': HERE} for name in ('body', 'door')]
        meshes += [{'identity': 'sea', 'matrix': HERE, 'volumetric': True}, {'identity': 'cut', 'matrix': HERE, 'boolean_face': True},
                   {'identity': 'wheel|rubber|0', 'matrix': HERE, 'instances': [HERE, HERE], 'instance_ids': ['wheel copy|0', 'loose|0']}]
        snapshot = {'meshes': meshes, 'extra_geometry': [{'identity': 'hair|0', 'matrix': HERE}], 'materials': {'paint': {'locator': 'here'}, 'glass': {'vertices': ['not a name'], 'by': ['there']}, 'chrome': {}}}
        names = incremental._names
        with mock.patch.object(places, 'read', lambda scene, whom: asked.append(sorted(whom)) or {}), \
                mock.patch.object(incremental, '_names', lambda value, found: walked.append(value) or names(value, found)), \
                mock.patch.dict(incremental._LAST, {'whom': ('of another scene',), 'took': {}}), mock.patch.dict(incremental._NAMED, clear=True):
            pieces = incremental.ready('scene', snapshot, loose=('loose',))
            self.assertEqual(asked, [], 'nothing until it is gone on with')
            # One thing after another: a part of the scene with many entries does not hold Modo as a whole.
            told = list(pieces)
            self.assertEqual([name for name in told if name in snapshot], ['materials'] * 3)
            self.assertEqual(asked, [['body', 'door', 'hair', 'wheel', 'wheel copy']])
            self.assertEqual(sorted(incremental._LAST['whom']), asked[0])
            # The pull that comes finds the names there, and its steps ask for the same items.
            walked.clear()
            self.assertEqual(incremental.named_among(snapshot, {'here', 'there', 'gone', 'not a name'}), {'here', 'there'})
            self.assertEqual(walked, [])
            # And the next time there is nothing of it to walk again.
            list(incremental.ready('scene', snapshot, loose=('loose',)))
            self.assertEqual(walked, [])
        import moonray_modo
        for module in ('cut_steps', 'motion_steps', 'pose_steps', 'scene_moves', 'scene_objects'):
            self.assertTrue(hasattr(moonray_modo, module), module)

    def test_the_panel_does_so_a_little_at_a_look(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        at = panel.index('    def _pull_ready(self):')
        made, calls, done, clock = {}, [], [], [0.0]
        exec(compile(textwrap.dedent(panel[at:panel.index('    def _skins_made(self):')]), 'panel', 'exec'), {'__package__': 'moonray_modo', 'READY_MOST': .004}, made)

        def ready(*a, **k):
            calls.append((a, k))
            for piece in range(10):
                done.append(piece)
                clock[0] += .0015       # (each takes so long)
                yield piece
            if k.get('loose') == ('fails',):
                raise LookupError('gone')
        held = types.SimpleNamespace(_kept_capture={'meshes': []}, _geometry_cache={'_loose_items': ('loose',)}, _kept_reading=4)
        look = lambda: made['_pull_ready'](held)
        with mock.patch.dict(sys.modules, {'modo': types.SimpleNamespace(Scene=lambda: 'scene')}), mock.patch.object(incremental, 'ready', ready), \
                mock.patch('time.perf_counter', lambda: clock[0]):
            look()
            self.assertEqual(done, [0, 1, 2])
            look(), look()
            self.assertEqual(len(done), 9)
            for _ in range(5):
                look()
            self.assertEqual(done, list(range(10)))
            self.assertEqual(calls, [(('scene', held._kept_capture), {'loose': ('loose',)})])
            # Another scene sent meanwhile: that one's.
            held._kept_reading = 5
            look()
            held._kept_reading, held._geometry_cache = 6, {'_loose_items': ('fails',)}
            for _ in range(6):
                look()                  # (what fails is found out at the pull)
            self.assertEqual(len(calls), 3)
            held._kept_capture, held._kept_reading = None, 7
            look()
            self.assertEqual((len(calls), held._readying), (3, None))
        # At rest alone, where drags are followed.
        self.assertIn('if xdrag or ipr and self._ipr_drags():self._pull_ready();self._skins_made()', panel)

    def test_it_is_built_and_held_against_modo(self):
        self.assertIn("str(root/'native-modo/places.cpp')", (ROOT / 'tools/build_modo_bridge.py').read_text(encoding='utf-8'))
        self.assertIn('MR_item_places', (ROOT / 'native-modo/places.cpp').read_text(encoding='utf-8'))
        self.assertTrue((ROOT / 'tools/probe_cl_places.py').is_file())


if __name__ == '__main__':
    unittest.main()
