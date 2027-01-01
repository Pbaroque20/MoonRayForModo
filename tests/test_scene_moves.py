# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light or an object pulled under realtime: its steps are where it now stands and nothing else (scene_moves.py). Up to 2026-12-30
each was the whole scene written and compared, and gave up the one still being written."""
import copy
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
from moonray_modo import motion_steps, rdla, scene_moves  # noqa: E402
from moonray_modo.scene_delta import difference  # noqa: E402
from test_edits_at_once import _function, quad, snapshot  # noqa: E402
from test_bucket_settings import persistent_session  # noqa: E402


def at(x, y=0.0, z=0.0, size=(1.0, 1.0, 1.0), turn=0.0):
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return [c * size[0], 0.0, -s * size[0], 0.0, 0.0, size[1], 0.0, 0.0, s * size[2], 0.0, c * size[2], 0.0, x, y, z, 1.0]


def scene(**more):
    """Two objects, a Modo light, a MoonRay one of uneven scale, a cloud of points."""
    held = snapshot(0.0, _xpu2_drag=True)
    for index, mesh in enumerate(held['meshes']):
        mesh.update(identity='mesh%03d' % index, matrix=at(index))
    held['lights'] = [{'identity': 'light1', 'name': 'Key', 'kind': 'SphereLight', 'matrix': at(2, 1), 'color': [1, 1, 1], 'intensity': 3.0, 'radius': 0.1}]
    held['entities'] = [{'identity': 'lamp', 'name': 'Lamp', 'class': 'SphereLight', 'matrix': at(3, 1, 0, (1.0, 2.0, 1.0), 20), 'parameters': {'intensity': 5.0}},
                        {'identity': 'soft', 'name': 'Soft', 'class': 'RectLight', 'matrix': at(-3, 1, 0, (1.0, 2.0, 1.0), 20), 'parameters': {'intensity': 5.0}}]
    held.update(more)
    return held


def moved(held, *what, by=0.25, kind='matrix'):
    """The scene a step reads (incremental.move_only): its meshes copied, what moved with another place, all else the same."""
    out = dict(held, meshes=[dict(mesh) for mesh in held['meshes']])

    def placed(record):
        there = list(record['matrix'])
        there[12] += by
        return dict(record, matrix=there)
    for name in what:
        for key in ('meshes', 'lights', 'entities'):
            if any(record.get('identity') == name for record in out[key]):
                out[key] = [placed(record) if record.get('identity') == name else record for record in out[key]]
        if name == 'cam':
            out['camera'] = placed(out['camera'])
    return out


def text(held, width=640, height=360):
    return rdla.scene_text(held, width, height)


class Learned(unittest.TestCase):
    """What a step changed, found again among the scene's records."""

    def step(self, *what):
        before = scene()
        now = moved(before, *what)
        return before, now, difference(text(before), text(now))

    def test_every_kind_of_thing_that_is_pulled(self):
        for what in (('mesh001',), ('light1',), ('lamp',), ('soft',), ('mesh000', 'mesh001', 'light1', 'lamp'), ('cam', 'lamp')):
            before, now, delta = self.step(*what)
            places = scene_moves.learn(delta, now)
            self.assertIsNotNone(places, (what, delta))
            self.assertEqual(len(places.entries), len(what))
            # The next step: what a whole writing of it would find changed, to the letter.
            after = moved(now, *what, by=0.5)
            self.assertTrue(places.alone(now, after), what)
            found, whole = places.text(after), difference(text(now), text(after))
            blocks = lambda edit: sorted(match.group(0) for match in scene_moves.BLOCK.finditer(edit))
            self.assertEqual(blocks(found), blocks(whole), what)

    def test_the_pictures_size_with_it(self):
        before = scene()
        now = moved(before, 'lamp')
        places = scene_moves.learn(difference(text(before), text(now, 700, 400)), now)
        self.assertEqual([entry[0] for entry in places.entries], ['SphereLight("/modo/entity/lamp")'])

    def test_the_renders_own_file_names_are_no_change(self):
        """Each pass names its files anew (render._begin_pass): in Modo's window no drag was learned from at first."""
        before = scene()
        now = moved(before, 'lamp')
        now['preview_buffer_files'] = {'beauty': 'C:/Temp/Kit-1/bbbb2222.beauty.exr'}
        delta = difference(text(before), text(now))
        self.assertIn('bbbb2222', delta)
        self.assertEqual([entry[0] for entry in scene_moves.learn(delta, now).entries], ['SphereLight("/modo/entity/lamp")'])

    def test_not_where_anything_else_changed(self):
        before = scene()
        now = moved(before, 'lamp')
        now['entities'] = [dict(now['entities'][0], parameters={'intensity': 6.0}), now['entities'][1]]
        self.assertIsNone(scene_moves.learn(difference(text(before), text(now)), now))
        bent = moved(before, 'mesh000')
        bent['meshes'][0]['vertices'] = [[v[0], v[1], v[2] + 1.0] for v in bent['meshes'][0]['vertices']]
        self.assertIsNone(scene_moves.learn(difference(text(before), text(bent)), bent))
        self.assertIsNone(scene_moves.learn(None, now))
        self.assertIsNone(scene_moves.learn('', now))
        # A place that is not written again to the letter is not sent as though it were.
        self.assertIsNone(scene_moves.learn('SphereLight("/modo/entity/lamp") {\n  ["node_xform"] = Mat4(1),\n}\n', now))
        self.assertIsNone(scene_moves.learn('SphereLight("/modo/entity/nobody") {\n  ["node_xform"] = Mat4(1),\n}\n', now))


