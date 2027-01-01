# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A joint pulled while XPU2 RT follows it (pose_steps.py): the points of the meshes it bends read and sent alone, with where what hangs from it
stands; read and sent as any edited mesh is wherever that would not be the whole of it."""
import array
import re
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import pose_steps, rdla, rdlb, rows, scene_moves, shapes  # noqa: E402

PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
FACES = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]


def at(x):
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, float(x), 0.0, 0.0, 1.0]


def points(pose, mark=None):
    held = array.array('f', [c + pose * (k % 5) for k, c in enumerate(c for a in (-1, 1) for b in (-1, 1) for d in (-1, 1) for c in (a, b, d))])
    return rows.Rows(held, 3, mark or 'mesh:3:%s' % rows.mark(held))


def mesh(identity, pose=0.0, x=0.0, **more):
    return dict({'name': identity, 'identity': identity + '|True|', 'vertices': points(pose), 'faces': FACES, 'material': 'blue', 'matrix': at(x), 'smooth': True,
                 'subdivision': True, 'subdivision_level': 2}, **more)


def scene_of(*meshes, **more):
    return dict({'meshes': list(meshes), 'camera': {'matrix': at(0)[:14] + [8.0, 1.0], 'focal_mm': 50.0, 'film_mm': 36.0}, 'materials': {'blue': {'color': [0, 0, 1]}},
                 'lights': [], 'environments': [], '_realtime': True, '_posed': ['skin']}, **more)


def arguments(scene):
    return scene, 64, 64, 1, 0.0, None


def written(scene):
    with rdlb.collecting() as sink:
        return rdla.scene_text(*arguments(scene)), sink


def step_of(scene, pose=None, x=None):
    """A step as incremental.move_only makes one: the skin in a pose, the eye that hangs from the joint at x."""
    meshes = [dict(m) for m in scene['meshes']]
    for m in meshes:
        if m['name'] == 'skin' and pose is not None:
            m['vertices'] = points(pose)
        if m['name'] == 'eye' and x is not None:
            m['matrix'] = at(x)
    return dict(scene, meshes=meshes)


def sent(pieces):
    """The points a step's binary scene holds, by object."""
    record, found = bytes(pieces), {}
    for name in re.findall(rb'/modo/mesh/\d+', record):
        own = record.split(rdlb.text('RdlMeshGeometry') + rdlb.text(name.decode()))[1]
        found[name.decode()] = own.split(rdlb.text('vertex_list_0') + b'\x00\x00', 1)[1]
    return found


