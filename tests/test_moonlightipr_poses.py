# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A joint pulled while MoonLightIPR follows it: the meshes something in Modo bends are packed for it (moonlightipr_scene.MESH_BENT), and a drag's
step gives their points alone (moonlightipr_steps._poses). Whatever it cannot say so has the scene packed whole, or waits for the mouse to be let go.
Its pictures are held against scenes packed whole by tools/check_moonlightipr_session_steps.py, which needs a graphics card; how a surface comes of
its points by test_surface_recipe."""
import struct
import sys
import unittest
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_scene as whole  # noqa: E402
from moonray_modo import moonlightipr_steps as steps  # noqa: E402
from moonray_modo import pose_steps  # noqa: E402
from moonray_modo.moonlightipr_materials import UV_SLOTS  # noqa: E402

SESSION = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
QUADS = [[0, 1, 2, 3], [5, 4, 7, 6], [1, 5, 6, 2], [4, 0, 3, 7], [3, 2, 6, 7], [4, 5, 1, 0]]
BOX = [[-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1], [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1]]


def at(x, y=0.0, z=0.0):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]


def scene(**more):
    def mesh(name, **own):
        return dict({'name': name, 'identity': name + '|a|0', 'source_item': name, 'vertices': [list(p) for p in BOX], 'faces': QUADS, 'matrix': at(0)}, **own)
    return dict({'camera': {'identity': 'cam', 'matrix': at(0, 1, 9), 'focal_mm': 50.0, 'film_mm': 36.0},
                 'meshes': [mesh('floor', matrix=at(0, -3)), mesh('wing', subdivision=True, subdivision_level=2), mesh('claw', matrix=at(4)),
                            mesh('horn', material_smoothing={'': 0.5}, matrix=at(-4))],
                 'lights': [], 'materials': {'': {'color': [.5, .5, .5], 'roughness': .4, 'metallic': 0}}, 'production': {}, 'entities': [], 'warnings': [],
                 '_posed': ['claw', 'horn', 'wing']}, **more)


def bent(before, *names, by=0.5):
    """Those meshes with their points elsewhere, the rest the very objects of the scene before."""
    return dict(before, _drag=True, meshes=[dict(mesh, vertices=[[x + by * y, y, z - by * x] for x, y, z in mesh['vertices']]) if mesh['name'] in names else mesh
                                            for mesh in before['meshes']])


def packed(held, known=()):
    placed = steps.Placed(held, .15, None)
    made, keys, _ = whole.pack(held, 320, 180, .15, known, 64, True, None, placed=placed)
    return made, keys, placed


def told(placed, held, poses=True):
    return steps.step(placed, held, 320, 180, .15, 1, True, None, cuts=True, poses=poses)


def poses_of(step):
    """What a step says of poses: {the mesh's number: (its points, its normals)}."""
    if steps.POSES not in step:
        return {}
    at_, found = step.index(steps.POSES) + len(steps.POSES), {}
    count, = struct.unpack_from('<I', step, at_)
    at_ += 4
    for _ in range(count):
        number, points, normals = struct.unpack_from('<3I', step, at_)
        at_ += 12
        lists = []
        for there in (True, bool(normals)):
            lists.append(array('f', step[at_:at_ + 12 * points]) if there else None)
            at_ += 12 * points if there else 0
        found[number] = tuple(lists)
    assert at_ == len(step)
    return found


class Packed(unittest.TestCase):
    def test_what_something_bends_is_marked_and_known_by_its_place(self):
        before = scene()
        payload, keys, placed = packed(before)
        self.assertEqual(sorted(placed.bends), ['claw|a|0', 'horn|a|0', 'wing|a|0'])
        # Two that were one mesh to the session, the floor and the claw, are two now: what is kept for poses is the claw's.
        plain, plain_keys, unmarked = packed({key: value for key, value in before.items() if key != '_posed'})
        self.assertFalse(unmarked.bends)
        self.assertEqual((len(plain_keys), len(keys)), (3, 4))
        self.assertEqual(whole.MESH_BENT, 8192)
        self.assertIn('MESH_BENT = 8192', SESSION)

    def test_a_pack_made_again_finds_its_meshes(self):
        before = scene()
        _, keys, _ = packed(before)
        again, _, _ = packed(before, known=keys)
        first, _, _ = packed(before)
        self.assertLess(len(again), len(first) - 600)
        # (And those it was made of stay kept, under keys of their own.)
        with patch.object(whole.hashlib, 'blake2b', side_effect=AssertionError('packed again')) as made:
            made.side_effect = None
            made.return_value = SimpleNamespace(digest=lambda: b'12345678')
            packed(before, known=keys)
            self.assertLessEqual(sum(1 for call in made.call_args_list if len(call.args[0]) > 200), 0)

    def test_one_that_is_displaced_moves_or_was_made_lighter_is_not(self):
        before = scene()
        with patch.object(whole, 'displaced', side_effect=lambda mesh, key, flags, payload, *a, **k: (key, flags | (whole.MESH_DISPLACE if mesh['name'] == 'claw' else 0), payload)):
            _, _, placed = packed(before)
        self.assertEqual(sorted(placed.bends), ['horn|a|0', 'wing|a|0'])
        before['meshes'][2]['vertices_close'] = [[x + 1, y, z] for x, y, z in BOX]
        _, _, placed = packed(before)
        self.assertNotIn('claw|a|0', placed.bends)


class Told(unittest.TestCase):
    def test_a_pose_is_its_points_alone(self):
        before = scene()
        _, _, placed = packed(before)
        after = bent(before, 'wing', 'claw')
        step = told(placed, after)
        found = poses_of(step)
        self.assertEqual(sorted(found), sorted(placed.bends[name][0] for name in ('wing|a|0', 'claw|a|0')))
        points, normals = found[placed.bends['wing|a|0'][0]]
        self.assertEqual(list(points), [v for p in after['meshes'][1]['vertices'] for v in p])
        self.assertIsNone(normals)
        # Put back where the scene has it, a step says nothing of it.
        self.assertEqual(poses_of(told(placed, dict(before, _drag=True))), {})

    def test_one_that_came_with_normals_brings_those_of_its_new_shape(self):
        before = scene()
        _, _, placed = packed(before)
        number, by_corner = placed.bends['horn|a|0']
        self.assertTrue(by_corner)
        after = bent(before, 'horn')
        points, normals = poses_of(told(placed, after))[number]
        self.assertEqual(len(points), 3 * 24)
        # What the scene packed whole with this pose has of it, number for number.
        from moonray_modo import geometry
        horn = geometry.prepare(dict(after['meshes'][3]))
        _, flags, payload, _ = whole.mesh_payload(horn, {'': 0}, {'': 0})
        self.assertTrue(flags & whole.MESH_HAS_NORMALS)
        vertices, _ = struct.unpack_from('<2I', payload)
        self.assertEqual(points.tobytes() + normals.tobytes(), payload[8:8 + 24 * vertices])

    def test_and_what_hangs_from_the_joint_moves_with_it(self):
        before = scene()
        _, _, placed = packed(before)
        after = bent(before, 'wing')
        after['meshes'][2] = dict(after['meshes'][2], matrix=at(5))
        step = told(placed, after)
        self.assertEqual(list(poses_of(step)), [placed.bends['wing|a|0'][0]])
        # (One that bends and is moved too is both.)
        after['meshes'][1] = dict(after['meshes'][1], matrix=at(0, 2))
        both = told(placed, after)
        self.assertEqual(len(both), len(step) + struct.calcsize('<I12f'))

    def test_nothing_else_of_a_mesh_is_a_pose(self):
        before = scene()
        _, _, placed = packed(before)
        self.assertIsNone(told(placed, bent(before, 'wing'), poses=False), 'a session that takes none')
        self.assertIsNone(told(placed, bent(before, 'floor')), 'nothing bends the floor')
        after = bent(before, 'wing')
        after['meshes'][1]['faces'] = QUADS[1:] + QUADS[:1]
        self.assertIsNone(told(placed, after), 'other faces')
        after = bent(before, 'wing')
        after['meshes'][1]['vertices'] = after['meshes'][1]['vertices'][:-1]
        self.assertIsNone(told(placed, after), 'another number of points')
        placed.lamps.add('wing|a|0')
        self.assertIsNone(told(placed, bent(before, 'wing')), 'a mesh that is a light')


class Followed(unittest.TestCase):
    def session(self, placed, **more):
        return SimpleNamespace(whole=placed, takes_poses=True, **more)

    def test_by_what_the_session_keeps_of_each(self):
        before = scene()
        _, _, placed = packed(before)
        follows = lambda items, session=None, held=before: pose_steps.followed_by_moonlightipr(session or self.session(placed), held, items)
        self.assertTrue(follows({'wing'}))
        self.assertTrue(follows({'wing', 'horn', 'claw'}))
        self.assertFalse(follows({'floor'}))
        self.assertFalse(follows(set()))
        self.assertFalse(follows({'wing'}, SimpleNamespace(whole=placed, takes_poses=False)))
        self.assertFalse(follows({'wing'}, SimpleNamespace(whole=None, takes_poses=True)))
        self.assertFalse(follows({'wing'}, held=dict(before, render_booleans=[{'cuts': ['wing|a|0']}])))
        self.assertFalse(follows({'wing'}, held=dict(before, meshes=[dict(mesh, normals=[[0, 1, 0]] * 24) for mesh in before['meshes']])))

    def test_the_panel_asks_that_and_releases_it_so(self):
        self.assertIn("(followed_by_moonlightipr if ipr else followed)(session", PANEL)
        self.assertIn("if (xdrag or ipr and self._ipr_drags()) and not (new or gone or seen or tree)", PANEL)
        self.assertIn("cuts=self._cuts_followed(),poses=poses or (),quick=only)\n                else:step=self._drag_scene", PANEL)

    def test_a_session_from_before_is_not_told(self):
        kit = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("return takes_cuts(directory) and os.environ.get('MOONRAY_MODO_IPR_POSES') != '0' and _knows(directory, moonlightipr_steps.POSES)", kit)
        self.assertIn('cuts=self.takes_cuts, poses=self.takes_poses)', kit)
        # And its meshes are packed for it as they always were.
        self.assertIn("if '_posed' in snapshot and not takes_poses(directory): del snapshot['_posed']", kit)


class Taken(unittest.TestCase):
    def test_the_session_reads_what_the_kit_writes(self):
        self.assertIn('const char POSES_WORD[] = "%s";' % steps.POSES.decode('ascii'), SESSION)
        self.assertIn('gives a pose to a mesh that takes none (%s)' % steps.POSES.decode('ascii'), SESSION)   # (so that it stands in the program: the kit looks there)
        # Its poses stand between its lights and its cuts.
        step = SESSION[SESSION.index('SceneSettings SceneLoader::step('):SESSION.index('SceneSettings SceneLoader::apply(')]
        self.assertLess(step.index('posed.read(in)'), step.index('cuts.read(in)'))
        # What a step says nothing of is put back, and so it is for a scene packed whole.
        self.assertIn('else pose(*bent, bent->points, bent->normals, false);', step)
        self.assertIn('if (bent) pose(*bent, bent->points, bent->normals, false);', SESSION[SESSION.index('SceneSettings SceneLoader::apply('):])

    def test_the_card_has_the_three_programs(self):
        picture = (ROOT / 'moonlightipr/src/picture/picture.cu').read_text(encoding='utf-8')
        held = (ROOT / 'moonlightipr/src/card_picture.h').read_text(encoding='utf-8')
        for name in ('posedRound', 'posedFaces', 'posedFacing'):
            self.assertIn('extern "C" __global__ void %s(' % name, picture)
            self.assertIn('"%s"' % name, held)


if __name__ == '__main__':
    unittest.main()
