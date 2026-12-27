# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion sub-samples for XPU2 and MoonLightIPR (motion_steps.py): a part whose way over the shutter its two ends do not tell
is given where it stands at moments between them, as many as the camera's Rotation Motion Keys, or more where it turns further;
what the ends do tell is left as it was. The user, 2026-12-17: "subsamples takes in the actual rotation, but rotation keys does
a chain of a -> b vectors from frame to frame"."""
import math
import pathlib
import re
import struct
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import geometry, incremental, instance_scale, moonlightipr_scene, motion, motion_steps, rdla, scene_digest  # noqa: E402
from moonray_modo.motion import IDENTITY  # noqa: E402
from test_moonlightipr import scene as packable  # noqa: E402

BOX = [[x, y, z] for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-0.2, 0.2)]
SHUTTER = (-.25, .25)


def placed(degrees, x=0.0, y=0.0, z=0.0, scale=1.0):
    """Turned about Z and placed: as Modo keeps it, basis vectors in rows."""
    c, s = scale * math.cos(math.radians(degrees)), scale * math.sin(math.radians(degrees))
    return [c, s, 0, 0, -s, c, 0, 0, 0, 0, scale, 0, x, y, z, 1]


def shot(ways, camera=None, copies=False):
    """A snapshot read with its motion, each part's way over the shutter given (0 its opening, 1 its closing), and what Modo
    is asked then (motion_steps.follow)."""
    frame = -SHUTTER[0] / (SHUTTER[1] - SHUTTER[0])

    def sample(u):
        if copies:
            meshes = [{'identity': 'part|m|0', 'name': 'Part', 'faces': [[0, 1, 2]], 'vertices': [list(p) for p in BOX], 'material': 'm',
                       'instances': [way(u) for way in ways.values()], 'instance_ids': ['%s|-1' % name for name in ways]}]
        else:
            meshes = [{'identity': '%s|m|0' % name, 'name': name, 'source_item': name, 'faces': [[0, 1, 2]], 'vertices': [list(p) for p in BOX],
                       'material': 'm', 'matrix': way(u)} for name, way in ways.items()]
        return {'camera': dict({'identity': 'cam', 'matrix': list(IDENTITY), 'focal_mm': 50}, **(camera or {})), 'meshes': meshes, 'lights': []}
    scene = sample(frame)
    motion.apply_motion(scene, sample(0.0), sample(1.0), list(SHUTTER))
    questions = []

    def asked(item, share):
        questions.append((item, share))
        return ways[item](share) if item in ways else None
    given = motion_steps.follow(scene, asked, frame)
    return scene, given, questions


def far(one, other):
    return max(abs(a - b) for a, b in zip(one, other))


class AskedOfModo(unittest.TestCase):
    def test_one_reader_a_moment_serves_every_part(self):
        ways = {'fast': lambda u: placed(270 * u), 'slower': lambda u: placed(200 * u, 4), 'gone': lambda u: placed(300 * u, 9)}
        scene, _, _ = shot(ways)
        expected, times, questions = [mesh['matrix_steps'] for mesh in scene['meshes']], [], []

        def places(document, time):
            times.append(time)
            share = (time * 24.0 - 10.0 - SHUTTER[0]) / (SHUTTER[1] - SHUTTER[0])

            def place(item):
                questions.append(item)
                return ways[item](share)
            return place

        def item(name):
            if name == 'gone':
                raise LookupError(name)
            return name
        with mock.patch.dict(sys.modules, {'moonray_modo.host': types.SimpleNamespace(places=places)}):
            given = motion_steps.read(types.SimpleNamespace(item=item), scene, 10.0 / 24.0, SHUTTER, 24.0)
        self.assertEqual(given, 2)
        self.assertNotIn('matrix_steps', scene['meshes'][2])
        for mesh, wanted in zip(scene['meshes'], expected[:2]):
            self.assertEqual(len(mesh['matrix_steps']), len(wanted))
            self.assertLess(max(far(a, b) for a, b in zip(mesh['matrix_steps'], wanted)), 1e-9)
        self.assertEqual(len(times), len(set(times)))
        self.assertLess(len(times), len(questions))


