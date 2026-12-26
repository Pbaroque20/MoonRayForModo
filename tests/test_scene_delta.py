# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What of a scene's text goes to the renderer as a change, and what has it load the scene again (scene_delta)."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo.scene_delta import difference  # noqa: E402

LOW = 'OpMap("/modo/native/stack/1016000/limits/metallic_color/low") { ["operation"] = 4, ["op1"] = %s, ["op2"] = Rgb(0,0,0) }\n'
MATERIAL = 'DwaMetalMaterial("/modo/native/stack/1016000") {\n  ["metallic_color"] = bind(OpMap("/modo/native/stack/1016000/limits/metallic_color/high"), Rgb(1,1,1)),\n  ["roughness"] = %s,\n}\n'


class OneLine(unittest.TestCase):
    """An object written on a line of its own, as a layered material's helpers are."""

    def test_its_value_goes_as_a_change(self):
        """A car's paint, a MoonShine metal in a layer: its colour is an OpMap's value. The whole car was loaded again for
        it, 5.4 s to the first picture, and Rhea's light cache began from nothing."""
        before = LOW % 'Rgb(0.1, 0.2, 0.3)' + MATERIAL % '0.3'
        after = LOW % 'Rgb(0.6, 0.2, 0.3)' + MATERIAL % '0.3'
        self.assertEqual(difference(before, after), 'OpMap("/modo/native/stack/1016000/limits/metallic_color/low") {\n  ["op1"] = Rgb(0.6, 0.2, 0.3),\n}\n')
        both = difference(before, LOW % 'Rgb(0.6, 0.2, 0.3)' + MATERIAL % '0.5')
        self.assertIn('["op1"] = Rgb(0.6, 0.2, 0.3)', both)
        self.assertIn('DwaMetalMaterial("/modo/native/stack/1016000") {\n  ["roughness"] = 0.5,\n}', both)

    def test_only_what_changed_is_sent(self):
        line = 'ModoTextureMap("/m") { ["background"] = bind(ImageMap("/a, {b}"), Rgb(1, 1, %s)), ["name"] = "a, \\"b\\" }", ["blend"] = %s }\n'
        self.assertEqual(difference(line % (1, 5), line % (1, 6)), 'ModoTextureMap("/m") {\n  ["blend"] = 6,\n}\n')
        self.assertEqual(difference(line % (1, 5), line % (0.5, 5)), 'ModoTextureMap("/m") {\n  ["background"] = bind(ImageMap("/a, {b}"), Rgb(1, 1, 0.5)),\n}\n')

    def test_another_shape_loads_the_scene(self):
        line = LOW % 'Rgb(0.1, 0.2, 0.3)'
        for other in (LOW % 'bind(ImageMap("/a"), Rgb(1,1,1))',  # a value that becomes a connection
                      line.replace('OpMap(', 'MathMap('), line.replace('/low"', '/lower"'),  # another object
                      line.replace(', ["op2"] = Rgb(0,0,0)', ''),  # an attribute gone
                      line.replace('["op2"]', '["mix"]'), LOW % 'local_colour'):
            why = []
            self.assertIsNone(difference(line, other, why=why), other)
            self.assertEqual(len(why), 1)
        # What the renderers read as they build their structures alone.
        edges = 'UserData("/modo/round_edges") { ["string_values_0"] = "%s" }\n'
        self.assertIsNone(difference(edges % 'e 1', edges % 'e 2'))
        mesh = 'RdlMeshGeometry("/m") { ["is_subd"] = %s }\n'
        self.assertIsNone(difference(mesh % 'true', mesh % 'false'))


class Bound(unittest.TestCase):
    """An attribute with something connected to it: a graph's Image with a colour of its own beside it."""
    TEXT = 'DwaBaseMaterial("/m") {\n  ["albedo"] = bind(%s, %s),\n}\n'

    def test_the_value_beside_a_connection_goes_as_a_change(self):
        before, after = self.TEXT % ('ImageMap("/a")', 'Rgb(1, 1, 1)'), self.TEXT % ('ImageMap("/a")', 'Rgb(0.5, 1, 1)')
        self.assertEqual(difference(before, after), 'DwaBaseMaterial("/m") {\n  ["albedo"] = bind(ImageMap("/a"), Rgb(0.5, 1, 1)),\n}\n')

    def test_another_connection_loads_the_scene(self):
        before = self.TEXT % ('ImageMap("/a")', 'Rgb(1, 1, 1)')
        for after in (self.TEXT % ('ImageMap("/b")', 'Rgb(1, 1, 1)'), 'DwaBaseMaterial("/m") {\n  ["albedo"] = Rgb(1, 1, 1),\n}\n', self.TEXT % ('ImageMap("/a")', 'other')):
            self.assertIsNone(difference(before, after), after)
            self.assertIsNone(difference(after, before), after)


if __name__ == '__main__':
    unittest.main()
