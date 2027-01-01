# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's step told to MoonLightIPR as where things now stand alone (moonlightipr_steps): laid over the scene packed before it, it is byte for
byte the scene packed whole with things elsewhere; whatever a step cannot say has the scene packed whole. And the session's side of it, by its
source (its pictures of steps and of whole scenes are compared by tools/check_moonlightipr_session_steps.py, which needs a graphics card)."""
import copy
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_scene as whole  # noqa: E402
from moonray_modo import moonlightipr_steps as steps  # noqa: E402
from moonray_modo import render_booleans  # noqa: E402
from moonray_modo.moonlightipr_materials import UV_SLOTS  # noqa: E402

RECORD = struct.calcsize(whole.INSTANCE)


def at(x, y=0.0, z=0.0, scale=1.0):
    return [scale, 0, 0, 0, 0, scale, 0, 0, 0, 0, scale, 0, x, y, z, 1]


def scene():
    def mesh(name, **more):
        return dict({'name': name, 'identity': name + '|a|0', 'source_item': name, 'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, len(name)]],
                     'faces': [[0, 1, 2], [2, 1, 3]], 'matrix': at(0)}, **more)
    return {'_geometry_revision': 'r', 'camera': {'identity': 'cam', 'matrix': at(0, 1, 9), 'focal_mm': 50.0, 'film_mm': 36.0, 'dof': True, 'f_stop': 4.0, 'focus_distance': 9.0},
            'meshes': [mesh('ball'), mesh('floor', matrix=at(0, -1)), mesh('leaf', instances=[at(1), at(2), at(3)]), mesh('lamp', matrix=at(0, 5))],
            'lights': [{'identity': 'sun', 'name': 'Sun', 'kind': 'DistantLight', 'color': [1, 1, 1], 'intensity': 2.0, 'matrix': at(0, 3)},
                       {'identity': 'key', 'name': 'Key', 'kind': 'RectLight', 'color': [1, .9, .8], 'intensity': 5.0, 'matrix': at(2, 3), 'width': 1.0, 'height': .5}],
            'environments': [{'kind': 'constant', 'name': 'Sky', 'identity': 'sky', 'zenith': [.2, .3, .5], 'nadir': [.1, .1, .1], 'intensity': 1.0}],
            'materials': {'': {'color': [.5, .5, .5], 'roughness': .4, 'metallic': 0}},
            'production': {'objects': {'lamp': {'mesh_light': True, 'light_intensity': 3.0, 'light_color': [1, 1, 1]}}}, 'entities': [], 'warnings': []}


def moved(before, camera=None, meshes=(), lights=(), **more):
    """A scene as a drag's step has it (incremental.move_only): what moved is new, the rest the very objects of the one before."""
    after = dict(before, _drag=True, **more)
    if camera:
        after['camera'] = dict(before['camera'], matrix=camera)
    if meshes:
        after['meshes'] = [dict(held, **meshes.get(held['name'], {})) for held in before['meshes']]
    if lights:
        after['lights'] = [dict(held, **lights.get(held['identity'], {})) for held in before['lights']]
    return after


def packed(held, known=()):
    placed = steps.Placed(held, .15, None)
    made, keys, _ = whole.pack(held, 320, 180, .15, known, 1 if held.get('_drag') else 64, True, None, placed=placed)
    return made, keys, placed


def told(placed, held):
    return steps.step(placed, held, 320, 180, .15, 1, True, None)


def parts(payload, head, count):
    """A packed scene's (rest between its head and its placements, its placements' records, its end), with the scene's few light sets."""
    end = len(payload) - 8 - 4 * 1 - 8          # two empty descriptions; one set of one word, and their numbers
    first = end - count * RECORD
    return payload[head:first], [payload[first + n * RECORD:first + (n + 1) * RECORD] for n in range(count)], payload[end:]