class Steps(unittest.TestCase):
    def setUp(self):
        self.scene = scene_of(mesh('skin'), mesh('eye'))
        self.text, _ = written(self.scene)

    def begun(self, step, left=None):
        return pose_steps.begun(arguments(self.scene), arguments(step), self.text, left)

    def test_a_pose_is_its_points_alone(self):
        step = step_of(self.scene, pose=0.1)
        poses = self.begun(step)
        self.assertEqual((poses.bent, poses.entries), ({0: '/modo/mesh/0'}, ()))
        text, lists = poses.edit(step)
        self.assertEqual(text, pose_steps.POINTS_ALONE)
        held = sent(lists)
        self.assertEqual(list(held), ['/modo/mesh/0'])
        self.assertIn(step['meshes'][0]['vertices'].data.tobytes(), held['/modo/mesh/0'])

    def test_and_what_hangs_from_the_joint_is_placed(self):
        step = step_of(self.scene, pose=0.1, x=0.5)
        poses = self.begun(step)
        self.assertEqual([entry[1:] for entry in poses.entries], [('meshes', 1)])
        text, lists = poses.edit(step)
        self.assertEqual([block.group(2) for block in scene_moves.BLOCK.finditer(text)], ['/modo/mesh/1'])
        self.assertIn('["node_xform"]', text)
        self.assertEqual(list(sent(lists)), ['/modo/mesh/0'])

    def test_the_steps_after_it_go_on_from_it(self):
        first, second = step_of(self.scene, pose=0.1), step_of(self.scene, pose=0.2)
        poses = self.begun(first)
        self.assertTrue(poses.alone(first, second))
        self.assertIn(second['meshes'][0]['vertices'].data.tobytes(), sent(poses.edit(second)[1])['/modo/mesh/0'])
        # Anything else of it is another edit: the eye moved, which the first step did not have; another colour; a mesh more.
        self.assertFalse(poses.alone(first, step_of(self.scene, pose=0.2, x=1.0)))
        self.assertFalse(poses.alone(first, dict(second, materials={'blue': {'color': [1, 0, 0]}})))
        self.assertFalse(poses.alone(first, dict(second, meshes=second['meshes'] + [mesh('more')])))

    def test_no_pose_and_no_other_edit_is_taken_for_one(self):
        self.assertIsNone(self.begun(step_of(self.scene, x=0.5)))       # (a drag of a thing alone: scene_moves)
        self.assertIsNone(self.begun(dict(step_of(self.scene, pose=0.1), materials={'blue': {'color': [1, 0, 0]}})))
        fewer = step_of(self.scene, pose=0.1)
        fewer['meshes'][0]['vertices'] = rows.Rows(points(0.1).data[:21], 3, 'fewer')
        self.assertIsNone(self.begun(fewer))
        # One with normals of its own, which are another for each pose and Modo's to tell.
        self.scene['meshes'][0].update(subdivision=False, normals=[[0, 0, 1]] * 24)
        self.assertIsNone(self.begun(step_of(self.scene, pose=0.1)))

    def test_a_polygon_mesh_brings_the_normals_of_its_new_shape(self):
        smooth = {'blue': 40.0}
        self.scene = scene_of(mesh('skin', subdivision=False, material_smoothing=smooth), mesh('eye'), mesh('plain', subdivision=False))
        self.text, sink = written(self.scene)
        self.assertIn(rdlb.text('normal_list'), sink.payload())
        step = step_of(self.scene, pose=0.1)
        poses = self.begun(step)
        self.assertEqual(poses.bent, {0: '/modo/mesh/0'})
        # The very normals that the text would have of that shape, a corner each, and its points.
        now = written(step)[1].payload()
        lists = bytes(poses.edit(step)[1])
        normals = pose_steps.normals_of(step['meshes'][0])
        self.assertEqual(len(normals), 24)
        held = rows.numbers(normals, 3)
        raw = held.tobytes() if held is not None else array.array('f', [c for n in normals for c in n]).tobytes()
        for record in (now, lists):
            self.assertIn(raw, record)
        self.assertNotIn(raw, sink.payload())
        self.assertIn('  ["normal_list"] = ', poses._written('/modo/mesh/0', step['meshes'][0]))
        # With none in the text the renderer smooths its points itself; and a cage has none to send.
        self.assertIsNone(pose_steps.normals_of(self.scene['meshes'][2]))
        self.assertIsNone(pose_steps.normals_of(self.scene['meshes'][1]))

    def test_another_drag_of_joints_keeps_what_the_last_one_bent(self):
        first = self.begun(step_of(self.scene, pose=0.1))
        # The eye pulled by itself next: the session holds the skin's last pose, and the text it was loaded with does not.
        step = step_of(self.scene, pose=0.1, x=0.5)
        both = self.begun(step, left=first)
        self.assertEqual((both.bent, [entry[1:] for entry in both.entries]), ({0: '/modo/mesh/0'}, [('meshes', 1)]))
        # Back in the pose the text has: sent all the same.
        back = self.begun(step_of(self.scene, x=0.5), left=both)
        self.assertEqual(back.bent, {0: '/modo/mesh/0'})
        self.assertIsNone(self.begun(step, left=scene_moves.Places(())))      # (another kind of drag's would stay where it was put)

    def test_a_mesh_let_go_where_the_text_has_it_is_set_back(self):
        poses = self.begun(step_of(self.scene, pose=0.1))
        self.assertEqual(poses.added('', step_of(self.scene, pose=0.2)), '')         # (its points are in the edit)
        back = poses.added('', step_of(self.scene, pose=0.0))
        self.assertIn('RdlMeshGeometry("/modo/mesh/0") {\n  ["vertex_list_0"] = ', back)
        self.assertIsNone(poses.added('', dict(self.scene, meshes=self.scene['meshes'][::-1])))

    def test_the_renderer_is_told_which_meshes_bend(self):
        self.assertIn('UserData("/modo/xpu2/posed") {\n  ["string_key"] = "xpu2_posed",\n  ["string_values"] = {"/modo/mesh/0"},\n}', self.text)
        self.assertIn(pose_steps.NOTE, written(scene_of(mesh('skin', subdivision=False)))[0])
        for other in (scene_of(mesh('skin'), _posed=[]), scene_of(mesh('skin'), _realtime=False), scene_of(mesh('skin', subdivision=False, normals=[[0, 0, 1]] * 24))):
            self.assertNotIn(pose_steps.NOTE, written(other)[0])


