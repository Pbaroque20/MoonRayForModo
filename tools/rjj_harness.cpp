// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The kit's Enhance: Modo (RJJ) patterns (native-port/maps/ModoProcedural/modo_patterns.h, as MoonRay, XPU2 and
// MoonLightIPR compile them) over the plane tools/probe_cl_rjj_reference.py renders in Modo: a 2 x 2 plane at the
// origin seen from straight above, image x along world X, image rows down along world +Z. Each pixel is
// color1 * t + color2 * (1 - t), as ModoProceduralMap writes it.
//
//   rjj_harness <case.txt> <out.pfm> <size> [samples]
//
// case.txt: pattern type, then 24 settings, 12 rows (three of x y z w), color1 (r g b), color2 (r g b), as
// tools/rjj_compare.py writes it from the probe's <label>.json. samples: per side within each pixel (4: 16).
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "../native-port/maps/ModoProcedural/modo_patterns.h"

int main(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "rjj_harness <case.txt> <out.pfm> <size> [samples]\n");
        return 2;
    }
    FILE* in = std::fopen(argv[1], "r");
    if (!in) return 1;
    int pattern = 0, type = 0;
    MP_Settings s;
    float rows[12], one[3], two[3];
    if (std::fscanf(in, "%d %d", &pattern, &type) != 2) return 1;
    for (int i = 0; i < 24; ++i) if (std::fscanf(in, "%f", &s.v[i]) != 1) return 1;
    for (int i = 0; i < 12; ++i) if (std::fscanf(in, "%f", &rows[i]) != 1) return 1;
    for (int i = 0; i < 3; ++i) if (std::fscanf(in, "%f", &one[i]) != 1) return 1;
    for (int i = 0; i < 3; ++i) if (std::fscanf(in, "%f", &two[i]) != 1) return 1;
    std::fclose(in);
    const int n = std::atoi(argv[3]);
    const int k = argc > 4 ? std::atoi(argv[4]) : 3;
    const bool wall = argc > 5 && argv[5][0] == 'w';   // the plane facing +Z, image up along +Y
    const float half = argc > 6 ? float(std::atof(argv[6])) : 1.0f;   // half the plane's side
    std::vector<float> pixels(size_t(n) * n * 3);
    for (int j = 0; j < n; ++j) {
        for (int i = 0; i < n; ++i) {
            float t = 0.0f;
            for (int b = 0; b < k; ++b) {
                for (int a = 0; a < k; ++a) {
                    const float wx = half * (-1.0f + 2.0f * (i + (a + 0.5f) / k) / n);
                    const float down = half * (-1.0f + 2.0f * (j + (b + 0.5f) / k) / n);
                    const float wy = wall ? -down : 0.0f;
                    const float wz = wall ? 0.0f : down;
                    const float x = rows[0] * wx + rows[1] * wy + rows[2] * wz + rows[3];
                    const float y = rows[4] * wx + rows[5] * wy + rows[6] * wz + rows[7];
                    const float z = rows[8] * wx + rows[9] * wy + rows[10] * wz + rows[11];
                    t += mp_pattern(pattern, type, x, y, z, s);
                }
            }
            t /= float(k * k);
            // PFM rows run bottom to top.
            float* px = &pixels[(size_t(n - 1 - j) * n + i) * 3];
            for (int c = 0; c < 3; ++c) px[c] = one[c] * t + two[c] * (1.0f - t);
        }
    }
    FILE* out = std::fopen(argv[2], "wb");
    if (!out) return 1;
    std::fprintf(out, "PF\n%d %d\n-1.0\n", n, n);
    std::fwrite(pixels.data(), sizeof(float), pixels.size(), out);
    std::fclose(out);
    return 0;
}