class Alone(unittest.TestCase):
    """Whether a step differs from the one before in those places, and in nothing else."""

    def setUp(self):
        self.before = scene()
        self.now = moved(self.before, 'lamp', 'mesh001')
        self.places = scene_moves.learn(difference(text(self.before), text(self.now)), self.now)

    def test_a_step(self):
        self.assertTrue(self.places.alone(self.now, moved(self.now, 'lamp', 'mesh001')))
        self.assertTrue(self.places.alone(self.now, moved(self.now, 'lamp')))
        self.assertTrue(self.places.alone(self.now, dict(moved(self.now, 'lamp'), _evaluated_data={'surfaces': []}, warnings=self.now.get('warnings', [])) if 'warnings' in self.now else moved(self.now, 'lamp')))
        # What is equal, though made anew, is no change.
        self.assertTrue(self.places.alone(dict(self.now, display={'view': 'aces'}), dict(moved(self.now, 'lamp'), display={'view': 'aces'})))

    def test_anything_else(self):
        step = moved(self.now, 'lamp')
        others = {
            'another object': moved(step, 'mesh000'), 'another light': moved(step, 'light1'), 'the camera': moved(step, 'cam'),
            'a value': dict(step, entities=[dict(step['entities'][0], parameters={'intensity': 9.0}), step['entities'][1]]),
            'its points': dict(step, meshes=[step['meshes'][0], dict(step['meshes'][1], vertices=[list(v) for v in step['meshes'][1]['vertices']] * 8)]),
            'an object more': dict(step, meshes=step['meshes'] + [quad('c')]), 'an object less': dict(step, meshes=step['meshes'][:1]),
            'the display': dict(step, display={'view': 'aces'}), 'something gone': {key: value for key, value in step.items() if key != 'lights'},
        }
        for what, other in others.items():
            self.assertFalse(self.places.alone(self.now, other), what)

    def test_copies_stand_where_they_did(self):
        """An object's copies are listed anew at each step (incremental.refresh_transforms)."""
        places = [at(0), at(1)]
        held = dict(self.now, meshes=[dict(self.now['meshes'][0], instances=places, instance_ids=['a', 'b']), self.now['meshes'][1]])
        still = moved(held, 'lamp')
        still['meshes'][0]['instances'] = list(places)
        self.assertTrue(self.places.alone(held, still))
        still['meshes'][0]['instances'] = [places[0], at(5)]
        self.assertFalse(self.places.alone(held, still))