class TheWayBetweenTwoMoments(unittest.TestCase):
    def test_the_ends_are_the_ends_for_sheared_and_mirrored_parts_too(self):
        sheared = [1.0, .4, 0, 0, -.3, 2.0, .1, 0, 0, .2, -1.5, 0, 3, 4, 5, 1]
        later = [.2, 1.1, 0, 0, -1.9, .4, .1, 0, .2, 0, -1.4, 0, 1, 2, 3, 1]
        for pivot in (None, [1.0, 2.0, 3.0]):
            self.assertLess(far(motion_steps.between(sheared, later, 0.0, pivot), sheared), 1e-9)
            self.assertLess(far(motion_steps.between(sheared, later, 1.0, pivot), later), 1e-9)

    def test_a_move_alone_goes_straight(self):
        self.assertLess(far(motion_steps.between(placed(30, 0), placed(30, 8), .25), placed(30, 2)), 1e-12)

    def test_a_turn_keeps_its_size_and_the_point_that_moves_least(self):
        # A door: its middle one unit from its hinge at the origin.
        door = lambda a: placed(a, math.cos(math.radians(a)), math.sin(math.radians(a)))
        self.assertLess(far(motion_steps.between(door(0), door(80), .5), door(40)), 1e-6)
        # About its middle, which slides along the chord, the hinge is pulled off.
        self.assertGreater(far(motion_steps.between(door(0), door(80), .5, [0, 0, 0]), door(40)), .15)

    def test_a_flat_or_newly_mirrored_part_is_blended_number_by_number(self):
        flat = [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 4, 0, 0, 1]
        self.assertEqual(motion_steps.between(list(IDENTITY), flat, .5), [(a + b) / 2 for a, b in zip(IDENTITY, flat)])


