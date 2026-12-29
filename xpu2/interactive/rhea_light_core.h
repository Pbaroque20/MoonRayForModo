// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's light alone (rhea/DESIGN.md 50 and 52), a view's points shaded where their rays are traced: what ObjectWarp::
// lightNode (rhea/object_warp.h) makes of a first hit on the CPU, written once for both devices. A point's own material
// read there, the store's light on its diffuse colour, its reflections, the lamps in them and what lies behind glass
// traced for the view. On the graphics card a launch of its own (async_rhea.cu, GpuLane::rheaLight); on the CPU the same
// source beside the CPU's own way, to check it by (XPU2_SESSION_RHEA_LIGHT_CORE=1).
//
// Included after the device's backend (async_gpu_device.h or async_cpu.h): its rays, materials, lobes and lights. The
// reflections of reflections, recursive on the CPU, are a short list of ways still to follow here (Point::ways), each with
// how much of its light reaches the point.
#pragma once
#include "rhea_store_core.h"

#ifdef __CUDACC__
#define RHEA_CALL __device__ __noinline__
#define RHEA_IN __device__ inline
#else
#define RHEA_CALL inline
#define RHEA_IN inline
#endif

namespace xpu2::interactive::rhealight {

using surface::V3;
namespace sh = shade;
typedef unsigned long long U64;

constexpr unsigned SeenAs = 0x80000000u;  // an object's cells of its colour as seen (ObjectStore::SeenAs)
constexpr unsigned NoRay = 0xfffffffeu;   // Lit::geom: the camera has no ray there
constexpr float BroadFrom = 0.25f;        // a reflection rougher than this is a broad one (rhea/matter.h MatterBroad)
constexpr float DiffuseFrom = 0.004f;     // a diffuse colour under this is none (MatterDiffuse)
constexpr int SkyLevels = 6;              // RoughSky::Levels

// The tables of a view, each the host's own where the core runs there, or their copies on the card.
struct Facing {  // an object's light by the way it faces (ObjectStore::Facing)
    float c[3][4] = {};
    float lo = 0, hi = 0;
    unsigned short made = 0, flaked = 0;  // made: there is a fit; flaked: its paint is one of flakes (cpu::Plan::flaked)
    unsigned short kept = 0, strands = 0; // kept: the object has cells of this kind (ObjectStore::has); strands: strandsAt
};
struct SkyMap {  // the environment as a surface this rough sees it (RoughSky)
    const float* rgb = nullptr;
    int w = 0, h = 0;
    float rough = 0;
    int pad = 0;
};
struct Plain {  // a mesh's mean colours, for broad reflections (ObjectWarp::Plain)
    unsigned seen = 0;
    float sum[15] = {};
};
struct Guess {  // a patch's estimated light (ObjectWarp::Guess)
    U64 key = 0;  // 0: free
    unsigned there = 0;
    float light[3] = {};
};
// A material as it is seen at one angle: what materialOf finds of one with nothing to read at a hit (no maps left:
// map_admission.h). A table of them is worked out once a material, by its own code (rhea/by_angle.h), and looked up in its
// place (angled): most of a car is paint, metal, glass and rubber of one colour each, and its materials, read and their lobes
// made anew at every hit, were most of what a step of a drag took on the card.
struct ByAngle {
    float diffuse[3] = {}, presence = 1;
    float emission[3] = {}, bend = 1;  // bend: the sine of the way on through it over that of the way it is seen
    float mirror[2][4] = {};           // its reflections, sharp and broad: how much they give back, and how rough
    float through[3] = {}, throughRough = 0;
    unsigned under = 0, pad[3] = {};
};
constexpr int Angles = 65;  // a table: by the angle's cosine from 0 to 1, seen from outside, then as many from inside
struct Soft {  // a node of the grid whose smoothed broad reflections a pixel takes (ObjectWarp::softAt)
    float w = 0, rough = 0;
    unsigned obj = 0;
    float back[3] = {}, soft[3] = {};
};

// A point asked for: its raster place and how (its phase among sixteen; how many times the rays over a lobe, 1, 2 or 4).
struct Ask {
    float x = 0, y = 0;
    unsigned how = 0;
};
constexpr unsigned PhaseBits = 15u, MoreShift = 4u, MoreBits = 7u;
constexpr unsigned WantGuess = 1u << 8;   // the estimated light too where the store has its own (it is eased into it)
constexpr unsigned GuessOnly = 1u << 9;   // that light alone
constexpr unsigned UseSoft = 1u << 10;    // its broad reflections from the grid's nodes about it, where they have them

// A point shaded.
struct Lit {
    float point[3] = {0, 0, 0};
    unsigned geom = ~0u;  // ~0u: nothing met; NoRay
    float normal[3] = {0, 0, 0}, backX = 0;  // back: its mirror direction about the face itself (ObjectWarp::Node::back)
    float lit[3] = {0, 0, 0}, conf = 0;     // the light the store gives it
    float fit[3] = {0, 0, 0}, learned = 0;  // the estimated light, or its object's by the way it faces
    float mul[3] = {0, 0, 0}, rough = 0;    // its diffuse colour (by its presence)
    float add[3] = {0, 0, 0};               // its glow, its narrow reflections, what is seen through it
    unsigned flags = 0;
    float wide[3] = {0, 0, 0}, backY = 0;   // the light its broad reflections gather
    float tint[3] = {0, 0, 0}, backZ = 0;   // and how much of it they give back
};
constexpr unsigned Seen = 1u, Found = 2u, Guessed = 4u, HasFit = 8u;
constexpr unsigned Undone = 16u;  // its material is one the card does not read: the CPU's to shade
constexpr unsigned RaysShift = 8u, MatterShift = 16u, ShadowShift = 24u;  // what it took: rays, materials read, shadow rays (8 bits each)
// (Both compilers lay these out alike: each goes over the bus as it lies.)
static_assert(sizeof(Lit) == 128 && sizeof(Ask) == 12 && sizeof(Soft) == 36 && sizeof(Guess) == 24 && sizeof(Facing) == 64 && sizeof(Plain) == 64 &&
              sizeof(ByAngle) == 96);

// What a ray through a raster place meets and no more (a launch of an outline's rays, Launch::met).
struct Met {
    unsigned obj = 0;  // its object plus one, 0: nothing; NoRay
    float w = 0, n[3] = {0, 0, 0};  // its lifted depth, and the way its face looks, toward the camera, one long
};
static_assert(sizeof(Met) == 20);

struct Settings {
    rheastore::View store;             // the store's cells and the view's camera (slots null: none)
    const Facing* facings = nullptr;   // two an object (its light, its colour as seen), the first two every object's
    unsigned facingObjects = 0;
    int skies = 0;                     // the levels of sky (0: no environment)
    SkyMap sky[SkyLevels];
    const ByAngle* angles = nullptr;   // tables of 2 * Angles
    const unsigned* angled = nullptr;  // a mesh's, counted from one (0: its material is read at each hit)
    unsigned angleTables = 0, angledMeshes = 0;
    Plain* plain = nullptr;            // one a mesh
    unsigned plains = 0;
    Guess* guess = nullptr;
    unsigned guesses = 0;              // slots, a power of two (0: no table)
    unsigned* guessesUsed = nullptr;
    const Soft* soft = nullptr;
    int softW = 0, softH = 0;
    float softStep = 1;
    float strength = 1, glint = 0.08f, plainFrom = 0.35f;
    int bounces = 1, panes = 5, lobes = 6, spread = 4, wide = 4, guessRays = 32;
    int first = 1, glints = 1;
    float glintLeast = 0.01f;          // lamps that together would add less than this much of a point's light to its highlights
                                       // are passed over, and one small against a reflection is looked for along its middle
                                       // alone (0: every lamp, with a ray's every direction)
    unsigned lights = 0, lamps = 0, skiesLit = 0;  // the scene's lights; those of them that are no environment, and that are
    float flat = 0;                    // an orthographic view's lifted depth (rhea::View::wOf): 1 less the depth by this; 0: one by it
};

// What a view gives a launch: its settings, the tables in them the host's own, and each table's making (a number of its
// own: sent to the card again only where it is another). The camera its rays are made with.
struct Job {
    Settings s;
    const surface::Camera* camera = nullptr;
    U64 facingsMade = 0, skyMade = 0, guessMade = 0, plainMade = 0, softMade = 0, anglesMade = 0;
};
// A launch, as the card reads it (LaunchParams::rheaStore's place).
struct Launch {
    Settings s;
    const surface::Camera* camera = nullptr;
    const Ask* asks = nullptr;
    Lit* out = nullptr;
    Met* met = nullptr;        // the asks' hits alone, here (out: none)
    unsigned* next = nullptr;  // the next point to take
    unsigned count = 0, pad = 0;
};

// --- Both devices' atomics (the plain colours and the estimated patches are written as points are shaded) ----------------
#ifdef __CUDACC__
RHEA_IN unsigned loadOf(const unsigned* p) { return *const_cast<const volatile unsigned*>(p); }
RHEA_IN U64 loadOf(const U64* p) { return *const_cast<const volatile U64*>(p); }
RHEA_IN U64 claimOf(U64* p, U64 key) { return atomicCAS(p, 0ull, key); }
RHEA_IN void addTo(unsigned* p, unsigned v) { atomicAdd(p, v); }
RHEA_IN void addTo(float* p, float v) { atomicAdd(p, v); }
RHEA_IN void publish(unsigned* p, unsigned v) {
    __threadfence();
    atomicExch(p, v);
}
#else
RHEA_IN unsigned loadOf(const unsigned* p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
RHEA_IN U64 loadOf(const U64* p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
RHEA_IN U64 claimOf(U64* p, U64 key) {
    U64 had = 0;
    __atomic_compare_exchange_n(p, &had, key, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
    return had;
}
RHEA_IN void addTo(unsigned* p, unsigned v) { __atomic_fetch_add(p, v, __ATOMIC_ACQ_REL); }
RHEA_IN void addTo(float* p, float v) {
    float had, now;
    __atomic_load(p, &had, __ATOMIC_RELAXED);
    do now = had + v;
    while (!__atomic_compare_exchange(p, &had, &now, true, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED));
}
RHEA_IN void publish(unsigned* p, unsigned v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }
#endif

// --- Small helpers --------------------------------------------------------------------------------------------------------
constexpr float Far = 3.4e38f, PiF = 3.14159265358979f, Golden = 2.39996322972865f;
RHEA_IN float lum(const float* c) { return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2]; }
RHEA_IN float lum3(const V3& a, const V3& b) { return 0.2126f * a.x * b.x + 0.7152f * a.y * b.y + 0.0722f * a.z * b.z; }
RHEA_IN float clampTo(float v, float a, float b) { return v < a ? a : v > b ? b : v; }
RHEA_IN int clampTo(int v, int a, int b) { return v < a ? a : v > b ? b : v; }
RHEA_IN float atLeast(float v, float a) { return v > a ? v : a; }
RHEA_IN bool finite(float v) { return surface::finite(v); }
RHEA_IN bool some(const V3& v) { return v.x != 0 || v.y != 0 || v.z != 0; }
RHEA_IN float along(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
RHEA_IN V3 scaled(const V3& a, float k) { return V3{a.x * k, a.y * k, a.z * k}; }
RHEA_IN V3 plus(const V3& a, const V3& b) { return V3{a.x + b.x, a.y + b.y, a.z + b.z}; }
RHEA_IN V3 mirrored(const V3& way, const V3& n) { return plus(way, scaled(n, -2.0f * along(way, n))); }
RHEA_IN void put(float* o, const float* c, const float* k) {
    for (int ch = 0; ch < 3; ++ch) {
        const float v = c[ch] * k[ch];
        if (finite(v)) o[ch] += v;
    }
}
// Two directions across one.
RHEA_IN bool across(const V3& way, V3& a, V3& b) {
    const V3 up = fabsf(way.y) < 0.9f ? V3{0, 1, 0} : V3{1, 0, 0};
    if (!surface::normalize(surface::cross(up, way), a)) return false;
    b = surface::cross(way, a);
    return true;
}
// How wide a reflection of this roughness spreads (rhea/matter.h coneOf).
RHEA_IN float coneOf(float rough) { return 2.0f * atanf(rough * rough); }

// --- A material at a hit (rhea/matter.h matterAt) --------------------------------------------------------------------------
struct Mirror {
    float k[3] = {0, 0, 0}, rough = 0;
};
struct Matter {
    float diffuse[3] = {0, 0, 0}, emission[3] = {0, 0, 0};
    Mirror mirror[2];  // sharp and broad
    float through[3] = {0, 0, 0}, throughRough = 0;
    V3 back{0, 0, 0}, on{0, 0, 0};
    float presence = 1;
    bool diffused = false, shaded = false, undone = false;
    bool hair = false;  // hair or fur (hairColour): its light is all that is seen of it over its colour
    bool under = false;  // light goes in and comes out beside (skin): with no diffuse colour, the store has its colour as seen
};
RHEA_IN void clear(Matter& m) { m = Matter{}; }  // (inside a template g++ 15 fails at it)
// A lobe asked in a direction, for a direction, and for how much it gives back in all. One of plain facets, or a plain diffuse
// one, with no coat, film or flakes about it, answers by its own function here: the general ones take any lobe there is, on the
// card each is a call into another module, and a point under twenty lamps made two hundred of them. The same numbers.
RHEA_IN bool plainFacets(const sh::Lobe& l) { return l.kind == sh::KindGGX || l.kind == sh::KindCookTorrance; }
RHEA_IN sh::Color lobeAsked(const sh::Bsdf& b, unsigned record, const sh::Slice& s, const V3& wi, float& pdf) {
    const sh::Lobe& l = b.records[record];
    if (l.kind == sh::KindGGX) return sh::evalGGX(b, l, s, wi, pdf);
    if (l.kind == sh::KindCookTorrance) return sh::evalBeckmann(b, l, s, wi, pdf);
    return sh::lobeEval(b, record, s, wi, pdf);
}
RHEA_IN sh::Color lobeWay(const sh::Bsdf& b, unsigned record, const sh::Slice& s, float r1, float r2, V3& wi, float& pdf) {
    const sh::Lobe& l = b.records[record];
    if (l.kind == sh::KindGGX) return sh::sampleGGX(b, l, s, r1, r2, wi, pdf);
    if (l.kind == sh::KindCookTorrance) return sh::sampleBeckmann(b, l, s, r1, r2, wi, pdf);
    return sh::lobeSample(b, record, s, r1, r2, wi, pdf);
}
RHEA_IN sh::Color lobeWhole(const sh::Bsdf& b, unsigned record, const sh::Slice& s) {
    const sh::Lobe& l = b.records[record];
    const bool diffuse = l.kind == sh::KindLambert || l.kind == sh::KindOrenNayar || l.kind == sh::KindFlatDiffuse;
    if (!diffuse && !plainFacets(l)) return sh::lobeAlbedo(b, record, s);
    const sh::Color c = sh::scaleAndFresnel(b, l, atLeast(along(l.frame.z, s.wo), 0.0f));
    return diffuse ? c * l.diffuse.albedo : c;
}
// How much of the light about its mirror direction a reflection gives back: its samples' own weight, four about its middle.
// (lobeAlbedo is MoonRay's figure to choose samples by. It sees a metal under a clear coat as steeply as the coat itself,
// where the coat bends the view, and a rough surface as if it were smooth: from the side a blue metallic paint gave back
// twice the white it should, the user's Cobra turned to chrome, 2026-12-23.) A sample past the horizon weighs nothing, and
// one near it next to nothing: no steps as a view turns. Halfway out (0.48) the samples' wider roughness evens out.
// rough: the lobe's own, made as wide as its samples lie apart: a coat spreads what comes out of it, at a slant by three
// times (a wing in the shade gathers the sky from far about, and its blue; in the coat's own narrow mirror it was black).
// It spreads it one way more than the other: the round lobe as wide as that, not as wide as it is long.
RHEA_CALL sh::Color givenBack(const sh::Bsdf& bsdf, unsigned record, const sh::Slice& slice, float& rough) {
    const sh::Lobe& l = sh::baseLobe(bsdf, record);
    const bool smoothed = l.kind == sh::KindCookTorrance || l.kind == sh::KindGGX || l.kind == sh::KindAnisoCookTorrance;
    const bool facets = smoothed || l.kind == sh::KindBerryCookTorrance || l.kind == sh::KindGlitterGGX;
    if (!facets && l.kind != sh::KindMirrorReflection) return lobeWhole(bsdf, record, slice);
    // (The first samples are its light scattered more than once: past them.)
    const float past = smoothed ? sh::ctCompensationWeight(l.ct) : 0.0f, at = past + (1.0f - past) * 0.48f;
    const int count = facets ? 4 : 1;
    sh::Color sum = sh::rgb(0);
    V3 ways[4], middle{0, 0, 0};
    int met = 0;
    for (int k = 0; k < count; ++k) {
        V3 wi{0, 0, 0};
        float pdf = 0;
        const sh::Color f = lobeWay(bsdf, record, slice, at, 0.125f + 0.25f * float(k), wi, pdf);
        if (!(pdf > 0) || !finite(pdf) || !sh::finite3(f)) continue;
        sum = sum + f * (1.0f / pdf), middle = plus(middle, wi), ways[met++] = wi;
    }
    if (met > 1 && surface::normalize(middle, middle)) {
        float apart = 0;
        if (met == 4) {  // (the four stand about the middle in turn: the area between them, twice a radius squared)
            const V3 over = surface::cross(plus(ways[2], scaled(ways[0], -1.0f)), plus(ways[3], scaled(ways[1], -1.0f)));
            apart = asinf(clampTo(0.5f * sqrtf(sqrtf(along(over, over))), 0.0f, 0.93f));
        } else {
            for (int k = 0; k < met; ++k) apart += acosf(clampTo(along(ways[k], middle), -1.0f, 1.0f)) / float(met);
        }
        rough = atLeast(sqrtf(tanf(0.5f * clampTo(apart, 0.0f, 1.2f))), rough);  // (coneOf's other way about)
    }
    return sum * (1.0f / float(count));
}
// Whether a lobe lies under a clear coat.
RHEA_CALL bool coated(const sh::Bsdf& bsdf, unsigned record) {
    for (unsigned k = 0; k < 8 && record < bsdf.recordCount; ++k) {
        const sh::Lobe& l = bsdf.records[record];
        if (l.kind == sh::KindUnderClearcoat) return l.fresnel != sh::NoIndex;
        if (!sh::isWrapper(l.kind)) return false;
        record = l.child;
    }
    return false;
}
// Which of its two reflections a lobe is part of (Matter::mirror): the narrow one, or the broad one, looked for all over it.
// A metal under a coat is a broad one from CoatedFrom on: with the coat's own, as sharp as glass, it would take its place.
constexpr float CoatedFrom = 0.12f;
RHEA_IN int partOf(const sh::Bsdf& bsdf, unsigned record, float rough) {
    return rough > BroadFrom || (rough > CoatedFrom && coated(bsdf, record)) ? 1 : 0;
}
// Hair and fur: light goes on from strand to strand, and what comes out of a tuft has the colour the hair was given (its
// absorption is made from that colour to that end). So a diffuse colour here, the light it gets being all that is seen of it
// over that colour (rhea_realtime.h lightOf), its highlights in it. Taken for the wide mirrors its lobes are, fur in the new
// look was a smooth dark lump (2026-12-23). Held off black: a black hair's shine is white, and would be divided by next to
// nothing.
constexpr float HairLeast = 0.05f;
RHEA_IN bool hairColour(const sh::Bsdf& bsdf, unsigned record, float* colour) {
    const sh::Lobe& l = sh::baseLobe(bsdf, record);
    if (l.kind < sh::KindHairOneSampler || l.kind > sh::KindHairTRRT || l.hair.record >= bsdf.hairCount) return false;
    const sh::Color& c = bsdf.hairs[l.hair.record].hairColor;
    const float k[3] = {c.x, c.y, c.z};
    for (int ch = 0; ch < 3; ++ch) {  // (the least of its lobes': a separate R lobe's is white)
        const float v = k[ch] > HairLeast ? (k[ch] < 1.0f ? k[ch] : 1.0f) : HairLeast;
        if (v < colour[ch]) colour[ch] = v;
    }
    return true;
}
RHEA_IN bool diffuseIs(const float* c) { return c[0] > DiffuseFrom || c[1] > DiffuseFrom || c[2] > DiffuseFrom; }

// The way a reflection about a normal goes, kept above the face itself.
RHEA_IN void backOf(const shade::State& st, const V3& n, V3& back) {
    V3 nn;
    if (!surface::normalize(n, nn)) return;
    V3 r = plus(scaled(nn, 2.0f * along(nn, st.wo)), scaled(st.wo, -1.0f));
    const float below = along(r, st.Ng);
    if (below < 0.01f) r = plus(r, scaled(st.Ng, 0.01f - below));
    surface::normalize(r, back);
}
// What a hit's lobes make of its surface.
RHEA_IN void matterFrom(const sh::Bsdf& bsdf, const shade::State& st, float presence, Matter& m) {
    m.presence = clampTo(presence, 0.0f, 1.0f);
    const float glow[3] = {bsdf.selfEmission.x, bsdf.selfEmission.y, bsdf.selfEmission.z};
    for (int c = 0; c < 3; ++c) m.emission[c] = finite(glow[c]) && glow[c] > 0 ? glow[c] : 0.0f;
    const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
    float most = 0, mostThrough = 0, weight[2] = {0, 0}, weightThrough = 0, hair[3] = {1, 1, 1};
    V3 n = st.N;
    for (unsigned q = 0; q < bsdf.topCount; ++q) {
        const unsigned record = bsdf.top[q];
        if (hairColour(bsdf, record, hair)) {
            m.hair = true;
            continue;
        }
        const sh::Lobe& lobe = sh::topLobe(bsdf, q);
        const bool mirrors = !(lobe.type & sh::Diffuse) && (lobe.type & sh::Reflection);
        float u = 0, v = 0;
        sh::lobeRoughness(bsdf, record, u, v);
        float rough = 0.5f * (clampTo(u, 0.0f, 1.0f) + clampTo(v, 0.0f, 1.0f));
        const sh::Color a = mirrors ? givenBack(bsdf, record, slice, rough) : lobeWhole(bsdf, record, slice);
        if (!sh::finite3(a)) continue;
        const float k[3] = {atLeast(a.x, 0.0f), atLeast(a.y, 0.0f), atLeast(a.z, 0.0f)};
        if (lobe.type & sh::Diffuse) {
            for (int c = 0; c < 3; ++c) m.diffuse[c] += k[c];
            continue;
        }
        const float l = lum(k);
        if (!(l > 0)) continue;
        if ((lobe.type & sh::Transmission) && !(lobe.type & sh::Reflection)) {
            for (int c = 0; c < 3; ++c) m.through[c] += k[c];
            m.throughRough += l * rough, weightThrough += l;
            if (l > mostThrough) {
                V3 wi{0, 0, 0};
                float pdf = 0;
                sh::lobeSample(bsdf, record, slice, 1e-3f, 0.25f, wi, pdf);
                if (pdf > 0 && finite(wi.x + wi.y + wi.z)) m.on = wi, mostThrough = l;
            }
            continue;
        }
        const int part = partOf(bsdf, record, rough);
        Mirror& to = m.mirror[part];
        for (int c = 0; c < 3; ++c) to.k[c] += k[c];
        to.rough += l * rough, weight[part] += l;
        if (l > most) n = sh::baseLobe(bsdf, record).frame.z, most = l;
    }
    for (int p = 0; p < 2; ++p)
        if (weight[p] > 0) m.mirror[p].rough /= weight[p];
    if (weightThrough > 0) m.throughRough /= weightThrough;
    if (m.hair)
        for (int c = 0; c < 3; ++c) m.diffuse[c] += hair[c];
    m.diffused = diffuseIs(m.diffuse), m.under = bsdf.bssrdf.type != sh::BssrdfNone;
    backOf(st, n, m.back);
    m.shaded = true;
}

template <class B>
RHEA_CALL void materialOf(B& backend, const surface::Ray& ray, const resume::Hit& hit, Matter& m, shade::State& st, bool closely) {
    clear(m);
    st = sh::State{};
    // What a reflection or glass shows, read as XPU2's paths past the camera read it: a texture's nearest texel at the ray's
    // level, not up to 56 of them. A third less of the time such a hit takes, and nearer the finished picture (a bumpy
    // paint's flakes behind glass came out as black specks).
    // A paint's flakes so too, in the view itself: the sheen all of them make, not the one flake a point lies on (which may
    // look away: a wing's blue went dark and speckled where the finished picture, of many flakes a pixel, is deep blue).
    st.pathType = closely ? sh::PathPrimary : sh::PathIndirectGlossy;
    float presence = 1.0f;
    sh::Bsdf& bsdf = backend.bsdf();
    sh::reset(bsdf);
    if (backend.shade(hit, ray, st, bsdf, presence) != tex::Ready) {
#ifdef __CUDACC__
        // Not to be read on the card: a view's own point is the CPU's then (Undone), a reflection's a middle grey. (Its plain
        // colour, below, is a third of this module's code, for materials the card is not given in the first place.)
        m.diffuse[0] = m.diffuse[1] = m.diffuse[2] = 0.18f, m.diffused = true, m.undone = true;
        return;
#else
        surface::Lambert l{};  // its plain diffuse colour and glow
        backend.material(hit, ray, l);
        m.diffuse[0] = l.albedo.x, m.diffuse[1] = l.albedo.y, m.diffuse[2] = l.albedo.z;
        m.emission[0] = l.emission.x, m.emission[1] = l.emission.y, m.emission[2] = l.emission.z;
        m.diffused = diffuseIs(m.diffuse);
        return;
#endif
    }
    matterFrom(bsdf, st, presence, m);
}
// Two angles' colours and how rough each is, between them (where it is there at one of them alone, as rough as at that one).
RHEA_IN void between(const float* a, const float* b, float f, float* k, float& rough) {
    const float wa = (1.0f - f) * lum(a), wb = f * lum(b);
    for (int ch = 0; ch < 3; ++ch) k[ch] = (1.0f - f) * a[ch] + f * b[ch];
    rough = wa + wb > 0 ? (wa * a[3] + wb * b[3]) / (wa + wb) : 0.0f;
}
// A material looked up in its table (ByAngle), its hit's state made (materialOf). The table is of a normal that is the face's own;
// one bent by its mesh's smoothing is held above it as the lobes' own frames are (shade_builder.h).
RHEA_CALL void angleMatter(const ByAngle* table, const shade::State& st, Matter& m) {
    clear(m);
    const V3 n = sh::adaptNormal(st, st.N);
    const float c = clampTo(along(n, st.wo), 0.0f, 1.0f), at = c * float(Angles - 1);
    const int i = clampTo(int(at), 0, Angles - 2);
    const float f = at - float(i);
    const ByAngle &a = table[(st.entering ? 0 : Angles) + i], &b = (&a)[1];
    for (int ch = 0; ch < 3; ++ch) m.diffuse[ch] = (1.0f - f) * a.diffuse[ch] + f * b.diffuse[ch], m.emission[ch] = (1.0f - f) * a.emission[ch] + f * b.emission[ch];
    for (int q = 0; q < 2; ++q) between(a.mirror[q], b.mirror[q], f, m.mirror[q].k, m.mirror[q].rough);
    between(a.through, b.through, f, m.through, m.throughRough);
    m.presence = (1.0f - f) * a.presence + f * b.presence;
    m.diffused = diffuseIs(m.diffuse), m.under = a.under != 0;
    backOf(st, lum(m.mirror[0].k) + lum(m.mirror[1].k) > 0 ? n : st.N, m.back);
    if (lum(m.through) > 0) {
        const float bend = (1.0f - f) * a.bend + f * b.bend, rest = 1.0f - bend * bend * (1.0f - c * c);
        surface::normalize(plus(scaled(plus(scaled(n, c), scaled(st.wo, -1.0f)), bend), scaled(n, -sqrtf(atLeast(rest, 0.0f)))), m.on);
    }
}

// --- What a surface is lit by ----------------------------------------------------------------------------------------------
RHEA_IN const Facing* facingOf(const Settings& s, unsigned obj) {
    const unsigned mesh = obj & ~SeenAs;
    return s.facings && mesh < s.facingObjects ? &s.facings[mesh * 2 + (obj & SeenAs ? 1u : 0u)] : nullptr;
}
RHEA_IN bool flakedAt(const Settings& s, unsigned obj) {
    const Facing* f = facingOf(s, obj);
    return f && f->flaked;
}
// Hair, fur or grass, a mesh of strands. What light reaches one is not asked with rays (guessBegin): sent through all the
// strands about it, those of one tuft of 4,000 hairs took the card from 90 ms a step of a drag to 170 and up to 400. Its
// object's own light by the way it faces is what a strand the store does not know is lit by.
RHEA_IN bool strandsAt(const Settings& s, unsigned geom) {
    const Facing* f = facingOf(s, geom + 1);
    return f && f->strands;
}
// (ObjectStore::facingLight and Facing::at)
RHEA_CALL bool facingAt(const Settings& s, unsigned obj, const V3& n, float out[3]) {
    const Facing* f = facingOf(s, obj);
    if (!f || !f->made) f = facingOf(s, 0);
    if (!f || !f->made) return false;
    for (int ch = 0; ch < 3; ++ch) out[ch] = atLeast(f->c[ch][0] + f->c[ch][1] * n.x + f->c[ch][2] * n.y + f->c[ch][3] * n.z, 0.0f);
    const float l = lum(out), held = clampTo(l, f->lo, f->hi > f->lo ? f->hi : f->lo);
    for (int ch = 0; ch < 3; ++ch) out[ch] = l > 1e-6f ? out[ch] * (held / l) : held;
    return true;
}
// The store's cells at a point (ObjectStore::lookup): foot, a pixel's width there.
// share, where asked for: how far they tell of it. Whole where they are of about the size looked for, up to eight times it;
// none where all there is, is a far larger one's (a sunlit sliver of a seat, a tenth of a sample, lit the whole of it behind
// the windscreen). The rest is the estimate's (take).
RHEA_CALL float toldAt(const Settings& s, const double p[3], const unsigned char bins[2], unsigned obj, double side) {
    using namespace rheastore;
    const int first = levelOf(side);
    const float past = float(log2(side) - double(first)) + 3.5f;
    float have = 0;
    for (int k = 0; k < 5 && past > float(k); ++k) {
        const double size = ldexp(1.0, first + k), fx = p[0] / size - 0.5, fy = p[1] / size - 0.5, fz = p[2] / size - 0.5;
        const long long x0 = (long long)floor(fx), y0 = (long long)floor(fy), z0 = (long long)floor(fz);
        const float tx = float(fx - double(x0)), ty = float(fy - double(y0)), tz = float(fz - double(z0));
        float there = 0;
        for (int corner = 0; corner < 8; ++corner) {
            const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
            const Entry* e = find(s.store.slots, s.store.mask, x0 + dx, y0 + dy, z0 + dz, first + k, bins[0], obj);
            if (!e && bins[1] != NoBin) e = find(s.store.slots, s.store.mask, x0 + dx, y0 + dy, z0 + dz, first + k, bins[1], obj);
            if (e && e->v[VW] > 0) there += (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty) * (dz ? tz : 1 - tz);
        }
        have += (1.0f - have) * clampTo(past - float(k), 0.0f, 1.0f) * clampTo(2.0f * there, 0.0f, 1.0f);
        if (have > 0.999f) return 1.0f;
    }
    return have;
}
RHEA_CALL bool cellsAt(const Settings& s, const V3& p, const V3& n, const V3& way, float foot, unsigned obj, float out[3], float* share = nullptr) {
    using namespace rheastore;
    if (!s.store.slots) return false;
    const double nd[3] = {n.x, n.y, n.z}, dd[3] = {way.x, way.y, way.z}, pd[3] = {p.x, p.y, p.z};
    unsigned char bins[2];
    binsOf(nd, bins);
    const double side = double(foot) * stretch(nd, dd, s.store.grazing) * s.store.scale;
    const int first = levelOf(side);
    const int most = s.store.levels + 6, levels = s.store.lookupUp >= 0 && s.store.lookupUp + 1 < most ? s.store.lookupUp + 1 : most;
    double m[NV];
    float conf = 0, learned = 0;
    int up = 0;
    if (!means(s.store, pd, bins, s.store.byObject ? obj : 0u, first, levels, m, conf, up, NB, learned)) return false;
    for (int ch = 0; ch < 3; ++ch) out[ch] = m[ch] > 0 ? float(m[ch]) : 0.0f;
    if (share) *share = (up == 0 && conf >= 0.5f) || !(side > 0) ? 1.0f : toldAt(s, pd, bins, s.store.byObject ? obj : 0u, side);
    return true;
}
RHEA_IN void texels(const SkyMap& m, float u, float v, float out[3]) {
    const float x = u * float(m.w) - 0.5f, y = clampTo(v * float(m.h) - 0.5f, 0.0f, float(m.h - 1));
    const float fx = floorf(x);
    const int x0 = int(fx), y0 = int(y) < m.h - 2 ? int(y) : m.h - 2;
    const float tx = x - fx, ty = y - float(y0);
    const int xa = ((x0 % m.w) + m.w) % m.w, xb = (xa + 1) % m.w;
    const float* a = m.rgb + (y0 * m.w + xa) * 3;
    const float* b = m.rgb + (y0 * m.w + xb) * 3;
    const float* c = m.rgb + ((y0 + 1) * m.w + xa) * 3;
    const float* d = m.rgb + ((y0 + 1) * m.w + xb) * 3;
    for (int ch = 0; ch < 3; ++ch) out[ch] = (1 - ty) * ((1 - tx) * a[ch] + tx * b[ch]) + ty * ((1 - tx) * c[ch] + tx * d[ch]);
}
// The environment about a direction as a surface this rough sees it (RoughSky::at).
RHEA_CALL bool roughSkyAt(const Settings& s, const V3& d, float rough, float out[3]) {
    out[0] = out[1] = out[2] = 0;
    if (s.skies < 2) return false;
    const float r = clampTo(rough, s.sky[0].rough, s.sky[s.skies - 1].rough);
    int k = 0;
    while (k + 2 < s.skies && r > s.sky[k + 1].rough) ++k;
    const float t = clampTo((r - s.sky[k].rough) / (s.sky[k + 1].rough - s.sky[k].rough), 0.0f, 1.0f);
    const float u = 0.5f + atan2f(d.x, -d.z) / (2 * PiF), v = acosf(clampTo(d.y, -1.0f, 1.0f)) / PiF;
    float a[3], b[3];
    texels(s.sky[k], u, v, a), texels(s.sky[k + 1], u, v, b);
    for (int ch = 0; ch < 3; ++ch) out[ch] = a[ch] + t * (b[ch] - a[ch]);
    return true;
}
// How much of the sky a place sees, by the light it gets against what the whole sky would give it: what a faint reflection
// no ray is sent for takes of it (a seat's dull shine, 9%, had all of it, and the floor of the car went white).
RHEA_CALL float openAt(const Settings& s, const V3& n, const float* light) {
    float whole[3];
    if (!roughSkyAt(s, n, 1.0f, whole)) return 1.0f;
    const float all = lum(whole);
    return all > 1e-6f ? clampTo(lum(light) / all, 0.0f, 1.0f) : 1.0f;
}
// The scene's lights a ray meets: the environment's where sky (blurred by cone), else the lamps' before far
// (ObjectStore::environment, ObjectWarp::lightsAlong).
template <class B>
RHEA_CALL bool lightsOn(B& backend, const Settings& s, const V3& p, const V3& way, bool sky, float cone, float far, float out[3]) {
    out[0] = out[1] = out[2] = 0;
    if (!(sky ? s.skiesLit : s.lamps)) return false;
    bool any = false;
    for (unsigned i = 0; i < s.lights; ++i) {
        const lights::Light& l = backend.light(i);
        if ((l.type == lights::Env) != sky) continue;
        lights::Hit h{};
        if (!lights::intersect(l, p, nullptr, way, far, h)) continue;
        float pdf = 0;
        const V3 c = lights::eval(l, p, way, h, pdf, sky && cone > 0 ? log2f(cone) : lights::NoFootprint);
        if (!finite(c.x + c.y + c.z)) continue;
        out[0] += c.x, out[1] += c.y, out[2] += c.z, any = true;
    }
    return any;
}
// The environment along a way by how wide the ray has spread (ObjectWarp::skyAlong).
template <class B>
RHEA_CALL bool skyAlong(B& backend, const Settings& s, const V3& p, const V3& way, float cone, float out[3]) {
    const float rough = sqrtf(tanf(0.5f * clampTo(cone, 0.0f, 1.5f))), first = 0.2f;
    if (rough >= first && roughSkyAt(s, way, rough, out)) return true;
    const bool any = lightsOn(backend, s, p, way, true, cone, Far, out);
    float wide[3];
    if (rough > 0.5f * first && any && roughSkyAt(s, way, first, wide)) {
        const float t = rough / (0.5f * first) - 1.0f;
        for (int ch = 0; ch < 3; ++ch) out[ch] += t * (wide[ch] - out[ch]);
    }
    return any;
}

// A shadow ray to send, and the light it brings where nothing stands in its way.
struct Shadow {
    V3 to{0, 0, 0};
    float near = 0, far = 0;
    float light[3] = {0, 0, 0};
    bool sky = false;   // the environment's light that way (worked out once it stands open)
    bool wide = false;  // a lamp's in a broad reflection
};

// The light where the store has none (ObjectWarp::guessLight): the environment as far as it stands open, the lamps past a
// shadow ray, a third of every object's light where something stands in the way. Its rays come one at a time (nextGuess),
// so that every shadow ray of a point is sent from one place (take).
struct Guessing {
    V3 n{0, 0, 0}, a{0, 0, 0}, b{0, 0, 0};
    float sum[3] = {0, 0, 0};
    int next = 0, blocked = 0;
    unsigned set = 0;
    Guess* patch = nullptr;  // the patch it is worked out for (none: the hit's alone)
    bool on = false;
};
template <class B>
RHEA_CALL bool nextGuess(B& backend, const Settings& s, const resume::Hit& hit, Guessing& g, Shadow& j) {
    const int count = s.guessRays > 0 ? s.guessRays : 1;
    if (g.next < count) {
        const float u = (float(g.next) + 0.5f) / float(count), r = sqrtf(u), c = sqrtf(1.0f - u), f = Golden * float(g.next);
        j.to = plus(scaled(g.n, c), plus(scaled(g.a, r * cosf(f)), scaled(g.b, r * sinf(f))));
        j.near = 0.0f, j.far = Far, j.sky = true, j.wide = false;
        ++g.next;
        return true;
    }
    if (g.next == count) g.set = s.lamps ? backend.lightSet(hit.geom) : 0u;
    while (s.lamps && g.next - count < int(s.lights)) {
        const unsigned i = unsigned(g.next++ - count);
        const lights::Light& L = backend.light(i);
        if (L.type == lights::Env || !backend.inSet(g.set, i)) continue;
        const float r[3] = {0.5f, 0.5f, 0.5f};
        V3 wi{0, 0, 0};
        lights::Hit lh{};
        if (!lights::sample(L, hit.point, &g.n, r, wi, lh)) continue;
        float pdf = 0;
        const V3 li = lights::eval(L, hit.point, wi, lh, pdf);
        const float cosine = along(g.n, wi);
        if (!(pdf > 0) || !(cosine > 0) || !finite(li.x + li.y + li.z)) continue;
        const float k = cosine / (PiF * pdf);
        j.light[0] = li.x * k, j.light[1] = li.y * k, j.light[2] = li.z * k;
        if (!(lum(j.light) > 1e-4f)) continue;
        j.to = wi, j.near = atLeast(L.minShadowDistance, 0.0f);
        j.far = atLeast(finite(lh.distance) ? lights::HitEpsilonEnd * lh.distance : Far, j.near), j.sky = false, j.wide = false;
        return true;
    }
    return false;
}
RHEA_CALL void guessTake(const Settings& s, Guessing& g, const Shadow& j, bool open) {
    if (!open) {
        if (j.sky) ++g.blocked;
        return;
    }
    float light[3] = {j.light[0], j.light[1], j.light[2]};
    float share = 1.0f;
    if (j.sky) {
        if (!roughSkyAt(s, j.to, 0.5f, light)) return;
        share = 1.0f / float(s.guessRays > 0 ? s.guessRays : 1);
    }
    for (int ch = 0; ch < 3; ++ch) g.sum[ch] += share * light[ch];
}
RHEA_CALL void guessDone(const Settings& s, const Guessing& g, float out[3]) {
    float mean[3], sum[3] = {g.sum[0], g.sum[1], g.sum[2]};
    // The sky alone lights the scene: what stands in the way of it is lit about as the place itself is, and gives two fifths
    // of that back (inside a car a third of every object's light, most of them out in the sun, was three times too much).
    if (g.blocked && !s.lamps)
        for (int ch = 0; ch < 3; ++ch) sum[ch] /= 1.0f - 0.4f * float(g.blocked) / float(s.guessRays > 0 ? s.guessRays : 1);
    else if (g.blocked && facingAt(s, 0, g.n, mean))
        for (int ch = 0; ch < 3; ++ch) sum[ch] += 0.33f * mean[ch] * float(g.blocked) / float(s.guessRays > 0 ? s.guessRays : 1);
    for (int ch = 0; ch < 3; ++ch) out[ch] = finite(sum[ch]) ? sum[ch] : 0.0f;
}

// That light kept by place (ObjectWarp::guessAt), blended over the eight patches about the hit as far as they are there. A
// patch another thread is still working out is not waited for: the hit's own light is worked out where it stands.
RHEA_IN U64 patchKey(long long x, long long y, long long z, int level, int bin, unsigned obj) {
    const U64 v[5] = {U64(x), U64(y), U64(z), U64(level) << 32 | U64(unsigned(bin)), U64(obj)};
    U64 k = 0x9e3779b97f4a7c15ull;
    for (int i = 0; i < 5; ++i) k ^= v[i], k *= 0xbf58476d1ce4e5b9ull, k ^= k >> 29, k *= 0x94d049bb133111ebull, k ^= k >> 32;
    return k | 1u;
}
struct Patches {  // where a hit lies among them
    double at[3] = {0, 0, 0};
    int level = 0, bin = 0;
    unsigned obj = 0;
};
RHEA_IN Guess* patchAt(const Settings& s, U64 key, bool claim, bool& mine) {
    mine = false;
    unsigned i = unsigned(key >> 20) & (s.guesses - 1);
    for (int k = 0; k < 64; ++k, i = (i + 1) & (s.guesses - 1)) {
        U64 had = loadOf(&s.guess[i].key);
        if (!had) {
            if (!claim) return nullptr;
            had = claimOf(&s.guess[i].key, key);
            if (!had) {
                mine = true;
                return &s.guess[i];
            }
        }
        if (had == key) return &s.guess[i];
    }
    return nullptr;
}
// The hit's own patch looked for: true where its light must be worked out first (g then on, its rays to come).
RHEA_CALL bool guessBegin(const Settings& s, const resume::Hit& hit, const V3& way, float foot, float wide, Patches& at, Guessing& g) {
    g = Guessing{};
    g.n = hit.normal;
    if (along(g.n, way) > 0) g.n = scaled(g.n, -1.0f);
    at.obj = hit.geom + 1;
    at.level = 1 << 20;
    const float eight = 8.0f * foot + 0.01f * hit.t, wider = 8.0f * wide < eight ? 8.0f * wide : eight, size = wider > wide ? wider : wide;
    bool work = true;
    if (s.guesses && size > 0 && finite(size)) {
        const V3& n = g.n;
        at.level = int(ceilf(log2f(size)));
        at.bin = (n.x > 0.35f) - (n.x < -0.35f) + 1 + 3 * ((n.y > 0.35f) - (n.y < -0.35f) + 1) + 9 * ((n.z > 0.35f) - (n.z < -0.35f) + 1);
        const double cube = ldexp(1.0, at.level);
        at.at[0] = hit.point.x / cube, at.at[1] = hit.point.y / cube, at.at[2] = hit.point.z / cube;
        bool mine = false;
        Guess* own = patchAt(s, patchKey((long long)floor(at.at[0]), (long long)floor(at.at[1]), (long long)floor(at.at[2]), at.level, at.bin, at.obj), true, mine);
        if (mine) g.patch = own;
        else if (own && loadOf(&own->there)) work = false;
        else at.level = 1 << 20;  // (a full table, or another thread at it)
    }
    g.on = work && across(g.n, g.a, g.b);
    return g.on;
}
// The light there: own, what was worked out for it (guessBegin true), kept with its patch.
RHEA_CALL void guessEnd(const Settings& s, const Patches& at, const Guessing& g, const float* own, float out[3]) {
    if (own) {
        out[0] = own[0], out[1] = own[1], out[2] = own[2];
        if (!g.patch) return;
        g.patch->light[0] = own[0], g.patch->light[1] = own[1], g.patch->light[2] = own[2];
        publish(&g.patch->there, 1u);
        if (s.guessesUsed) addTo(s.guessesUsed, 1u);
    } else
        out[0] = out[1] = out[2] = 0;
    if (at.level == 1 << 20) return;
    float sum[3] = {0, 0, 0}, weight = 0;
    for (int q = 0; q < 8; ++q) {
        long long c[3];
        float w = 1;
        for (int i = 0; i < 3; ++i) {
            const double base = floor(at.at[i] - 0.5);
            const float part = float(at.at[i] - 0.5 - base);
            c[i] = (long long)base + ((q >> i) & 1);
            w *= ((q >> i) & 1) ? part : 1.0f - part;
        }
        if (!(w > 1e-4f)) continue;
        bool mine;
        const Guess* p = patchAt(s, patchKey(c[0], c[1], c[2], at.level, at.bin, at.obj), false, mine);
        if (!p || !loadOf(&p->there)) continue;
        for (int ch = 0; ch < 3; ++ch) sum[ch] += w * p->light[ch];
        weight += w;
    }
    if (weight > 1e-4f)
        for (int ch = 0; ch < 3; ++ch) out[ch] = sum[ch] / weight;
}

// The lamps in a hit's broad reflections (ObjectWarp::glints), from the lobes its material was just read into: a shadow
// ray for each lamp a lobe shows, along the brightest of its directions.
struct Glinting {
    struct Dir {
        V3 wi;
        float f[3], pdf;
    } dirs[16];
    unsigned lobe = 0, light = 0, set = 0;
    int made = -1;  // the lobe's directions (-1: not taken yet)
    bool in = false;  // the lobe is one to look at
    bool wide = false, on = false;
    float whole = 0;            // how much the lobe gives back in all
    float least = 0, left = 0;  // what may be passed over of the point's light, and what was
};
// How a lamp lies in a lobe of plain facets.
struct Lamp {
    V3 to{0, 0, 0};      // the way to its middle, and how far off its surface stands there
    float distance = 0;
    float open = 0;      // the solid angle it is seen under
    float most = Far;    // what it could add at the most (Far: not told)
    // It is so small against the lobe that a direction over the lobe as good as never finds it: its own middle is then all
    // there is to look at.
    bool small = false;
};
// most: the lobe's answer where its facets would stand nearest to the lobe's own middle, were the lamp's nearest edge met,
// none of them in another's shadow, their Fresnel at its height. More than what is seen wherever the lamp is; far off the
// middle, where most lamps are, not by much. Not told of a lamp the surface's own horizon cuts: what shows of it may lie nearer
// to the lobe's middle than its own middle does.
RHEA_IN void lampIn(const sh::Lobe& lobe, const shade::State& st, float whole, const lights::Light& L, Lamp& lamp) {
    lamp = Lamp{};
    if (!plainFacets(lobe) || L.image || L.sidedness != lights::Regular) return;
    float half;  // half the angle it is seen under
    if (L.type == lights::Distant) {
        lamp.to = scaled(L.direction, -1.0f), lamp.distance = lights::DistantDistance;
        half = sqrtf(2.0f * L.versineThetaMax), lamp.open = 2.0f * PiF * L.versineThetaMax;
    } else if (L.type == lights::Sphere) {
        const V3 to = plus(L.position, scaled(st.P, -1.0f));
        const float d2 = along(to, to);
        if (!(d2 > 16.0f * L.radiusSq)) return;
        const float d = sqrtf(d2), sine = L.radiusSq / d2;
        lamp.to = scaled(to, 1.0f / d), lamp.distance = d - L.radius;
        half = L.radius / d, lamp.open = 2.0f * PiF * sine / (1.0f + sqrtf(1.0f - sine));
    } else
        return;
    if (!(half < 0.25f)) return;
    lamp.small = lamp.open > 0 && half < 0.1f * lobe.ct.roughness;
    const float no = along(lobe.frame.z, st.wo), ni = along(lobe.frame.z, lamp.to);
    V3 m;
    if (!(no > 0.0f) || ni <= -half) {
        lamp.most = 0.0f;
    } else if (ni >= half && surface::normalize(plus(lamp.to, st.wo), m)) {
        const float mi = atLeast(along(m, lamp.to), 0.05f), c = clampTo(along(m, lobe.frame.z), 1e-3f, 1.0f), turn = 0.6f * half / mi;
        const float t = sqrtf(1.0f - c * c) / c, near = t > turn ? (t - turn) / (1.0f + t * turn) : 0.0f, t2 = near * near;
        const float a2 = lobe.ct.roughness * lobe.ct.roughness, d4 = 0.25f * a2 * (1.0f + t2) * (1.0f + t2) / (PiF * (a2 + t2) * (a2 + t2));
        const float rise = 1.0f - clampTo(mi - half, 0.0f, 1.0f), r2 = rise * rise, fresnel = whole + atLeast(1.0f - whole, 0.0f) * r2 * r2 * rise;
        // (Half as much again: a Beckmann lobe's shoulder is that much above the other's. And what its facets scatter among
        // themselves.)
        lamp.most = lum3(L.radiance, L.fallback) * lamp.open * (1.5f * d4 * fresnel / atLeast(no, 1e-3f) + 0.64f * sh::ctCompensationWeight(lobe.ct));
    }
}
template <class B>
RHEA_CALL bool nextGlint(B& backend, const Settings& s, const shade::State& st, const resume::Hit& hit, unsigned phase, int more, bool noBroad, Glinting& g,
                         Shadow& j) {
    const sh::Bsdf& bsdf = backend.bsdf();
    const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
    const int over = clampTo(s.lobes * more, 1, 16);
    for (; g.lobe < bsdf.topCount; ++g.lobe, g.light = 0, g.made = -1, g.in = false) {
        const unsigned record = bsdf.top[g.lobe];
        const sh::Lobe& lobe = sh::topLobe(bsdf, g.lobe);
        if (!g.in) {
            if (!(lobe.type & sh::Glossy) || !(lobe.type & sh::Reflection)) continue;
            float u = 0, v = 0;
            sh::lobeRoughness(bsdf, record, u, v);
            const float rough = 0.5f * (u + v);
            if (!(rough > s.glint)) continue;
            g.wide = rough > BroadFrom;
            if (g.wide && noBroad) continue;
            const sh::Color much = lobeWhole(bsdf, record, slice);
            g.whole = 0.2126f * much.x + 0.7152f * much.y + 0.0722f * much.z;
            if (!(g.whole > 0.004f)) continue;
            g.in = true;
        }
        while (g.light < s.lights) {
            const unsigned i = g.light++;
            const lights::Light& L = backend.light(i);
            if (L.type == lights::Env || !backend.inSet(g.set, i)) continue;
            Lamp lamp;
            if (s.glintLeast > 0) lampIn(lobe, st, g.whole, L, lamp);
            if (g.left + lamp.most <= g.least) {
                g.left += lamp.most;
                continue;
            }
            if (!lamp.small && g.made < 0) {  // the lobe's directions, once a lamp asks for them
                g.made = 0;
                for (int k = 0; k < over; ++k) {
                    Glinting::Dir& w = g.dirs[g.made];
                    const bool phased = s.wide > 0 && g.wide;
                    const float at = phased ? float(k) * 16.0f + float(phase) : float(k);
                    const float r1 = (at + 0.5f) / (phased ? 16.0f * float(over) : float(over)), r2 = fmodf(0.5f + 0.6180339887f * at, 1.0f);
                    lobeWay(bsdf, record, slice, r1, r2, w.wi, w.pdf);
                    if (!(w.pdf > 0) || !finite(w.pdf)) continue;
                    const sh::Color f = lobeAsked(bsdf, record, slice, w.wi, w.pdf);
                    if (!(w.pdf > 0) || !sh::finite3(f)) continue;
                    w.f[0] = f.x, w.f[1] = f.y, w.f[2] = f.z;
                    ++g.made;
                }
            }
            float best = 0, distance = 0;
            j.light[0] = j.light[1] = j.light[2] = 0;
            if (lamp.small) {
                float pdf = 0;
                const sh::Color c = lobeAsked(bsdf, record, slice, lamp.to, pdf);
                if (!(along(st.N, lamp.to) > 1e-4f) || !sh::finite3(c)) continue;
                j.light[0] = L.radiance.x * L.fallback.x * c.x * lamp.open, j.light[1] = L.radiance.y * L.fallback.y * c.y * lamp.open;
                j.light[2] = L.radiance.z * L.fallback.z * c.z * lamp.open;
                best = lum(j.light), j.to = lamp.to, distance = lamp.distance;
            }
            for (int k = -1; !lamp.small && k < g.made; ++k) {  // the lamp's own middle first, then the lobe's directions
                V3 wi{0, 0, 0};
                float f[3], weight = 0, pdfL = 0;
                lights::Hit lh{};
                if (k < 0) {
                    const float r[3] = {0.5f, 0.5f, 0.5f};
                    if (!lights::sample(L, st.P, &st.N, r, wi, lh)) continue;
                } else {
                    wi = g.dirs[k].wi;
                    if (!lights::intersect(L, st.P, &st.N, wi, Far, lh)) continue;
                }
                const V3 li = lights::eval(L, st.P, wi, lh, pdfL);
                if (k < 0) {
                    float pdf = 0;
                    const sh::Color c = lobeAsked(bsdf, record, slice, wi, pdf);
                    if (!(pdfL > 0) || !sh::finite3(c)) continue;
                    f[0] = c.x, f[1] = c.y, f[2] = c.z, weight = 1.0f / (pdfL + float(over) * atLeast(pdf, 0.0f));
                } else
                    f[0] = g.dirs[k].f[0], f[1] = g.dirs[k].f[1], f[2] = g.dirs[k].f[2], weight = 1.0f / (atLeast(pdfL, 0.0f) + float(over) * g.dirs[k].pdf);
                const float c[3] = {li.x * f[0] * weight, li.y * f[1] * weight, li.z * f[2] * weight};
                if (!finite(c[0] + c[1] + c[2])) continue;
                for (int ch = 0; ch < 3; ++ch) j.light[ch] += c[ch];
                if (lum(c) > best) best = lum(c), j.to = wi, distance = lh.distance;
            }
            if (!(best > 1e-4f)) continue;
            j.near = atLeast(L.minShadowDistance, 0.0f);
            const float far = finite(distance) ? lights::HitEpsilonEnd * distance : Far;
            j.far = atLeast(far - (L.clearRadiusFalloff > 0.0f ? 0.0f : L.clearRadius), j.near), j.sky = false, j.wide = g.wide;
            return true;
        }
    }
    return false;
}

// A hit on a material that has a table, looked up. Not a view's own point with lamps to be seen in its reflections: those are
// made from its lobes (nextGlint).
template <class B>
RHEA_IN bool angled(B& backend, const Settings& s, const surface::Ray& ray, const resume::Hit& hit, bool first, Matter& m, shade::State& st) {
    if (hit.geom >= s.angledMeshes || !s.angled[hit.geom]) return false;
    st = sh::State{};
    if (!backend.surfaceState(hit, ray, st)) return false;
    angleMatter(s.angles + size_t(s.angled[hit.geom] - 1) * (2 * Angles), st, m);
    return !(first && s.lamps && s.glints && ((lum(m.mirror[0].k) > 0.004f && m.mirror[0].rough > s.glint) || lum(m.mirror[1].k) > 0.004f));
}

// --- What a ray from a surface comes to (ObjectWarp::meets) ------------------------------------------------------------------
constexpr unsigned PlainLeast = 48;
RHEA_CALL bool plainOf(const Settings& s, const resume::Hit& hit, const V3& way, Matter& m) {
    if (hit.geom >= s.plains) return false;
    const Plain& p = s.plain[hit.geom];
    const unsigned seen = loadOf(&p.seen);
    if (seen < PlainLeast) return false;
    clear(m);
    const float each = 1.0f / float(seen);
    for (int ch = 0; ch < 3; ++ch)
        m.diffuse[ch] = p.sum[ch] * each, m.emission[ch] = p.sum[3 + ch] * each, m.mirror[0].k[ch] = p.sum[6 + ch] * each, m.mirror[1].k[ch] = p.sum[9 + ch] * each;
    m.mirror[0].rough = p.sum[12] * each, m.mirror[1].rough = p.sum[13] * each;
    m.diffused = lum(m.diffuse) > DiffuseFrom, m.under = p.sum[14] * each > 0.5f;
    return surface::normalize(mirrored(way, hit.normal), m.back);
}
RHEA_IN void plainLearn(const Settings& s, unsigned geom, const Matter& m) {
    if (geom >= s.plains || loadOf(&s.plain[geom].seen) >= PlainLeast) return;
    Plain& p = s.plain[geom];
    for (int ch = 0; ch < 3; ++ch)
        addTo(&p.sum[ch], m.diffuse[ch]), addTo(&p.sum[3 + ch], m.emission[ch]), addTo(&p.sum[6 + ch], m.mirror[0].k[ch]), addTo(&p.sum[9 + ch], m.mirror[1].k[ch]);
    addTo(&p.sum[12], m.mirror[0].rough), addTo(&p.sum[13], m.mirror[1].rough), addTo(&p.sum[14], m.under ? 1.0f : 0.0f);
    addTo(&p.seen, 1u);
}
// A way still to follow: how much of its light reaches the point, how wide it is where it starts and how it spreads, the
// reflections and the surfaces of glass it may still go through.
struct Way {
    V3 from, way;
    float much[3];
    unsigned mask;
    float foot, cone;
    int bounces, panes;
};
RHEA_CALL bool rayOf(const Way& w, surface::Ray& r) {
    r = surface::Ray{};
    r.origin = w.from, r.direction = w.way, r.nearT = 0.0f, r.farT = Far, r.mask = w.mask;
    V3 a, b;
    if (!across(w.way, a, b)) return false;
    const float s = clampTo(w.cone, 1e-4f, 0.5f);
    if (!surface::normalize(plus(w.way, scaled(a, s)), r.dx) || !surface::normalize(plus(w.way, scaled(b, s)), r.dy)) return false;
    r.ox = scaled(a, w.foot), r.oy = scaled(b, w.foot);
    return true;
}

// The grid's smoothed broad reflections at a raster place, from its nodes of the same surface about it (ObjectWarp::softAt).
RHEA_CALL bool softAt(const Settings& s, float px, float py, unsigned obj, float w, const float* back, float rough, float out[3]) {
    if (!s.soft) return false;
    const float x = (px - 0.5f) / s.softStep, y = (py - 0.5f) / s.softStep;
    const int ci = int(floorf(x)), cj = int(floorf(y));
    const float alpha = clampTo(rough * rough, 0.01f, 0.6f), turn = 0.25f / (alpha * alpha);
    float sum[3] = {0, 0, 0}, all = 0;
    for (int j = cj - 1; j <= cj + 2; ++j)
        for (int i = ci - 1; i <= ci + 2; ++i) {
            if (i < 0 || j < 0 || i >= s.softW || j >= s.softH) continue;
            const Soft& p = s.soft[j * s.softW + i];
            if (p.obj != obj || !(p.rough > 0) || fabsf(p.rough - rough) > 0.12f || fabsf(p.w - w) > 0.15f * w) continue;
            const float la = p.back[0] * p.back[0] + p.back[1] * p.back[1] + p.back[2] * p.back[2], lb = back[0] * back[0] + back[1] * back[1] + back[2] * back[2];
            const float l = sqrtf(la * lb), facing = l > 0 ? (p.back[0] * back[0] + p.back[1] * back[1] + p.back[2] * back[2]) / l : 1.0f;
            const float dx = x - float(i), dy = y - float(j), weight = expf(-0.5f * (dx * dx + dy * dy) - turn * (1.0f - facing));
            for (int ch = 0; ch < 3; ++ch) sum[ch] += weight * p.soft[ch];
            all += weight;
        }
    if (!(all > 0.05f)) return false;
    for (int ch = 0; ch < 3; ++ch) out[ch] = sum[ch] / all;
    return true;
}

// --- A point of the view (ObjectWarp::lightNode, restOf) ---------------------------------------------------------------------
// One ray at a time: its camera ray, then what its surface reflects and shows through, then its broad reflection's rays,
// each a pass of the same loop (shadePoint; the card's raygen, which gives a thread its next point in the same loop). One
// place sends every ray and one every shadow ray: OptiX makes the code about each such place anew, and nested as the CPU's
// own is (35 of them) this module took over five minutes to compile.
constexpr unsigned Mirrored = 64u, Through = 128u;  // rdl2's visibility: what mirror reflections and transmissions meet
struct Point {
    enum { Room = 8, Most = 32 };  // the ways waiting at once; the rays followed beside the broad reflection's
    Ask ask;
    Lit o;
    Way now, ways[Room];
    int waiting = 0, traced = 0;
    int spreads = 0, spread = 0, open = 0;  // the broad reflection's rays: in all, sent, gone out of the scene
    unsigned rays = 0, matters = 0, shadows = 0;
    bool first = true, broadRay = false;
    float rest[3] = {0, 0, 0}, met[3] = {0, 0, 0};
    V3 back{0, 0, 0}, face{0, 0, 0}, from{0, 0, 0}, at{0, 0, 0};
    float rough = 0, foot = 0;
};
RHEA_IN void begin(Point& p, const Ask& ask) {
    p = Point{};
    p.ask = ask;
}
RHEA_IN void push(Point& p, const Way& w) {
    if (p.waiting < Point::Room && lum(w.much) > 1e-4f) p.ways[p.waiting++] = w;
}
// The broad reflection's next ray (ObjectWarp::spread): over the lobe, one of the sixteen phases.
RHEA_CALL bool spreadWay(const Settings& s, Point& p) {
    const int q = p.spread++, count = p.spreads;
    V3 a, b;
    if (!across(p.back, a, b)) return false;
    const bool phased = s.wide > 0;
    const float at = phased ? float(q) * 16.0f + float(p.ask.how & PhaseBits) : float(q);
    const float u = phased ? (at + 0.5f) / (16.0f * float(count)) : count > 1 ? (float(q) + 0.5f) / float(count) : 0.0f;
    const float wideAt = 2.0f * atanf(p.rough * p.rough * sqrtf(u / (1.0f - u))), t = wideAt < 1.5f ? wideAt : 1.5f, f = Golden * at;
    V3 way = plus(scaled(p.back, cosf(t)), plus(scaled(a, sinf(t) * cosf(f)), scaled(b, sinf(t) * sinf(f))));
    const float under = along(way, p.face);
    if (under < 0.02f) {  // into the surface: turned back out of it
        way = plus(way, scaled(p.face, 0.04f - 2.0f * (under < 0 ? under : 0.0f)));
        if (!surface::normalize(way, way)) return false;
    }
    Way& w = p.now;
    w.from = p.from, w.way = way, w.mask = Mirrored, w.foot = p.foot, w.cone = coneOf(p.rough) / sqrtf(float(count)), w.bounces = 0, w.panes = 0;
    w.much[0] = w.much[1] = w.much[2] = 1.0f;
    return true;
}
// The point's next ray; false: it has no more.
RHEA_CALL bool nextRay(const Settings& s, Point& p, surface::Ray& ray) {
    for (;;) {
        if (p.waiting > 0 && p.traced < Point::Most) {
            p.now = p.ways[--p.waiting], p.broadRay = false, ++p.traced;
        } else if (p.spread < p.spreads) {
            p.broadRay = true;
            if (!spreadWay(s, p)) continue;
        } else
            return false;
        if (rayOf(p.now, ray)) return true;
    }
}
// Where a view's own hit lies: its normal toward the camera, its lifted depth, a pixel's width there.
RHEA_CALL void placeOf(const Settings& s, const surface::Ray& ray, const resume::Hit& hit, Point& p, float& lifted) {
    Lit& o = p.o;
    o.point[0] = hit.point.x, o.point[1] = hit.point.y, o.point[2] = hit.point.z;
    o.normal[0] = hit.normal.x, o.normal[1] = hit.normal.y, o.normal[2] = hit.normal.z;
    const rheastore::View& v = s.store;
    const double at[3] = {hit.point.x, hit.point.y, hit.point.z};
    double c[4];
    for (int j = 0; j < 4; ++j) c[j] = at[0] * v.toCamera[0][j] + at[1] * v.toCamera[1][j] + at[2] * v.toCamera[2][j] + v.toCamera[3][j];
    const float x = float(c[0] / c[3]), y = float(c[1] / c[3]), z = float(c[2] / c[3]);
    const float depth = v.kind == 2 ? sqrtf(x * x + y * y + z * z) : -z;
    if (!surface::normalize(hit.normal, p.face)) p.face = scaled(ray.direction, -1.0f);
    if (along(p.face, ray.direction) > 0) p.face = scaled(p.face, -1.0f);
    p.foot = float(v.kind == 1 ? v.angle : v.angle * double(depth)), p.from = hit.origin, p.at = hit.point;
    lifted = s.flat > 0 ? 1.0f - depth / s.flat : 1.0f / depth;
    const V3 turned = mirrored(ray.direction, p.face);
    o.backX = turned.x, o.backY = turned.y, o.backZ = turned.z;
}
// What a ray of a launch of hits alone met.
RHEA_CALL void metOf(const Settings& s, const surface::Ray& ray, const resume::Hit& hit, Point& p, Met& o) {
    o = Met{};
    if (hit.geom == ~0u) return;
    placeOf(s, ray, hit, p, o.w);
    o.obj = hit.geom + 1, o.n[0] = p.face.x, o.n[1] = p.face.y, o.n[2] = p.face.z;
}
// What the view's own point is made of, once its light is known: its parts, and the ways its reflections go.
RHEA_CALL void firstParts(const Settings& s, const surface::Ray& ray, const resume::Hit& hit, const Matter& m, const rheastore::Look& look, bool beside, bool guessed,
                          const float* fit, const float* glint, Point& p) {
    Lit& o = p.o;
    const bool found = look.found != 0;
    const unsigned obj = hit.geom + 1;
    o.flags = found ? Found | Seen : 0u, o.conf = look.conf, o.learned = look.learned;
    if (strandsAt(s, hit.geom)) o.flags |= Guessed;  // (what it fades into is its fit below: no estimate is to be asked for)
    if (guessed) o.fit[0] = fit[0], o.fit[1] = fit[1], o.fit[2] = fit[2], o.flags |= Guessed | HasFit;
    else if (facingAt(s, obj, p.face, o.fit)) o.flags |= HasFit;
    else
        for (int ch = 0; ch < 3; ++ch) o.fit[ch] = found ? look.rgb[ch] : 0.5f;
    for (int ch = 0; ch < 3; ++ch) o.lit[ch] = found ? look.rgb[ch] : o.fit[ch];
    const float here = m.presence < 0.999f ? m.presence : 1.0f, share = s.strength * here;
    for (int ch = 0; ch < 3; ++ch) {
        const float glow = here * m.emission[ch] + share * glint[ch];
        p.rest[ch] = finite(glow) ? glow : 0.0f, o.mul[ch] = m.diffused ? m.presence * m.diffuse[ch] : 0.0f, o.tint[ch] *= s.strength * m.presence;
    }
    if (!m.diffused) {
        // No diffuse colour of its own (a mirror, glass, black paint): nothing the store does not know of it.
        float e[3];
        if (const Facing* f = m.under ? facingOf(s, obj | SeenAs) : nullptr; f && f->kept && (cellsAt(s, hit.point, p.face, ray.direction, p.foot, obj | SeenAs, e) || facingAt(s, obj | SeenAs, p.face, e)))
            for (int ch = 0; ch < 3; ++ch) p.rest[ch] += here * e[ch];
        o.flags |= Seen, o.conf = 1.0f;
    }
    Way w;
    w.foot = p.foot, w.bounces = s.bounces;
    if (here < 1.0f) {  // partly there: what lies straight behind it shows through
        w.from = hit.below, w.way = ray.direction, w.mask = ray.mask, w.cone = 0.002f, w.panes = s.panes;
        w.much[0] = w.much[1] = w.much[2] = 1.0f - here;
        push(p, w);
    }
    if (s.panes > 0 && lum(m.through) > 0.004f && some(m.on)) {
        w.from = hit.below, w.way = m.on, w.mask = Through, w.cone = atLeast(coneOf(m.throughRough), 0.005f), w.panes = s.panes - 1;
        for (int ch = 0; ch < 3; ++ch) w.much[ch] = share * m.through[ch];
        push(p, w);
    }
    if (some(m.back)) {
        if (lum(m.mirror[0].k) > 0.004f) {
            w.from = hit.origin, w.way = m.back, w.mask = Mirrored, w.cone = atLeast(coneOf(m.mirror[0].rough), 0.01f), w.panes = s.panes;
            for (int ch = 0; ch < 3; ++ch) w.much[ch] = share * m.mirror[0].k[ch];
            push(p, w);
        }
        if (lum(m.mirror[1].k) > 0.004f && !beside)
            p.spreads = clampTo(s.spread * clampTo(int((p.ask.how >> MoreShift) & MoreBits), 1, 4), 1, 64), p.back = m.back, p.rough = m.mirror[1].rough;
    }
}
// What a ray sent on met: its surface's own light and what it glows with into the point, and the ways it goes on.
template <class B>
RHEA_CALL void nextParts(B& backend, const Settings& s, const resume::Hit& hit, const Matter& m, const float* light, bool lit, float wide, Point& p) {
    const Way w = p.now;
    float* out = p.broadRay ? p.met : p.rest;
    const unsigned obj = hit.geom + 1;
    const bool partly = m.presence < 0.999f && w.panes > 0;
    const float here = partly ? m.presence : 1.0f, much[3] = {w.much[0] * here, w.much[1] * here, w.much[2] * here};
    put(out, m.emission, much);
    float e[3];
    if (m.diffused) {
        for (int ch = 0; ch < 3; ++ch) e[ch] = light[ch];
        if (lit || facingAt(s, obj, hit.normal, e)) {
            for (int ch = 0; ch < 3; ++ch) e[ch] *= m.diffuse[ch];
            put(out, e, much);
        }
    } else if (const Facing* f = m.under ? facingOf(s, obj | SeenAs) : nullptr; f && f->kept && (cellsAt(s, hit.point, hit.normal, w.way, wide, obj | SeenAs, e) || facingAt(s, obj | SeenAs, hit.normal, e)))
        put(out, e, much);
    Way to;
    to.mask = w.mask, to.foot = wide;
    if (partly) {
        to.from = hit.below, to.way = w.way, to.cone = w.cone, to.bounces = w.bounces, to.panes = w.panes - 1;
        for (int ch = 0; ch < 3; ++ch) to.much[ch] = w.much[ch] * (1.0f - here);
        push(p, to);
    }
    if (w.panes > 0 && lum(m.through) > 0.01f && some(m.on)) {
        to.from = hit.below, to.way = m.on, to.cone = w.cone + coneOf(m.throughRough), to.bounces = w.bounces, to.panes = w.panes - 1;
        for (int ch = 0; ch < 3; ++ch) to.much[ch] = much[ch] * m.through[ch];
        push(p, to);
    }
    // (A paint or a metal is its reflections alone: a ray for them however faint. The scuttle behind the windscreen had the
    // open sky where the finished picture has the mirror hanging over it.)
    const float least = m.diffused || partly || lum(m.through) > 0.01f ? 0.1f : 0.01f;
    for (int q = 0; q < 2; ++q) {
        const Mirror& k = m.mirror[q];
        const float share = lum(k.k);
        if (!(share > 0.01f)) continue;
        to.cone = w.cone + coneOf(k.rough), to.from = hit.origin, to.way = m.back;
        const bool inside = w.panes < s.panes && share > 0.5f && w.panes > 0;  // (a ray that cannot leave glass goes on inside it)
        if (inside || (w.bounces > 0 && share > least)) {
            to.bounces = inside ? w.bounces : w.bounces - 1, to.panes = inside ? w.panes - 1 : w.panes;
            for (int ch = 0; ch < 3; ++ch) to.much[ch] = much[ch] * k.k[ch];
            push(p, to);
        } else if (skyAlong(backend, s, hit.point, m.back, to.cone, e)) {
            const float open = lit && m.diffused ? openAt(s, along(hit.normal, w.way) > 0 ? scaled(hit.normal, -1.0f) : hit.normal, light) : 1.0f;
            for (int ch = 0; ch < 3; ++ch) e[ch] *= k.k[ch] * open;
            put(out, e, much);
        }
    }
}
// What the point's ray met taken into it.
template <class B>
RHEA_IN void take(B& backend, const Settings& s, Point& p, const surface::Ray& ray, const resume::Hit& hit) {
    const bool first = p.first;
    p.first = false, ++p.rays;
    float light[3] = {0, 0, 0}, lifted = 0, wide = 0, told = 0;  // told: how far the store's own light tells of the place
    if (first) p.o.geom = hit.geom;
    else {
        float* out = p.broadRay ? p.met : p.rest;
        if (s.lamps && p.now.cone <= coneOf(s.glint) && lightsOn(backend, s, p.now.from, p.now.way, false, 0.0f, hit.geom == ~0u ? Far : hit.t, light)) put(out, light, p.now.much);
        if (hit.geom == ~0u) {
            if (p.broadRay) ++p.open;
            else if (skyAlong(backend, s, p.now.from, p.now.way, p.now.cone, light)) put(out, light, p.now.much);
        }
    }
    if (hit.geom == ~0u) return;
    const unsigned obj = hit.geom + 1;
    rheastore::Look look;
    if (first) {
        placeOf(s, ray, hit, p, lifted);
        wide = p.foot;
    } else
        wide = p.now.foot + p.now.cone * hit.t;
    const bool only = first && (p.ask.how & GuessOnly);
    Matter m;
    shade::State st;
    bool known = false, guess = only, beside = false;
    Glinting glints;
    const int more = clampTo(int((p.ask.how >> MoreShift) & MoreBits), 1, 4);
    float glint[3] = {0, 0, 0};
    if (!only) {
        const bool plain = p.broadRay && p.rough >= s.plainFrom;
        if (!angled(backend, s, ray, hit, first, m, st) && (!plain || !plainOf(s, hit, ray.direction, m))) {
            materialOf(backend, ray, hit, m, st, first && !flakedAt(s, obj)), ++p.matters;
            if (plain) plainLearn(s, hit.geom, m);
        }
        if (first) {
            if (m.undone) {
                p.o.flags = Undone;
                return;
            }
            const float dir[3] = {ray.direction.x, ray.direction.y, ray.direction.z};
            rheastore::lookupHit(s.store, dir, p.o.point, p.o.normal, hit.geom, look);
            known = look.found != 0;
            guess = (!known || (p.ask.how & WantGuess)) && m.diffused && s.guessRays > 0 && s.first && !strandsAt(s, hit.geom);
            const float broad = lum(m.mirror[1].k);
            if (broad > 0.004f) {
                float soft[3] = {0, 0, 0};
                p.o.rough = atLeast(m.mirror[1].rough, 0.01f);
                const float back[3] = {p.o.backX, p.o.backY, p.o.backZ};
                if (p.ask.how & UseSoft) beside = softAt(s, p.ask.x, p.ask.y, obj, lifted, back, p.o.rough, soft);
                for (int ch = 0; ch < 3; ++ch) p.o.tint[ch] = atLeast(m.mirror[1].k[ch], 0.02f * broad), p.o.wide[ch] = beside ? soft[ch] : 0.0f;
            }
            // The lamps in its broad reflections, from the lobes its material was just read into (what follows shades others).
            glints.on = s.lamps && s.glints && m.shaded && ((lum(m.mirror[0].k) > 0.004f && m.mirror[0].rough > s.glint) || (broad > 0.004f && !beside));
            if (glints.on) {
                glints.set = backend.lightSet(hit.geom);
                if (known) glints.least = s.glintLeast * (0.2126f * look.rgb[0] * m.diffuse[0] + 0.7152f * look.rgb[1] * m.diffuse[1] + 0.0722f * look.rgb[2] * m.diffuse[2]);
            }
        } else if (m.diffused) {
            known = cellsAt(s, hit.point, hit.normal, p.now.way, wide, obj, light, &told);
            guess = (!known || told < 0.999f) && s.guessRays > 0 && !strandsAt(s, hit.geom);
        }
    }
    Patches at;
    Guessing g;
    const bool work = guess && guessBegin(s, hit, ray.direction, first ? p.foot : p.now.foot, wide, at, g);
    // Every shadow ray of the point: its lamps' glints, then the light of a place the store does not know.
    Shadow j;
    while ((glints.on && (nextGlint(backend, s, st, hit, p.ask.how & PhaseBits, more, beside, glints, j) || (glints.on = false))) || (g.on && nextGuess(backend, s, hit, g, j))) {
        const bool open = backend.visible(hit.origin, j.to, j.near, j.far);
        ++p.shadows;
        if (!glints.on) guessTake(s, g, j, open);
        else if (open)
            for (int ch = 0; ch < 3; ++ch) {
                if (!j.wide) glint[ch] += j.light[ch];
                else if (!beside && p.o.tint[ch] > 0) p.o.wide[ch] += j.light[ch] / p.o.tint[ch];
            }
    }
    if (guess) {
        float own[3], fit[3];
        if (work) guessDone(s, g, own);
        guessEnd(s, at, g, work ? own : nullptr, fit);
        const float keep = !first && known ? told : 0.0f;
        for (int ch = 0; ch < 3; ++ch) light[ch] = fit[ch] + keep * (light[ch] - fit[ch]);
        known = true;
    }
    if (only) p.o.fit[0] = light[0], p.o.fit[1] = light[1], p.o.fit[2] = light[2], p.o.flags = Guessed | HasFit;
    else if (first) firstParts(s, ray, hit, m, look, beside, guess, light, glint, p);
    else nextParts(backend, s, hit, m, light, known, wide, p);
}
// Its parts put together.
template <class B>
RHEA_CALL void finish(B& backend, const Settings& s, Point& p) {
    Lit& o = p.o;
    if (p.spreads > 0) {
        float sky[3] = {0, 0, 0};
        if (p.open) skyAlong(backend, s, p.at, p.back, coneOf(p.rough), sky);
        for (int ch = 0; ch < 3; ++ch) o.wide[ch] += (p.met[ch] + float(p.open) * sky[ch]) / float(p.spreads);
    }
    for (int ch = 0; ch < 3; ++ch) {
        o.add[ch] = finite(p.rest[ch]) ? atLeast(p.rest[ch], 0.0f) : 0.0f;
        o.wide[ch] = finite(o.wide[ch]) ? atLeast(o.wide[ch], 0.0f) : 0.0f;
    }
    o.flags |= (p.rays < 255u ? p.rays : 255u) << RaysShift | (p.matters < 255u ? p.matters : 255u) << MatterShift | (p.shadows < 255u ? p.shadows : 255u) << ShadowShift;
}
template <class B>
RHEA_IN void shadePoint(B& backend, const Settings& s, const surface::Ray& camera, const Ask& ask, Lit& o) {
    Point p;
    begin(p, ask);
    surface::Ray ray = camera;
    do {
        const resume::Hit hit = backend.trace(ray);
        take(backend, s, p, ray, hit);
    } while (nextRay(s, p, ray));
    finish(backend, s, p);
    o = p.o;
}

}  // namespace xpu2::interactive::rhealight
