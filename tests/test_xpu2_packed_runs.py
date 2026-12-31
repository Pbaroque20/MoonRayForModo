# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's kept tessellations packed (packed_runs.h; the user, 2026-12-30: "yes try compressing the prepared meshes"): an
array comes back as it was, whichever way it went, and a file cut short or spoiled is known for one."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include "packed_runs.h"
#include <cmath>
#include <cstdio>
#include <fstream>
#include <functional>
#include <random>
#include <sstream>
using namespace xpu2::interactive;
static int wrong = 0;
static const auto always = [] { return true; };
static void need(bool v, const char* what) { if (!v) { std::printf("WRONG: %s\n", what); ++wrong; } }
template <class T> static std::string packedOf(const std::vector<T>& v) {
    std::stringstream f(std::ios::in | std::ios::out | std::ios::binary);
    packed::Writer w; w.write(f, v.data(), v.size() * sizeof(T), always); return f.str(); }
// Read back, its runs unpacked in any order; false where it is known not to be what was written.
template <class T> static bool back(const std::string& file, std::vector<T>& v) {
    std::istringstream f(file, std::ios::binary); std::vector<packed::Packed> runs;
    if (!packed::read(f, file.size(), v, [&](packed::Packed run) { runs.push_back(std::move(run)); })) return false;
    for (size_t k = runs.size(); k--;) if (!packed::unpack(runs[k])) return false;
    return true; }
template <class T> static void round(const char* name, const std::vector<T>& v, double most) {
    const std::string file = packedOf(v); std::vector<T> r{T{}}; need(back(file, r), name); need(r == v, name);
    if (v.size() * sizeof(T) > 100000) need(double(file.size()) <= most * double(v.size() * sizeof(T)) + 200, (std::string(name) + ": larger than it should be").c_str());
    std::printf("%s: %zu bytes in %zu, way %d\n", name, v.size() * sizeof(T), file.size(), v.empty() ? 0 : int(file[8])); }
int main() {
    std::mt19937 chance(5); const size_t M = 1 << 20;
    for (size_t bytes : {size_t(0), size_t(4), size_t(12), size_t(4000), M - 4, M, M + 4, 4 * M - 4, 4 * M, 4 * M + 4, 9 * M + 12}) {
        std::vector<float> smooth(bytes / 4); for (size_t k = 0; k < smooth.size(); ++k) smooth[k] = std::sin(float(k) * 1e-4f) * 3 + float(k % 3);
        std::vector<float> noise(bytes / 4); for (float& x : noise) x = float(chance()) * 1e-9f;
        round("smooth", smooth, .95); round("noise", noise, 1.01); }
    // What stands at each corner: the same few values again and again, best as they are; numbers that count, best sorted.
    std::vector<float> corners; for (size_t t = 0; t < 400000; ++t) for (size_t c : {t / 2, t / 2 + 1, t / 2 + 700}) { std::mt19937 at{unsigned(c)}; corners.push_back(float(at()) * 1e-9f); corners.push_back(float(at()) * 1e-9f); }
    round("corners", corners, .45); need(packedOf(corners)[8] == 1, "corners go as they are");
    std::vector<unsigned> count; for (unsigned t = 0; t < 900000; ++t) for (unsigned c : {t, t + 1, t + 700}) count.push_back(c);
    round("triangles", count, .2); need(packedOf(count)[8] == 2, "triangles go sorted");
    round("letters", std::vector<char>{'a', 'b', 'c', 'd', 'e', 'f', 'g'}, 9); round("no letters", std::vector<char>{}, 9);
    // Several arrays in one file, one after another.
    { std::stringstream f(std::ios::in | std::ios::out | std::ios::binary); packed::Writer w; w.write(f, corners.data(), corners.size() * 4, always); w.write(f, nullptr, 0, always); w.write(f, count.data(), count.size() * 4, always);
      const std::string file = f.str(); std::istringstream in(file, std::ios::binary); std::vector<float> a, b{1}; std::vector<unsigned> c; const auto take = [](packed::Packed run) { need(packed::unpack(run), "a run"); };
      need(packed::read(in, file.size(), a, take) && packed::read(in, file.size(), b, take) && packed::read(in, file.size(), c, take), "three arrays"); need(a == corners && b.empty() && c == count, "three arrays as they were"); }
    // Told to stop: at the next run, and it says so.
    { std::stringstream f(std::ios::in | std::ios::out | std::ios::binary); packed::Writer w; const std::vector<unsigned> long_(5 * M, 7); int asked = 0;
      need(!w.write(f, long_.data(), long_.size() * 4, [&] { return ++asked < 3; }) && asked == 3, "told to stop"); }
    // Cut short anywhere, and spoiled anywhere: known, and nothing asked for that the file cannot hold.
    count.resize(60000); const std::string whole = packedOf(count); unsigned cut = 0, spoiled = 0, unharmed = 0; std::vector<unsigned> r;
    for (size_t at = 0; at < whole.size(); at += 1 + at / 40) { need(!back(whole.substr(0, at), r), "cut short"); ++cut; }
    for (int turn = 0; turn < 4000; ++turn) {
        std::string held = whole; const size_t at = turn % 2 ? chance() % 17 : chance() % held.size(); held[at] = char(held[at] ^ (1 << chance() % 8));
        const bool said = back(held, r); if (said) { ++unharmed; need(r == count, "spoiled and not known"); } else ++spoiled; }
    need(spoiled > 3900, "spoiled files known"); std::printf("cut %u, spoiled %u, unharmed %u\n", cut, spoiled, unharmed);
    std::printf(wrong ? "%d wrong\n" : "all as they were\n", wrong); return wrong ? 1 : 0;
}
'''


@unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'Requires the toolchain')
class PackedRuns(unittest.TestCase):
    def test_each_array_comes_back(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'runs.cc', Path(folder) / 'runs.exe'
            source.write_text(PROGRAM, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(ROOT / 'xpu2/interactive'), str(source), '-o', str(program), '-lzstd'],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            ran = subprocess.run([str(program)], env=env, capture_output=True, text=True, timeout=100)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-500:])
            self.assertIn('all as they were', ran.stdout)


if __name__ == '__main__':
    unittest.main()
