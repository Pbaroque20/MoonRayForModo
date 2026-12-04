# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A UsdPreviewSurface in the specular workflow in MoonLightIPR reflects its specular colour as MoonRay does with the
MoonRay Source Override "USD specular workflow" (moonlightipr_materials.usd_specular_workflow): a white specular colour
all reflection, a dielectric's 4% the default glossy surface, colours between a share of metal; off, no highlight, as
MoonRay's source. The Parameter Sweep's usd_specular cell found MoonLightIPR at 0.78 of MoonRay's brightness, its
specular colour not followed. Run outside Modo, no GPU needed."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_materials as materials  # noqa: E402


def surface(specular, on=True):
    saved = os.environ.get('MOONRAY_MODO_USD_SPECULAR')
    os.environ['MOONRAY_MODO_USD_SPECULAR'] = '1' if on else '0'
    try:
        return materials.native_surface('UsdPreviewSurface', {'useSpecularWorkflow': 1, 'specularColor': specular,
                                                              'diffuseColor': [0.1, 0.1, 0.4], 'roughness': 0.15}, lambda what: None)
    finally:
        if saved is None:
            os.environ.pop('MOONRAY_MODO_USD_SPECULAR', None)
        else:
            os.environ['MOONRAY_MODO_USD_SPECULAR'] = saved


class UsdSpecular(unittest.TestCase):
    def test_white_is_all_reflection(self):
        made = surface([1.0, 1.0, 1.0])
        self.assertAlmostEqual(made['metallic'], 1.0)
        self.assertEqual([round(c, 6) for c in made['color']], [1.0, 1.0, 1.0])
        self.assertGreater(made['specular_amount'], 0)

    def test_four_percent_is_the_plain_dielectric(self):
        made = surface([0.04, 0.04, 0.04])
        self.assertAlmostEqual(made['metallic'], 0.0)
        self.assertAlmostEqual(made['ior'], 1.5, places=4)
        self.assertEqual([round(c, 6) for c in made['color']], [0.1, 0.1, 0.4])

    def test_a_colour_between_reflects_it_at_normal_incidence(self):
        s = [0.6, 0.3, 0.2]
        metal, colour, _, shown = materials.usd_specular_workflow(s)
        os.environ.pop('MOONRAY_MODO_USD_SPECULAR', None)
        self.assertTrue(shown)
        for c, want in zip(colour, s):
            self.assertAlmostEqual(metal * c + (1 - metal) * 0.04, want, places=6)

    def test_off_has_no_highlight(self):
        made = surface([1.0, 1.0, 1.0], on=False)
        self.assertEqual(made['specular_amount'], 0.0)
        self.assertAlmostEqual(made['metallic'], 0.0)


if __name__ == '__main__':
    unittest.main()
