// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// A rain curtain's rainbow as an overlay (the user, 2026-12-10: "the curtain's z-depth is infinitely deep, so it
// functions like it's part of an environment", "a control where the raindrops aren't visible", "a feathering control
// along the edges of the curtain"). Shared by MoonRay (a Source Override in its path integrator), XPU2 and MoonLightIPR.
//
// In overlay the rain is no medium: it neither dims what is behind it nor scatters light about. A ray crossing the
// curtain's box gains the light its drops would send it from the sun (single scattering), sun * phase(angle):
//   infinite depth: the light of a curtain with no back, sun * phase (an endless homogeneous curtain's single
//                   scattering, sigma_s / sigma_t = 1 past the forward peak), part of the sky: only a ray that meets
//                   nothing (sky) gains it, so whatever stands in front, an infinite dwOcean to its horizon among them,
//                   hides it (the user, 2026-12-19: "fogvolume when set to infinite depth doesn't go behind an infinite
//                   dwocean, same with icecloud"; drawn over the sea, it should stay behind it);
//   finite depth:   as much as the part of the box the ray crosses before what it hits: sun * phase * (1 - exp(-sigma d)).
// The phase is the rain's (rainbow_phase.h), or its colours alone with the drops hidden (Mixer::bowOnly): the light
// each angle sends less its colourless part, so the haze and the white light inside the bow go and the bows stay.
// Feathering fades it toward the box's sides, top and bottom over a share of the box's half size there.
#pragma once

#include "rainbow_phase.h"

namespace rainbow {

struct Curtain {
    float toLocal[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};  // render space to the curtain's own, 3x4 rows (p' = R p + t)
    float half[3] = {1, 1, 1};                                 // the box's half sizes in its own space
    float sunDirection[3] = {0, 1, 0};                         // toward the sun, unit (render space)
    float sun[3] = {0, 0, 0};                                   // the sun's irradiance where the rain is, per channel
    float sigma = 0.0f;                                        // the rain's extinction per unit of length (finite depth)
    float feather = 0.0f;                                      // 0: hard edges; up to 1: the fade's share of each half size
    int infinite = 0;                                          // 1: no back (the light of an endless curtain)
};

// A curtain and the index of its phase among a renderer's rain tables (MoonLightIPR's LaunchParams::rainOverlays).
struct Overlay {
    Curtain curtain;
    unsigned view = 0;
    unsigned pad = 0;
};

// How far in from a box's side p (curtain space) is, as the fade has it: 1 inside the fade, falling to 0 at the side.
// The depth axis (z) is not faded: the curtain's sides, top and bottom are.
RAINBOW_HD inline float featherAt(const Curtain& c, const float p[3]) {
    if (!(c.feather > 0.0f)) return 1.0f;
    float f = 1.0f;
    for (int k = 0; k < 2; ++k) {
        const float width = c.feather * c.half[k];
        if (!(width > 0.0f)) continue;
        const float in = c.half[k] - fabsf(p[k]);
        const float x = fminf(1.0f, fmaxf(0.0f, in / width));
        f *= x * x * (3.0f - 2.0f * x);  // smoothstep
    }
    return f;
}

// The light a ray (o, d unit, render space) gains crossing the curtain before tHit (out: rgb, added to). false where
// it does not cross it. sky: the ray met nothing (tHit is where it ends); an infinite curtain lights no other. The phase at the scattering angle between the light's travel (-sunDirection) and the way it
// leaves toward the viewer (-d): cos theta = dot(-sunDirection, -d) = dot(sunDirection, d), -1 looking straight away
// from the sun (the point the bows circle).
RAINBOW_HD inline bool overlay(const Curtain& c, const View& v, const float o[3], const float d[3], float tHit, bool sky, float out[3]) {
    if (!v.valid()) return false;
    if (c.infinite && !sky) return false;
    // The ray in the curtain's space (a rigid or scaled frame: distances along it scale by |R d|).
    float lo[3], ld[3];
    for (int r = 0; r < 3; ++r) {
        lo[r] = c.toLocal[4 * r] * o[0] + c.toLocal[4 * r + 1] * o[1] + c.toLocal[4 * r + 2] * o[2] + c.toLocal[4 * r + 3];
        ld[r] = c.toLocal[4 * r] * d[0] + c.toLocal[4 * r + 1] * d[1] + c.toLocal[4 * r + 2] * d[2];
    }
    float t0 = 0.0f, t1 = tHit;
    for (int k = 0; k < 3; ++k) {
        if (fabsf(ld[k]) < 1e-12f) {
            if (fabsf(lo[k]) > c.half[k]) return false;
            continue;
        }
        float a = (-c.half[k] - lo[k]) / ld[k], b = (c.half[k] - lo[k]) / ld[k];
        if (a > b) {
            const float s = a;
            a = b, b = s;
        }
        t0 = fmaxf(t0, a), t1 = fminf(t1, b);
    }
    if (!(t1 > t0)) return false;
    // The fade, averaged over the crossing (a few points: it changes slowly across a wide curtain).
    float fade = 0.0f;
    const int n = c.feather > 0.0f ? 8 : 1;
    for (int i = 0; i < n; ++i) {
        const float t = t0 + (t1 - t0) * (float(i) + 0.5f) / float(n);
        const float p[3] = {lo[0] + t * ld[0], lo[1] + t * ld[1], lo[2] + t * ld[2]};
        fade += featherAt(c, p);
    }
    fade /= float(n);
    if (!(fade > 0.0f)) return false;
    float amount = 1.0f;
    if (!c.infinite) {
        // The crossing's length in render space (d unit), the curtain's light that far in.
        amount = 1.0f - expf(-c.sigma * (t1 - t0));
    }
    float phase[3];
    v.eval(c.sunDirection[0] * d[0] + c.sunDirection[1] * d[1] + c.sunDirection[2] * d[2], phase);
    for (int k = 0; k < 3; ++k) out[k] += c.sun[k] * phase[k] * amount * fade;
    return true;
}

}  // namespace rainbow