class LetGo(unittest.TestCase):
    """The release, compared with the text there was before the steps."""

    def test_where_it_was_let_go_goes_whatever_the_text_says(self):
        before = scene()
        first = moved(before, 'lamp')
        places = scene_moves.learn(difference(text(before), text(first)), first)
        applied = {'text': text(first), 'places': places}
        # Let go exactly where the first step had it: no difference between the texts, and the session at the last step.
        delta = difference(applied['text'], text(first))
        self.assertNotIn('node_xform', delta)
        self.assertEqual(scene_moves.settled(delta, applied, first).strip(), places.text(first).strip())
        # Elsewhere: once, not twice.
        last = moved(first, 'lamp')
        settled = scene_moves.settled(difference(applied['text'], text(last)), applied, last)
        self.assertEqual(settled.count('["node_xform"]'), 1)
        # With no steps before it, and where the whole scene goes, nothing is added.
        self.assertEqual(scene_moves.settled('x', {'text': ''}, last), 'x')
        self.assertIsNone(scene_moves.settled(None, applied, last))

    def test_the_session_makes_it_so_too(self):
        """persistent._change: an edit made against the scene applied since the writer began."""
        change = _function('persistent.py', '_change', difference=difference, change=None)
        first = moved(scene(), 'lamp')
        places = scene_moves.learn(difference(text(scene()), text(first)), first)
        request = {'text': text(first), 'again': (first, 640, 360)}
        delta, lists = change({'text': text(first), 'places': places}, request, False)
        self.assertIn('SphereLight("/modo/entity/lamp")', delta)
        self.assertNotIn('node_xform', change({'text': text(first)}, request, False)[0])


