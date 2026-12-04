// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The wiring test's effect check (tools/soak/effect_check.py): each line "mode pattern type s0 .. s23 r0 .. r11", mode 0
// a pattern through a 4-unit cube taken into the texture's space by its rows r (mp_pattern), 1 a process of the colour beneath it over a cube of colours (mp_process, the
// Waveforms, Process and RegionalHSV). Prints 512 values (a process: each colour's three, summed) per line.
#include <cstdio>
#include <cmath>
#include <algorithm>
#include "modo_patterns.h"
int main() {
    int mode, pattern, type;
    while (std::scanf("%d %d %d", &mode, &pattern, &type) == 3) {
        MP_Settings s;
        for (int i = 0; i < 24; ++i) std::scanf("%f", &s.v[i]);
        float r[12];
        for (int i = 0; i < 12; ++i) std::scanf("%f", &r[i]);
        for (int k = 0; k < 8; ++k) for (int j = 0; j < 8; ++j) for (int i = 0; i < 8; ++i) {
            float v;
            if (mode == 1) {
                MP_Rgb c = mp_process(pattern, (i + 0.5f) / 8.0f, (j + 0.5f) / 8.0f, (k + 0.5f) / 8.0f, s);
                v = c.r + c.g + c.b;
            } else {
                float px = 0.37f + 0.53f * i, py = 0.11f + 0.47f * j, pz = 0.23f + 0.51f * k;
                float x = r[0] * px + r[1] * py + r[2] * pz + r[3], y = r[4] * px + r[5] * py + r[6] * pz + r[7];
                float z = r[8] * px + r[9] * py + r[10] * pz + r[11];
                v = mp_pattern(pattern, type, x, y, z, s);
            }
            std::printf("%.5f ", std::isfinite(v) ? v : -9.0f);
        }
        std::printf("\n");
    }
}
