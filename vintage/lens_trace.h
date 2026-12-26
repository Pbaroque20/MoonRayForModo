// SPDX-License-Identifier: Apache-2.0
// The dwVintageCamera's lens traced in single precision, one source for a graphics card and a processor: XPU2's two
// lanes (xpu2/interactive/camera_core.h, async_lens.cu) and MoonLightIPR (moonlightipr/src/device) trace this one.
//
// helios.h is the lens: it has the optics, sets one up (focus, iris, chief rays, falloff) and traces it for MoonRay in
// double precision, which a GeForce card runs at a sixty-fourth of its speed. lens_table.h takes a lens helios.h has set
// up and writes what a ray needs of it as one block of words, copied to a card as it is (its arrays are found by their
// distance from its start): the chosen lens's surfaces and no other's, the wavelength bands in use and the scattering
// tables in use. Below are helios::Lens::sample and differential over that block, step for step. Single precision asked
// for four things:
//
// - A place is kept from the vertex of the surface it is measured against, not from the front of the lens.
// - An asphere's last Newton step is the one taken within a tenth of a micrometre of it. helios.h stops once it is
//   there to 1e-10 mm, which single precision never is.
// - A scattering angle is kept as one less its cosine: a forward peak's angles are microradians, whose cosine is 1.
// - Each colour's share of a scattering bin is worked out beforehand, in double precision.
//
// Lengths are millimetres. The film is at the origin and the scene along -Z. No constant stands at namespace scope: a
// card's program would hold each as a variable of its own.
#pragma once
#if !defined(__CUDACC_RTC__)
#include <math.h>
#endif
// What its functions are marked with, where the program that includes it has not said.
#ifndef LENS_HD
#if defined(__CUDACC__)
#define LENS_HD __host__ __device__
#else
#define LENS_HD
#endif
#endif
// The namespace whose cosf, sinf and expf are called: XPU2 names its own (sample_stream.h), the same to the bit on a card
// and on a processor.
#ifndef LENS_TRACE_MATH
#define LENS_TRACE_MATH
#endif

