# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Save a Deep EXR as the kit writes it (re-checked 2026-12-17: tools/check_deep_output.py renders both formats in MoonRay
and XPU2; OpenDCX 2 files carry the subpixel mask and flags, both flatten to the beauty). Here: the four settings in the
scene (format OpenEXR 2 = 0, OpenDCX 2 = 1; the tolerances clamped), the deep beauty output of its own, and nothing deep
where no file is written (a preview)."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import rdla, scene_settings  # noqa: E402


def scene(deep, deep_file='C:/renders/shot.deep.exr'):
    made = {'camera': {'matrix': rdla.IDENTITY, 'film_mm': 36, 'focal_mm': 50}, 'lights': [],
            'materials': {'a': {'name': 'A', 'color': [1, 0, 0]}},
            'meshes': [{'identity': 'm', 'name': 'M', 'material': 'a', 'vertices': [[0, 0, 0], [1, 0, 0], [0, 1, 0]], 'faces': [[0, 1, 2]],
                        'matrix': rdla.IDENTITY}], 'deep': deep}
    if deep_file:
        made['_deep_file'] = deep_file
    return made


class DeepOutput(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(scene_settings.DEEP_FORMATS, [('OpenEXR 2', 0), ('OpenDCX 2', 1)])
        for fmt in (0, 1):
            text = rdla.scene_text(scene({'enabled': True, 'format': fmt, 'curvature': 30.0, 'z': 1.5, 'volume': 12}), 16, 16, 1, 0.0, 'C:/renders/shot.exr')
            self.assertIn('["deep_format"] = %d,' % fmt, text)
            self.assertIn('["deep_curvature_tolerance"] = 30,', text)
            self.assertIn('["deep_z_tolerance"] = 1.5,', text)
            self.assertIn('["deep_vol_compression_res"] = 12,', text)
            self.assertIn('RenderOutput("/modo/deep/beauty")', text)
            self.assertIn('["output_type"] = "deep",', text)
            self.assertIn('C:/renders/shot.deep.exr', text)

    def test_values_clamped(self):
        text = rdla.scene_text(scene({'enabled': True, 'format': 7, 'curvature': 500.0, 'z': -3.0, 'volume': 5000}), 16, 16, 1, 0.0, 'C:/r/s.exr')
        self.assertIn('["deep_format"] = 0,', text)
        self.assertIn('["deep_curvature_tolerance"] = 180,', text)
        self.assertIn('["deep_z_tolerance"] = 0,', text)
        self.assertIn('["deep_vol_compression_res"] = 1000,', text)

    def test_nothing_deep_without_a_file(self):
        text = rdla.scene_text(scene({'enabled': True, 'format': 1}, deep_file=None), 16, 16, 1, 0.0, 'C:/r/s.exr')
        self.assertNotIn('deep_format', text)
        self.assertNotIn('/modo/deep/beauty', text)
        preview = rdla.scene_text(scene({'enabled': True, 'format': 1}), 16, 16, 1, 0.0, None)
        self.assertNotIn('deep_format', preview)

    def test_defaults(self):
        self.assertEqual(scene_settings.DEFAULTS['deep'], {'enabled': False, 'format': 0, 'curvature': 45.0, 'z': 2.0, 'volume': 10})


if __name__ == '__main__':
    unittest.main()
