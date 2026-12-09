# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 renders a scene with no geometry itself, on the processor and the graphics card, and takes Light and Material
Samples up to 16 (2026-12-07), read from its source. The scene's preparation let an empty scene through on the
processor (cpu_scene.h); on the card, building a tree over no instances failed with OptiX error 7001 and the scene went
to MoonRay XPU all the same, until the empty tree was left out (async_gpu.h): a ray traced against the empty handle
misses. Checked by the validation kit against MoonRay XPU (an environment alone; a mesh at 16 x 16)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'


class EmptyScene(unittest.TestCase):
    def test_the_plan_lets_it_through(self):
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('need(paths?true:(!allGeometry.empty()&&allGeometry==setGeometry),"Geometry sets must contain exactly the rendered meshes");', source)

    def test_the_card_builds_no_tree_over_nothing(self):
        source = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        body = source[source.index('void buildTops(const cpu::Plan& plan) {'):]
        body = body[:body.index('auto instanceBuffer')]
        self.assertIn('if (instances_.empty()) {', body)
        self.assertIn('scene_.traversable = 0;', body)
        self.assertIn('return;', body)


class SmallInstances(unittest.TestCase):
    def test_a_very_small_instance_is_not_singular(self):
        # A replicator's jellies scaled to a ten-thousandth (determinant under 1e-12) refused the whole scene
        # ("Singular instance transform", 2026-12-08); only a determinant of exactly 0 has no inverse.
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        body = source[source.index('inline void placeInstance(Mesh& e,const rdl::Mat4d& x){'):]
        body = body[:body.index('const auto w=x.inverse();')]
        self.assertIn('need(std::isfinite(det),"Singular instance transform");', body)
        self.assertIn('const bool singular=!(std::abs(det)>0.0);', body)
        self.assertNotIn('1e-12', body.split('const bool singular')[1])


class Samples(unittest.TestCase):
    def test_up_to_16(self):
        scene = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('bsdfSamples>=1&&bsdfSamples<=16&&lightSamples>=1&&lightSamples<=16', scene)
        integrator = (XPU2 / 'async_integrator.h').read_text(encoding='utf-8')
        self.assertIn('c.bsdfSamples > 256 || c.lightSamples == 0 || c.lightSamples > 256', integrator)
        # Past 8 x 8 a light's draws start a branch of their own every 64.
        self.assertIn('lid.branch = childBranch(lightAddress, s >> 6, 1);', integrator)


if __name__ == '__main__':
    unittest.main()
