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
        body = source[source.index('inline void placeInstance(Mesh& e,const rdl::Mat4d& given){'):]
        body = body[:body.index('const auto w=x.inverse();')]
        self.assertIn('const bool singular=!(std::abs(det)>0.0);', body)
        self.assertNotIn('1e-12', body.split('const bool singular')[1])

    def test_an_instance_not_a_number_is_left_out_not_the_scene(self):
        # A replicator's texture giving a transform that is not a number on some entry: that instance is placed as
        # nothing (scaled to zero), where XPU2 refused the whole scene ("Singular instance transform", 2026-12-11).
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertNotIn('need(std::isfinite(det),"Singular instance transform")', source)
        body = source[source.index('inline void placeInstance(Mesh& e,const rdl::Mat4d& given){'):]
        body = body[:body.index('const auto w=x.inverse();')]
        self.assertIn('finite=finite&&std::isfinite(given[r][c]);', body)
        self.assertIn('const rdl::Mat4d x=finite?given:rdl::Mat4d(0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1);', body)
        self.assertIn('if(!std::isfinite(det))det=0.0;', body)


class CoarseRenders(unittest.TestCase):
    def test_a_switch_off_by_default(self):
        # A final render starts with the full scene unless Coarse first picture in renders is on (the user, 2026-12-11:
        # the coarse pass restarted the mosquito at 83%; then "make it a switch", the first pixel later without it).
        session = (XPU2 / 'xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('limits.coarse = coarseFirst && (realtimeAsked() ? !plan : coarseRenders) && heavyTessellation();', session)
        self.assertIn('scene.coarseRenders = envOn("XPU2_SESSION_COARSE_RENDERS", false);', session)
        kit = ROOT / 'kit/MoonRayForModo'
        self.assertIn("'xpu2/coarse_renders': (False, bool)", (kit / 'python/moonray_modo/preferences.py').read_text(encoding='utf-8'))
        self.assertIn("'XPU2_SESSION_COARSE_RENDERS': '1' if xpu2_coarse_renders() else '0',", (kit / 'python/moonray_modo/native.py').read_text(encoding='utf-8'))
        self.assertIn('cmd moonray.pref.xpu2CoarseRenders ?', (kit / 'preferences.cfg').read_text(encoding='utf-8'))


class ManyTextures(unittest.TestCase):
    def test_past_256_textures(self):
        # The user's attic scene went over to MoonRay XPU at "At most 256 textures" (2026-12-11). The limit is a sanity
        # one now; xpu2/interactive/many_textures_test.py renders 300 textures on each lane (0.6.3's XPU2 refuses it).
        source = (XPU2 / 'map_admission.h').read_text(encoding='utf-8')
        self.assertNotIn('table.size() < 256', source)
        self.assertIn('need(table.size() < 65536, "At most 65536 textures");', source)
        self.assertIn("p.add_argument('--count', type=int, default=300)", (XPU2 / 'many_textures_test.py').read_text(encoding='utf-8'))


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