class Remembered(unittest.TestCase):
    """The same thing pulled again: its first step is known from the drag before (scene_moves.Known)."""

    def written(self, held, name, **more):
        """The arguments a render's text is written with, its files named anew (render._begin_pass)."""
        files = {'preview_buffer_files': {'beauty': 'C:/Temp/Kit-1/%s.beauty.exr' % name}, '_rhea_outputs': 'C:/Temp/Kit-1/%s.rhea.exr' % name}
        return (dict(held, **files, **more), 640, 360, 8, None, None)

    def setUp(self):
        self.stood = scene()
        self.first = moved(self.stood, 'lamp')
        self.places = scene_moves.learn(difference(text(self.stood), text(self.first)), self.first)
        self.known = scene_moves.Known()
        self.known.keep(self.places, self.written(self.stood, 'aaaa1111'), self.written(self.first, 'bbbb2222'))
        self.rest = moved(self.first, 'lamp', by=2.0)       # where it was let go

    def find(self, stood, step, left=None, **more):
        return self.known.find(self.written(stood, 'cccc3333'), self.written(step, 'dddd4444', **more), left)

    def test_pulled_again(self):
        again = moved(self.rest, 'lamp', by=-0.5)
        places = self.find(self.rest, again)
        self.assertIs(places, self.places)
        blocks = lambda edit: sorted(match.group(0) for match in scene_moves.BLOCK.finditer(edit))
        self.assertEqual(blocks(places.text(again)), blocks(difference(text(self.rest), text(again))))
        # Whatever else was put elsewhere between the two.
        shifted = moved(self.rest, 'mesh000', 'cam', by=3.0)
        self.assertIs(self.find(shifted, moved(shifted, 'lamp')), self.places)

    def test_nothing_else(self):
        again = moved(self.rest, 'lamp')
        self.assertIsNone(self.find(self.rest, moved(again, 'mesh000')))
        self.assertIsNone(self.find(self.rest, moved(self.rest, 'light1')))
        self.assertIsNone(self.known.find(None, self.written(again, 'dddd4444')))
        # The scene another since, both before and in the drag: what follows from a thing's place may be another too.
        for what, change in {
            'a value': lambda s: dict(s, entities=[s['entities'][0], dict(s['entities'][1], parameters={'intensity': 9.0})]),
            'its points': lambda s: dict(s, meshes=[dict(s['meshes'][0], vertices=[list(v) for v in s['meshes'][0]['vertices']] * 9), s['meshes'][1]]),
            'an object more': lambda s: dict(s, meshes=s['meshes'] + [quad('c')]),
            'a setting': lambda s: dict(s, scene_scale=0.25),
        }.items():
            self.assertIsNone(self.find(change(self.rest), change(again)), what)
        # Another size of picture, other files of it.
        small = self.written(again, 'dddd4444')[:1] + (320, 180, 8, None, None)
        self.assertIsNone(self.known.find(self.written(self.rest, 'cccc3333'), small))
        more = {'preview_buffer_files': {'beauty': 'C:/Temp/Kit-1/dddd4444.beauty.exr', 'depth': 'C:/Temp/Kit-1/dddd4444.depth.exr'}}
        self.assertIsNone(self.known.find(self.written(self.rest, 'cccc3333'), (dict(self.written(again, 'dddd4444')[0], **more),) + small[1:]))

    def test_what_other_steps_left_elsewhere(self):
        """A drag of one thing begun before another's release was written: the session has that where its last step was."""
        again = moved(self.rest, 'lamp')
        other = moved(self.rest, 'mesh000')
        others = scene_moves.learn(difference(text(self.rest), text(other)), other)
        self.assertIsNone(self.find(self.rest, again, others))
        self.assertIs(self.find(self.rest, again, self.places), self.places)

    def test_a_scene_that_is_no_more_is_let_go(self):
        self.known.trim(self.written(self.rest, 'eeee5555'))
        self.assertEqual(len(self.known.held), 1)
        bent = dict(self.rest, meshes=[dict(self.rest['meshes'][0], vertices=[list(v) for v in self.rest['meshes'][0]['vertices']] * 9), self.rest['meshes'][1]])
        self.known.trim(self.written(bent, 'ffff6666'))
        self.assertEqual(self.known.held, [])
        # One of each kind, and a few kinds.
        for k in range(20):
            self.known.keep(scene_moves.Places([('Lamp("%d")' % (k % 11), 'entities', k % 11)]), ({},), ({},))
        self.assertEqual(len(self.known.held), self.known.MOST)
        self.assertEqual(self.known.held[-1][0].entries[0][2], 19 % 11)

    def test_the_first_step_goes_so(self):
        source = (PACKAGE / 'render.py').read_text(encoding='utf-8')
        begin = source[source.index('                # The first step of a drag of lights or objects, nothing but places') - 400:source.index('            if self.using_session:\n                # A render by the MoonRay kept loaded')]
        self.assertIn("getattr(self.session,'sent',None) is None", begin)       # (an edit still on its way is not in the text)
        self.assertIn('written=stood,places=places,lists=lists)', begin)
        self.assertIn('self.moves=(self.session_serial,places)', begin)
        submit = (PACKAGE / 'persistent.py').read_text(encoding='utf-8')
        self.assertIn("if (prepared or {}).get('places') is not None:request['places']=prepared['places']", submit)


