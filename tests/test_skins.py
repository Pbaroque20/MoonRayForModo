# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A mesh that joints bend, its points worked out beside Modo from where the joints stand (moonray_modo/skins.py, native-modo/skin.cpp): made once, used for a
drag's steps alone, held against Modo's own points as it is made and at each release, and never where it was found to be off."""
import sys
import types
import unittest
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import mesh_reader, pose_steps, rows, skins  # noqa: E402

SKIN = (ROOT / 'native-modo/skin.cpp').read_text(encoding='utf-8')
PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')


def made(values):
    held = array('f', values)
    return mesh_reader.Mesh.rows(held, rows.mark(held))


class Held(unittest.TestCase):
    """The plug-in and Modo made up: the joints' pose is one number, which the points go by."""
    def setUp(self):
        skins.forget()
        self.pose, self.off, self.read_, self.asked, self.freed, self.refuses = 1.0, 0.0, [], [], [], None
        self.addCleanup(skins.forget)
        outer = self

        class Library:
            def MR_skin(self, scene, mesh, own, time, count, why):
                if outer.refuses:
                    why.value = outer.refuses.encode()
                    return None
                count._obj.value = 2
                return 77

            def MR_skin_free(self, held):
                outer.freed.append(held)
        patches = [mock.patch.object(skins, '_library', lambda: Library()), mock.patch.object(skins, '_points', self.points), mock.patch.object(skins, '_apart', lambda library, skin, scene, his: self.off),
                   mock.patch.object(skins, '_now', lambda: 0.0)]
        modo = sys.modules['modo']
        lx = sys.modules['lx']
        provider = SimpleNamespace(meshFromMeshChannel=lambda item, channel: SimpleNamespace(__peekobj__=lambda: 5))
        patches += [mock.patch.object(modo, 'meshgeometry', SimpleNamespace(MeshProvider=provider), create=True),
                    mock.patch.object(lx, 'object', SimpleNamespace(Item=lambda item: item, Scene=lambda scene: SimpleNamespace(__peekobj__=lambda: 6)), create=True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.scene = SimpleNamespace(item=lambda identity: identity)

    def points(self, library, skin, scene):
        self.asked.append(self.pose)
        return made([self.pose] * 6)

    def read(self, item, count):
        self.read_.append(item)
        return made([self.pose] * 3 * count)

    def step(self, quick, meshes=None):
        meshes = meshes or [{'identity': 'skin|True|map1', 'source_item': 'skin', 'vertices': made([0.0] * 6), 'faces': []}]
        return pose_steps.posed(self.scene, meshes, {'skin'}, self.read, quick=quick)

    def test_a_step_asks_the_skin_and_the_release_asks_modo(self):
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))
        self.assertEqual(self.read_, ['skin'])      # (to be held against, once)
        self.pose = 2.0
        out = self.step(True)
        self.assertEqual((self.read_, self.asked, tuple(out[0]['vertices'][0])), (['skin'], [2.0], (2.0, 2.0, 2.0)))
        self.step(False)
        self.assertEqual((self.read_, self.asked), (['skin'] * 2, [2.0]))

    def test_without_one_modo_is_asked(self):
        self.step(True)
        self.assertEqual((self.read_, self.asked), (['skin'], []))

    def test_what_is_no_weighted_joints_has_none_and_says_why(self):
        self.refuses = 'bent by a morphDeform'
        self.assertFalse(skins.prepared(self.scene, 'skin', self.read))
        self.assertEqual((skins.why('skin'), skins.known('skin')), ('bent by a morphDeform', True))
        # (Not tried again at each look.)
        self.refuses = None
        self.assertFalse(skins.prepared(self.scene, 'skin', self.read))
        skins.forget('skin')
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))

    def test_a_drags_line_says_why_modo_bent_them(self):
        self.assertEqual(skins.lacking({'skin'}), 'no skin made yet')
        self.refuses = 'bent by a morphDeform'
        skins.prepared(self.scene, 'skin', self.read)
        self.assertEqual(skins.lacking({'skin'}), 'bent by a morphDeform')
        skins.forget('skin')
        self.refuses = None
        skins.prepared(self.scene, 'skin', self.read)
        self.assertEqual((skins.lacking({'skin'}), skins.lacking({'skin', 'teeth'})), ('', 'no skin made yet'))

    def test_while_the_setup_is_edited_there_is_none_and_afterwards_there_is(self):
        self.refuses = skins.SETUP
        self.assertIn('throw std::runtime_error("%s")' % skins.SETUP, SKIN)
        for _ in range(3):
            self.assertFalse(skins.prepared(self.scene, 'skin', self.read))
            self.assertFalse(skins.known('skin'))
        self.refuses = None
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))
        # A pull let go in there, twice: nothing can be said of the skin, and it is not held against it.
        for _ in range(2):
            self.off = float('inf')
            self.step(False)
            self.assertFalse(skins.known('skin'))
            self.off = 0.0
            self.assertTrue(skins.prepared(self.scene, 'skin', self.read))

    def test_one_that_is_off_is_not_used(self):
        self.off = 1e-3
        self.assertFalse(skins.prepared(self.scene, 'skin', self.read))
        self.assertIn('off by', skins.why('skin'))
        self.assertIsNone(skins.points(self.scene, 'skin', 2))

    def test_one_found_off_at_a_release_is_let_go_of(self):
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))
        self.step(False)
        self.assertIsNotNone(skins.points(self.scene, 'skin', 2))
        self.off = 1e-2
        self.step(False)
        self.assertIsNone(skins.points(self.scene, 'skin', 2))
        self.assertEqual(self.freed, [77])
        # Made anew once: the joints may have been placed anew in the setup, which tells nothing of the mesh.
        self.assertFalse(skins.known('skin'))
        self.off = 0.0
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))
        # Off again in another pose, and it is not such a mesh: Modo is asked from now on.
        self.off = 1e-2
        self.step(False)
        self.assertIn('another pose', skins.why('skin'))
        self.off = 0.0
        self.assertFalse(skins.prepared(self.scene, 'skin', self.read))
        skins.forget('skin')
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))

    def test_another_number_of_points_is_another_mesh(self):
        self.assertTrue(skins.prepared(self.scene, 'skin', self.read))
        self.assertIsNone(skins.points(self.scene, 'skin', 3))


    def test_several_meshes_are_asked_for_in_one_call(self):
        """A dragon's body and its teeth and claws hang on the same joints, each of which was asked for once for either."""
        teeth = {'identity': 'teeth|True|map1', 'source_item': 'teeth', 'vertices': made([0.0] * 6), 'faces': []}
        body = dict(teeth, identity='skin|True|map1', source_item='skin')
        for item in ('skin', 'teeth'):
            self.assertTrue(skins.prepared(self.scene, item, self.read))
        calls, pulls = [], []

        def together(library, held, scene, pull=None):
            calls.append(len(held))
            pulls.append(pull)
            return [made([7.0] * 6) for _ in held]
        step = lambda quick=True: pose_steps.posed(self.scene, [body, teeth], {'skin', 'teeth'}, self.read, quick=quick)
        with mock.patch.object(skins, '_together', together):
            self.assertEqual([tuple(mesh['vertices'][0]) for mesh in step()], [(7.0, 7.0, 7.0)] * 2)
            self.assertEqual((calls, self.asked), ([2], []))
            # Another number of points is another mesh, and one without a skin is Modo's to say.
            self.assertEqual(sorted(skins.at_once(self.scene, {'skin': 2, 'teeth': 3, 'claws': 2})), ['skin'])
            step(False)
            self.assertEqual(calls, [2, 1], 'and the release asks Modo')
            # What the pull moves goes with it, for its other joints not to be asked for again.
            pose_steps.posed(self.scene, [body, teeth], {'skin', 'teeth'}, self.read, quick=True, pull=(5, b'head\njaw'))
            self.assertEqual(pulls, [None, None, (5, b'head\njaw')])
        # A plug-in from before it gives them one by one.
        step()
        self.assertEqual(self.asked, [1.0, 1.0])


    def test_what_a_pull_moves_and_its_number(self):
        from moonray_modo import incremental
        turn, both, known = {'turn'}, {'turn', 'shift'}, {}
        self.assertIsNone(incremental.pull_of(None, turn))
        known['reach', frozenset(turn)] = {'turn', 'jaw', 'head'}, set(), {'head', 'jaw'}
        known['reach', frozenset(both)] = {'turn', 'shift', 'jaw', 'head'}, set(), None
        first = incremental.pull_of(known, turn)
        self.assertEqual((first[1], incremental.pull_of(known, {'turn'})), (b'head\njaw\nturn', first))
        self.assertIsNone(incremental.pull_of(known, both), 'an expression may move any joint')
        # The next drag is another (the panel lets go of what was known of this one), of the same joint as well: what stood may have moved since.
        again = incremental.pull_of({('reach', frozenset(turn)): known['reach', frozenset(turn)]}, turn)
        self.assertEqual((again[1], again[0] != first[0], first[0] > 0), (first[1], True, True))


