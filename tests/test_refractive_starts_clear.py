# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Refractive material added to the Shader Tree or the MoonShine graph starts clear, at roughness 0, where MoonRay's own
default is 0.5 (the user, 2026-12-07). A material saved before, its roughness left at MoonRay's default, keeps it."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import node_defaults  # noqa: E402


class RefractiveStartsClear(unittest.TestCase):
    def test_a_new_node_starts_at_roughness_0(self):
        self.assertEqual(node_defaults.parameters('DwaRefractiveMaterial')['roughness'], 0.0)

    def test_a_saved_one_keeps_moonrays_default(self):
        self.assertNotIn('roughness', node_defaults.started('DwaRefractiveMaterial', {}))

    def test_every_material_with_a_roughness_starts_smooth_but_base(self):
        # "for all materials carrying that property" (the user, 2026-12-07), but DwaBaseMaterial: "set the dwBaseMaterial
        # roughness back to 0.5 but for a refractive material set its roughness to 0" (2026-12-14).
        from moonray_modo import nodes
        kinds = [k for k in nodes.kinds() if nodes.category(k) == 'material' and 'roughness' in nodes.specs(k)]
        self.assertIn('DwaBaseMaterial', kinds)
        for kind in kinds:
            self.assertEqual(node_defaults.parameters(kind)['roughness'], 0.5 if kind == 'DwaBaseMaterial' else 0.0, kind)
            self.assertNotIn('roughness', node_defaults.started(kind, {}), kind)

    def test_base_starts_at_moonrays_default(self):
        self.assertEqual(node_defaults.parameters('DwaBaseMaterial')['roughness'], 0.5)
        self.assertNotIn('DwaBaseMaterial', node_defaults.NEW_STARTS)

    def test_the_shader_tree_path_uses_it(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/materials.py').read_text(encoding='utf-8')
        self.assertIn("held['native_parameters']=dict(NEW_STARTS[shader],**(held.get('native_parameters') or {}))", text)


if __name__ == '__main__':
    unittest.main()