class Skies(unittest.TestCase):
    """An environment's picture turned (incremental.environments_turned): its light's place alone, as the scene written whole has it."""

    LAYER = {'kind': 'image', 'layer_identity': 'picture', 'effect': 'envColor', 'path': 'sky.exr', 'image_channel': 'ignore', 'opacity': 1.0, 'blend': 'normal', 'matrix': at(0, turn=15)}
    ALONE = dict(LAYER, identity='env', name='Environment', intensity=3.0)
    STACK = {'kind': 'stack', 'identity': 'env', 'name': 'Environment', 'intensity': 2.0,
             'layers': [dict(LAYER, opacity=.5), {'kind': 'color', 'layer_identity': 'plain', 'effect': 'envColor', 'color': [.2, .2, .2], 'opacity': 1.0, 'blend': 'normal'}]}
    ARGUMENTS = (640, 360, 8, None, None)

    def setUp(self):
        from moonray_modo import environments
        self.made = mock.patch.object(environments, '_guarded', lambda make, environment, what: 'made of %s' % what)
        self.made.start()
        self.addCleanup(self.made.stop)

    def turned(self, held, degrees):
        out = []
        for environment in held['environments']:
            if environment['kind'] == 'stack':
                out.append(dict(environment, layers=[dict(layer, matrix=at(0, turn=degrees)) if 'matrix' in layer else layer for layer in environment['layers']]))
            else:
                out.append(dict(environment, matrix=at(0, turn=degrees)) if 'matrix' in environment else environment)
        return dict(held, environments=out)

    def test_told_from_the_scenes_and_written_as_the_whole_scene_has_it(self):
        for environment in (self.ALONE, self.STACK):
            stood = scene(environments=[{'kind': 'constant', 'identity': 'dome', 'intensity': 1.0, 'zenith': [1, 1, 1]}, environment])
            step = self.turned(stood, 40)
            places = scene_moves.supposed((stood,) + self.ARGUMENTS, (step,) + self.ARGUMENTS, text(stood))
            self.assertIsNotNone(places, environment['kind'])
            self.assertEqual(places.entries, (('EnvLight("/modo/environment/scene/1")', 'environments', 1),))
            blocks = lambda edit: sorted(match.group(0) for match in scene_moves.BLOCK.finditer(edit))
            delta = difference(text(stood), text(step))
            self.assertEqual(blocks(places.text(step)), blocks(delta))
            self.assertEqual(scene_moves.learn(delta, step).entries, places.entries)
            # The next step goes on from this one, one with a brighter lamp does not.
            after = self.turned(step, 65)
            self.assertTrue(places.alone(step, after))
            self.assertNotEqual(places.text(after), places.text(step))
            self.assertFalse(places.alone(step, dict(after, environments=[after['environments'][0], dict(after['environments'][1], intensity=9.0)])))

    def test_a_stack_turned_through_its_rest_keeps_its_place(self):
        """At rest it is written with no place at all (environment_layers.held_placement): in a step it has one."""
        stood = scene(environments=[self.STACK])
        self.assertNotIn('node_xform', text(self.turned(stood, 0)).split('EnvLight("/modo/environment/scene/0") {')[1].split('})')[0])
        places = scene_moves.supposed((stood,) + self.ARGUMENTS, (self.turned(stood, 5),) + self.ARGUMENTS, text(stood))
        self.assertIn('Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)', places.text(self.turned(stood, 0)))

    def test_one_that_is_baked_anew_is_written_whole(self):
        sky = dict(self.STACK, layers=[self.STACK['layers'][0], {'kind': 'grad4', 'layer_identity': 'sky', 'effect': 'envColor', 'opacity': 1.0, 'blend': 'normal', 'zenith': [0, 0, 1], 'sky': [0, 0, 1],
                                                                 'ground': [0, 0, 0], 'nadir': [0, 0, 0], 'sky_exponent': 4.0, 'ground_exponent': 4.0}])
        stood = scene(environments=[sky])
        self.assertIsNone(scene_moves.supposed((stood,) + self.ARGUMENTS, (self.turned(stood, 40),) + self.ARGUMENTS, text(stood)))


