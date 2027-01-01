# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rhea's Live materials (rhea/DESIGN.md 50, 52 and 54): its cells keep the light alone, and its points are shaded on the
graphics card by a program of its own. The default look since 2026-12-23, wherever the card shades it."""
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


class TheDefault(unittest.TestCase):
    """The user, 2026-12-23: "yes make the new look the default"."""
    def setUp(self):
        self.session = code(text(XPU2 / 'xpu2_session.cc'))

    def why_not(self):
        return self.session.split('auto rheaLightNot = [&]() -> std::string {')[1].split('\n    };')[0]

    def test_on_unless_another_style_is_chosen(self):
        self.assertIn('bool rheaLive = true;', self.session)
        self.assertIn('rheaLive = style == "live";', self.session)
        self.assertIn('if (!rheaLive) return "another Rhea style is chosen";', self.why_not())
        # The environment first: 1 on the processor too, 0 never.
        self.assertTrue(self.why_not().strip().startswith('if (std::getenv("XPU2_SESSION_RHEA_LIGHT")) return'))

    def test_never_on_the_processor_unasked(self):
        # What rheaUseCard leaves to the processor, which takes seven times as long for a step of a drag: the hybrid look.
        why, card = self.why_not(), self.session.split('auto rheaUseCard = [&](bool on) {')[1][:1200]
        for reason in ('mode == 0', 'gpu::cardCount() == 0', 'gpu->rheaLightNever()', 'scene.plan->cpuOnlyMeshes != 0',
                       'sceneHasCpuAloneObjects', 'async::GpuLane::cpuOnly(scene.plan)', '"XPU2_SESSION_RHEA_GPU_HITS"',
                       '"XPU2_SESSION_RHEA_GPU_STORE"', '"XPU2_SESSION_RHEA_LIGHT_CARD"'):
            self.assertIn(reason, why, reason)
        for reason in ('scene.plan->cpuOnlyMeshes != 0', 'sceneHasCpuAloneObjects', '!rheaCardHits', '!gpuUsable'):
            self.assertIn(reason, card, reason)

    def test_decided_in_one_place_before_anything_is_drawn(self):
        # Before the first scene (the card's program made ahead, a kept store taken back by its kind), then at every command
        # before phase one, so that a style chosen shows with the next command and the scene is not loaded again.
        self.assertNotRegex(self.session, r'rheaView\.op\.light\s*=[^=]')
        self.assertEqual(self.session.count('rheaReadDraft(), rheaSetLook();'), 2)
        first, command = [m.start() for m in re.finditer(re.escape('rheaReadDraft(), rheaSetLook();'), self.session)]
        self.assertLess(first, self.session.index('auto makeLane = [&]'))
        self.assertLess(self.session.index('scene.prepare();', first), command)
        self.assertLess(command, self.session.index('const bool rheaKeeps ='))
        self.assertLess(command, self.session.index('rheaEarlyDone = rheaEarlyPhaseOne('))

    def test_the_two_kinds_of_cells_never_mix(self):
        self.assertIn('if (rheaView.op.light != why.empty()) rheaPutBy(), rheaView.look(why.empty());', self.session)
        self.assertRegex(code(text(ROOT / 'rhea/rhea_realtime.h')),
                         r'void look\(bool light\) \{\s*if \(op\.light == light\) return;\s*op\.light = light;\s*reset\(\);\s*\}')
        cache = code(text(ROOT / 'rhea/rhea_cache.h'))
        self.assertIn('if (it->key != key || it->store->shapeFlags() != live.shapeFlags()) continue;', cache)      # in memory
        self.assertRegex(code(text(ROOT / 'rhea/object_warp.h')), r'albedo != shapeFlags\(\)\) return false;')          # on disk
        self.assertIn('(op.lightOnly ? 12 : 0)', code(text(ROOT / 'rhea/object_warp.h')))


class ProgramOfItsOwn(unittest.TestCase):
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
        # OptiX makes the code around each trace anew: about 35 places took it over six minutes to compile, one 25 seconds. (One
        # in each of its two programs, the points' and the one ahead of it: tests/test_rhea_shadows.py.)
        core = code(text(XPU2 / 'rhea_light_core.h'))
        self.assertEqual(core.count('backend.trace('), 2)
        self.assertEqual(core.count('backend.visible('), 2)
        # (And one each for what is asked of the scene as it was beside the one that is: tests/test_rhea_stands.py.)
        self.assertEqual((core.count('backend.traceIn('), core.count('backend.openIn(')), (1, 1))
        self.assertEqual(code(text(XPU2 / 'async_rhea.cu')).count('backend.trace('), 2)      # their first hits, the outlines' rays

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

    def test_hair_by_its_own_colour(self):
        # Its lobes taken for the wide mirrors they are, a tuft was a smooth dark lump. Both devices take it for a surface of the
        # colour it was given, and it learns from all that is seen of it: its light is in no diffuse output.
        for source in (XPU2 / 'rhea_light_core.h', ROOT / 'rhea/matter.h'):
            body = code(text(source))
            self.assertRegex(body, r'if \((xpu2::interactive::rhealight::)?hairColour\(bsdf, record, hair\)\) \{\s*m\.hair = true;\s*continue;', source.name)
            self.assertRegex(body, r'if \(m\.hair\)\s*for \(int c = 0; c < 3; \+\+c\) m\.diffuse\[c\] \+= hair\[c\];\s*m\.diffused = ', source.name)
        learning = code(text(ROOT / 'rhea/rhea_realtime.h'))
        self.assertIn('m.hair = made.hair, m.under = made.under;', learning)
        self.assertIn('!lightMatter[i].hair ? av[o.diffuse + c] : film.rgba[i * 4 + c] - ', learning)

    def test_what_lies_beside_is_not_a_surfaces_own(self):
        # The user's Cobra, 2026-12-24: its paint is a metal, with no diffuse colour. Its pixels along a badge's rim had some of
        # the badge's red and white in them, and that, kept as the paint's colour as seen, was all there was for the whole car: it
        # turned purple. Only light that comes from under a surface is kept so, and only such a surface asks for it.
        core, warp, learning = code(text(XPU2 / 'rhea_light_core.h')), code(text(ROOT / 'rhea/object_warp.h')), code(text(ROOT / 'rhea/rhea_realtime.h'))
        for source in (XPU2 / 'rhea_light_core.h', ROOT / 'rhea/matter.h'):
            self.assertIn('m.under = bsdf.bssrdf.type != sh::BssrdfNone;', code(text(source)), source.name)
        self.assertRegex(learning, r'\} else if \(lightMatter\[i\]\.under && [^\n]*\{\s*for [^\n]*\s*q\.weight = weight, q\.seen = ObjectStore::SeenAs;')
        self.assertEqual(learning.count('ObjectStore::SeenAs'), 1)
        self.assertEqual(core.count('= m.under ? facingOf(s, obj | SeenAs) : nullptr; f && f->kept &&'), 2)
        self.assertEqual(core.count('facingOf(s, obj | SeenAs)'), 2)
        self.assertEqual(len(re.findall(r'm\.under && store\.has\((o\.)?obj \| ObjectStore::SeenAs\)', warp)), 2)
        self.assertEqual(len(re.findall(r'store\.has\((o\.)?obj \| ObjectStore::SeenAs\)', warp)), 2)
        # A mesh's mean colours, which broad reflections go by, tell it too.
        self.assertIn('addTo(&p.sum[14], m.under ? 1.0f : 0.0f)', core)
        self.assertIn('m.under = p.sum[14] * each > 0.5f;', core)
        self.assertIn('p.sum[14] += m.under ? 1.0f : 0.0f;', warp)
        self.assertIn('m.under = s[14] * Each > 0.5f;', warp)

    def test_a_dark_pixel_beside_a_bright_one_counts_for_little(self):
        # With a corner of white in it, a black pixel's light over its middle's colour is forty times what it gets, and all
        # along a texture's edge none beside it says otherwise.
        learning = code(text(ROOT / 'rhea/rhea_realtime.h'))
        body = learning.split('float lightClean(')[1].split('\n    }\n')[0]
        self.assertIn('* lightClean(w, h, unsigned(i - y * w), unsigned(y));', learning)
        self.assertIn('const float* albedo = lightMatter[i].diffuse;', learning)
        # Never by the colour of what stands before it or behind: a blue ball was dark wherever a white one had hidden it.
        self.assertIn('if (!m.known || (m.hair && !own.hair) || std::fabs(learnDepth[j] - learnDepth[i]) > op.warpJump * learnDepth[i]) continue;', body)
        # An edge's own pixels are not learned from, but those beside them have their colour: it is read before that is settled.
        matter = learning.split('template <class Left> void lightMatterOf(')[1].split('\n    }\n')[0]
        self.assertLess(matter.index('m.diffuse[c] = float(made.diffuse[c] * made.presence);'), matter.index('m.known = 2;'))

    def test_no_rays_for_the_light_of_a_strand(self):
        # Sent through the strands about it they took the card longer than all the rest of a step of a drag.
        core, warp = code(text(XPU2 / 'rhea_light_core.h')), code(text(ROOT / 'rhea/object_warp.h'))
        for line in re.findall(r'\n\s+guess = [^;]*guessRays[^;]*;', core):
            self.assertIn('&& !strandsAt(s, hit.geom)', line)
        self.assertEqual(len(re.findall(r'\n\s+guess = [^;]*guessRays', core)), 2)
        self.assertIn('if (strandsAt(s, hit.geom)) o.flags |= Guessed;', core)
        self.assertIn('].strands = strandsOf(plan, unsigned(i));', warp)
        self.assertIn('!strandsOf(*scene.plan, hit.geom) && guessAt(scene, backend, store, hit, way, foot, wide, fit)', warp)
        self.assertIn('const bool guessed = !o.guessed && !found', warp)

    def test_what_a_cell_may_be_drawn_across(self):
        # Never two objects, nor one that faces two ways: teeth along a gap, a wheel's spokes as blocks.
        warp = text(ROOT / 'rhea/object_warp.h')
        body = warp.split('    bool bareAlike(const Bare& a, const Bare& b) const {')[1].split('\n    }\n')[0]
        self.assertIn('if (!(op.objectEdges || op.light) || a.kind != 1 || b.kind != 1) return true;', body)
        self.assertIn('if (a.obj != b.obj) return false;', body)
        self.assertIn('return c >= float(op.creaseCos) || none(a) || none(b);', body)
        # One rule, whoever asks: a node at a time, or a step's whole grid (tests/test_rhea_step_lists.py holds it to what it says).
        self.assertIn('auto oneSurface = [&](const Node* a, const Node* b) { return bareAlike(bareOf(*a), bareOf(*b)); };', warp)
        self.assertEqual(warp.count('smoothBare('), 3)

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