class Read(unittest.TestCase):
    """The points of the bent meshes, and nothing else of the scene."""

    def read(self, meshes, items=('skin',), now=None):
        asked = []

        def read(item, count):
            asked.append((item, count))
            return now if now is not None else points(0.3)
        out = pose_steps.posed(SimpleNamespace(item=lambda identity: 'item ' + identity), meshes, set(items), read)
        return out, asked

    def test_each_once_the_rest_as_it_is(self):
        meshes = [mesh('skin'), mesh('eye'), dict(mesh('skin'), identity='skin|True|other')]
        out, asked = self.read(meshes)
        self.assertEqual(asked, [('item skin', 8)])
        self.assertIs(out[1], meshes[1])
        self.assertEqual(out[0]['vertices'].data, points(0.3).data)
        self.assertIs(out[0]['vertices'], out[2]['vertices'])
        self.assertIs(out[0]['faces'], FACES)
        self.assertIsNot(out[0], meshes[0])
        # A pose that leaves it as it was: the very same record.
        self.assertIs(self.read(meshes, now=points(0.0))[0][0], meshes[0])

    def test_none_where_one_cannot_be_had(self):
        self.assertIsNone(self.read([mesh('eye')])[0])
        self.assertIsNone(self.read([mesh('skin', normals=[[0, 0, 1]])])[0])
        self.assertIsNone(self.read([mesh('skin', instances=[at(0)])])[0])
        with mock.patch.object(pose_steps, 'poseable', lambda m: True):
            self.assertIsNone(pose_steps.posed(SimpleNamespace(item=str), [mesh('skin')], {'skin'}, lambda item, count: None))

    def test_the_adapter_reads_no_more_than_asked(self):
        from moonray_modo import mesh_reader

        def adapter(count):
            def function(address, out, asked, threads):
                if asked == count:
                    (array.array('f', range(3 * count)), None)
                    import ctypes
                    (ctypes.c_float * (3 * count)).from_address(out)[:] = range(3 * count)
                return count
            function.argtypes = True
            return SimpleNamespace(MR_mesh_points=function)
        held = SimpleNamespace(__peekobj__=lambda: 1)
        with mock.patch.object(mesh_reader, 'bridge', lambda: adapter(4)):
            read = mesh_reader.points(held, 4)
            self.assertEqual((len(read), list(read[3])), (4, [9.0, 10.0, 11.0]))
            self.assertIsNone(mesh_reader.points(held, 5))
        with mock.patch.object(mesh_reader, 'bridge', lambda: SimpleNamespace()):      # (an adapter built before it)
            self.assertIsNone(mesh_reader.points(held, 4))


class Followed(unittest.TestCase):
    def setUp(self):
        # (The session's own module needs Modo's Qt.)
        session = types.ModuleType('moonray_modo.persistent')
        session.takes = lambda held, what: what in held._takes and held.xpu2_active and held.scene_memory
        patch = mock.patch.dict(sys.modules, {'moonray_modo.persistent': session})
        patch.start()
        self.addCleanup(patch.stop)

    def session(self, **more):
        return SimpleNamespace(**dict(dict(_takes=frozenset(['lists', 'poses']), _poses={'/modo/mesh/0'}, xpu2_active=True, scene_memory=True), **more))

    def test_by_a_renderer_that_says_so_of_each(self):
        scene = scene_of(mesh('skin'), mesh('eye'))
        self.assertTrue(pose_steps.followed(self.session(), scene, {'skin'}))
        self.assertFalse(pose_steps.followed(self.session(), scene, {'skin', 'eye'}))       # (one it has not told of)
        self.assertFalse(pose_steps.followed(self.session(), scene, {'gone'}))
        self.assertFalse(pose_steps.followed(self.session(_takes=frozenset(['lists'])), scene, {'skin'}))
        self.assertFalse(pose_steps.followed(self.session(_poses=set()), scene, {'skin'}))
        self.assertFalse(pose_steps.followed(self.session(), dict(scene, render_booleans=[{'cuts': ['skin|True|']}]), {'skin'}))

    def test_the_meshes_told_of_are_those_a_deformer_bends(self):
        held = lambda bent: shapes.Shaped(frozenset(['joint']), frozenset(['joint']), bent, None)
        self.assertEqual(pose_steps.bent({'_shapes': {'meshes': {'skin': held(True), 'cut': held(False)}, 'driven': False}}), ['skin'])
        self.assertEqual((pose_steps.bent(None), pose_steps.bent({'_shapes': None})), ([], []))


class Wired(unittest.TestCase):
    def test_the_panel_makes_them_steps(self):
        tick = PANEL[PANEL.index('    def _live_tick(self):'):]
        self.assertIn("if poses:reuse='transforms'", tick)
        # At each step; and at the release, of XPU2's RT and of MoonLightIPR, by the skins where that is the only step (test_left_to_modo).
        self.assertEqual((tick.count('poses=poses or (),quick=True,known=self._drag_reshaped)'), tick.count('poses=poses or (),quick=only)')), (1, 2))
        # One that cannot be told so waits for the release, and is then read as any edited mesh is.
        self.assertIn("self._drag_count('waited: '+(REFUSED[0] if REFUSED else 'a pose'))", tick)
        self.assertIn('if poses and fast is None:reuse=read_as', tick)
        kept = PANEL[PANEL.index('    def _reading_in_place(self):'):][:2600]
        self.assertIn("meshes=posed(modo.Scene(),cache['meshes'],bent)", kept)

    def test_the_session_works_them_out_without_a_tessellation(self):
        self.assertIn('TAKES lists cuts objects poses', SESSION)
        self.assertIn('@@MODO_XPU2 POSES %s\\n', SESSION)
        placed = SESSION[SESSION.index('if (placementOnly && basePlan && !coarse) {'):]
        self.assertLess(placed.index('ok = poseMeshes(*next, why);'), placed.index('++epoch;'))
        # In a drag's steps the processor's trees stay as they are; the release makes them.
        self.assertIn('if (cpuScene && cpuScene->plan && passing && !posed.empty()) {', placed)
        self.assertIn('scene.passing = rheaDragStep && rheaWanted;', SESSION)


if __name__ == '__main__':
    unittest.main()