class Supposed(unittest.TestCase):
    """The very first drag of a thing: what its first step moves told from the two scenes and the text that stands, and never said where
    the scene written whole would say more."""

    ARGUMENTS = (640, 360, 8, None, None)

    def suppose(self, stood, step, words=None):
        return scene_moves.supposed((stood,) + self.ARGUMENTS, (step,) + self.ARGUMENTS, text(stood) if words is None else words)

    def check(self, stood, *what, by=0.4):
        """The Places supposed, or None; where there are any, they are the whole of what a writing of the step finds changed."""
        step = moved(stood, *what, by=by)
        places, delta = self.suppose(stood, step), difference(text(stood), text(step))
        if places is not None:
            blocks = lambda edit: sorted(match.group(0) for match in scene_moves.BLOCK.finditer(edit))
            self.assertIsNotNone(delta, what)
            self.assertEqual(blocks(places.text(step)), blocks(delta), what)
        return places

    def test_what_is_pulled(self):
        for what in (('mesh001',), ('light1',), ('lamp',), ('soft',), ('mesh000', 'mesh001', 'light1', 'lamp')):
            places = self.check(scene(), *what)
            self.assertIsNotNone(places, what)
            self.assertEqual(len(places.entries), len(what))

    def test_a_mesh_that_shines_goes_with_its_light(self):
        places = self.check(scene(production={'objects': {'mesh001': {'mesh_light': True}}}), 'mesh001')
        self.assertEqual([entry[0] for entry in places.entries], ['RdlMeshGeometry("/modo/mesh/1")', 'RdlMeshGeometry("/modo/meshLight/geometry/1")'])

    def test_a_light_with_something_of_its_own_is_written_whole(self):
        """Its filters stand where it does (light_filters, ies_lights), its shape too (a Mesh Light's), and an object's steps through the shutter."""
        held = scene()
        for name in ('/modo/light/light1/cookie', '/modo/light/light1/geometry'):
            words = text(held) + '\nCookieLightFilter("%s") {\n  ["node_xform"] = Mat4(1),\n}\n' % name
            self.assertIsNone(self.suppose(held, moved(held, 'light1'), words), name)
            self.assertIsNotNone(self.suppose(held, moved(held, 'lamp'), words))
        for after in ('/modo/mesh/1/steps', motion_steps.NAMED + '/modo/mesh/1'):
            words = text(held) + '\nUserData("%s") {\n}\n' % after
            self.assertIsNone(self.suppose(held, moved(held, 'mesh001'), words), after)
            self.assertIsNotNone(self.suppose(held, moved(held, 'mesh000'), words), after)
        shape = dict(quad('shape'), matrix=at(2, 1))
        lit = scene(lights=[dict(scene()['lights'][0], kind='MeshLight', shape=shape)])
        self.assertIsNone(self.check(lit, 'light1'))

    def test_a_mesh_with_values_at_its_points_and_corners(self):
        """They are named after it and go nowhere with it. 2027-01-01: every mesh with texture coordinates had its first pull written and compared
        whole, and Modo's thread waited for it."""
        held = scene()
        for name in ('uv_sets', 'point_attributes', 'attributes'):
            meshes = list(held['meshes'])
            at_ = next(k for k, mesh in enumerate(meshes) if mesh['identity'] == 'mesh001')
            corners, points = sum(len(face) for face in meshes[at_]['faces']), len(meshes[at_]['vertices'])
            own = {'uv_sets': {'Texture': [(0.25, 0.5)] * corners}, 'point_attributes': {'Weight': {'kind': 'float', 'values': [(0.5,)] * points}}, 'attributes': [{'name': 'seed', 'type': 'float', 'value': 3.0}]}[name]
            meshes[at_] = dict(meshes[at_], **{name: own})
            stood = dict(held, meshes=meshes)
            self.assertIn('"/modo/mesh/1/', text(stood), name)
            places = self.check(stood, 'mesh001')
            self.assertIsNotNone(places, name)
            self.assertEqual([entry[0] for entry in places.entries], ['RdlMeshGeometry("/modo/mesh/1")'], name)

    def test_a_sun_that_rain_or_clouds_go_by(self):
        sun = dict(scene()['lights'][0], kind='DistantLight')
        self.assertIsNotNone(self.check(scene(lights=[sun]), 'light1'))
        cloud = {'identity': 'fog', 'name': 'Fog', 'class': 'FogVolume', 'matrix': at(0), 'parameters': {}}
        held = scene(lights=[sun])
        self.assertIsNone(self.suppose(dict(held, entities=held['entities'] + [cloud]), moved(dict(held, entities=held['entities'] + [cloud]), 'light1'), text(held)))

    def test_the_text_is_not_read_where_something_else_is_another(self):
        """A Render Boolean's first step had it read through for each of its cut faces, 60 ms of Modo's thread, and was none of these (2027-01-01)."""
        class Text(str):
            def find(self, *what):
                raise AssertionError('read')
            count = __contains__ = find
        held = dict(scene(), render_booleans=[{'identity': 'cutter', 'matrix': at(0)}])
        words = Text(text(held))
        step = dict(moved(held, 'mesh001'), render_booleans=[{'identity': 'cutter', 'matrix': at(1)}])
        self.assertIsNone(self.suppose(held, step, words))
        with self.assertRaisesRegex(AssertionError, 'read'):
            self.suppose(held, moved(held, 'mesh001'), words)

    def test_a_name_that_begins_another(self):
        """/modo/mesh/1 is not /modo/mesh/12, whatever is named after that one."""
        held = scene()
        words = text(held) + '\nCookieLightFilter("/modo/mesh/12/cookie") {\n}\nRdlMeshGeometry("/modo/mesh/12") {\n  ["node_xform"] = Mat4(1),\n}\n'
        self.assertIsNotNone(self.suppose(held, moved(held, 'mesh001'), words))
        # Twice there, it is not told which is meant.
        self.assertIsNone(self.suppose(held, moved(held, 'mesh001'), words + '\nRdlMeshGeometry("/modo/mesh/1") {\n  ["node_xform"] = Mat4(1),\n}\n'))

    def test_not_where_anything_else_is_another(self):
        held = scene()
        step = moved(held, 'lamp')
        self.assertIsNone(self.suppose(held, dict(step, scene_scale=0.5)))
        self.assertIsNone(self.suppose(held, dict(step, entities=[dict(step['entities'][0], parameters={'intensity': 6.0}), step['entities'][1]])))
        self.assertIsNone(self.suppose(held, held))
        self.assertIsNone(scene_moves.supposed((held,) + self.ARGUMENTS, (step, 320, 180, 8, None, None), text(held)))
        # Nor where the text that stands has it otherwise than the scene, or not at all.
        self.assertIsNone(self.suppose(held, step, text(moved(held, 'lamp', by=9))))
        self.assertIsNone(self.suppose(held, step, ''))
        self.assertIsNone(self.suppose(held, step, text(held) * 2))
        cloud = {'identity': 'fog', 'name': 'Fog', 'class': 'FogVolume', 'matrix': at(0), 'parameters': {}}
        volume = dict(held, entities=held['entities'] + [cloud])
        self.assertIsNone(self.suppose(volume, moved(volume, 'fog'), text(held)))

    def test_known_from_then_on_and_looked_over_at_the_release(self):
        known, held = scene_moves.Known(), scene()
        written = lambda one: (one,) + self.ARGUMENTS
        step, words = moved(held, 'lamp'), text(held)
        places = known.find(written(held), written(step), None, words)
        self.assertEqual([entry[0] for entry in places.entries], ['SphereLight("/modo/entity/lamp")'])
        self.assertIs(known.find(written(held), written(step)), places)         # (the next drag needs no text)
        self.assertIsNone(known.find(written(held), written(moved(held, 'soft')), places, words))       # another's last step still stands
        rest = moved(held, 'lamp', by=3.0)
        known.look_over(places, difference(words, text(rest)), written(rest))
        self.assertIs(known.find(written(rest), written(moved(rest, 'lamp'))), places)
        # More was another than where it stands: written whole from then on, until the scene is another.
        followed = dict(rest, lights=[dict(rest['lights'][0], intensity=9.0)])
        known.look_over(places, difference(words, text(followed)), written(followed))
        self.assertIsNone(known.find(written(followed), written(moved(followed, 'lamp')), None, text(followed)))
        known.trim(written(followed))
        self.assertIsNone(known.find(written(followed), written(moved(followed, 'lamp')), None, text(followed)))
        edited = dict(followed, scene_scale=0.5)
        known.trim(written(edited))
        self.assertIsNotNone(known.find(written(edited), written(moved(edited, 'lamp')), None, text(edited)))


