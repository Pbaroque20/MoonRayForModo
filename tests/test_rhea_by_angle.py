# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's Live materials look up the materials that are one thing by the angle they are seen at (rhea/by_angle.h, rhea/DESIGN.md
56; 2026-12-25), read from the source: which have a table, what is still shaded, and that the graphics card and the processor
read the same one."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'


def code(path):
    return re.sub(r'//[^\n]*', '', Path(path).read_text(encoding='utf-8'))


class Tables(unittest.TestCase):
    def setUp(self):
        self.tables = code(ROOT / 'rhea/by_angle.h')
        self.light = code(XPU2 / 'rhea_light_core.h')

    def test_none_for_what_reads_more_than_the_angle(self):
        # Maps, hair, points, rounded edges.
        self.assertIn('!readsNothing(plan->materialPool, r.maps)) continue;', self.tables)
        self.assertIn('mesh.data->points || mesh.data->curveBasis', self.tables)
        self.assertIn('plan->roundMeshGrid[i] >= 0', self.tables)
        self.assertIn('if (m.hair) return false;', self.tables)

    def test_flat_normal_maps_read_nothing(self):
        # Each material of a Shader Tree carries two, bumped or not: with those taken for something to read none had a table.
        self.assertIn('if (program == sh::NoMapProgram) return true;', self.tables)
        self.assertIn('if (h.kind != sh::MapModoNormal || h.bindingCount || n[0] != 0.0f || n[1] != 0.0f || !(n[2] > 0.0f)) return false;', self.tables)

    def test_whether_the_angle_is_all_there_is_to_it_is_tried(self):
        # In three places, turned another way in each, and refused where they do not agree.
        self.assertIn('constexpr int Count = 3, Turns = 4;', self.tables)
        self.assertIn('if (hi[q] > lo[q] && !within(lo[q], hi[q], 0.15f)) return false;', self.tables)
        # What a place has none of is not told: a material without reflections was refused for having no roughness.
        self.assertIn('if (back > 0.02f * float(Turns)) tell(5, rough / back);', self.tables)
        # Brushed one way: its mean over all the ways round would lose the grain.
        self.assertIn('lobe.kind == sh::KindAnisoCookTorrance && lobe.ct.inputRoughness != lobe.ct.inputRoughnessV) return false;', self.tables)

    def test_seen_from_outside_and_from_inside(self):
        self.assertIn('st.entering = side == 0', self.tables)
        self.assertIn('table[(st.entering ? 0 : Angles) + i]', self.light)
        self.assertIn('Entries = 2 * Angles', self.tables)

    def test_the_card_and_the_processor_look_up_the_same(self):
        self.assertIn('angleMatter(s.angles', self.light)
        self.assertIn('rhealight::angleMatter(&tables[', self.tables)
        warp = code(ROOT / 'rhea/object_warp.h')
        self.assertEqual(warp.count('angles.matter(backend, '), 2)
        self.assertIn('angles.update(scene.plan, std::max(1u, op.threads));', warp)

    def test_lamps_in_a_reflection_need_its_lobes(self):
        self.assertRegex(self.light, r'return !\(first && s\.lamps && s\.glints && ')
        self.assertRegex(code(ROOT / 'rhea/object_warp.h'), r'\(op\.lightGlints && lamps_ && ')

    def test_the_same_materials_keep_their_tables(self):
        # Another plan for a camera, a light or a mesh moved; the card is sent them again only where they are others.
        self.assertIn('if (made && mark == mark_) return;', self.tables)
        self.assertIn('r.anglesMade != job.anglesMade', code(XPU2 / 'async_gpu.h'))

    def test_a_switch(self):
        self.assertIn('op.lightAngles = envOn("XPU2_SESSION_RHEA_LIGHT_ANGLES", true);', code(XPU2 / 'xpu2_session.cc'))


if __name__ == '__main__':
    unittest.main()
