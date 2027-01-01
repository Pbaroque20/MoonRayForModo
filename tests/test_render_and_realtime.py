# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime switched on after a render, and a render after realtime: what XPU2 keeps of the one for the other, and what it no longer waits
for (xpu2/interactive/INDEXER.md 27). A car at 3840 x 2160 took 9 s to its first picture in realtime after a render."""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / 'xpu2' / 'interactive'


def source(name):
    return (HERE / name).read_text(encoding='utf-8')


def part(text, begins, ends):
    start = text.index(begins)
    return text[start:text.index(ends, start + len(begins))]


class TheProcessorsScene(unittest.TestCase):
    """In two levels for realtime, in one for a render, which is traced faster in it: another one each time."""

    def test_one_serves_the_other_no_more_than_before(self):
        self.assertIn('bool serves(const cpu::Plan& p) const { return plan && two == cpuTwoLevels(p); }', source('async_cpu.h'))
        prepare = part(source('xpu2_session.cc'), '            if (madeAlongside) {\n', '        rhea::stepLaps()("the processor\'s scene");')
        self.assertEqual(prepare.count('cpuScene->serves(*plan)'), 3)

    def test_made_beside_the_cards_and_waited_for_before_it_is_used(self):
        text = source('xpu2_session.cc')
        self.assertIn('cpuComing = std::async(std::launch::async, [p = plan] { return std::make_unique<async::CpuScene>(p); });', text)
        # Not where the card has nothing to be made ready, nor in a drag.
        self.assertIn('scene.cpuBeside = fresh && !rheaDragStep && gpu && gpuUsable && gpuPlan && envOn("XPU2_SESSION_CPU_BESIDE", true);', text)
        made = text.index('                    renderer = std::make_unique<async::Renderer>(scene.plan, *scene.cpuScene,')
        self.assertLess(0, made - text.rindex('scene.takeCpu();', 0, made), 80)
        phase_one = part(text, 'auto rheaEarlyPhaseOne = [&](bool atOnce) -> bool {', 'rheaReadDraft();')
        self.assertIn('scene.takeCpu();', phase_one)
        # A command cut short, or the next one: none is left on its way while the scene it is made from is edited.
        self.assertIn('~AlongsideCleared() { scene.alongside = nullptr, scene.settleCpu(); }', text)
        self.assertRegex(text, r'void prepare\(\) \{\n        takeCpu\(\);')


class TheCard(unittest.TestCase):
    def setUp(self):
        self.text = source('async_gpu.h')

    def test_the_hosts_films_stay_where_the_size_does(self):
        self.assertIn('if (plan_ && !otherSize(*plan)) holdHostFilms();', self.text)
        # And are let go of however the preparation ends.
        self.assertIn('~FilmsGone() { held.clear(); }', self.text)
        films = part(self.text, '    void makeFilms(const cpu::Plan& held) {', '    std::vector<gpu::B> hostFilms_;')
        for name in ('hostSums', 'hostOdd', 'hostCounts', 'hostProvSums', 'hostProvCounts', 'hostErrors', 'hostAovs', 'hostHeat'):
            self.assertRegex(films, r'scene_\.%s = hostFilm\(' % name)
            self.assertIn('&scene_.%s' % name, part(self.text, '    void holdHostFilms() {', '\n    }\n'))

    def test_a_lights_picture_goes_there_once(self):
        lights = part(self.text, 'const auto pictureOnCard = [&]', 'uploadLights(*plan, deviceLights);')
        self.assertIn('if (const auto had = picturesBefore.find(data.get()); had != picturesBefore.end()) at = std::move(had->second);', lights)
        self.assertEqual(self.text.count('= pictureOnCard(data);'), 2)      # a light's, a filter's
        # Not kept from a scene that is let go of whole.
        self.assertIn('cardPictures_.clear();', part(self.text, '    void dropScene() {', '\n    }\n'))

    def test_the_threads_memory_is_taken_over(self):
        self.assertLess(self.text.index('gpu::B scratchBefore = std::move(scene_.scratch);'), self.text.index('        plan_ = plan;\n        scene_ = {};'))
        self.assertIn('if (scratchBefore) freeNow += scratchBefore->bytes;', self.text)       # (counted as free, as it was before)
        self.assertRegex(self.text, r'scratchBefore->bytes >= scratchBytes && scratchBefore->bytes - scratchBytes <= scratchBytes / 4\)\n\s+'
                                    r'scene_\.scratch = std::move\(scratchBefore\);')


class APictureNobodyWaitsFor(unittest.TestCase):
    """Realtime switched off asks for its last picture to be finished, with all its outputs. A render that waits by then has no use for it."""

    def test_let_go(self):
        text = source('xpu2_session.cc')
        frames = part(text, 'async::RenderResult x = renderer->render(o);', 'const bool cut = (completion || parts) && (x.cancelled || fadeQuit);')
        self.assertIn('if (x.drained && !x.failed && waiting()) x.cancelled = true;', frames)
        # After what a stopped frame's launches are left for, before the learning and once more after it.
        self.assertEqual([m.group(0) for m in re.finditer(r'rheaHarvestPlan = scene\.plan;|unwanted\(\);|rheaView\.learn\(', frames)],
                         ['rheaHarvestPlan = scene.plan;', 'unwanted();', 'rheaView.learn(', 'unwanted();'])
        self.assertIn('if (!result.cancelled && !held && !standalone().on && (scene.plan->realtime || result.drained) && waiting()) result.cancelled = true;', text)

    def test_nor_its_files(self):
        # Of a render that was stopped, never of one that ends by itself: those are what was asked for. Realtime's for any step (test_rhea_view_ahead).
        text = source('xpu2_session.cc')
        self.assertIn('else if (result.drained && !standalone().on) unwanted = waiting;', text)
        self.assertIn('aov::writeOutputs(*scene.plan->aovs, result, width, height, warnings, false, {}, unwanted);', text)
        self.assertIn('complete = !(result.drained && !standalone().on && waiting()) && !filesLeft;', text)      # (said as stopped: they may not be whole)
        # Before a render's own are begun no other is asked for: a checkpoint's are written to the end.
        self.assertEqual(text.count('aov::writeOutputs('), 2)


if __name__ == '__main__':
    unittest.main()
