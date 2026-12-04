# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Modo Mesh Light: its shape is no surface of the scene, so no ray off a surface can meet it
(hitLightShape leaves mesh lights to their objects, and it has none). Its light sample counts whole: weighed against the
surface's own sample, which never comes, it lit at a few percent (the lights soak's mesh_light cell, 0.004 where MoonRay
gave 0.058, 2026-12-02). Source checks; no GPU."""
import unittest
from pathlib import Path

KERNEL = Path(__file__).resolve().parents[1] / 'moonlightipr/src/device/kernel.cu'


class MeshLightAlone(unittest.TestCase):
    def setUp(self):
        self.kernel = KERNEL.read_text(encoding='utf-8')

    def test_surface_lights_count_its_sample_whole(self):
        self.assertIn('lightOnly = lights[i].type == LIGHT_MESH && (lights[i].pad & LIGHT_ALONE);', self.kernel)
        self.assertIn('const float pdf = lightOnly ? 0.0f : lobes.specular * e.specularPdf + (1.0f - lobes.specular) * e.diffusePdf;',
                      self.kernel)

    def test_hair_too(self):
        self.assertIn('const float shared = lights[i].type == LIGHT_MESH && (lights[i].pad & LIGHT_ALONE) ? 0.0f : pdf;', self.kernel)
        self.assertIn('(powerHeuristic(lampPdf, shared) / lampPdf)', self.kernel)

    def test_the_weight_is_whole_with_no_other_sample(self):
        start = self.kernel.index('ML_INLINE float powerHeuristic(float a, float b) {')
        self.assertIn('return a * a / (a * a + b * b);', self.kernel[start:start + 120])

    def test_bounces_still_leave_mesh_lights_to_their_objects(self):
        self.assertIn('if (light.type == LIGHT_MESH) return false;     // found by hitting its object instead', self.kernel)


if __name__ == '__main__':
    unittest.main()