class Handed(unittest.TestCase):
    """render.Renderer.step and its way there."""

    def renderer(self, **more):
        before = scene()
        first = moved(before, 'lamp')
        places = scene_moves.learn(difference(text(before), text(first)), first)
        handed = []
        session = SimpleNamespace(applied={'id': 6, 'written': ('before the drag',)}, latest={'id': 7, 'again': (first, 640, 360)}, xpu2_active=True,
                                  step=lambda serial, prepared: handed.append((serial, prepared)) or True)
        r = SimpleNamespace(closed=False, canceled=False, pending=None, using_session=True, phase='render', writer=None, gather=None, session=session,
                            session_serial=7, generation=20, active={'snapshot': first, 'width': 640, 'generation': 20}, drag_steps={7: first},
                            process=SimpleNamespace(state=lambda: 0), progress_state=None, session_files={}, current_base='base', moves=(7, places),
                            _held_notes=lambda: 'notes', _started=lambda: None)
        r.__dict__.update(more)
        step = _function('render.py', 'step', QtCore=SimpleNamespace(QProcess=SimpleNamespace(NotRunning=0)), rdla=rdla)
        return r, first, places, handed, lambda held, earlier: step(r, held, earlier)

    def test_where_it_now_stands(self):
        r, first, places, handed, step = self.renderer()
        second = moved(first, 'lamp')
        self.assertTrue(step(second, first))
        serial, prepared = handed[0]
        self.assertEqual((serial, prepared['delta'], prepared['absolute'], prepared['places']), (8, places.text(second) + rdla.size_delta(640, 360), True, places))
        self.assertIs(prepared['again'][0]['entities'], second['entities'])     # what a whole writing would take
        self.assertEqual(r.moves, (8, places))
        third = moved(second, 'lamp')
        self.assertTrue(step(third, second))
        self.assertEqual(handed[1][1]['delta'], places.text(third) + rdla.size_delta(640, 360))

    def test_the_long_way_where_anything_else_moves(self):
        r, first, places, handed, step = self.renderer()
        self.assertFalse(step(moved(first, 'mesh000'), first))
        self.assertFalse(step(dict(moved(first, 'lamp'), _xpu2_drag=False), first))
        for name, value in (('moves', None), ('moves', (6, places)), ('writer', object())):
            r, first, _, handed, step = self.renderer(**{name: value})
            self.assertFalse(step(moved(first, 'lamp'), first), name)
        self.assertEqual(handed, [])

    def test_a_step_being_written_is_not_given_up_for_the_next(self):
        begin = _function('render.py', '_begin_pending')
        for asked, writing, given_up in ((True, True, False), (True, False, True), (False, True, True), (False, False, True)):
            writer = SimpleNamespace(abandoned=False, context=({}, {'_xpu2_drag': writing}))
            begin(SimpleNamespace(closed=False, pending={'snapshot': {'_xpu2_drag': asked}}, writer=writer))
            self.assertEqual(writer.abandoned, given_up, (asked, writing))
        source = (PACKAGE / 'render.py').read_text(encoding='utf-8')
        written = source[source.index('    def _written(self):'):source.index('    def _pass_ready(self')]
        self.assertLess(written.index('self._pass_ready(*worker.context'), written.index("if not self.step(request['snapshot'], self.active['snapshot']):"))

    def test_the_session_keeps_what_the_steps_moved(self):
        Session = persistent_session()
        state = SimpleNamespace(closed=False, stopping=False, running=lambda: True, idle=SimpleNamespace(cancel=lambda: None), latest={'id': 7, 'drag': True, 'text': 't'},
                                sent={'id': 7}, command_channel=None, scene_memory=True, applied={'id': 6})
        prepared = {'delta': 'here', 'again': ('scene',), 'written': ('whole',), 'absolute': True, 'places': 'these'}
        self.assertTrue(Session.step(state, 8, prepared))
        self.assertEqual(state.latest['places'], 'these')
        # (The camera's step after it in the same drag: what was moved before it still is not where the text has it.)
        self.assertTrue(Session.step(state, 9, dict(prepared, places=None)))
        self.assertEqual(state.latest['places'], 'these')


if __name__ == '__main__':
    unittest.main()