namespace lenstrace {

struct V {
    float x, y, z;
};
LENS_HD inline V operator+(V a, V b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
LENS_HD inline V operator-(V a, V b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
LENS_HD inline V operator*(V a, float k) { return {a.x * k, a.y * k, a.z * k}; }
LENS_HD inline float dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
LENS_HD inline V cross(V a, V b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
LENS_HD inline V unit(V a) { return a * (1.0f / ::sqrtf(dot(a, a))); }

struct Surface {
    float gap;      // from its vertex to the vertex behind it, toward the film (0: the last surface)
    float curve;    // one over its radius
    float quartic;  // its sag's term in the fourth power of the height
    float clear;    // its clear opening's radius, squared
};

// The particles of one kind that a thin sheet holds: its scattering table (lens_mie.cpp), a colour each.
struct Particles {
    float cover;          // the area they cover, as a fraction (0: none, and no tables)
    float extinction[3];  // the efficiencies, held even where there are none
    float scattering[3];
    int cdf;              // where its tables start (words from the block's): the mean of the colours' phase, summed over the
    int shares;           // bins up to each edge, and in each bin each colour's share of that mean
};

// A front filter, in the order the light meets them from the lens.
struct Plate {
    int bare;             // a sheet alone in front of a lens with no hood: the ray keeps its place on the front surface
    int ghosts;           // 0: none drawn; 1: round trips inside the glass; 2: also a return off what is behind it
    float thickness;      // 0: a thin sheet
    float reflection;     // what its coating leaves of the reflection of bare glass
    float bore;           // the ring's clear radius, squared (0: no ring)
    float rear, lip;      // its rear face and its ring's front edge, from the first surface's vertex
    float transmission[3];
    float absorb[3];      // minus the logarithm of the transmission
    Particles diffusion;
};

struct Lens {
    enum { MaxPlates = 4, MaxBlades = 8, Bisections = 15 };
    int words;     // the block's size, this included
    int count;     // its surfaces, the scene's side first
    int split;     // how many of them are in front of the iris
    int blades;    // the pairs of opposite sides its iris closes with (0: wide open, a circle)
    int bands;     // 3: each sample traces one wavelength band; 1: all trace the d line
    int fields;    // the steps of the tables over the film's radius
    int bins;      // the steps of the scattering tables
    int surfaces;  // where the arrays start (words from the block's start; 0: not there): Surface[count];
    int ratios;    // for each band, the index behind each surface over the index in front of it;
    int chief;     // for each band, the height on the last vertex's plane that passes the middle of the iris, by field;
    int correction;  // for each band, the light given back for the falloff, by field;
    int angles;    // one less the cosine at each edge of the scattering bins
    float unit;    // the millimetres in one of the scene's units
    float focal;   // its focal length, which frames the picture on the film
    float sensor;  // from the film to the last surface's vertex
    float back;    // from the film to the first surface's vertex
    float stop;    // the iris, from the vertex behind it
    float barrel;  // the iris wide open: its radius, squared
    float apothem; // the distance of its sides from the axis
    float bladeX[MaxBlades], bladeY[MaxBlades];
    float reach;   // the largest radius on the last vertex's plane the pupil's edge is looked for in
    float perField;  // table steps to a millimetre of field
    float gain;    // a sample's light over the visible pupil's radius squared, on the axis
    Particles haze, dust;
    int plates;
    Plate plate[MaxPlates];
    float hoodRear, hoodMouth;        // its two ends, from the first surface's vertex
    float hoodRearClear, hoodMouthClear;  // their radii, squared (0: no hood)

    LENS_HD const float* at(int offset) const { return reinterpret_cast<const float*>(this) + offset; }
    LENS_HD const Surface* glass() const { return reinterpret_cast<const Surface*>(at(surfaces)); }
};

// What a front filter did to a sample's ray, for the rays beside it to do again: the direction its diffusion took about
// the ray, and its path (-1: returned off what is behind it; 1 and 2: round trips inside the glass).
struct PlateDraw {
    V local;
    int path;
};
struct Traced {
    V p, d;       // the ray as it leaves for the scene, from the film's middle
    float rgb[3]; // its weight
    bool seen;    // whether any of the pupil is seen from the film there
    // For the rays beside it (beside): the place on the last vertex's plane, the band, and what was drawn on the way.
    float rearX, rearY;
    int band;
    V scattered;
    PlateDraw draws[Lens::MaxPlates];
};

LENS_HD inline V along(V p, V d, float z) { return p + d * ((z - p.z) / d.z); }
LENS_HD inline bool within(V p, float clear) { return clear == 0.0f || p.x * p.x + p.y * p.y <= clear; }

// helios::Transfer::surface: a ray to a surface, p from its vertex, and through it. eta: the index it leaves over the one
// it enters. reverse: from the film's side.
LENS_HD inline bool refract(const Surface& s, float eta, bool reverse, bool clip, V& p, V& d) {
    V n;
    if (s.quartic == 0.0f) {
        const float h = d.z - s.curve * dot(p, d);
        const float f = s.curve * dot(p, p) - 2.0f * p.z;
        const float det = h * h - s.curve * f;
        if (!(det > 0.0f)) return false;
        const float root = ::sqrtf(det);
        const float t = f / (reverse ? h - root : h + root);
        if (!(t >= -1.0e-4f)) return false;
        p = p + d * t;
        n = {-p.x * s.curve, -p.y * s.curve, 1.0f - s.curve * p.z};
    } else {
        if (!(::fabsf(d.z) > 1.0e-6f)) return false;
        float t = -p.z / d.z;
        for (int step = 0;; ++step) {
            const V q = p + d * t;
            const float h2 = q.x * q.x + q.y * q.y;
            const float off = q.z - h2 * (0.5f * s.curve + s.quartic * h2);
            const float slope = s.curve + 4.0f * s.quartic * h2;
            const float closing = d.z - slope * (q.x * d.x + q.y * d.y);
            if (step > 8 || !(::fabsf(closing) > 1.0e-6f)) return false;
            t -= off / closing;
            if (::fabsf(off) < 1.0e-4f) break;
        }
        if (!(t >= -1.0e-4f)) return false;
        p = p + d * t;
        const float slope = s.curve + 4.0f * s.quartic * (p.x * p.x + p.y * p.y);
        n = unit(V{-p.x * slope, -p.y * slope, 1.0f});
    }
    if (clip && p.x * p.x + p.y * p.y > s.clear) return false;
    const float ci = reverse ? -dot(n, d) : dot(n, d);
    const float ct = 1.0f - eta * eta * (1.0f - ci * ci);
    if (!(ci > 0.0f && ct > 0.0f)) return false;
    const float bend = eta * ci - ::sqrtf(ct);
    d = d * eta + n * (reverse ? bend : -bend);
    return true;
}

LENS_HD inline bool throughIris(const Lens& lens, V p) {
    if (p.x * p.x + p.y * p.y > lens.barrel) return false;
    for (int i = 0; i < lens.blades; ++i)
        if (::fabsf(p.x * lens.bladeX[i] + p.y * lens.bladeY[i]) > lens.apothem) return false;
    return true;
}

// A ray from a place on the film through a place on the last vertex's plane and all the glass, p then from the first
// surface's vertex. clip: stopped by the iris and by each surface's edge.
LENS_HD inline bool throughGlass(const Lens& lens, int band, float sx, float sy, float x, float y, bool clip, V& p, V& d) {
    p = {sx, sy, lens.sensor};
    d = unit(V{x - sx, y - sy, -lens.sensor});
    const Surface* glass = lens.glass();
    const float* ratio = lens.at(lens.ratios) + band * lens.count;
    for (int k = lens.count - 1; k >= 0; --k) {
        if (clip && k == lens.split - 1 && !throughIris(lens, along(p, d, lens.stop))) return false;
        p.z += glass[k].gap;
        if (!refract(glass[k], ratio[k], true, clip, p, d)) return false;
    }
    return true;
}

// helios::Lens::pupilSample: a ray through the part of the pupil seen from a place on the film, by its azimuth and its
// share of the radius there (a place on the unit disk). p from the first surface's vertex; its light in rgb.
LENS_HD inline bool throughPupil(const Lens& lens, float sx, float sy, float lx, float ly, Traced& out) {
    const float field = ::sqrtf(sx * sx + sy * sy);
    float f = field * lens.perField;
    if (!(f < float(lens.fields))) f = float(lens.fields);
    int i = int(f);
    if (i > lens.fields - 1) i = lens.fields - 1;
    const float* chief = lens.at(lens.chief) + out.band * (lens.fields + 1);
    const float a = (chief[i] + (chief[i + 1] - chief[i]) * (f - float(i))) / (field > 1.0e-6f ? field : 1.0e-6f);
    float size = ::sqrtf(lx * lx + ly * ly);
    const float dx = size > 0.0f ? lx / size : 1.0f, dy = size > 0.0f ? ly / size : 0.0f;
    if (!(size < 1.0f)) size = 1.0f;
    const float cx = sx * a, cy = sy * a;
    float lo = 0.0f, hi = lens.reach;
    for (int step = 0; step < Lens::Bisections; ++step) {
        const float mid = (lo + hi) * 0.5f;
        if (throughGlass(lens, out.band, sx, sy, cx + mid * dx, cy + mid * dy, true, out.p, out.d)) lo = mid;
        else hi = mid;
    }
    const float r = lo * size;
    out.rearX = cx + r * dx;
    out.rearY = cy + r * dy;
    if (lo == 0.0f || !throughGlass(lens, out.band, sx, sy, out.rearX, out.rearY, true, out.p, out.d)) return false;
    const float ex = out.rearX - sx, ey = out.rearY - sy, s2 = lens.sensor * lens.sensor;
    const float cos2 = s2 / (s2 + (ex * ex + ey * ey));
    float light = lens.gain * (lo * lo) * (cos2 * cos2);
    if (lens.correction) {
        const float* given = lens.at(lens.correction) + out.band * (lens.fields + 1);
        light *= given[i] + (given[i + 1] - given[i]) * (f - float(i));
    }
    for (int c = 0; c < 3; ++c) out.rgb[c] = lens.bands == 1 ? light : (c == out.band ? 3.0f * light : 0.0f);
    return true;
}

// A direction turned by another about it: local's Z is dir. (An undrawn one, 0 0 1, leaves dir as it is; one drawn within
// a quarter of a milliradian of it has the same Z here, and turns it.)
LENS_HD inline bool turns(V local) { return !(local.x == 0.0f && local.y == 0.0f && local.z > 0.0f); }
LENS_HD inline V deflect(V dir, V local) {
    if (!turns(local)) return dir;
    const V x = unit(V{-dir.z, 0.0f, dir.x}), y = cross(dir, x);
    return unit(dir * local.z + x * local.x + y * local.y);
}

// In and out of a parallel plate of glass, 1.5: a ray trapped in it leaves along +Z, which contributes no light.
LENS_HD inline V enterPlate(V dir) { return {dir.x / 1.5f, dir.y / 1.5f, -::sqrtf(1.0f - (1.0f - dir.z * dir.z) / 2.25f)}; }
LENS_HD inline V exitPlate(V dir) {
    const float z2 = 1.0f - 2.25f * (dir.x * dir.x + dir.y * dir.y);
    if (dir.z >= 0.0f || z2 <= 1.0e-7f) return {0.0f, 0.0f, 1.0f};
    return {dir.x * 1.5f, dir.y * 1.5f, -::sqrtf(z2)};
}
LENS_HD inline float fresnel(float cosine, float n) {
    const float c = cosine < 0.0f ? 0.0f : (cosine > 1.0f ? 1.0f : cosine);
    const float t = ::sqrtf(1.0f - (1.0f - c * c) / (n * n));
    const float s = (c - n * t) / (c + n * t), p = (n * c - t) / (n * c + t);
    return 0.5f * (s * s + p * p);
}

// helios::Lens::scatter: a ray crossing a sheet of particles at this cosine leaves as it came or off one particle, Beer's
// law taking the rest. u: which, how far aside, and which way.
LENS_HD inline void scatter(const Lens& lens, const Particles& a, const Particles* b, float cosine, const float* u, float* rgb, V& local) {
    float power[3][3], share[3] = {0.0f, 0.0f, 0.0f};
    const float ha = a.cover / cosine, hb = b ? b->cover / cosine : 0.0f;
    for (int c = 0; c < 3; ++c) {
        const float tau = ha * a.extinction[c] + (b ? hb * b->extinction[c] : 0.0f);
        // 1 - exp(-tau), a thin sheet's by its series.
        const float taken = tau < 0.05f ? tau * (1.0f - tau * (0.5f - tau * (1.0f / 6.0f - tau * (1.0f / 24.0f))))
                                        : 1.0f - LENS_TRACE_MATH::expf(-tau);
        const float common = tau > 0.0f ? taken / tau : 1.0f;
        power[0][c] = 1.0f - taken;
        power[1][c] = ha * a.scattering[c] * common;
        power[2][c] = b ? hb * b->scattering[c] * common : 0.0f;
        for (int j = 0; j < 3; ++j) share[j] += power[j][c] / 3.0f;
    }
    const float total = share[0] + share[1] + share[2], which = u[0] * total;
    const int j = which < share[0] ? 0 : (share[2] == 0.0f || which < share[0] + share[1] ? 1 : 2);
    for (int c = 0; c < 3; ++c) rgb[c] *= power[j][c] * total / share[j];
    if (j == 0) return;
    const Particles& off = j == 1 ? a : *b;
    const float* cdf = lens.at(off.cdf);
    int lo = 0, hi = lens.bins;
    while (hi - lo > 1) {
        const int mid = (hi + lo) / 2;
        if (cdf[mid] < u[1]) lo = mid;
        else hi = mid;
    }
    const float* shares = lens.at(off.shares) + 3 * lo;
    for (int c = 0; c < 3; ++c) rgb[c] *= shares[c];
    const float mass = cdf[hi] - cdf[lo];
    const float* angle = lens.at(lens.angles);
    const float less = angle[lo] + (angle[hi] - angle[lo]) * (mass > 0.0f ? (u[1] - cdf[lo]) / mass : 0.5f);
    const float turn = 6.283185307f * u[2], across = less * (2.0f - less);
    const float radius = across > 0.0f ? ::sqrtf(across) : 0.0f;
    local = {radius * LENS_TRACE_MATH::cosf(turn), radius * LENS_TRACE_MATH::sinf(turn), 1.0f - less};
}

// helios::Lens::choosePath: a front filter's faint ghosts are drawn more often than their light, and weighted for it.
LENS_HD inline int choosePath(const Plate& plate, float u, float* rgb) {
    if (!plate.ghosts) return 0;
    const bool returns = plate.ghosts == 2;
    const int path = u < 0.025f ? (returns ? -1 : 0) : (u < 0.05f ? 1 : (u < 0.052f ? 2 : 0));
    const float chance = path == 0 ? (returns ? 0.948f : 0.973f) : (path == 2 ? 0.002f : 0.025f);
    for (int c = 0; c < 3; ++c) rgb[c] /= chance;
    return path;
}

// helios::Lens::approach: from the glass or the filter behind to a filter's rear face, on the path drawn. rgb: null for a
// ray beside the sample's, which nothing stops.
LENS_HD inline bool approach(const Lens& lens, int i, int path, int band, V& p, V& d, float* rgb) {
    const Plate& plate = lens.plate[i];
    if (plate.bare) return true;
    if (d.z >= -1.0e-5f) return false;
    p = along(p, d, plate.rear);
    if (rgb && !within(p, plate.bore)) return false;
    if (path != -1) return true;
    float power = plate.reflection * fresnel(-d.z, 1.5f);
    d.z = -d.z;
    if (i > 0) {
        // Off the front face of the filter behind, once.
        const Plate& last = lens.plate[i - 1];
        if (rgb && !within(along(p, d, last.lip), last.bore)) return false;
        p = along(p, d, last.rear - last.thickness);
        if (rgb && !within(p, last.bore)) return false;
        power *= last.reflection * fresnel(d.z, 1.5f);
        d.z = -d.z;
        if (rgb && !within(along(p, d, last.lip), last.bore)) return false;
    } else {
        const Surface& front = *lens.glass();
        const float index = lens.at(lens.ratios)[band * lens.count];
        const V incident = d;
        if (!refract(front, 1.0f / index, false, rgb != nullptr, p, d)) return false;
        const V n{-p.x * front.curve, -p.y * front.curve, 1.0f - p.z * front.curve};
        const float ci = dot(incident, n);
        d = incident - n * (2.0f * ci);
        if (d.z >= -1.0e-5f) return false;
        power *= fresnel(ci, index);
    }
    if (rgb)
        for (int c = 0; c < 3; ++c) rgb[c] *= power;
    p = along(p, d, plate.rear);
    return !rgb || within(p, plate.bore);
}

// helios::Lens::throughPlate: through a filter and out of its ring.
LENS_HD inline bool throughPlate(const Lens& lens, int i, const PlateDraw& draw, V& p, V& d, float* rgb) {
    if (d.z >= -1.0e-5f) return false;
    const Plate& plate = lens.plate[i];
    if (plate.thickness == 0.0f) {
        if (turns(draw.local)) d = exitPlate(deflect(enterPlate(d), draw.local));
        if (rgb)
            for (int c = 0; c < 3; ++c) rgb[c] *= plate.transmission[c];
    } else {
        // The round trips unfolded: it scatters halfway through its first pass, and must be inside the ring there too.
        const V in = enterPlate(d), out = deflect(in, draw.local), exit = exitPlate(out);
        if (exit.z >= -1.0e-5f) return false;
        const float trips = draw.path > 0 ? 2.0f * float(draw.path) : 0.0f;
        const float before = 0.5f / -in.z, after = (0.5f + trips) / -out.z;
        if (rgb && !within(p + in * (before * plate.thickness), plate.bore)) return false;
        p = p + (in * before + out * after) * plate.thickness;
        p.z = plate.rear - plate.thickness;
        if (rgb) {
            if (!within(p, plate.bore)) return false;
            const float ri = plate.reflection * fresnel(-d.z, 1.5f), ro = plate.reflection * fresnel(-exit.z, 1.5f);
            float power = (1.0f - ri) * (1.0f - ro);
            for (float j = 0.0f; j < trips; j += 1.0f) power *= ro;
            for (int c = 0; c < 3; ++c)
                rgb[c] *= power * LENS_TRACE_MATH::expf(-(plate.absorb[c] * (before + after) +
                                                          plate.diffusion.cover * plate.diffusion.extinction[c] * trips / -out.z));
        }
        d = exit;
    }
    return d.z < -1.0e-5f && (!rgb || within(along(p, d, plate.lip), plate.bore));
}

// The wavelength band a sample traces: one after another, each pixel from its own (helios::mix).
LENS_HD inline int bandOf(const Lens& lens, unsigned pixel, unsigned index) {
    if (lens.bands == 1) return 0;
    unsigned x = pixel;
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    x ^= x >> 16;
    return int((index % 3U + x % 3U) % 3U);
}

// A sample no light comes by, no part of the pupil being seen: along the axis from the film's middle.
LENS_HD inline void unlit(Traced& out) {
    out.seen = false;
    out.p = {0.0f, 0.0f, 0.0f};
    out.d = {0.0f, 0.0f, -1.0f};
    out.rgb[0] = out.rgb[1] = out.rgb[2] = 0.0f;
}

// helios::Lens::sample: the ray of a sample at a place on the film, through the lens and what is in front of it. lx, ly: a
// place on the unit disk. random(group, u): four numbers in [0, 1), a group for the lens's own dust and haze (0) and one
// for each filter (from 1). A ray that something stops keeps the way it had through the lens, its weight zero.
template <class Random>
LENS_HD inline void trace(const Lens& lens, float sx, float sy, float lx, float ly, int band, const Random& random, Traced& out) {
    out.band = band;
    out.scattered = {0.0f, 0.0f, 1.0f};
    for (int i = 0; i < Lens::MaxPlates; ++i) out.draws[i] = {{0.0f, 0.0f, 1.0f}, 0};
    out.seen = throughPupil(lens, sx, sy, lx, ly, out);
    if (!out.seen) {
        unlit(out);
        return;
    }
    V p = out.p, d = out.d;
    float u[4];
    if (lens.haze.cover > 0.0f || lens.dust.cover > 0.0f) {
        random(0u, u);
        scatter(lens, lens.haze, &lens.dust, -d.z, u, out.rgb, out.scattered);
        d = deflect(d, out.scattered);
        // Off a particle back into the lens: lost.
        if (d.z >= -1.0e-5f) {
            d = {0.0f, 0.0f, -1.0f};
            out.rgb[0] = out.rgb[1] = out.rgb[2] = 0.0f;
        }
    }
    bool passes = true;
    for (int i = 0; i < lens.plates && passes; ++i) {
        const Plate& plate = lens.plate[i];
        const bool spreads = plate.diffusion.cover > 0.0f;
        if (plate.ghosts || spreads) random(1u + unsigned(i), u);
        out.draws[i].path = choosePath(plate, u[0], out.rgb);
        passes = approach(lens, i, out.draws[i].path, band, p, d, out.rgb);
        if (passes && spreads) scatter(lens, plate.diffusion, nullptr, -enterPlate(d).z, u + 1, out.rgb, out.draws[i].local);
        passes = passes && throughPlate(lens, i, out.draws[i], p, d, out.rgb);
    }
    if (passes && lens.hoodRearClear > 0.0f)
        passes = within(along(p, d, lens.hoodRear), lens.hoodRearClear) && within(along(p, d, lens.hoodMouth), lens.hoodMouthClear);
    if (passes) {
        out.p = p;
        out.d = d;
    } else {
        out.rgb[0] = out.rgb[1] = out.rgb[2] = 0.0f;
    }
    out.p.z -= lens.back;
    // Rounding is not known to lose a sample, and would lose that one alone.
    if (!(out.d.z < 0.0f) || !(out.rgb[0] + out.rgb[1] + out.rgb[2] < 1.0e30f)) unlit(out);
}

// helios::Lens::differential: the ray from a place beside the sample's on the film, through the same place on the last
// vertex's plane and with the same draws on the way; false where it is the sample's own. The iris and the edges stop the
// sample alone: a ray beside it does not jump where they cut.
LENS_HD inline bool beside(const Lens& lens, const Traced& main, float sx, float sy, V& p, V& d) {
    if (!main.seen || !(main.rgb[0] + main.rgb[1] + main.rgb[2] > 0.0f)) return false;
    if (!throughGlass(lens, main.band, sx, sy, main.rearX, main.rearY, false, p, d)) return false;
    d = deflect(d, main.scattered);
    if (d.z >= -1.0e-5f) return false;
    for (int i = 0; i < lens.plates; ++i)
        if (!approach(lens, i, main.draws[i].path, main.band, p, d, nullptr) || !throughPlate(lens, i, main.draws[i], p, d, nullptr)) return false;
    p.z -= lens.back;
    return true;
}

}  // namespace lenstrace
