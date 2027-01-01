# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a render at a large size waited for (the user, 2026-12-30: "we need to account for xpu2 performance on larger resolutions.
textures stream in at first and at high resolutions, both cpu/gpu stalls"): xpu2/interactive/INDEXER.md 26. Of the session's sources;
the pictures were compared by hand. (Textures read beside a render's frame: test_rhea_phase_two.)"""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

XPU2 = Path(__file__).resolve().parents[1] / 'xpu2/interactive'
GPP = Path(__file__).resolve().parents[1] / 'toolchain/msys64/ucrt64/bin/g++.exe'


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
        self.assertIn('const U64 mayRefine = partial_ ? (rest ? rest->most : samples ? samples : U64(count) * itemsPerChunk_)', self.gpu)
        ring, most = (int(re.search(name + r' = (?:1u << )?(\d+)', self.gpu).group(1)) for name in ('ringChunks', 'maxChunksPerLaunch'))
        self.assertGreaterEqual(1 << ring, 3 * most)

    def test_a_large_render_begins_with_the_whole_view(self):
        self.assertIn('if (!scene.plan->realtime && generations && size_t(width) * height >= 2000000 && envOn("XPU2_SESSION_RENDER_COARSE", true)) '
                      'options.coarseFirst = coarseStart = true;', self.session)
        # Not one that is saved to be taken up again, whose passes are counted from the first (ResumeState::generated).
        saved = self.session.index('} else if (checkpointed && generations) {')
        self.assertLess(saved, self.session.index('envOn("XPU2_SESSION_RENDER_COARSE", true)'))
        # All of one pass before the next, in every cell (below); in realtime they are put out one behind the other anyway.
        self.assertIn('if (!plan_->realtime && state.levels > 1) grid.passesInOrder(state.levels);', self.render)
        self.assertIn('grid.passOut(j);', self.render)
        # One generation, as before, for whoever reads the log; and no cell of it outlined.
        self.assertIn('if (levels > 1 && j + 1 < levels) shareSamples += samples;', self.render)
        self.assertIn('flights(claim.data(), counted && state.coarse() ? 0 : got);', self.render)

    def test_none_of_it_is_in_the_card_programs(self):
        headers = (XPU2 / 'build_async.py').read_text(encoding='utf-8').split('HEADERS')[1].split('\n\n')[0]
        for name in ('async_render.h', 'async_gpu.h'):
            self.assertNotIn("'%s'" % name, headers)


GRID = r'''
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <memory>
#include <random>
#include <stdexcept>
#include <thread>
#include <vector>
namespace xpu2::interactive::async {
using U32 = unsigned; using U64 = unsigned long long;
constexpr U32 TileSize = 8, TilePixels = 64;
struct Chunk { U32 tile, first, count, cell; };
@GRID@
}
using namespace xpu2::interactive::async;
constexpr U32 Passes = 5, First = 3;  // three over the whole view, and two of the generation after them
static std::unique_ptr<Grid> filled(bool ordered) {
    GridOptions o;
    auto g = std::make_unique<Grid>(512u, 384u, 8u, o, nullptr, true);
    if (ordered) g->passesInOrder(First);
    for (U32 j = 0; j < Passes; ++j) {
        std::vector<std::vector<Chunk>> cells(g->cellCount());
        for (U32 t = 0; t < 64 * 48; ++t) cells[g->cellOf(t)].push_back({t, j, 1, g->cellOf(t)});
        for (U32 c = 0; c < cells.size(); ++c) g->append(c, cells[c].data(), U32(cells[c].size()));
        g->passOut(j);
    }
    return g;
}
int main() {
    // One after another in a random order, sixteen workers of the card and six of the processor. How many samples of a later pass went out while
    // the same device had some of an earlier one to take.
    for (const bool ordered : {true, false}) {
        auto g = filled(ordered);
        std::mt19937 r(7);
        std::vector<U32> at(22, ~0u);
        std::vector<std::vector<U32>> left(2, std::vector<U32>(Passes, 0));
        for (U32 c = 0; c < g->cellCount(); ++c) for (U32 j = 0; j < Passes; ++j) left[U32(g->owner(c))][j] += 64;
        U32 early = 0, got = 0, whole = 0;
        std::vector<char> seen(64 * 48 * Passes, 0);
        for (bool any = true; any;) {
            any = false;
            std::vector<U32> turn(22);
            for (U32 i = 0; i < 22; ++i) turn[i] = i;
            std::shuffle(turn.begin(), turn.end(), r);
            for (U32 w : turn) {
                const Device d = w < 16 ? Device::Gpu : Device::Cpu;
                const U32 cell = g->choose(d, at[w], w);
                if (cell == ~0u) continue;
                at[w] = cell;
                Chunk out[8];
                const U32 n = g->claim(cell, 8, out, d);
                any |= n > 0;
                for (U32 i = 0; i < n; ++i) {
                    if (seen[out[i].tile * Passes + out[i].first]++) { std::printf("handed out twice\n"); return 1; }
                    ++got;
                    U32& of = left[U32(g->owner(cell))][out[i].first];
                    --of;
                    for (U32 j = 0; j < std::min(out[i].first, First); ++j) early += left[U32(d)][j] > 0;
                }
                if (!whole && !left[0][0] && !left[1][0]) whole = got;
            }
        }
        std::printf("%s: %u of %u handed out, %u too early, the view once over after %u\n", ordered ? "in order" : "as they came", got, 64 * 48 * Passes, early, whole);
    }
    // All at once: each chunk once, whoever takes it.
    auto g = filled(true);
    std::vector<std::atomic<int>> taken(64 * 48 * Passes);
    std::vector<std::thread> threads;
    for (U32 w = 0; w < 8; ++w) threads.emplace_back([&, w] {
        const Device d = w < 3 ? Device::Gpu : Device::Cpu;
        U32 cell = ~0u;
        while (!g->empty()) {
            cell = g->choose(d, cell, w);
            Chunk out[8];
            if (cell == ~0u) continue;
            for (U32 i = 0, n = g->claim(cell, d == Device::Gpu ? 8 : 1, out, d); i < n; ++i) ++taken[out[i].tile * Passes + out[i].first];
        }
    });
    for (auto& t : threads) t.join();
    long wrong = 0;
    for (auto& t : taken) wrong += t.load() != 1;
    std::printf("side by side: %ld not handed out once\n", wrong);
    return 0;
}
'''


class TheWholeViewFirst(unittest.TestCase):
    @unittest.skipUnless(GPP.exists(), 'needs the toolchain')
    def test_no_pass_begins_while_one_before_it_is_left(self):
        # A user's car at 3840 x 2160 stood in flat blocks for 40 s: each worker finished its cell, all its passes, before it went on.
        source = (XPU2 / 'async_grid.h').read_text(encoding='utf-8')
        grid = source[source.index('enum class Device'):source.rindex('}  // namespace')]
        with tempfile.TemporaryDirectory() as folder:
            made = Path(folder) / 'order.cpp'
            made.write_text(GRID.replace('@GRID@', grid), encoding='utf-8')
            env = dict(os.environ, PATH=str(GPP.parent) + os.pathsep + os.environ['PATH'])
            built = subprocess.run([str(GPP), '-std=c++17', '-O2', '-pthread', '-static', str(made), '-o', str(made.with_suffix('.exe'))], capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            said = subprocess.run([str(made.with_suffix('.exe'))], capture_output=True, text=True, env=env, timeout=60).stdout.splitlines()
        self.assertRegex(said[0], r'^in order: 15360 of 15360 handed out, 0 too early, the view once over after 3\d\d\d$', said)
        # (As they came, it is not until nearly all is.)
        self.assertGreater(int(said[1].split()[-1]), 9000, said)
        self.assertEqual(said[2], 'side by side: 0 not handed out once')


if __name__ == '__main__':
    unittest.main()
