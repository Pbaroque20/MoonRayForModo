# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a render at a large size waited for (the user, 2026-12-30: "we need to account for xpu2 performance on larger resolutions.
textures stream in at first and at high resolutions, both cpu/gpu stalls"): xpu2/interactive/INDEXER.md 26. Of the session's sources;
the pictures were compared by hand. (Textures read beside a render's frame: test_rhea_phase_two.)"""
import re
import unittest
from pathlib import Path

XPU2 = Path(__file__).resolve().parents[1] / 'xpu2/interactive'


def text(name):
    return re.sub(r'\s+', ' ', (XPU2 / name).read_text(encoding='utf-8'))


class LargePictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gpu, cls.render, cls.session = text('async_gpu.h'), text('async_render.h'), text('xpu2_session.cc')

    def test_a_render_s_launch_is_counted_in_samples(self):
        # A chunk of the first pass holds a quarter of a later one's: counted in chunks, half of the card's threads had nothing.
        self.assertIn('const bool counted = !plan_->realtime && adaptive;', self.render)
        self.assertIn('U64(gpu_->launchThreads()) * launchEach()', self.render)
        self.assertIn('if (counted) return U32(std::min<U64>(cap, remainingChunks));', self.render)
        # Each of the card's workers its share of them, so that the work stays spread over the picture.
        self.assertIn('const U64 mostEach = counted ? (most + gpuCells.size() - 1) / gpuCells.size() : ~0ull;', self.render)
        # And never more than the ring of provisional samples takes, by the samples a launch holds.
        self.assertIn('gpu_->sampleRoom(refineCount)', self.render)
        self.assertIn('const U64 mayRefine = partial_ ? (samples ? samples : U64(count) * itemsPerChunk_)', self.gpu)
        ring, most = (int(re.search(name + r' = (?:1u << )?(\d+)', self.gpu).group(1)) for name in ('ringChunks', 'maxChunksPerLaunch'))
        self.assertGreaterEqual(1 << ring, 3 * most)

    def test_a_large_render_begins_with_the_whole_view(self):
        self.assertIn('if (!scene.plan->realtime && generations && size_t(width) * height >= 2000000 && envOn("XPU2_SESSION_RENDER_COARSE", true)) '
                      'options.coarseFirst = coarseStart = true;', self.session)
        # Not one that is saved to be taken up again, whose passes are counted from the first (ResumeState::generated).
        saved = self.session.index('} else if (checkpointed && generations) {')
        self.assertLess(saved, self.session.index('envOn("XPU2_SESSION_RENDER_COARSE", true)'))
        # One generation, as before, for whoever reads the log; and no cell of it outlined.
        self.assertIn('if (levels > 1 && j + 1 < levels) shareSamples += samples;', self.render)
        self.assertIn('flights(claim.data(), counted && state.coarse() ? 0 : got);', self.render)

    def test_none_of_it_is_in_the_card_programs(self):
        headers = (XPU2 / 'build_async.py').read_text(encoding='utf-8').split('HEADERS')[1].split('\n\n')[0]
        for name in ('async_render.h', 'async_gpu.h'):
            self.assertNotIn("'%s'" % name, headers)


if __name__ == '__main__':
    unittest.main()
