# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a drag's step in Rhea works through on the processor (rhea/object_warp.h, virtual_surface.h; rhea/DESIGN.md 61): which cells of its
grid are smooth, the lists of points the graphics card is handed, sorted by what they are made of, where an outline is looked for, and the
threads all of it is shared among."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


def cut(text, first, last):
    """A piece of the source, from one line up to another."""
    return text[text.index(first):text.index(last, text.index(first))]


def ran(case, source):
    env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
    with tempfile.TemporaryDirectory() as folder:
        path, exe = Path(folder) / 'check.cpp', Path(folder) / 'check.exe'
        path.write_text(source, encoding='utf-8')
        built = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', str(path), '-o', str(exe)], capture_output=True, text=True, env=env)
        case.assertEqual(built.returncode, 0, built.stderr[-3000:])
        case.assertNotIn('array subscript', built.stderr)
        done = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=60)
    case.assertEqual(done.returncode, 0, done.stdout + done.stderr)
    return {name: float(value) for name, value in re.findall(r'(\w+) ([\d.e+-]+)', done.stdout)}


LISTS = r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <set>
#include <vector>
template <class F> void parallel(unsigned, size_t n, F f) { for (size_t k = 0; k < n; ++k) f(k); }
struct Node {
    float rgb[3], conf = 1, depth = 1, share = 1;
    double w = 1;
    std::uint8_t kind = 1;
    bool known = true, seen = true, kept = false;
    std::uint32_t obj = 1;
    float n[3], soft[3], tint[3];
};
struct Warp {
    struct { bool objectEdges = false, light = true; double jump = 0.03, creaseCos = 0.8, lightContrast = 0.12; bool lightSorted = true; } op;
    unsigned ranks_ = 7;
    std::vector<std::uint8_t> cells_;
    unsigned rankOf(const Node& o) const { return o.obj; }
@BARE@
@SORTS@
@RULE@
@EDGES@
};
static std::mt19937 at(61);
static double U(double a = 0, double b = 1) { return std::uniform_real_distribution<double>(a, b)(at); }
// The rule as it was told of a cell's four nodes, in doubles.
static bool smoothNodes(const Warp& s, const std::array<const Node*, 4>& c) {
    for (int k = 0; k < 4; ++k)
        if (c[k]->kind != c[0]->kind || (c[k]->kind != 1 && c[k]->kind != 2)) return false;
    if (c[0]->kind == 2) return true;
    double lo = c[0]->w, hi = lo;
    for (int k = 1; k < 4; ++k) lo = std::min(lo, c[k]->w), hi = std::max(hi, c[k]->w);
    if (!(lo > 0) || hi - lo > s.op.jump * hi) return false;
    for (int k = 1; k < 4; ++k) {
        const Node &a = *c[0], &b = *c[k];
        if (a.obj != b.obj) return false;
        double d = 0, la = 0, lb = 0;
        for (int i = 0; i < 3; ++i) d += double(a.n[i]) * b.n[i], la += double(a.n[i]) * a.n[i], lb += double(b.n[i]) * b.n[i];
        if (la > 0 && lb > 0 && d < s.op.creaseCos * std::sqrt(la * lb)) return false;
    }
    for (int ch = 0; ch < 3; ++ch) {
        double least = 1, most = 0;
        for (int k = 0; k < 4; ++k) {
            const double v = std::sqrt(std::clamp(double(c[k]->rgb[ch]) - double(c[k]->tint[ch]) * c[k]->soft[ch], 0.0, 1.0));
            least = std::min(least, v), most = std::max(most, v);
        }
        if (most - least > s.op.lightContrast) return false;
    }
    return true;
}
int main() {
    Warp s;
    int smooth = 0, apart = 0;
    for (int k = 0; k < 200000; ++k) {
        Node n[4];
        const double base = U(0.2, 0.8), much = U(0, 0.2), turn = U(0, 0.8), deep = U(0, 0.03);
        for (int i = 0; i < 4; ++i) {
            Node& o = n[i];
            o.w = 0.5 * (1 + U(0, deep)), o.obj = U() < 0.97 ? 1 : 2, o.kind = U() < 0.98 ? 1 : 2;
            const double a = U(0, turn), b = U(0, 6.28), l = U(0.5, 2);
            o.n[0] = float(l * std::sin(a) * std::cos(b)), o.n[1] = float(l * std::sin(a) * std::sin(b)), o.n[2] = float(l * std::cos(a));
            for (int c = 0; c < 3; ++c) o.tint[c] = 0.3f, o.soft[c] = float(U()), o.rgb[c] = float(base + U(0, much)) + o.tint[c] * o.soft[c];
        }
        const bool want = smoothNodes(s, {&n[0], &n[1], &n[2], &n[3]});
        const bool got = s.smoothBare(s.bareOf(n[0]), s.bareOf(n[1]), s.bareOf(n[2]), s.bareOf(n[3]));
        smooth += want, apart += want != got;
    }
    std::printf("smooth %d apart %d\n", smooth, apart);
    // The details' cells: each once, those of one material together, its points' places one after another, the picture's edge cut off.
    int wrong = 0;
    size_t cells = 0;
    for (int k = 0; k < 200; ++k) {
        const unsigned step = 1 + at() % 5, w = 9 + at() % 90, h = 9 + at() % 70, cw = (w - 1) / step + 1, ch = (h - 1) / step + 1;
        s.cells_.assign(size_t(cw) * ch, 0), s.cellRank_.assign(s.cells_.size(), 0);
        size_t all = 0;
        for (unsigned c = 0; c < cw * ch; ++c)
            if (c % cw * step < w && c / cw * step < h && U() < 0.4) s.cells_[c] = 1, s.cellRank_[c] = std::uint16_t(at() % 9), ++all;
        const size_t count = s.sortDetails(cw, ch, step, w, h);
        std::set<unsigned> had;
        size_t next = 0;
        unsigned rank = 0;
        for (const auto& d : s.details_) {
            const unsigned x = d.cell % cw * step, y = d.cell / cw * step, r = std::min<unsigned>(s.cellRank_[d.cell], s.ranks_ - 1);
            wrong += !s.cells_[d.cell] || !had.insert(d.cell).second || d.at != next || r < rank;
            rank = r, next += size_t(std::min(x + step, w) - x) * (std::min(y + step, h) - y);
        }
        wrong += had.size() != all || next != count, cells += all;
        // Where an outline is looked for: a cell that is none smooth and the eight about it, and about those the ones they look at.
        s.edgesAbout(cw, ch, step, 1);
        for (long y = 0; y < long(ch); ++y)
            for (long x = 0; x < long(cw); ++x) {
                int want = 0;
                for (long b = std::max(0l, y - 2); b <= std::min(long(ch) - 1, y + 2); ++b)
                    for (long a = std::max(0l, x - 2); a <= std::min(long(cw) - 1, x + 2); ++a)
                        if (s.cells_[size_t(b * long(cw) + a)]) want = std::max(want, std::max(std::labs(a - x), std::labs(b - y)) < 2 ? 2 : 1);
                wrong += s.edgeCells_[size_t(y * long(cw) + x)] != (step < 3 ? 1 : want == 2 ? 1 : want == 1 ? 2 : 0);
            }
    }
    std::printf("wrong %d cells %zu\n", wrong, cells);
}
'''
POOL = r'''
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <mutex>
#include <random>
#include <thread>
#include <vector>
#if defined(_WIN32)
#define NOMINMAX
#include <windows.h>
#endif
@POOL@
int main() {
    // Every item of every pass once and all of them by its end, passes of any length one after another, from four threads at a time.
    Pool pool(11);
    std::atomic<int> wrong{0}, passes{0};
    std::vector<std::thread> callers;
    for (int c = 0; c < 4; ++c)
        callers.emplace_back([&, c] {
            std::mt19937 at(c);
            std::vector<std::atomic<int>> seen(3000);
            for (int k = 0; k < 5000; ++k) {
                const size_t n = at() % (k % 7 ? 40 : 3000);
                for (size_t i = 0; i < n; ++i) seen[i].store(0, std::memory_order_relaxed);
                pool.run(n, [&](size_t i) { seen[i].fetch_add(1, std::memory_order_relaxed); });
                for (size_t i = 0; i < n; ++i) wrong += seen[i].load(std::memory_order_relaxed) != 1;
                ++passes;
                if (k % 500 == 0) std::this_thread::sleep_for(std::chrono::microseconds(at() % 300));
            }
        });
    for (auto& t : callers) t.join();
    // More items than one ticket counts, and pools of few workers, of none and of low priority, let go while they sleep or linger.
    std::atomic<long long> sum{0};
    pool.run(2500000, [&](size_t i) { sum.fetch_add(long(i), std::memory_order_relaxed); });
    wrong += sum.load() != 2500000ll * 2499999ll / 2;
    for (int k = 0; k < 40; ++k) {
        Pool few(unsigned(k % 4), k % 2 != 0);
        std::atomic<int> did{0};
        few.run(100, [&](size_t) { ++did; });
        wrong += did != 100;
        if (k % 3) std::this_thread::sleep_for(std::chrono::microseconds(k * 5));
    }
    std::printf("wrong %d passes %d\n", wrong.load(), passes.load());
}
'''


@unittest.skipUnless(COMPILER.is_file(), 'needs the compiler in toolchain/')
class StepLists(unittest.TestCase):
    def test_what_is_smooth_and_what_goes_to_the_card(self):
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        source = LISTS
        for name, first, last in (('@BARE@', "    // The grid's nodes in short: what a step's picture needs", '    struct Grid {\n'),
                                  ('@SORTS@', "    // The details' cells so (ringTogether)", '    std::vector<Bare> bare_;\n'),
                                  ('@RULE@', '    std::vector<Bare> bare_;\n', "    // The fine grid's nodes in short (ringTogether), and in the same look"),
                                  ('@EDGES@', '    // Where an outline may be: 1,', '    std::function<void()> gridMeanwhile_;')):
            source = source.replace(name, cut(warp, first, last))
        said = ran(self, source)
        # (Told in floats now: of cells on the very border between the two, one in ten thousand may go the other way.)
        self.assertGreater(said['smooth'], 20000, said)
        self.assertLess(said['apart'], 20, said)
        self.assertEqual(said['wrong'], 0, said)
        self.assertGreater(said['cells'], 10000, said)

    def test_the_threads_do_every_item_once(self):
        surface = (ROOT / 'rhea/virtual_surface.h').read_text(encoding='utf-8')
        said = ran(self, POOL.replace('@POOL@', cut(surface, 'class Pool {', '// Work on a thread marked as background')))
        self.assertEqual((said['wrong'], said['passes']), (0, 20000), said)

    def test_a_step_walks_its_grid_on_every_thread(self):
        """No look over all of the grid's nodes on one thread, in a step whose store knows the view."""
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertIn('if (!(wholeFine && wholeNodes_)) fillNodes(g, op.fillDepth, op.objectEdges);', warp)
        self.assertIn('if (fading_ && lightTogether_) guessTogether(nv, scene, g, threads);', warp)
        fade = cut(warp, '    void hybridFadeGrid(Grid& g, unsigned threads) {', '        const double sigma = ')
        self.assertIn('fading_ = unseen.load();\n        if (!fading_) return;', fade)
        self.assertNotIn('std::all_of(g.nodes', fade)


if __name__ == '__main__':
    unittest.main()
