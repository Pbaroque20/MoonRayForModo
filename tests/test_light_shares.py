# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where a render's light comes from (light_shares): the change that has the loaded scene measured and the one that puts it back, what is
asked by light path expressions, and what is made of the small picture. The session's side of it: test_measuring. No Modo or renderer."""
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import light_shares, outputs  # noqa: E402

TEXT = '''lights = {}
table.insert(lights, EnvLight("/modo/environment/scene/0") {
  ["label"] = "modo_environment",
  ["intensity"] = 1,
})
table.insert(lights, RectLight("/modo/light/area1") {
  ["intensity"] = 2,
  ["label"] = "Key",
})
table.insert(lights, SphereLight("/modo/entity/lamp1") {
  ["intensity"] = 3,
})
table.insert(lights, DiskLight("/modo/entity/lamp1/disc") {
  ["intensity"] = 3,
})
table.insert(lights, MeshLight("/modo/meshLight/1") {
  ["intensity"] = 4,
})
do
  local geometry
  geometry = RdlMeshGeometry("/modo/mesh/0") {
  }
  assign(geometry, "part0", "", "mesh1")
  geometry = RdlMeshGeometry("/modo/mesh/1") {
  }
  assign(geometry, "part0", "glow", "mesh2")
end
SceneVariables {
  ["image_width"] = 1920,
  ["image_height"] = 1080,
  ["sampling_mode"] = 2,
  ["pixel_samples"] = 8,
  ["light_samples"] = 2,
  ["bsdf_samples"] = 2,
  ["bssrdf_samples"] = 2,
  ["max_depth"] = 4,
  ["max_diffuse_depth"] = 2,
  ["max_glossy_depth"] = 2,
  ["max_mirror_depth"] = 4,
  ["max_volume_depth"] = 1,
  ["max_presence_depth"] = 16,
  ["checkpoint_active"] = true,
}
UserData("/modo/xpu2/generations") {
  ["float_values_0"] = {2, 1, 64, 1, 0.01, 4, 64, 1, 0, 1},
}
RenderOutput("/modo/preview/beauty") {
  ["result"] = 0,
  ["file_name"] = "C:/out/beauty.exr",
}
RenderOutput("/modo/preview/depth") {
  ["result"] = 1,
  ["active"] = false,
}
'''
KINDS = ('total', 'diffuse', 'glossy', 'mirror')


def blocks(text):
    """What a text sets: {object: {attribute: value as written}}."""
    held = {}
    for name, body in re.findall(r'(?ms)^(?:table\.insert\(lights, )?(SceneVariables|\w+\("[^"]+"\)) \{\n(.*?)^\}', text):
        held.setdefault(name, {}).update(re.findall(r'(?m)^  \["(\w+)"\] = (.*?),?$', body))
    return held


def questions(made):
    """What each pass of a plan asks."""
    return [[what for what, _ in asked] for _, _, asked in made.passes]


def changed(held, change):
    for name, values in blocks(change).items():
        held.setdefault(name, {}).update(values)
    return held