class WhichPartsAreGivenMoments(unittest.TestCase):
    def steps(self, way, **more):
        scene, given, questions = shot({'part': way}, **more)
        return scene['meshes'][0].get('matrix_steps'), given, questions

    def test_what_the_ends_tell_is_left_as_it_was(self):
        for name, way in {'moved': lambda u: placed(20, 6 * u), 'turned a little': lambda u: placed(24 * u),
                          'a wheel on its axle': lambda u: placed(170 * u, 3, 1), 'grown': lambda u: placed(0, scale=1 + u)}.items():
            held, given, questions = self.steps(way)
            self.assertIsNone(held, name)
            self.assertEqual(given, 0, name)
            # Asked where it opens and at the one more moment, no more.
            self.assertEqual(len(questions), 2, name)

    def test_what_stands_still_is_not_asked_for(self):
        self.assertEqual(self.steps(lambda u: placed(20, 3))[2], [])

    def test_three_quarters_of_a_turn_goes_the_long_way_round(self):
        held, given, _ = self.steps(lambda u: placed(270 * u))
        self.assertEqual(given, 1)
        for k, m in enumerate(held):
            self.assertLess(far(m, placed(270 * k / (len(held) - 1))), 1e-9)
        # No further than APART from one to the next, where sixteen keys would leave eighteen degrees.
        self.assertGreaterEqual(len(held), 270 / motion_steps.APART + 1)

    def test_a_whole_turn_does_not_stand_still(self):
        held, _, _ = self.steps(lambda u: placed(360 * u))
        self.assertLess(far(held[len(held) // 2], placed(360 * (len(held) // 2) / (len(held) - 1))), 1e-9)
        self.assertGreater(far(held[0], held[len(held) // 3]), .5)

    def test_three_turns_are_followed_all_the_way(self):
        held, _, _ = self.steps(lambda u: placed(1080 * u))
        turned = sum(math.degrees(motion_steps.turn(a, b)) for a, b in zip(held, held[1:]))
        self.assertAlmostEqual(turned, 1080, delta=1)

    def test_a_turn_that_speeds_up(self):
        held, _, _ = self.steps(lambda u: placed(160 * u * u))
        # As many as it needs where it turns fastest: sixteen would leave 20.6 degrees between the last two.
        self.assertEqual(len(held), 27)
        self.assertLess(max(math.degrees(motion_steps.turn(a, b)) for a, b in zip(held, held[1:])), motion_steps.APART + .2)
        self.assertLess(far(held[8], placed(160 * (8 / 26) ** 2)), 1e-9)

    def test_a_wheel_that_rolls_and_what_flies_along_a_curve(self):
        for way in (lambda u: placed(-120 * u, 2.1 * u), lambda u: placed(0, 5 * math.cos(3 * u), 5 * math.sin(3 * u))):
            held, _, _ = self.steps(way)
            self.assertEqual(len(held), 16)
            self.assertLess(far(held[5], way(5 / 15)), 1e-9)

    def test_a_door_the_preview_would_pull_off_its_hinge(self):
        # XPU2 finds the hinge from the two ends; MoonLightIPR moves the door's middle along straight lines by way of the frame.
        door = lambda u: placed(100 * u, 4 * math.cos(math.radians(100 * u)), 4 * math.sin(math.radians(100 * u)))
        self.assertLess(far(motion_steps.between(door(0), door(1), motion_steps.PROBE), door(motion_steps.PROBE)), 1e-6)
        self.assertIsNotNone(self.steps(door)[0])

    def test_as_many_as_the_camera_has_rotation_motion_keys(self):
        from moonray_modo.camera_motion import KEYS, ROTATION
        curve = lambda u: placed(0, 5 * u, 3 * u * u)
        self.assertEqual(len(self.steps(curve, camera={KEYS: 40})[0]), 40)
        self.assertIsNone(self.steps(curve, camera={KEYS: 2})[0])
        self.assertIsNone(self.steps(curve, camera={ROTATION: False})[0])

    def test_a_part_that_is_not_where_its_item_is_keeps_its_ends(self):
        scene, _, _ = shot({'part': lambda u: placed(270 * u)})
        for mesh in scene['meshes']:
            mesh.pop('matrix_steps')
        self.assertEqual(motion_steps.follow(scene, lambda item, share: placed(270 * share, 9), .5), 0)
        self.assertEqual(motion_steps.follow(scene, lambda item, share: None, .5), 0)
        self.assertNotIn('matrix_steps', scene['meshes'][0])

    def test_a_heavy_mesh_is_given_the_cameras_keys_and_no_more(self):
        self.assertGreater(motion_steps._most({'vertices': BOX}, 16), 60)
        self.assertEqual(motion_steps._most({'vertices': range(1000000)}, 16), 16)
        self.assertEqual(motion_steps._most({'vertices': range(20000), 'subdivision': True, 'subdivision_level': 4}, 16), 16)

    def test_copies_each_for_itself(self):
        ways = {'still': lambda u: placed(0, 9), 'spun': lambda u: placed(270 * u), 'moved': lambda u: placed(0, 4 * u), 'curved': lambda u: placed(0, 5 * u, 3 * u * u)}
        scene, given, _ = shot(ways, copies=True)
        held = scene['meshes'][0]['instances_steps']
        self.assertEqual([bool(steps) for steps in held], [False, True, False, True])
        self.assertEqual(given, 2)
        # An instancer takes one count of moments: the curve's are brought to the spun copy's.
        which, steps = motion_steps.of_copies(held)
        self.assertEqual(which, [1, 3])
        self.assertEqual(len(steps[0]), len(steps[1]))
        self.assertLess(far(steps[1][-1], ways['curved'](1.0)), 1e-9)
        self.assertLess(far(steps[1][7], ways['curved'](7 / (len(steps[1]) - 1))), .01)
        self.assertEqual(motion_steps.of_copies(held, [3, 0])[0], [0])


class WhatTheEnginesAreGiven(unittest.TestCase):
    def spun(self):
        scene, _, _ = shot({'part': lambda u: placed(270 * u, 1, 2, 3)})
        return scene['meshes'][0]

    def values(self, text):
        found = re.search(r'\["float_values_0"\] = \{([^}]*)\}', text)
        return [float(v) for v in found.group(1).split(',') if v.strip()]

    def test_the_scenes_text_names_the_mesh_and_gives_twelve_numbers_a_moment(self):
        mesh = self.spun()
        text = rdla.scene_text({'camera': {'matrix': list(IDENTITY), 'focal_mm': 50, 'film_mm': 36.0}, 'meshes': [mesh], 'lights': [], 'materials': {}, 'motion_steps': list(SHUTTER)})
        self.assertIn('UserData("/modo/xpu2/motion/modo/mesh/0") {', text)
        self.assertLess(text.index('RdlMeshGeometry("/modo/mesh/0")'), text.index('UserData("/modo/xpu2/motion/modo/mesh/0")'))
        values = self.values(text[text.index('/modo/xpu2/motion/modo/mesh/0'):])
        self.assertEqual(len(values), 12 * len(mesh['matrix_steps']))
        self.assertLess(far(values[:12], [1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 2, 3]), 1e-5)
        mesh.pop('matrix_steps')
        self.assertNotIn('/modo/xpu2/motion', rdla.scene_text({'camera': {'matrix': list(IDENTITY), 'focal_mm': 50, 'film_mm': 36.0}, 'meshes': [mesh], 'lights': [], 'materials': {}}))

    def test_an_instancers_copies_in_both_the_kits_ways(self):
        ways = {'still': lambda u: placed(0, 9), 'spun': lambda u: placed(270 * u)}
        scene, _, _ = shot(ways, copies=True)
        held = scene['meshes'][0]
        for paired, named, copy in ((True, '/modo/instances/0', '1'), (False, '/modo/instances/0/1', '0')):
            lines = []
            from moonray_modo.instance_motion import emit
            emit(held, 0, 'm', {'_paired_instance_motion': paired}, False, lines)
            text = '\n'.join(lines)
            self.assertEqual(text.count('UserData("/modo/xpu2/motion'), 1)
            self.assertIn('UserData("/modo/xpu2/motion%s") {' % named, text)
            self.assertIn('["int_values"] = {%s},' % copy, text.replace('{ ', '{').replace(' }', '}'))
            self.assertEqual(len(self.values(text)), 12 * len(held['instances_steps'][1]))

    def test_xpu2_reads_what_the_kit_writes(self):
        source = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('named="%s"' % motion_steps.NAMED, source)
        for name in ('int_values', 'float_values_0'):
            self.assertIn('"%s"' % name, source[source.index('motionSteps(const std::map'):][:1600])

    def test_the_preview_is_given_them_after_the_frames_place(self):
        held = packable()
        held['motion_steps'] = list(SHUTTER)
        steps = [placed(270 * k / 24) for k in range(25)]
        held['meshes'][0].update(instances=[steps[0], placed(0, 7)], instances_close=[steps[-1], placed(0, 8)], instances_frame=[steps[12], placed(0, 7.5)],
                                 instances_steps=[steps, None])
        payload, _, _ = moonlightipr_scene.pack(held, 320, 180)
        self.assertEqual(payload[:4], b'MLSp')
        row = lambda m: struct.pack('<12f', *moonlightipr_scene.transform(m))
        self.assertIn(row(steps[-1]) + row(steps[12]) + struct.pack('<I', 25) + b''.join(map(row, steps)), payload)
        self.assertIn(row(placed(0, 8)) + row(placed(0, 7.5)) + struct.pack('<I', 0), payload)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('0x%02x534c4d' % payload[3], loader)
        self.assertLess(loader.index('in.floats(instance.frameTransform, 12);'), loader.index('instance.steps.resize('))


class WhatFollowsAScene(unittest.TestCase):
    def test_a_part_that_only_its_moments_move_moves(self):
        still = {'camera': {}, 'meshes': [{'matrix': placed(0), 'matrix_close': placed(0)}]}
        self.assertFalse(motion.moves(still))
        self.assertTrue(motion.moves({'camera': {}, 'meshes': [dict(still['meshes'][0], matrix_steps=[placed(0), placed(90), placed(0)])]}))
        self.assertTrue(motion.moves({'camera': {}, 'meshes': [dict(still['meshes'][0], matrix_frame=placed(180))]}))

    def test_a_whole_turn_keeps_where_it_stands_at_the_frame(self):
        scene, _, _ = shot({'part': lambda u: placed(360 * u), 'still': lambda u: placed(0, 3)})
        self.assertLess(far(scene['meshes'][0]['matrix_frame'], placed(180)), 1e-9)
        self.assertNotIn('matrix_frame', scene['meshes'][1])

    def test_other_moments_are_another_scene(self):
        mesh = {'identity': 'a', 'matrix': placed(0), 'matrix_steps': [placed(0), placed(90), placed(180)]}
        other = dict(mesh, matrix_steps=[placed(0), placed(91), placed(180)])
        self.assertEqual(scene_digest.HEAVY.count('matrix_steps'), 1)
        self.assertNotEqual(scene_digest.digest({'meshes': [mesh]}), scene_digest.digest({'meshes': [other]}))
        self.assertEqual(scene_digest.digest({'meshes': [mesh]}), scene_digest.digest({'meshes': [dict(mesh, matrix_steps=[list(m) for m in mesh['matrix_steps']])]}))

    def test_a_drag_lets_go_of_them(self):
        for copies in (False, True):
            scene, _, _ = shot({'part': lambda u: placed(270 * u)}, copies=copies)
            with mock.patch.dict(sys.modules, {'moonray_modo.host': types.SimpleNamespace(world_matrix=lambda item: placed(10, 5))}):
                incremental.refresh_transforms(types.SimpleNamespace(item=lambda name: name), scene, {'part'})
            mesh = scene['meshes'][0]
            if copies:
                self.assertEqual(mesh['instances_steps'], [None])
                self.assertEqual(mesh['instances'], [placed(10, 5)])
            else:
                self.assertNotIn('matrix_steps', mesh)
                self.assertEqual(mesh['matrix'], placed(10, 5))

    def test_a_copy_written_as_a_mesh_of_its_own_takes_its_moments(self):
        scene, _, _ = shot({'still': lambda u: placed(0, 9), 'spun': lambda u: placed(270 * u)}, copies=True)
        made = list(geometry.render_meshes(scene['meshes'], expand_instances=True))
        self.assertEqual([bool(mesh.get('matrix_steps')) for mesh in made], [False, True])
        self.assertFalse(any('instances_steps' in mesh for mesh in made))

    def test_a_scale_taken_into_the_points_is_taken_out_of_them(self):
        size = 100.0
        mesh = {'name': 'a', 'identity': 'a', 'vertices': [[v * .01 for v in p] for p in BOX], 'faces': [[0, 1, 2]], 'material': 'm', 'matrix': placed(0, scale=size),
                'matrix_close': placed(270, scale=size), 'matrix_steps': [placed(270 * k / 24, scale=size) for k in range(25)]}
        made = instance_scale._single(mesh)
        baked = made['baked_instance_scale']
        for held, was in zip(made['matrix_steps'], mesh['matrix_steps']):
            point = made['vertices'][3]
            self.assertLess(far(motion_steps._placed([point], held)[0], motion_steps._placed([mesh['vertices'][3]], was)[0]), 1e-6)
        self.assertNotEqual(baked, 1.0)


if __name__ == '__main__':
    unittest.main()
