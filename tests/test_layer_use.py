# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Which of a material's layers MoonLightIPR looks at for a bump, a slope or a presence (moonlightipr/src/layer_use.h), against going through all
of them: made-up stacks of layers, with groups, masks and gradients, gone through as the kernel does (evalLayers) with and without the marks."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include "layer_use.h"
#include <cstdio>
#include <cstdlib>
#include <random>
using namespace moonlightipr;
struct Row { unsigned channel, blend, flags, uvSlot; float value, opacity; };
// The kernel's loop, one number for each channel; what a layer brings goes by its value and, for a gradient, by another channel.
static void through(const std::vector<Row>& rows, unsigned only, float* channel) {
    float saved[GROUP_DEPTH][CHANNEL_COUNT]; unsigned savedUsed[GROUP_DEPTH], level = 0, used = 0; float masks[MASK_REGISTERS] = {1, 1, 1, 1};
    for (unsigned c = 0; c < CHANNEL_COUNT; ++c) channel[c] = c == CHANNEL_GROUP_MASK ? 1.0f : 0.01f * float(c);
    for (const Row& r : rows) {
        if (only && !(r.flags & only)) continue;
        const float masked = (r.flags & LAYER_MASKED) ? masks[(r.flags >> LAYER_MASK_SHIFT) & (MASK_REGISTERS - 1)] : 1.0f;
        if (r.channel == LAYER_GROUP_BEGIN) {
            if (level < GROUP_DEPTH) { for (unsigned c = 0; c < CHANNEL_COUNT; ++c) saved[level][c] = channel[c]; savedUsed[level] = used; used = 0; channel[CHANNEL_GROUP_MASK] = 1.0f; ++level; }
            continue;
        }
        if (r.channel == LAYER_GROUP_END) {
            if (level) {
                --level; const float own = (used >> CHANNEL_GROUP_MASK) & 1 ? channel[CHANNEL_GROUP_MASK] : 1.0f;
                for (unsigned c = 0; c < CHANNEL_COUNT; ++c) { if (c == CHANNEL_GROUP_MASK || !((used >> c) & 1)) continue; const float w = r.opacity * own * masked; channel[c] = saved[level][c] * (1 - w) + channel[c] * w; }
                channel[CHANNEL_GROUP_MASK] = saved[level][CHANNEL_GROUP_MASK]; used = savedUsed[level] | (used & ~(1u << CHANNEL_GROUP_MASK));
            }
            continue;
        }
        const bool mask = r.channel >= LAYER_MASK_BASE && r.channel < LAYER_MASK_BASE + MASK_REGISTERS;
        if (r.channel >= CHANNEL_COUNT && !mask) continue;
        const float value = (r.flags & LAYER_RAMP) && r.uvSlot < CHANNEL_COUNT ? r.value * channel[r.uvSlot] : r.value, w = r.opacity * masked;
        if (mask) { masks[r.channel - LAYER_MASK_BASE] = (1 - w) + value * w; continue; }
        channel[r.channel] = channel[r.channel] * (1 - w) + value * w; used |= 1u << r.channel;
    }
}
int main() {
    std::mt19937 dice(20261231); auto roll = [&](unsigned n) { return unsigned(dice() % n); }; auto part = [&] { return float(dice() % 1000) / 1000.0f; };
    const struct { unsigned mark; std::vector<unsigned> channels; } looks[] = {{LAYER_FOR_BUMP, {CHANNEL_BUMP}}, {LAYER_FOR_SLOPE, {CHANNEL_SLOPE}}, {LAYER_FOR_PRESENCE, {CHANNEL_DISSOLVE, CHANNEL_STENCIL}}};
    size_t all = 0, marked = 0; int wrong = 0;
    for (int k = 0; k < 20000; ++k) {
        std::vector<Row> rows; unsigned open = 0; const unsigned many = 4 + roll(24);
        for (unsigned i = 0; i < many; ++i) {
            Row r{}; r.value = part(), r.opacity = part(); const unsigned kind = roll(12);
            if (kind == 0 && open < GROUP_DEPTH) r.channel = LAYER_GROUP_BEGIN, ++open;
            else if (kind == 1 && open) r.channel = LAYER_GROUP_END, --open;
            else if (kind < 4) r.channel = LAYER_MASK_BASE + roll(MASK_REGISTERS);
            else if (kind == 4) r.channel = CHANNEL_GROUP_MASK;
            else if (kind < 7) r.channel = roll(2) ? CHANNEL_BUMP : roll(2) ? CHANNEL_SLOPE : roll(2) ? CHANNEL_DISSOLVE : CHANNEL_STENCIL;
            else r.channel = roll(CHANNEL_COUNT);
            if (roll(3) == 0) r.flags |= LAYER_MASKED | roll(MASK_REGISTERS) << LAYER_MASK_SHIFT;
            if (roll(4) == 0 && r.channel < LAYER_GROUP_BEGIN) r.flags |= LAYER_RAMP, r.uvSlot = roll(CHANNEL_COUNT);
            rows.push_back(r);
        }
        while (open--) { Row r{}; r.channel = LAYER_GROUP_END, r.opacity = part(); rows.push_back(r); }
        markLayers(rows.data(), unsigned(rows.size()));
        float whole[CHANNEL_COUNT], some[CHANNEL_COUNT]; through(rows, 0, whole);
        for (const auto& look : looks) {
            bool any = false; for (const Row& r : rows) for (unsigned c : look.channels) any |= r.channel == c;
            if (!any) continue;
            through(rows, look.mark, some);
            for (unsigned c : look.channels) if (some[c] != whole[c]) ++wrong;
            all += rows.size(); for (const Row& r : rows) marked += (r.flags & look.mark) != 0;
        }
    }
    std::printf("wrong %d, marked %.3f\n", wrong, double(marked) / double(all)); return wrong != 0;
}
'''


class Marks(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'no compiler here')
    def test_the_same_with_fewer_layers(self):
        with tempfile.TemporaryDirectory() as folder:
            made = Path(folder) / 'marks.exe'
            (Path(folder) / 'marks.cpp').write_text(PROGRAM, encoding='utf-8')
            env = dict(__import__('os').environ, PATH=str(COMPILER.parent))
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-Wall', '-static', '-I' + str(ROOT / 'moonlightipr/src'), str(made.with_suffix('.cpp')), '-o', str(made)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual((built.returncode, built.stderr), (0, ''))
            said = subprocess.run([str(made)], capture_output=True, text=True).stdout
        found = re.match(r'wrong (\d+), marked ([\d.]+)', said)
        self.assertEqual(int(found.group(1)), 0, said)
        self.assertLess(float(found.group(2)), .75, said)       # (made-up stacks are far more tangled than a material's)

    def test_each_look_takes_its_own(self):
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('if (only && !(layer.flags & only)) continue;', kernel)
        for mark in ('LAYER_FOR_BUMP', 'LAYER_FOR_SLOPE', 'LAYER_FOR_PRESENCE'):
            self.assertEqual(len(re.findall(r'evalLayers\([^;]*%s\);' % mark, kernel)), 1, mark)
        self.assertIn('markLayers(&layerTable[material.layerStart], material.layerCount);', (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
