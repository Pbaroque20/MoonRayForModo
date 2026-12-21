# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An image node's Invert on a graph's presence counts in MoonLightIPR. MoonLightIPR shows presence as Dissolve, one less
it, and set that layer's invert outright: an image node on presence with Invert on looked the same as with it off, so
pressing Invert sent the scene again and the picture stayed as it was, where MoonRay and XPU2 (nodes.py: one less the
image, then the presence) turned it over. The user, 2026-12-21, a library scene's thermometer icon (its albedo and its
presence from one picture): "it's when i apply the invert option where moonlight has trouble updating". No Modo."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))

from moonray_modo import moonlightipr_materials as materials  # noqa: E402

ICON = 'H:/HW/experience/icons/18_temp_thermometer.jpg'


def thermometer(invert):
    """The library scene's graph: one picture on the albedo (sRGB) and on the presence (raw, Invert as given)."""
    graph = {'version': 1, 'root': 'surface', 'overrides': [], 'nodes': {
        'surface': {'type': 'DwaBaseMaterial', 'parameters': {'albedo': [0.6, 0.6, 0.6]},
                    'inputs': {'albedo': 'colour', 'presence': 'cutout'}},
        'colour': {'type': 'image', 'parameters': {'file': ICON, 'invert': False, 'srgb': True}, 'inputs': {}},
        'cutout': {'type': 'image', 'parameters': {'file': ICON, 'invert': invert, 'srgb': False}, 'inputs': {}}}}
    return {'node_graph': graph, 'native_parameters': {}, 'shader': 'DwaBaseMaterial'}


def dissolve(invert):
    layers = materials.graph_layers(thermometer(invert), lambda what: None)
    found = [layer for layer in layers if layer.get('effect') == 'dissolve']
    assert len(found) == 1, layers
    return found[0]


class PresenceInvert(unittest.TestCase):
    def test_presence_is_shown_as_dissolve_one_less_it(self):
        # The image as the presence: white present, so its Dissolve is the image turned over.
        self.assertTrue(dissolve(False).get('invert'))

    def test_the_nodes_invert_turns_it_back(self):
        # Invert on: the presence is one less the image (as MoonRay renders it), so its Dissolve is the image itself.
        self.assertFalse(dissolve(True).get('invert'))

    def test_pressing_invert_changes_what_moonlightipr_is_sent(self):
        self.assertNotEqual(bool(dissolve(False).get('invert')), bool(dissolve(True).get('invert')))

    def test_the_albedo_from_the_same_picture_is_left_alone(self):
        for invert in (False, True):
            layers = materials.graph_layers(thermometer(invert), lambda what: None)
            colour = [layer for layer in layers if layer.get('effect') == 'diffCol']
            self.assertEqual(len(colour), 1)
            self.assertFalse(colour[0].get('invert'))

    def test_moonray_turns_the_image_over_before_the_presence(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/nodes.py').read_text(encoding='utf-8')
        self.assertIn("if params.get('invert'):ref=definition('ModoTextureMap',path+'/invert',", source)

    def test_a_stack_of_arithmetic_on_presence_is_turned_over_too(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_materials.py').read_text(encoding='utf-8')
        self.assertIn("stack[-1]['invert'] = not stack[-1].get('invert')", source)
        self.assertNotIn("stack[-1]['invert'] = True", source)


if __name__ == '__main__':
    unittest.main()
