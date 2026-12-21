# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Invert of an input's image, the image node's own in MoonShine, in both of a MoonRay material's forms: the
material item's (material_forms.cfg) and the MoonRay material param form a Modo Material shows (material_properties.cfg).
The user, 2026-12-21: "show the invert option in the modo properties form reflecting what we have in moonshine, at all
places where invert is available ... i mean the moonray material param". No Modo."""
import json
import pathlib
import re
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
sys.path.insert(0, str(KIT / 'python'))
for _name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(_name, types.ModuleType(_name))
from moonray_modo import graph_images  # noqa: E402

CATALOG = json.loads((KIT / 'python/moonray_modo/material_catalog.json').read_text(encoding='utf-8'))
TYPES = [''] + sorted(CATALOG)


def expected():
    """Every (shader number, attribute number) whose input takes an image."""
    found = set()
    for i, shader in enumerate(TYPES):
        if not shader:
            continue
        texturable = graph_images.offered(shader)
        for j, (key, _spec) in enumerate(sorted(CATALOG[shader]['attributes'].items())):
            if key in texturable:
                found.add((i, j))
    return found


class FormInvert(unittest.TestCase):
    def test_both_forms_have_an_invert_for_every_image_input(self):
        want = expected()
        self.assertTrue(want)
        for name in ('material_forms.cfg', 'material_properties.cfg'):
            text = (KIT / name).read_text(encoding='utf-8')
            got = {(int(i), int(j)) for i, j in re.findall(r'cmd moonray\.material\.invert(\d+)_(\d+) \?', text)}
            self.assertEqual(got, want, name)

    def test_the_param_form_puts_it_under_the_inputs_own_row(self):
        text = (KIT / 'material_properties.cfg').read_text(encoding='utf-8')
        i = TYPES.index('DwaBaseMaterial')
        j = sorted(CATALOG['DwaBaseMaterial']['attributes']).index('presence')
        value = text.index('cmd moonray.material.param%d_%d ?' % (i, j))
        invert = text.index('cmd moonray.material.invert%d_%d ?' % (i, j))
        self.assertLess(value, invert)
        # Nothing else between them.
        self.assertNotIn('cmd moonray.material.', text[value + 10:invert])

    def test_the_command_is_registered_for_each(self):
        source = (KIT / 'lxserv/moonray_material_forms.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(invert_command(shader,key),'moonray.material.invert%d_%d'%(i,j))", source)
        # The same numbering in both: a blank first entry, then the shaders sorted.
        properties = (KIT / 'lxserv/moonray_material_properties.py').read_text(encoding='utf-8')
        self.assertIn("TYPES=['']+sorted(shader_library.catalog())", properties)
        self.assertIn("TYPES=['']+sorted(shader_library.catalog())", source)

    def test_it_reads_and_writes_the_image_nodes_invert(self):
        settings = {'node_graph': {'root': 's', 'nodes': {
            's': {'type': 'DwaBaseMaterial', 'inputs': {'presence': 'cut', 'albedo': 'col'}, 'parameters': {}},
            'cut': {'type': 'image', 'parameters': {'file': 'icon.jpg', 'invert': True}, 'inputs': {}},
            'col': {'type': 'image', 'parameters': {'file': 'icon.jpg'}, 'inputs': {}}}}}
        self.assertIs(graph_images.inverted(settings, 'presence'), True)
        self.assertIs(graph_images.inverted(settings, 'albedo'), False)
        self.assertIsNone(graph_images.inverted(settings, 'roughness'))
        graph = graph_images.set_inverted(settings, 'presence', False)
        self.assertIs(graph['nodes']['cut']['parameters']['invert'], False)
        # The material's own graph is left as it was: the command writes the new one through the material's settings.
        self.assertIs(settings['node_graph']['nodes']['cut']['parameters']['invert'], True)
        self.assertIsNone(graph_images.set_inverted(settings, 'roughness', True))


if __name__ == '__main__':
    unittest.main()
