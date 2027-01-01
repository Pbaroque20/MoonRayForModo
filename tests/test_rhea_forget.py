# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Rhea's cache lets go of (rhea/object_warp.h ObjectStore::forget, takeOut): a thing that was pulled, its cells taken out where they lie while every other
stays, held to less. Laid out anew and published again, 724,000 cells took 0.7 s of the first picture after the mouse was up."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
WARP = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
CHECK = r'''
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <map>
#include <random>
#include <thread>
#include <unordered_map>
#include <vector>
#define X2_HD
namespace xpu2::interactive::surface { struct V3 { float x, y, z; }; }
#include "@STORE@"
namespace surface = xpu2::interactive::surface;
template <class F>
void parallel(unsigned threads, size_t n, F f) {
    std::atomic<size_t> next{0};
    std::vector<std::thread> all;
    for (unsigned t = 0; t < threads; ++t) all.emplace_back([&] { for (size_t k; (k = next++) < n;) f(k); });
    for (std::thread& t : all) t.join();
}
struct Store {
    static constexpr int NB = xpu2::interactive::rheastore::NB, NV = xpu2::interactive::rheastore::NV, VW = xpu2::interactive::rheastore::VW;
    static constexpr std::uint32_t SeenAs = 0x80000000u;
    struct { bool lightOnly = true, byObject = true; unsigned threads = 5; } op;
@TABLE@
    Table light, fine, shown;
    struct Noise { float off = 0, own = 0; };
    std::vector<Noise> noise;
    struct Facing { int kept = 0; };
    std::map<std::uint32_t, Facing> facings;
    struct Add { std::uint32_t obj; };
    struct Coming { std::vector<std::vector<Add>> rows; };
    std::vector<Coming> coming;
    int published = 0, summed = 0;
    std::uint64_t generation = 0;
    static std::uint64_t freshGeneration() { static std::uint64_t n = 0; return ++n; }
    bool publish() { ++published; return true; }
    void sumFacings() { ++summed; }
@FORGET@
};
struct Key { long long x, y, z; int level, bin; std::uint32_t obj; bool operator<(const Key& o) const { return std::tie(x, y, z, level, bin, obj) < std::tie(o.x, o.y, o.z, o.level, o.bin, o.obj); } };
int main() {
    std::mt19937 at(11);
    const auto any = [&](int n) { return int(at() % unsigned(n)); };
    int wrong = 0, gone = 0, kept = 0, held = 0, pages = 0;
    for (int trial = 0; trial < 12; ++trial) {
        Store s;
        s.op.lightOnly = trial % 3 != 2;
        const bool extras = trial % 3 == 2, slopes = s.op.lightOnly;
        // (Cells of a few small objects close together, so that runs of full slots hold several of them; and one trial whose table is half full.)
        const int many = trial == 11 ? 32000 : 9000;
        std::map<Key, std::array<float, 4>> was;
        for (int k = 0; k < many; ++k) {
            const int level = any(3) - 2;
            const double size = std::ldexp(1.0, level);
            const std::uint32_t obj = std::uint32_t(1 + any(9)) | (any(5) ? 0u : Store::SeenAs);
            const surface::V3 p{float((any(40) + 0.5) * size), float((any(40) + 0.5) * size), float((any(40) + 0.5) * size)};
            const int bin = any(6);
            Store::Table::Entry& e = s.light.slot(p, level, bin, obj);
            if (e.v[Store::VW] > 0) continue;
            for (float& v : e.v) v = 0.5f + any(1000) * 0.01f;
            e.v[Store::VW] = 1.0f + any(40);
            const size_t i = s.light.last;
            if (extras) for (float& v : s.light.more(i).v) v = e.v[0];
            if (slopes) for (float& v : s.light.slope(i).s) v = e.v[1];
            was[{e.x, e.y, e.z, e.level, e.bin, e.obj}] = {e.v[0], e.v[3], e.v[Store::VW], 0};
        }
        // As it is once its cells are published: beside each, slot for slot, what lookups read.
        const size_t size = s.light.slots.size();
        s.light.regrown = trial % 6 == 3, s.light.changed.assign(size, 0), s.light.dirty.assign(size / Store::Table::PageSlots + 1, 0);
        s.shown.slots.assign(size, {}), s.shown.grads.assign(size, {}), s.noise.assign(size, {});
        for (size_t i = 0; i < size; ++i) {
            const Store::Table::Entry& e = s.light.slots[i];
            if (!e.full) continue;
            s.shown.slots[i] = e, s.shown.slots[i].v[0] = 2 * e.v[0], s.noise[i].off = e.v[0] / e.v[Store::VW];
            s.shown.grads[i].s[4] = 3 * e.v[0], s.light.changed[i] = e.x % 7 == 0;
        }
        s.shown.used = s.light.used, s.shown.regrown = false;
        for (std::uint32_t obj = 1; obj < 10; ++obj) s.facings[obj], s.facings[obj | Store::SeenAs];
        s.coming.push_back({{{{2}, {3}, {2u | Store::SeenAs}}}});
        std::vector<std::uint8_t> out(10, 0);
        out[2] = out[5] = 1;
        const bool moved = trial % 2 == 0, beside = s.op.lightOnly && !s.light.regrown;
        const double most = trial % 4 == 1 ? 0 : 8;
        const auto goes = [&](std::uint32_t obj) { return out[obj & ~Store::SeenAs] && (moved || !s.op.lightOnly || (obj & Store::SeenAs)); };
        s.forget(out, most, moved);
        size_t full = 0;
        for (const auto& [k, v] : was) {
            const long long i = s.light.index(k.x, k.y, k.z, k.level, k.bin, k.obj);
            if (goes(k.obj)) { wrong += i >= 0, ++gone; continue; }
            if (i < 0) { ++wrong; continue; }
            ++kept, ++full;
            const Store::Table::Entry& e = s.light.slots[size_t(i)];
            const float by = most > 0 && v[2] > most ? float(most / v[2]) : 1.0f;
            held += by < 1;
            const auto near = [&](float a, float b) { if (!(std::fabs(a - b) <= 1e-5f * std::fabs(b))) ++wrong; };
            near(e.v[0], v[0] * by), near(e.v[Store::VW], v[2] * by), near(e.v[3], v[1] * (s.op.lightOnly ? by * by : by));
            if (extras) near(s.light.extras[size_t(i)].v[1], v[0] * by);
            if (!beside) continue;
            const Store::Table::Entry& o = s.shown.slots[size_t(i)];
            wrong += !o.full || o.x != e.x || o.y != e.y || o.z != e.z || o.obj != e.obj || o.level != e.level || o.bin != e.bin;
            near(o.v[0], 2 * v[0] * by), near(o.v[Store::VW], v[2] * by), near(s.shown.grads[size_t(i)].s[4], 3 * v[0] * by), near(s.noise[size_t(i)].off, v[0] / v[2]);
            wrong += s.light.changed[size_t(i)] != (k.x % 7 == 0);
            wrong += !s.shown.dirty[size_t(i) / Store::Table::PageSlots] && by < 1;
        }
        size_t lies = 0, shows = 0;
        for (const auto& e : s.light.slots) lies += e.full;
        for (const auto& e : s.shown.slots) shows += e.full;
        wrong += lies != full || s.light.used != full || (beside && (shows != full || s.shown.used != full || s.shown.regrown));
        wrong += s.published != (s.op.lightOnly && !beside) || s.summed != beside || s.generation == 0;
        wrong += s.facings.count(2u | Store::SeenAs) || s.facings.count(2) != (goes(2) ? 0u : 1u) || s.facings.count(3) != 1;
        wrong += s.coming[0].rows[0].size() != (goes(2) ? 1u : 2u);
        pages += int(s.light.slots.size() / Store::Table::PageSlots);
    }
    std::printf("wrong %d gone %d kept %d held %d pages %d\n", wrong, gone, kept, held, pages);
}
'''