ADAPTER = ROOT / 'kit/MoonRayForModo/bin/MoonRayGeometry.lx'


class Bent(unittest.TestCase):
    """The two ways of bending, and the one shared among threads, held against one another and against the sum written out here."""
    @unittest.skipUnless(ADAPTER.is_file(), 'needs the plug-in in the kit')
    def test_the_same_points_to_the_last_bit(self):
        import ctypes
        import random
        try:
            call = ctypes.CDLL(str(ADAPTER)).MR_skin_try
        except (OSError, AttributeError) as exc:
            self.skipTest('a plug-in from before it: %s' % exc)
        call.argtypes = [ctypes.c_int, ctypes.c_int] + [ctypes.c_void_p] * 4 + [ctypes.c_int] + [ctypes.c_void_p] * 2
        chance, points, joints = random.Random(3), 2600, 40
        base = array('f', (chance.uniform(-20, 20) for _ in range(3 * points)))
        moves = array('d', (chance.uniform(-2, 2) if k % 4 < 3 else 0.0 for k in range(16 * joints)))
        first, of, share = array('I', [0]), array('H'), array('f')
        for _ in range(points):
            those = [chance.uniform(.01, 1) for _ in range(chance.choice((0, 1, 2, 4, 15)))]
            for weight in those:
                of.append(chance.randrange(joints))
                share.append(weight / sum(those))
            first.append(len(of))
        at = lambda held: held.buffer_info()[0]

        def bent(way):
            out = array('f', bytes(12 * points))
            return out if call(way, points, at(base), at(first), at(of), at(share), joints, at(moves), at(out)) else None
        plain = bent(0)
        for p in chance.sample(range(points), 60):
            m, x = [0.0] * 12, base[3 * p:3 * p + 3]
            for k in range(first[p], first[p + 1]):
                for i in range(12):
                    m[i] += share[k] * moves[16 * of[k] + i // 3 * 4 + i % 3]
            wanted = [x[0] * m[i] + x[1] * m[3 + i] + x[2] * m[6 + i] + m[9 + i] for i in range(3)] if first[p + 1] > first[p] else x
            self.assertEqual(plain[3 * p:3 * p + 3], array('f', wanted))
        for way in (1, 2):
            other = bent(way)
            if other is not None:       # (a processor without AVX)
                self.assertEqual(other.tobytes(), plain.tobytes(), way)


class Wired(unittest.TestCase):
    def test_what_the_plug_in_takes(self):
        for line in ('"genInfluence"', 'wordOf(channels, deformer, "type") != "mapWeight"', 'typeOf(service, above) != "deformGroup"', 'std::fabs(sum - 1.0) > 2e-3', '"an influence that is keyed"', '"a folder that is keyed"'):
            self.assertIn(line, SKIN)
        # (A number, not one of Modo's results: LXe_TRUE is 0, and by it every channel that nothing keys was taken for keyed.)
        self.assertIn('channels.IsAnimated(item, int(channel)) != 0', SKIN)
        # (None of the system's threads that has not begun yet is waited for.)
        self.assertIn('WaitForThreadpoolWorkCallbacks(help, TRUE)', SKIN)
        # (Neither made nor asked while the setup is being edited.)
        self.assertEqual(SKIN.count('if (scene.SetupMode() == LXe_TRUE) throw'), 2)
        self.assertIn("str(root/'native-modo/skin.cpp')", (ROOT / 'tools/build_modo_bridge.py').read_text(encoding='utf-8'))

    def test_the_panel_makes_them_while_it_has_nothing_to_do(self):
        tick = PANEL[PANEL.index('    def _live_tick('):]
        tick = tick[:tick.index('\n    def ', 10)]
        idle = tick[tick.index('if not (full or items or gone or seen or tree or changed or settling or released):'):]
        self.assertLess(idle.index('if not held:'), idle.index('self._skins_made()'))
        self.assertLess(idle.index('self._skins_made()'), idle.index("self._drag_count('nothing told');return"))
        making = PANEL[PANEL.index('    def _skins_made('):]
        self.assertIn('self._skin_rest=done+4*(done-began)', making[:making.index('\n    def ', 10)])
        # And lets go of them where their mesh, or the scene, is read anew.
        reading = PANEL[PANEL.index('    def _capture_read('):]
        self.assertIn("for item in reuse.get('dirty_meshes') or ():skins.forget(item)", reading[:reading.index('\n    def ', 10)])


if __name__ == '__main__':
    unittest.main()
