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
                'a cutter': moved(before, meshes={'ball': {'matrix': at(1)}}, render_booleans=[{'identity': 'cut'}]),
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


class Session(unittest.TestCase):
    LOADER = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
    PROGRAM = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
    KIT = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py').read_text(encoding='utf-8')

    def test_the_word_it_is_told_by(self):
        self.assertIn('"%s"' % steps.WORD.decode('ascii'), self.PROGRAM)
        self.assertIn("'step %d %s %d %s' % (request['id'], moonlightipr_steps.WORD.decode('ascii'), whole.id, told.hex())", self.KIT)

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