class Planned(unittest.TestCase):
    def plan(self, text=TEXT, kinds=KINDS):
        return light_shares.plan(text, kinds, 'C:/temp folder/light')

    def test_what_is_changed_is_put_back(self):
        # After all of its passes, and after the first alone, as when something else is asked for meanwhile.
        for passes in (3, 1):
            made = self.plan(kinds=KINDS + ('volume', 'presence'))
            before, after = blocks(TEXT), blocks(TEXT)
            self.assertIn('SceneVariables', before)
            for delta, _, _ in made.passes[:passes]:
                changed(after, delta)
            changed(after, made.undo)
            for name, values in before.items():
                for key, value in values.items():
                    self.assertEqual(after[name][key], value, (name, key))
            # A light without a label has an empty one again, a render output that was on is on; what was added rests.
            self.assertEqual(after['SphereLight("/modo/entity/lamp1")']['label'], '""')
            self.assertEqual((after['RenderOutput("/modo/preview/beauty")']['active'], after['RenderOutput("/modo/preview/depth")']['active']), ('true', 'false'))
            added = [name for name in after if name not in before]
            self.assertTrue(added)
            self.assertTrue(all(name.startswith('RenderOutput("/modo/measure/') and after[name]['active'] == 'false' for name in added), added)

    def test_each_pass_writes_its_own_picture_alone(self):
        made = self.plan(kinds=KINDS + ('volume', 'presence'))
        held = blocks(TEXT)
        self.assertEqual(len({str(file) for _, file, _ in made.passes}), 3)
        for delta, file, asked in made.passes:
            on = {name: values for name, values in changed(held, delta).items() if name.startswith('RenderOutput(') and values.get('active', 'true') == 'true'}
            self.assertEqual({values['channel_name'].strip('"') for values in on.values()}, {channel for _, channel in asked})
            self.assertEqual({values['file_name'].strip('"') for values in on.values()}, {file.as_posix()})
            self.assertEqual(asked[0], ('beauty', 'beauty'))

    def test_a_pass_asks_few_things(self):
        # All at once they made a table of path states that took MoonRay and XPU2 over a minute, and with volumes it did not end.
        self.assertEqual(questions(self.plan()), [
            ['beauty', 'lit', 'shining', 'adds total', 'past total', 'light m0', 'light m1', 'light m2', 'light m3'],
            ['beauty', 'adds diffuse', 'past diffuse', 'adds glossy', 'past glossy', 'adds mirror']])
        self.assertEqual(questions(self.plan(kinds=KINDS + ('volume', 'presence')))[2], ['beauty', 'adds volume', 'past volume', 'adds presence'])
        # Diffuse and Glossy at 10, and Total above them: each has a pass of its own.
        far = TEXT.replace('["max_depth"] = 4', '["max_depth"] = 12').replace('["max_diffuse_depth"] = 2', '["max_diffuse_depth"] = 10').replace('["max_glossy_depth"] = 2', '["max_glossy_depth"] = 10')
        self.assertEqual([asked[1:] for asked in questions(self.plan(far))[1:]], [['adds diffuse', 'past diffuse'], ['adds glossy', 'past glossy'], ['adds mirror', 'past mirror']])
        # Past a limit of dozens there is nothing to look for.
        self.assertNotIn('past total', sum(questions(self.plan(TEXT.replace('["max_depth"] = 4', '["max_depth"] = 40'))), []))
        # Hair's bounces are glossy ones with a limit of their own.
        self.assertNotIn('past glossy', sum(questions(self.plan(kinds=KINDS + ('hair',))), []))

    def test_it_is_a_small_render_that_sees_past_the_limits(self):
        now = changed(blocks(TEXT), self.plan().passes[0][0])
        held = now['SceneVariables']
        width, height = int(held['image_width']), int(held['image_height'])
        self.assertEqual((width % 8, height % 8), (0, 0))
        self.assertLess(abs(width / height - 16 / 9), .05)
        self.assertLess(abs(width * height / light_shares.PIXELS['moonray'] - 1), .1)
        self.assertEqual([held[key] for key in ('sampling_mode', 'pixel_samples', 'light_samples', 'max_depth', 'max_diffuse_depth', 'max_mirror_depth', 'checkpoint_active')],
                         ['0', '2', '1', '8', '6', '8', 'false'])
        # Nothing else of the scene's own is written while it goes on, and XPU2 takes as few samples as MoonRay.
        self.assertTrue(all(values['active'] == 'false' for name, values in now.items() if name.startswith('RenderOutput("/modo/preview/')))
        self.assertEqual(now['UserData("/modo/xpu2/generations")']['float_values_0'], '{2, 1, 4, 1, 0.01, 4, 4, 1, 0, 1}')
        # What the scene does not have is not raised, nor asked of.
        self.assertEqual((held['max_volume_depth'], held['max_presence_depth']), ('1', '16'))
        # A setting the scene's text leaves out is left alone: there would be nothing to put it back to.
        without = changed({}, self.plan(TEXT.replace('  ["light_samples"] = 2,\n', '')).passes[0][0])
        self.assertNotIn('light_samples', without['SceneVariables'])

    def test_volumes_and_see_through_surfaces(self):
        made = self.plan(kinds=KINDS + ('volume', 'presence'))
        self.assertIn('  ["max_volume_depth"] = 2,', made.passes[0][0])
        asked = sum(questions(made), [])
        self.assertTrue({'adds volume', 'past volume', 'adds presence'} <= set(asked))
        # Sixteen see-through surfaces deep nothing is asked of what lies beyond; at a limit of 0 it is.
        self.assertNotIn('past presence', asked)
        solid = self.plan(TEXT.replace('["max_presence_depth"] = 16', '["max_presence_depth"] = 0'), KINDS + ('presence',))
        self.assertIn('past presence', sum(questions(solid), []))
        self.assertIn('  ["max_presence_depth"] = 4,', solid.passes[0][0])

    def test_every_light_has_a_label_of_its_own(self):
        made = self.plan()
        self.assertEqual(made.lights, {'m0': ['environment:0'], 'm1': ['area1'], 'm2': ['lamp1'], 'm3': ['mesh2']})
        now = blocks(made.passes[0][0])
        # A lamp's disc, which is only seen, has its lamp's.
        self.assertEqual([now[name]['label'] for name in ('SphereLight("/modo/entity/lamp1")', 'DiskLight("/modo/entity/lamp1/disc")')], ['"m2"', '"m2"'])
        self.assertEqual(blocks(made.undo)['RectLight("/modo/light/area1")']['label'], '"Key"')

    def test_many_lights_are_measured_in_part(self):
        lamp = 'table.insert(lights, SphereLight("/modo/light/lamp%d") {\n  ["intensity"] = 1,\n})\n'
        sun = 'table.insert(lights, DistantLight("/modo/light/sun") {\n  ["intensity"] = 1,\n})\n'
        made = self.plan(''.join(lamp % index for index in range(100)) + sun + TEXT)
        self.assertEqual(len(made.lights), light_shares.LIGHTS)
        # The sky and the sun by themselves, wherever they stand.
        self.assertEqual((made.lights['m0'], made.lights['m1']), (['environment:0'], ['sun']))
        self.assertEqual(sum(len(held) for held in made.lights.values()), 105)

    def test_the_quicker_renderer_makes_the_larger_one(self):
        # (The user, 2026-12-29, of these pictures: "a bit of a higher-res".)
        dots = {}
        for engine in ('xpu2', 'moonray', 'another'):
            made = light_shares.plan(TEXT, KINDS, 'C:/pictures', engine)
            dots[engine] = made.across * light_shares.FINE, made.up * light_shares.FINE
        self.assertEqual(dots, {'xpu2': (240, 136), 'moonray': (180, 100), 'another': (180, 100)})

    def test_a_render_region_is_measured_alone(self):
        made = self.plan(TEXT.replace('  ["image_height"] = 1080,\n', '  ["image_height"] = 1080,\n  ["sub_viewport"] = {480, 270, 1440, 810},\n'))
        box = [int(part) for part in re.findall(r'\d+', blocks(made.passes[0][0])['SceneVariables']['sub_viewport'])]
        self.assertEqual([side % 8 for side in box], [0] * 4)
        self.assertEqual(((box[2] - box[0]) // 8, (box[3] - box[1]) // 8), (made.across, made.up))
        self.assertLess(abs((box[2] - box[0]) * (box[3] - box[1]) / light_shares.PIXELS['moonray'] - 1), .1)

    def test_a_text_that_is_no_scenes_is_refused(self):
        with self.assertRaises(ValueError):
            self.plan('nothing')


class Expressions(unittest.TestCase):
    def test_the_kits_own_check_takes_them_all(self):
        # (outputs.lpe_problem: what a user may write as an expression too.)
        for expression in [light_shares.LIT, light_shares.SHINING, light_shares.lit_by('m0')] + [
                light_shares.bounced(kind, count) for kind in ('total', 'diffuse', 'glossy', 'mirror', 'volume', 'presence') for count in (1, 5, 17)]:
            self.assertFalse(outputs.lpe_problem(expression), expression)

    def test_none_asks_for_nothing_times(self):
        # OSL's reader ends the program at a count of {0}.
        made = [light_shares.bounced(kind, 1) for kind in KINDS + ('volume', 'presence')]
        self.assertFalse([expression for expression in made if re.search(r'\{0[,}]', expression)])


class Found(unittest.TestCase):
    def made(self, across=4, up=1, **more):
        return SimpleNamespace(**dict({'across': across, 'up': up, 'lights': {'m0': ['sky'], 'm1': ['key'], 'm2': ['a', 'b']}}, **more))

    @staticmethod
    def dots(spots, across=4):
        """A picture whose spots are all of one light each: that of its dots."""
        fine = light_shares.FINE
        rows = [[light for light in spots[row:row + across] for _ in range(fine)] for row in range(0, len(spots), across)]
        return [light for row in rows for _ in range(fine) for light in row]

    def test_the_shares(self):
        pictures = {'beauty': [4.0, 4.0, 2.0, 0.0], 'lit': [0.0, 4.0, 2.0, 0.0], 'shining': [0.0, 0.0, .6, 0.0],
                    'adds total': [0.0, 2.0, 1.0, 0.0], 'past total': [0.0, 1.0, 0.0, 0.0],
                    'light m0': [0.0, 3.0, 0.0, 0.0], 'light m1': [0.0, 1.0, .5, 0.0], 'light m2': [0.0, 0.0, .9, 0.0]}
        # What the kinds add was counted in a pass of its own, half as bright by its own few samples.
        kinds = {'beauty': [2.0, 2.0, 1.0, 0.0], 'adds diffuse': [0.0, .5, .5, 0.0], 'past diffuse': [0.0, 0.0, .25, 0.0]}
        found = light_shares.shares(self.made(), [{what: self.dots(light) for what, light in asked.items()} for asked in (pictures, kinds)])
        self.assertAlmostEqual(found.seen, .4)
        self.assertAlmostEqual(found.adds['total'], .3)
        self.assertAlmostEqual(found.adds['diffuse'], .2)
        self.assertAlmostEqual(found.direct, .3)
        # What a light gives is a share of the light on the scene, not of the picture with the lights that are seen in it.
        self.assertAlmostEqual(found.lights['sky'], .5)
        self.assertAlmostEqual(found.lights['key'], .25)
        self.assertAlmostEqual(found.others, .15)
        self.assertAlmostEqual(found.shining, .1)
        self.assertAlmostEqual(found.past['total'][0], .1)
        self.assertAlmostEqual(found.past['diffuse'][0], .05)
        self.assertGreaterEqual(found.past['total'][1], found.past['total'][0])

    def test_where_a_limit_takes_the_most(self):
        whole = [1.0] * 100
        lost = [0.0] * 90 + [.5] * 10
        made = self.made(across=10, up=10, lights={})
        pictures = {what: self.dots(light, 10) for what, light in (('beauty', whole), ('lit', whole), ('shining', [0.0] * 100), ('past glossy', lost))}
        over, there = light_shares.shares(made, [pictures]).past['glossy']
        self.assertAlmostEqual(over, .05)
        self.assertAlmostEqual(there, .5)
        # A spot or two that lose much, of a hundred, are left out of it: a handful of samples makes them.
        pictures['past glossy'] = self.dots([0.0] * 98 + [.9, .9], 10)
        self.assertAlmostEqual(light_shares.shares(made, [pictures]).past['glossy'][1], 0.0)

    def test_where_it_is_as_a_picture(self):
        # A bright spot, one half as bright, a dark one and a black one: the shares there, not the light.
        pictures = {'beauty': [4.0, 2.0, .01, 0.0], 'lit': [4.0, 2.0, 0.0, 0.0], 'shining': [0.0] * 4, 'adds total': [1.0, 2.0, .01, 0.0], 'past total': [0.0, 1.0, 0.0, 0.0],
                    'light m0': [4.0, 0.0, 0.0, 0.0], 'light m1': [0.0, 2.0, 0.0, 0.0], 'light m2': [0.0] * 4}
        found = light_shares.shares(self.made(), [{what: self.dots(light) for what, light in pictures.items()}])
        self.assertEqual((found.across, found.up), (4 * light_shares.FINE, light_shares.FINE))
        # (Lights measured together have none: nobody could say whose light it is.)
        self.assertEqual(sorted(found.pictures), ['adds total', 'light key', 'light sky', 'past total'])
        for picture in found.pictures.values():
            self.assertEqual((type(picture), len(picture)), (bytes, found.across * found.up))
        # (A dot from inside each spot: those at its edges take in some of the light beside it.)
        spots = lambda what: list(found.pictures[what][1:found.across:light_shares.FINE])
        # The dark spot is held to a tenth of the picture's own light: a few samples there would shine as brightly as the lit wall.
        self.assertEqual(spots('adds total'), [64, 255, round(255 * .01 / (.1 * 6.01 / 4)), 0])
        self.assertEqual(spots('past total'), [0, 128, 0, 0])
        self.assertEqual((spots('light sky'), spots('light key')), ([255, 0, 0, 0], [0, 255, 0, 0]))

    def test_a_dot_takes_in_some_of_the_light_beside_it(self):
        # One bright dot among black ones, and one in a corner: beyond the picture's edge it goes on as at the edge.
        self.assertEqual(light_shares._soft([0.0, 0.0, 0.0, 0.0, 16.0, 0.0, 0.0, 0.0, 0.0], 3), [1.0, 2.0, 1.0, 2.0, 4.0, 2.0, 1.0, 2.0, 1.0])
        self.assertEqual(light_shares._soft([16.0, 0.0, 0.0, 0.0, 0.0, 0.0], 3), [9.0, 3.0, 0.0, 3.0, 1.0, 0.0])
        self.assertEqual(light_shares._soft([3.0] * 12, 4), [3.0] * 12)

    def test_a_scene_nothing_lights_has_pictures_all_the_same(self):
        pictures = {'beauty': [1.0] * 16, 'lit': [0.0] * 16, 'shining': [0.0] * 16, 'light m0': [0.0] * 16, 'light m1': [0.0] * 16, 'light m2': [0.0] * 16}
        found = light_shares.shares(self.made(across=1), [pictures])
        self.assertEqual((found.seen, found.lights['sky'], found.pictures['light sky']), (1.0, 0.0, bytes(16)))

    def test_the_pictures_are_finer_than_the_spots(self):
        made = SimpleNamespace(across=20, up=25, passes=[('', Path('small.exr'), [('beauty', 'beauty')])])
        arguments, files = light_shares.steps(made, Path('there'))
        self.assertIn('%dx%d' % (20 * light_shares.FINE, 25 * light_shares.FINE), arguments)
        self.assertEqual(list(files[0]), ['beauty'])

    def test_a_black_picture_says_nothing(self):
        self.assertIsNone(light_shares.shares(self.made(), [{'beauty': [0.0, 0.0]}]))


if __name__ == '__main__':
    unittest.main()