class Forget(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
    def test_what_goes_goes_and_all_else_is_found(self):
        table = WARP[WARP.index('    struct Table {'):WARP.index('    Table light, fine;  // the colours')]
        begins = WARP.index('    void forget(const std::vector<std::uint8_t>& gone, double most, bool moved = false) {')
        forget = WARP[begins:WARP.index('    // Something added to the scene or taken from it:', begins)]
        text = CHECK.replace('@STORE@', (ROOT / 'xpu2/interactive/rhea_store_core.h').as_posix()).replace('@TABLE@', table).replace('@FORGET@', forget)
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'forget.cpp'), Path(folder, 'forget.exe')
            source.write_text(text, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-o', str(program), str(source)], env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, '\n'.join(line for line in made.stderr.splitlines() if 'error' in line)[:3000])
            said = subprocess.run([str(program)], check=True, env=env, capture_output=True, text=True, timeout=120).stdout
        numbers = dict(zip(said.split()[::2], map(int, said.split()[1::2])))
        self.assertEqual(numbers['wrong'], 0, said)
        self.assertTrue(numbers['gone'] > 5000 and numbers['kept'] > 30000 and numbers['held'] > 10000, said)

    def test_a_thing_let_go_of_leaves_no_light_where_it_was(self):
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('rheaView.store.forget(still.rigid, rheaKeptWeight, true);', session)


if __name__ == '__main__':
    unittest.main()
