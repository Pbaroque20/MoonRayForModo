# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 keeps every second sample of a pixel apart, and the two halves compared say how noisy it is: its sampler stops by that, and
the History's noise is made of it. Here the kit's own sequence (sample_stream.h) and its order of a pair (async_integrator.h,
pairPlace) are compiled and drawn over edges, slopes and plain noise: what the halves say has to fall as the samples grow, and to
be no less than what a pixel is off by; the samples themselves have to be the sequence's own."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include "sample_stream.h"
#include <cmath>
#include <cstdio>
#include <initializer_list>
using namespace xpu2::interactive::sample;
%s
static double shown(int kind, U32 p, double x, double y, double u) {
    const double at = (p %% 97) / 97.0;
    if (kind == 0) return y < at ? 1.0 : 0.05;
    if (kind == 1) return x < at ? 1.0 : 0.05;
    if (kind == 2) return 0.2 + 0.5 * y + 0.2 * x;
    return u < 0.2 ? 1.0 : 0.1;
}
static double truth(int kind, U32 p) {
    const double at = (p %% 97) / 97.0;
    return kind < 2 ? 0.05 + 0.95 * at : kind == 2 ? 0.55 : 0.28;
}
int main() {
    const U32 pixels = 3000;
    // The same samples, whatever their order: those of an even number from the first, and each place used once.
    for (U32 p = 0; p < pixels; ++p)
        for (U32 i = 0; i < 64; i += 2)
            if ((pairPlace(p, i) ^ pairPlace(p, i + 1)) != 1u || (pairPlace(p, i) | 1u) != (i | 1u)) return 1;
    long changed = 0;
    for (U32 p = 0; p < pixels; ++p)
        for (U32 i = 0; i < 64; i += 2) changed += pairPlace(p, i) != i;
    std::printf("changed %%.4f\n", double(changed) / (pixels * 32.0));
    for (int kind = 0; kind < 4; ++kind)
        for (int n : {5, 19, 65, 257}) {
            double read = 0, real = 0;
            for (U32 p = 0; p < pixels; ++p) {
                double sum = 0, odd = 0;
                for (int i = 0; i < n; ++i) {
                    const Identity id{p, pairPlace(p, U32(i)), 12345, 0};
                    const double v = shown(kind, p, draw(id, 0, 7), draw(id, 1, 7), unit(word(id, 40)));
                    sum += v;
                    if (i & 1) odd += v;
                }
                const double apart = odd / (n / 2) - (sum - odd) / (n - n / 2), off = sum / n - truth(kind, p);
                read += apart * apart / 4;
                real += off * off;
            }
            std::printf("%%d %%d %%.6f %%.6f\n", kind, n, std::sqrt(read / pixels), std::sqrt(real / pixels));
        }
    return 0;
}
'''


def order():
    """The order of a pair's samples, as the path tracer has it."""
    text = (SOURCE / 'async_integrator.h').read_text(encoding='utf-8')
    return re.search(r'X2_HD inline U32 pairPlace\(U32 pixel, U32 index\) \{\n.*?\n\}\n', text, re.S).group(0)


@unittest.skipUnless(COMPILER.is_file(), 'the compiler is not here')
class Halves(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'halves.cc', Path(folder) / 'halves.exe'
            source.write_text(PROGRAM % order(), encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-I', str(SOURCE), str(source), '-o', str(program)], check=True, env=env)
            said = subprocess.run([str(program)], check=True, env=env, stdout=subprocess.PIPE, universal_newlines=True).stdout.split('\n')
        cls.changed = float(said[0].split()[1])
        cls.found = {}
        for line in said[1:]:
            if line.strip():
                kind, samples, read, real = line.split()
                cls.found[('level edge', 'upright edge', 'slope', 'noise')[int(kind)], int(samples)] = float(read), float(real)

    def test_half_of_the_pairs_change_places(self):
        self.assertAlmostEqual(self.changed, 0.5, delta=0.01)

    def test_what_the_halves_say_falls_as_the_samples_grow(self):
        # By the root of the samples. (They said 0.27 of a level edge at any number of samples.)
        for scene in ('level edge', 'upright edge', 'slope', 'noise'):
            for few, many in ((5, 19), (19, 65), (65, 257)):
                fell = self.found[scene, few][0] / self.found[scene, many][0]
                self.assertAlmostEqual(fell / (many / few) ** 0.5, 1.0, delta=0.15, msg='%s, %d to %d' % (scene, few, many))

    def test_and_is_no_less_than_what_a_pixel_is_off_by(self):
        for (scene, samples), (read, real) in self.found.items():
            self.assertGreater(read, 0.95 * real, '%s, %d samples' % (scene, samples))
        # Where chance alone is at work the two are the same.
        for samples in (5, 19, 65, 257):
            read, real = self.found['noise', samples]
            self.assertAlmostEqual(read / real, 1.0, delta=0.06)

    def test_the_samples_are_as_even_as_the_sequence_makes_them(self):
        # An edge through a pixel is 0.44 / 257 ** 0.5 = 0.027 off by chance alone.
        self.assertLess(self.found['level edge', 257][1], 0.008)
        self.assertLess(self.found['upright edge', 257][1], 0.008)


class Used(unittest.TestCase):
    def test_every_sample_of_the_path_tracer_takes_its_place_so(self):
        text = (SOURCE / 'async_integrator.h').read_text(encoding='utf-8')
        paths = text[text.index('X2_HD inline SampleStatus integratePaths(const mixed::Config& c, U32 pixel, U32 frameIndex'):]
        self.assertIn('const U32 index = pairPlace(pixel, c.sampleBase ? frameIndex + c.sampleBase[pixel] : frameIndex);', paths)
        self.assertLess(paths.index('pairPlace('), paths.index('const sample::Identity root{pixel, index, c.seed, 0};'))
        # The half a sample is of goes by its number in the frame, on the card and on the processor.
        self.assertIn('if (index & 1) {', (SOURCE / 'async_gpu.cu').read_text(encoding='utf-8'))
        self.assertIn('if (index & 1) odd[p][c] += v[c];', (SOURCE / 'async_cpu.h').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
