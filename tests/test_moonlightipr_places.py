# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Each material keeps its place in the table MoonLightIPR is sent for as long as a preview follows the scene (text_numbers.places). A mesh has its
faces' materials by those places: numbered by their order alone, a material given to a cube moved the others along, and all of a car's meshes were
sent and built again, 4 s of the 7 until it was seen (the user, 2026-12-31: "these optimizations should also apply to moonlightIPR")."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_scene, text_numbers  # noqa: E402
from test_moonlightipr import scene  # noqa: E402


def made(tags, open_scene='scene 7'):
    """A mesh for each tag, its faces in the material of that tag."""
    held = scene()
    mesh = held['meshes'][0]
    held['materials'] = dict({tag: {'color': [ord(tag[0]) / 128, .5, .2], 'roughness': .3} for tag in tags}, **{'': {'color': [.5] * 3}})
    held['meshes'] = [dict(copy.deepcopy(mesh), name=tag, identity='mesh ' + tag, material='', face_materials=[tag] * len(mesh['faces']),
                           vertices=[[x + 3 * ord(tag[0]), y, z] for x, y, z in mesh['vertices']]) for tag in tags]
    return dict(held, _numbers=open_scene) if open_scene else held


def keys(held, known=()):
    return moonlightipr_scene.pack(held, 320, 180, .2, known)[1]


class Places(unittest.TestCase):
    def setUp(self):
        text_numbers._held.clear()
        moonlightipr_scene._MATERIALS_HELD.clear()
        self.addCleanup(text_numbers._held.clear)
        self.addCleanup(moonlightipr_scene._MATERIALS_HELD.clear)

    def test_kept_and_taken_over(self):
        held = {'_numbers': 'scene 7'}
        places = lambda *names: text_numbers.places(held, 'materials here', names)
        self.assertEqual(places('b', 'd'), [0, 1])
        self.assertEqual(places('a', 'b', 'c', 'd'), [2, 0, 3, 1])
        self.assertEqual(places('a', 'c', 'd'), [2, 3, 1])
        self.assertEqual(places('a', 'c', 'd', 'e'), [2, 3, 1, 0])          # the place of the one that is gone
        self.assertEqual(text_numbers.places({'_numbers': 'scene 8'}, 'materials here', ['a', 'c']), [0, 1])
        self.assertEqual(text_numbers.places({}, 'materials here', ['x', 'a', 'c']), [0, 1, 2])

    def test_one_more_leaves_the_other_meshes_as_they_are(self):
        first = keys(made(['paint', 'tyre']))
        more = keys(made(['added', 'paint', 'tyre']), first)
        self.assertLess(set(first), set(more))
        self.assertEqual(len(set(more) - set(first)), 1)
        # By their order, as before and wherever nothing follows the scene, all of them were others.
        alone = keys(made(['paint', 'tyre'], None))
        self.assertFalse(set(alone) & set(keys(made(['added', 'paint', 'tyre'], None))))
        # Taken away again, or renamed.
        self.assertEqual(set(keys(made(['paint', 'tyre']), more)), set(first))
        self.assertLess({key for key in keys(made(['paint', 'glass']), first)} - set(first), set(keys(made(['paint', 'glass']))))

    def test_the_first_scene_is_packed_as_ever(self):
        self.assertEqual(moonlightipr_scene.pack(made(['paint', 'tyre']), 320, 180, .2)[0], moonlightipr_scene.pack(made(['paint', 'tyre'], None), 320, 180, .2)[0])

    def test_each_record_is_in_its_place(self):
        records = {}
        compiled = moonlightipr_scene._materials_compiled

        def seen(*arguments):
            records['made'], records['index'] = compiled(*arguments), arguments[-1]
            return records['made']
        moonlightipr_scene._materials_compiled = seen
        self.addCleanup(setattr, moonlightipr_scene, '_materials_compiled', compiled)
        keys(made(['paint', 'tyre']))
        before, places = list(records['made']), dict(records['index'])
        self.assertEqual(len(before), 3)
        keys(made(['added', 'paint', 'tyre', 'wheel']))
        for tag in ('', 'paint', 'tyre'):
            self.assertEqual((records['index'][tag], records['made'][places[tag]]), (places[tag], before[places[tag]]))
        self.assertEqual(len(records['made']), 5)
        keys(made(['added', 'tyre', 'wheel']))              # a place without a material: there is a record in it all the same
        self.assertEqual(len(records['made']), 5)
        self.assertEqual(records['made'][places['tyre']], before[places['tyre']])
        self.assertTrue(all(records['made']))

    def test_the_session_marks_every_scene(self):
        session = (Path(moonlightipr_scene.__file__).parent / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("snapshot = dict(snapshot, _numbers='scene %s' % scene_watch.identity())", session)
        # A drag's steps with the scene they began from: packed whole, one of them would have them all by their order again.
        self.assertIn("numbered = {key: before['snapshot'][key] for key in ('_numbers',) if key in before['snapshot']}", session)
        self.assertIn("snapshot=dict(snapshot, **numbered)", session)


if __name__ == '__main__':
    unittest.main()
