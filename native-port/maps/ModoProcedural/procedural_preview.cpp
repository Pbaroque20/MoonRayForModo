// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// modo_procedural_preview.dll: a Modo procedural's picture for the MoonShine graph editor's node, made at once from the
// same patterns every engine draws (modo_patterns.h), so the picture follows a value while it is dragged. MoonRay's
// render of the node comes after, as before; this is what is shown meanwhile (node_previews, the user, 2026-12-03:
// "graph editor procedurals to update in realtime on drag").
//
// The picture is the graph editor's preview square (graph_bake.scene with a frame): extent across, depth above the
// origin, top row first (the square's v = 0 at the top, as MoonRay's render shows it); each point taken through the record's rows as ModoProceduralMap takes it,
// the pattern's colours mixed as it mixes them, written as sRGB bytes. A process (pattern 400 on: the Process,
// RegionalHSV, the Waveforms) works on a ramp from black to white across the square, as the previews have it
// (node_previews.PREVIEW_RAMP).
#include <cmath>
#include <cstdint>

#include "modo_patterns.h"

namespace {

unsigned char encoded(float v)
{
    if (!(v == v)) v = 0.0f;
    v = v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v);
    const float s = v <= 0.0031308f ? 12.92f * v : 1.055f * std::pow(v, 1.0f / 2.4f) - 0.055f;
    return static_cast<unsigned char>(std::lround(255.0f * s));
}

}  // namespace

extern "C" __declspec(dllexport) int mp_preview_rgb(int pattern, int type, const float* settings, const float* color1,
                                                     const float* color2, float alpha1, float alpha2, int output,
                                                     const float* rows, float extent, float depth, int size,
                                                     unsigned char* out)
{
    if (!settings || !color1 || !color2 || !rows || !out || size <= 0 || size > 4096) return 0;
    MP_Settings s;
    for (int i = 0; i < 24; ++i) s.v[i] = settings[i];
    // Each pixel the mean of a few points across it, as MoonRay's several samples a pixel average a fine pattern.
    const int across = 3;
    for (int row = 0; row < size; ++row) {
        for (int column = 0; column < size; ++column) {
            float r = 0.0f, g = 0.0f, b = 0.0f;
            for (int sy = 0; sy < across; ++sy) {
                // The top row is the near side of the square (v near 0), as MoonRay's render of the preview square shows it.
                const float v = (float(row) + (float(sy) + 0.5f) / float(across)) / float(size);
                for (int sx = 0; sx < across; ++sx) {
                    const float u = (float(column) + (float(sx) + 0.5f) / float(across)) / float(size);
                    if (pattern >= 400) {
                        const MP_Rgb made = mp_process(pattern, u, u, u, s);
                        if (output == 1) { r += 1.0f; g += 1.0f; b += 1.0f; } else { r += made.r; g += made.g; b += made.b; }
                        continue;
                    }
                    const float px = u * extent, py = v * extent, pz = depth;
                    const float x = rows[0] * px + rows[1] * py + rows[2] * pz + rows[3];
                    const float y = rows[4] * px + rows[5] * py + rows[6] * pz + rows[7];
                    const float z = rows[8] * px + rows[9] * py + rows[10] * pz + rows[11];
                    const float t = mp_pattern(pattern, type, x, y, z, s);
                    if (output == 1) {
                        const float low = alpha1 < alpha2 ? alpha1 : alpha2, high = alpha1 < alpha2 ? alpha2 : alpha1;
                        float alpha = alpha1 * t + alpha2 * (1.0f - t);
                        alpha = alpha < low ? low : (alpha > high ? high : alpha);
                        r += alpha; g += alpha; b += alpha;
                    } else {
                        r += color1[0] * t + color2[0] * (1.0f - t);
                        g += color1[1] * t + color2[1] * (1.0f - t);
                        b += color1[2] * t + color2[2] * (1.0f - t);
                    }
                }
            }
            const float share = 1.0f / float(across * across);
            r *= share; g *= share; b *= share;
            unsigned char* at = out + 3 * (row * size + column);
            at[0] = encoded(r);
            at[1] = encoded(g);
            at[2] = encoded(b);
        }
    }
    return 1;
}