class Steps(unittest.TestCase):
    COUNT = 6                                    # the scene's placements

    def laid(self, before, after):
        """after's bytes made of before's, packed whole, and the step between them."""
        first, _, placed = packed(before)
        made = told(placed, after)
        self.assertIsNotNone(made)
        last, _, _ = packed(after, known=packed(before)[1])
        first, _, _ = packed(before, known=packed(before)[1])
        size = len(b''.join(whole._head(after, [], 320, 180, 1, True, None, [])[0]))
        old = len(b''.join(whole._head(before, [], 320, 180, 64, True, None, [])[0]))
        self.assertEqual(made[:size], last[:size])
        count = struct.unpack_from('<I', made, size)[0]
        middle, records, end = parts(first, old, self.COUNT)
        for n in range(count):
            place = size + 4 + n * 52
            number = struct.unpack_from('<I', made, place)[0]
            records[number] = records[number][:20] + made[place + 4:place + 52]
        lights = made[size + 4 + count * 52:]
        now, as_packed, last_end = parts(last, size, self.COUNT)
        self.assertEqual(records, as_packed)
        self.assertEqual(end, last_end)
        if struct.unpack_from('<I', lights)[0]:
            # All its lights again: the rest of the scene is the same before them and after.
            self.assertIn(lights[4:], now)
            place = now.index(lights[4:])
            self.assertEqual((middle[:place], middle[place + len(lights) - 4:]), (now[:place], now[place + len(lights) - 4:]))
        else:
            self.assertEqual((len(lights), middle), (4, now))
        return count

    def test_the_camera_alone(self):
        before = scene()
        self.assertEqual(self.laid(before, moved(before, camera=at(3, 1, 8))), 0)

    def test_objects_instances_and_lights(self):
        before = scene()
        after = moved(before, camera=at(1, 1, 8), meshes={'ball': {'matrix': at(4, 2, 1, .5)}, 'leaf': {'instances': [at(1), at(2, 7), at(3)]}},
                      lights={'key': {'matrix': at(-2, 3)}, 'sun': {'matrix': [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1]}})
        self.assertEqual(self.laid(before, after), 4)

    def test_every_step_is_laid_over_the_scene_packed_whole(self):
        # An object that went back is not told of; the session puts it back (SceneLoader::Whole::moved).
        before = scene()
        self.assertEqual(self.laid(before, moved(moved(before, meshes={'ball': {'matrix': at(4)}}), meshes={'ball': {'matrix': at(0)}})), 0)

    def test_what_a_step_cannot_say(self):
        before = scene()
        _, _, placed = packed(before)
        self.assertIsNotNone(told(placed, moved(before, camera=at(1))))
        for what, after in {
                'a colour': moved(before, materials={'': {'color': [1, 0, 0], 'roughness': .4, 'metallic': 0}}),
                'a point': moved(before, meshes={'ball': {'vertices': [[0, 0, 1], [1, 0, 0], [0, 1, 0], [1, 1, 4]]}}),
                'another mesh': dict(moved(before), meshes=before['meshes'][:-1]),
                'a mesh that is a light': moved(before, meshes={'lamp': {'matrix': at(1, 5)}}),
                'a light gone': dict(moved(before), lights=before['lights'][:1]),
                'an environment': moved(before, environments=[dict(before['environments'][0], intensity=2.0)]),
                'a draft': moved(before, _draft=2),
                'a cutter, to a session that does not take them': moved(before, meshes={'ball': {'matrix': at(1)}}, render_booleans=[{'identity': 'cut'}]),
                'something this kit does not know of': moved(before, another={'thing': 1})}.items():
            with self.subTest(what):
                self.assertIsNone(told(placed, after))
        # The same things as new objects of the same value are no change.
        self.assertIsNotNone(told(placed, dict(moved(before), materials=copy.deepcopy(before['materials']), environments=copy.deepcopy(before['environments']))))
        # And another environment light, or a session that could not lay one over the scene.
        self.assertIsNone(steps.step(placed, moved(before, camera=at(1)), 320, 180, .5, 1, True, None))
        placed.refused = True
        self.assertIsNone(told(placed, moved(before, camera=at(1))))

    def test_a_rounding_mesh_or_a_sea_is_packed_where_it_stands(self):
        before = scene()
        with patch('moonray_modo.round_edges.on', return_value=True), patch('moonray_modo.round_edges.description', return_value='mesh i0 1\n'):
            _, _, placed = packed(before)
        self.assertEqual(placed.standing, {'ball|a|0'})
        self.assertIsNone(told(placed, moved(before, meshes={'ball': {'matrix': at(1)}})))
        self.assertIsNotNone(told(placed, moved(before, meshes={'floor': {'matrix': at(1)}})))

    def test_a_step_is_shown_sharp(self):
        before = scene()
        _, _, placed = packed(before)
        flags = struct.unpack_from('<I', told(placed, moved(before, motion_steps=[-.5, .5])), 4 + 32)[0]
        self.assertEqual(flags & (whole.SCENE_MOTION | whole.SCENE_DRAG), whole.SCENE_DRAG)


