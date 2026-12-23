# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's new look (rhea/DESIGN.md 50 and 52, XPU2_SESSION_RHEA_LIGHT): its cells keep the light alone, and its points are
shaded on the graphics card by a program of its own."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'


def text(path):
    return Path(path).read_text(encoding='utf-8')


def code(source):
    """A C++ source without its comments."""
    return re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', '', source, flags=re.S))


class ProgramOfItsOwn(unittest.TestCase):
    def test_off_unless_asked_for(self):
        session = text(XPU2 / 'xpu2_session.cc')
        self.assertEqual(session.count('rheaView.op.light = envOn("XPU2_SESSION_RHEA_LIGHT", false);'), 2)

    def test_no_other_program_changes_with_it(self):
        # A change of the light's source alone must not have everyone compile XPU2's shaders again (17 minutes).
        for other in XPU2.glob('*.cu'):
            if other.name != 'async_rhea.cu':
                self.assertNotIn('rhea_light_core.h', text(other), other.name)
        self.assertNotIn("'rhea_light_core.h'", text(XPU2 / 'build_async.py').split('HEADERS')[1].split('\n\n')[0])
        session = text(XPU2 / 'xpu2_session.cc')
        mark = re.search(r'for \(const std::string\* s : \{([^}]*)\}\) mix\(', session)[1]
        self.assertNotIn('rhea', mark.lower())

    def test_shipped_with_the_others(self):
        build = text(XPU2 / 'build_session.py')
        self.assertEqual(build.count("'rhea/async_rhea.ptx'"), 2)      # copied beside the program, and in its record

    def test_one_place_traces(self):
        # OptiX makes the code around each trace anew: about 35 places took it over six minutes to compile, one 25 seconds.
        core = code(text(XPU2 / 'rhea_light_core.h'))
        self.assertEqual(core.count('backend.trace('), 1)
        self.assertEqual(core.count('backend.visible('), 1)
        self.assertEqual(code(text(XPU2 / 'async_rhea.cu')).count('backend.trace('), 1)      # the outlines' rays

    def test_the_processor_goes_on_where_the_card_cannot(self):
        warp = text(ROOT / 'rhea/object_warp.h')
        self.assertIn('if (count && !lits) return lightTogether_ = false;', warp)
        self.assertIn('if (!(wholeFine && lightTogether_ && ringTogether())) {', warp)


class Colours(unittest.TestCase):
    def test_a_reflection_by_its_own_samples(self):
        # The user's Cobra, 2026-12-23: a dark blue metal under a clear coat came out nearly chrome by lobeAlbedo, a figure
        # MoonRay chooses samples by. Both devices read a material the same way.
        for source in (XPU2 / 'rhea_light_core.h', ROOT / 'rhea/matter.h'):
            self.assertRegex(code(text(source)), r'mirrors \? (xpu2::interactive::rhealight::)?givenBack\(', source.name)

    def test_what_a_cell_may_be_drawn_across(self):
        # Never two objects, nor one that faces two ways: teeth along a gap, a wheel's spokes as blocks.
        warp = text(ROOT / 'rhea/object_warp.h')
        body = warp.split('auto oneSurface = [&](const Node* a, const Node* b) {')[1].split('};')[0]
        self.assertIn('if (!(op.objectEdges || op.light) || a->kind != 1 || b->kind != 1) return true;', body)
        self.assertIn('if (a->obj != b->obj) return false;', body)
        self.assertIn('c >= op.creaseCos * la * lb', body)

    def test_a_filled_in_point_knows_its_place(self):
        # Worked out before the loop's own w (one over the depth) hides the picture's width: the background's points between
        # the traced ones all showed the picture's corner.
        warp = text(ROOT / 'rhea/object_warp.h')
        place = warp.index('o.at[0] = float(std::min<double>(double(i) * fine.step, w - 1) + 0.5)')
        self.assertLess(place, warp.index('double w = 0, depth = 0, conf = 0, weight = 0, learned = 0'))

    def test_no_debugging_prints_left(self):
        self.assertNotIn('RHEA_DEBUG_NODE', text(ROOT / 'rhea/object_warp.h'))


if __name__ == '__main__':
    unittest.main()
