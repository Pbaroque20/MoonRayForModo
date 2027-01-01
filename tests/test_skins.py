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


class Wired(unittest.TestCase):
    def test_what_the_plug_in_takes(self):
        for line in ('"genInfluence"', 'wordOf(channels, deformer, "type") != "mapWeight"', 'typeOf(service, above) != "deformGroup"', 'std::fabs(sum - 1.0) > 2e-3', '"an influence that is keyed"', '"a folder that is keyed"'):
            self.assertIn(line, SKIN)
        # (A number, not one of Modo's results: LXe_TRUE is 0, and by it every channel that nothing keys was taken for keyed.)
        self.assertIn('channels.IsAnimated(item, int(channel)) != 0', SKIN)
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