def face(owner, x, cutter='knife', **more):
    """A cut face as render_booleans.place makes one: its points where it stands in the world."""
    return dict({'name': 'Boolean cut of ' + owner, 'identity': 'boolean:%s:%s' % (cutter, owner), 'matrix': at(0), 'material': '', 'face_materials': [''], 'uvs': [], 'uv_sets': {},
                 'vertices': [(x, 0.0, 0.0), (x + 1.0, 0.0, 0.0), (x, 1.0, 0.0)], 'faces': [[0, 1, 2]], 'normals': [(0.0, 0.0, 1.0)] * 3, 'smooth': True,
                 'visibility': [True] * 6, 'boolean_face': True, 'boolean_exact': True, 'boolean_owner': owner, 'boolean_cutter': cutter}, **more)


def cutter(x, cuts, identity='knife', **more):
    return dict({'identity': identity, 'name': identity, 'shape': 0, 'radius': .4, 'height': 1.0, 'matrix': at(x), 'reach': ([x - .4] * 3, [x + .4] * 3), 'cuts': list(cuts),
                 'faces': [('boolean:%s:%s' % (identity, owner), owner) for owner in cuts]}, **more)


class Cuts(unittest.TestCase):
    """Render Booleans in a drag's step (the user, 2026-12-31: "moonlightIPR has to also be optimized like rhea"): the cut faces that are others
    than the scene's, where they go among its placements, and what cuts what, by those placements."""
    BALL, FLOOR, LEAF = 'ball|a|0', 'floor|a|0', 'leaf|a|0'

    def before(self, **more):
        held = scene()
        return dict(held, meshes=held['meshes'] + [face(self.BALL, 0.0), face(self.FLOOR, 0.0)], render_booleans=[cutter(0.0, [self.BALL, self.FLOOR])], **more)

    def cut(self, before, x, owners, kept=(), **more):
        """The cutter at x, cutting these: their faces new, those of kept as they were."""
        solid = [mesh for mesh in before['meshes'] if not mesh.get('boolean_face')]
        faces = [mesh for mesh in before['meshes'] if mesh.get('boolean_owner') in kept] + [face(owner, x) for owner in owners]
        return moved(dict(before, meshes=solid + faces, render_booleans=[cutter(x, list(kept) + list(owners))]), **more)

    def told(self, placed, held):
        with patch('moonray_modo.render_booleans.on', return_value=True):
            return steps.step(placed, held, 320, 180, .15, 1, True, None, cuts=True)

    def packed(self, held):
        with patch('moonray_modo.render_booleans.on', return_value=True):
            return packed(held)

    def read(self, made):
        """(places moved, [(key, flags, points)], [(placement, mesh, material, seen)], the description's lines) of a step without lights."""
        start = made.index(steps.CUTS)
        size = start - 4
        self.assertEqual(struct.unpack_from('<I', made, size)[0], 0)
        at_ = start + len(steps.CUTS)

        def take(form):
            nonlocal at_
            values = struct.unpack_from('<' + form, made, at_)
            at_ += struct.calcsize('<' + form)
            return values if len(values) > 1 else values[0]
        meshes = []
        for _ in range(take('I')):
            key, flags = take('8s'), take('I')
            at_ += 4 * UV_SLOTS
            points, triangles = take('II')
            meshes.append((key, flags, take('%df' % (3 * points))))
            at_ += (12 * points if flags & whole.MESH_HAS_NORMALS else 0) + 12 * triangles + (4 * triangles if flags & whole.MESH_HAS_MATERIAL_IDS else 0)
        faces = [take('IIII') for _ in range(take('I'))]
        text = made[at_ + 4:].decode('utf-8')
        self.assertEqual(len(text), take('I'))
        return meshes, faces, text.split('\n')

    def test_a_cutter_moved_on_in_what_it_cuts(self):
        before = self.before()
        _, _, placed = self.packed(before)
        numbers = placed.instances
        meshes, faces, lines = self.read(self.told(placed, self.cut(before, .5, [self.BALL, self.FLOOR])))
        self.assertEqual([m[2][0] for m in meshes], [.5, .5])
        self.assertEqual([f[:2] for f in faces], [(numbers['boolean:knife:' + owner][0], n) for n, owner in enumerate((self.BALL, self.FLOOR))])
        self.assertTrue(all(flags & whole.MESH_HAS_DATA for _, flags, _ in meshes))
        self.assertIn('cut\tc0\ti%d' % numbers[self.BALL][0], lines)
        self.assertIn('0.5', lines[0].replace('-', ''))

    def test_faces_that_come_and_go(self):
        # Into a part it had not cut, out of one it had: a placement past the scene's, and one where nothing is any more.
        before = self.before()
        _, _, placed = self.packed(before)
        meshes, faces, lines = self.read(self.told(placed, self.cut(before, 2.0, [self.LEAF], kept=[self.BALL])))
        self.assertEqual(len(meshes), 1)
        self.assertEqual([f[:2] for f in faces], [(len(placed.records), 0), (placed.instances['boolean:knife:' + self.FLOOR][0], 0xffffffff)])
        self.assertIn('made\ti%d' % len(placed.records), lines)
        self.assertNotIn('made\ti%d' % placed.instances['boolean:knife:' + self.FLOOR][0], lines)
        # And each step says it of the scene packed whole, not of the step before it.
        _, again, _ = self.read(self.told(placed, self.cut(before, 2.1, [self.LEAF], kept=[self.BALL])))
        self.assertEqual([f[:2] for f in again], [f[:2] for f in faces])

    def test_put_back_or_nothing_moved_says_nothing_of_them(self):
        before = self.before()
        _, _, placed = self.packed(before)
        for held in (moved(before, camera=at(1)), dict(moved(before), meshes=list(before['meshes']), render_booleans=copy.deepcopy(before['render_booleans']))):
            self.assertNotIn(steps.CUTS, self.told(placed, held))

    def test_a_part_that_is_cut_is_moved_with_its_faces(self):
        before = self.before()
        _, _, placed = self.packed(before)
        after = self.cut(before, 0.0, [self.BALL], kept=[self.FLOOR])
        after['meshes'] = [dict(mesh, matrix=at(3)) if mesh['name'] == 'ball' else mesh for mesh in after['meshes']]
        made = self.told(placed, after)
        meshes, faces, _ = self.read(made)
        self.assertEqual((len(meshes), [f[0] for f in faces]), (1, [placed.instances['boolean:knife:' + self.BALL][0]]))
        size = made.index(steps.CUTS) - 4 - 52 - 4
        self.assertEqual(struct.unpack_from('<2I', made, size), (1, placed.instances[self.BALL][0]))

    def test_what_takes_the_scene_packed_whole(self):
        before = self.before()
        _, _, placed = self.packed(before)
        step = self.cut(before, .5, [self.BALL, self.FLOOR])
        self.assertIsNotNone(self.told(placed, step))
        surface = dict(step, render_booleans=[dict(step['render_booleans'][0], shape=render_booleans.MESH_GRID)])
        fields = dict(step, meshes=[dict(mesh, boolean_exact=False) if mesh.get('boolean_face') else mesh for mesh in step['meshes']])
        painted = dict(step, materials={'': dict(step['materials'][''], color=[1, 0, 0])})
        for what, held in {'a cutter that uses a surface': surface, 'a cut that is not exact': fields, 'a colour with it': painted}.items():
            with self.subTest(what):
                self.assertIsNone(self.told(placed, held))
        # A new face where lights are linked: which reach it is worked out with the whole scene.
        placed.sets = 2
        self.assertIsNone(self.told(placed, self.cut(before, 2.0, [self.LEAF], kept=[self.BALL])))
        self.assertIsNotNone(self.told(placed, step))
        self.assertIsNone(steps.step(placed, step, 320, 180, .15, 1, True, None))        # (and to a session that does not take them)


class Session(unittest.TestCase):
    LOADER = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
    PROGRAM = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
    KIT = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py').read_text(encoding='utf-8')

    def test_the_word_it_is_told_by(self):
        self.assertIn('"%s"' % steps.WORD.decode('ascii'), self.PROGRAM)
        self.assertIn("'step %d %s %d %s' % (request['id'], moonlightipr_steps.WORD.decode('ascii'), whole.id, told.hex())", self.KIT)
        # To one that takes cuts, the bytes themselves after the line; read by the block, not a character at a time.
        self.assertIn("'step %d %s %d %d' % (request['id'], moonlightipr_steps.CUTS.decode('ascii'), whole.id, len(told)), told)", self.KIT)
        self.assertIn('command.line.find(" %s ")' % steps.CUTS.decode('ascii'), self.PROGRAM)
        self.assertNotIn('std::getline(std::cin', self.PROGRAM)

    def test_the_word_its_cuts_are_told_by(self):
        word = steps.CUTS.decode('ascii')
        self.assertIn('const char CUTS_WORD[] = "%s";' % word, self.LOADER)
        self.assertIn('that is not %s");' % word, self.LOADER)          # (in the program as it stands here: the kit reads it off the file)
        self.assertIn('cuts=self.takes_cuts, ', self.KIT)
        self.assertIn("return takes_steps(directory) and os.environ.get('MOONRAY_MODO_IPR_CUTS') != '0' and _knows(directory, moonlightipr_steps.CUTS)", self.KIT)

    def test_a_steps_cuts_are_laid_over_the_whole_scene_and_put_back(self):
        step = self.LOADER[self.LOADER.index('SceneSettings SceneLoader::step('):self.LOADER.index('SceneSettings SceneLoader::apply(')]
        self.assertIn('if (placed) instances = whole->instances;', step)
        self.assertIn('cuts.any ? cuts.description : whole->booleans);', step)
        self.assertLess(step.index('cuts.read(in);'), step.index('trailing data'))
        # Its cut faces in the memory of the step before, and nothing waited for.
        self.assertIn('renderer.passingMesh(', step)
        self.assertNotIn('removeMesh', step)

    def test_a_step_is_read_whole_before_any_of_it_is_taken_up(self):
        step = self.LOADER[self.LOADER.index('SceneSettings SceneLoader::step('):self.LOADER.index('SceneSettings SceneLoader::apply(')]
        self.assertLess(step.index('trailing data'), step.index('renderer.'))
        # And nothing is laid over a scene that did not load, or moves while the shutter is open.
        self.assertIn('if (!whole || !whole->still) throw', step)
        apply = self.LOADER[self.LOADER.index('SceneSettings SceneLoader::apply('):]
        self.assertLess(apply.index('whole.reset();'), apply.index('readHead(in, path)'))
        self.assertLess(apply.index('    finish(head);'), apply.index('whole = std::make_unique<Whole>();'))

    def test_a_step_refused_has_the_scene_packed_whole(self):
        self.assertIn('if self.whole is not None: self.whole.refused = True', self.KIT)

    def test_the_newest_step_is_the_one_rendered(self):
        # Told as they are made, and passed over where a newer one, or a whole scene, waits by the time the picture before is done.
        passed = self.PROGRAM.index('if (verb == "step" && commands.overtaken()) {')
        self.assertLess(passed, self.PROGRAM.index('settings = loader.step(bytes.data(), bytes.size());'))
        self.assertIn('event("APPLIED", generation);', self.PROGRAM[passed:passed + 120])

    def test_a_drags_picture_is_shown_though_the_next_step_waits(self):
        loop = self.PROGRAM[self.PROGRAM.index('renderer.setGeometryAovs('):]
        self.assertLess(loop.index('if (settings.drag && publish())'), loop.index('if (interrupted()) break;'))


if __name__ == '__main__':
    unittest.main()
