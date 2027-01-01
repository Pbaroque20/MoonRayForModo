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
#include "dielectric_core.h"
#include "rhea_store_core.h"

#ifdef __CUDACC__
#define RHEA_CALL __device__ __noinline__
#define RHEA_IN __device__ inline
#define RHEA_EIGHT _Pragma("unroll")
#else
#define RHEA_CALL inline
#define RHEA_IN inline
#define RHEA_EIGHT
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
struct SkySun {  // a sun in the environment (RoughSky::Sun; half 0: none)
    V3 way{0, 0, 0};
    float half = 0, light[3] = {0, 0, 0}, pad = 0;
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
struct Told {  // what the rays of a place's own launch told of a cube of it (toldAdd), added up
    U64 key = 0;        // 0: free
    float much = 0;     // of how many rays
    float could = 0;    // of a lamp's: what they would have brought with nothing in the way, against what was said of it (lampAbout)
    float sum[3] = {};  // what came of that; or the light that came from about the place
    float square = 0;   // that light's squares, ray by ray: how much they differ
};
struct Own {  // what a point's own rays told (spotDone): there on the device alone, from their launch to its points'
    float sun[3] = {}, sunCame[3] = {};      // what the suns would give it with nothing in their way, and how much of it came
    float lamps[3] = {}, lampsCame[3] = {};  // the other lamps' likewise
    float far[3] = {};                       // the light of the sky and of the surfaces about it
    unsigned asked = 0;                      // 0: nothing asked for there; SunAsked and the others
    // Where its light stood (ChangeAsked; Settings::stood): that light, and how far it is told of. The lamps above are then
    // those that are another now, far what they changed of the light about it, and these the same lamps as they were.
    float was[3] = {}, conf = 0;
    float goneSun[3] = {}, learned = 0, goneLamps[3] = {}, pad = 0;
};
constexpr unsigned HereAsked = 1u, SunAsked = 2u, LampsAsked = 4u, FarAsked = 8u, ChangeAsked = 16u;
constexpr unsigned MovedAsked = 32u;  // things that moved may have changed its light (Settings::bounds)
constexpr unsigned OnceAsked = 128u;  // and its light is none of the store's, but as it was estimated before they moved (Settings::once)
constexpr unsigned Stays = 64u;       // what moved comes by none of the ways its light came along: it shows what it did (stays)
// The scene as it was before they did, for a program that traces that as well (async_rhea.cu): its trees, and by mesh its triangles and attributes.
struct Before {
    U64 top = 0;
    const void *geometry = nullptr, *attributes = nullptr;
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
}  // namespace xpu2::interactive::rhealight
// What is asked for, and what comes of it. Taken in here and not above: a program's text has its constants in their order, and a computer
// that has compiled this one compiles it anew for another text.
#include "rhea_light_data.h"
namespace xpu2::interactive::rhealight {
static_assert(sizeof(Guess) == 24 && sizeof(Facing) == 64 && sizeof(Plain) == 64 && sizeof(ByAngle) == 96 && sizeof(Told) == 32 && sizeof(Own) == 112);

constexpr unsigned ChangedMost = 8;  // the lamps that may change with the light still standing
// The view's camera and a cell's measures in floats (storeAt): where it stands (and past, what a float leaves of that, far from the
// scene's middle), its axes (a way times their columns is that way as the camera has it), its focal point as it has it, a pixel's angle.
struct Eye {
    float at[3] = {0, 0, 0}, past[3] = {0, 0, 0}, axes[3][3] = {}, focal[3] = {0, 0, 0};
    float angle = 0, grazing = 8, scale = 2;
};
struct Settings {
    rheastore::View store;             // the store's cells and the view's camera (slots null: none)
    Eye eye;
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
    // A dwVintageCamera's lens (rhea/lens_view.h): where the camera, a pinhole at its pupil, has what the lens shows at a raster
    // place. Its axis's place, a slope's square from the way there (xx, 2 xy, yy), the curve that bends by it, and where that ends.
    float lensAt[2] = {0, 0}, lensPer[3] = {0, 0, 0}, lensBend[4] = {1, 0, 0, 0}, lensPast = 0;
    int lens = 0;
    // What the store does not know lit by a few rays a point, ahead of the points (ownOf): their table, a power of two of
    // slots (0: by the patches above), each mesh's mean colours from the view's own hits, how many rays a point sends to the
    // lamps and about its normal, the turn they take among every step's, and how far apart their points stand, in pixels.
    Told* told = nullptr;
    unsigned tolds = 0;
    int lampRays = 0;
    unsigned* toldUsed = nullptr;
    int diffuses = 4;  // how often the scene lets light go on from one surface to the next
    // The path tracer's own limits: how many times a path goes on in all, how many of those through glass or off a mirror, and
    // whether these go on past the first (mirrorOutsideTotal); most: the most one path may bring, the colour of the place it is
    // brought to in it (its clamp, times the paths it sends out from there; 0: any).
    int depth = 8, mirrors = 10, beyond = 1;
    float most = 0;
    Plain* worn = nullptr;
    int farRays = 0;
    unsigned turn = 0;
    float grain = 1;
    // The table as it was until a light or an object moved, and how much of it a cube told of anew starts with (0: nothing).
    float keep = 0;
    const Told* before = nullptr;
    SkySun sun;   // the environment's sun, asked for as a lamp is (its number: lights),
    SkyMap bare;  // and the environment without it
    // The light as it stood before lamps were moved or edited (rhea/DESIGN.md 60; slots null: none does): the store's cells
    // then, those lamps as they were (gone; goneAs: the scene's light each is now, for what it lights), and which of the
    // scene's lights are another now (fresh). What is told of the gone ones has a table of its own, which stays from step to
    // step of a drag: they do not move.
    rheastore::View stood;
    const lights::Light* gone = nullptr;
    Told* goneTold = nullptr;
    unsigned* goneUsed = nullptr;
    unsigned goneLamps = 0, freshLamps = 0;
    unsigned goneAs[ChangedMost] = {}, fresh[ChangedMost] = {};
    int stoodSeen = 1;  // its objects' colours as they were seen too (SeenAs): not once a material was edited
    // Or as it stood before things moved, or bent, the lamps as they were (rhea/DESIGN.md 73): the boxes round them where they are, and after
    // those the boxes round where they were (none: nothing did), and a byte a mesh that says whether it did. What they change of the light is
    // asked of the scene as it is and as it was, by the same rays; so only a backend that has both is given any (Remembers).
    const Bounds* bounds = nullptr;
    unsigned boundsNow = 0, boundsAll = 0;
    const unsigned char* moved = nullptr;
    Trails trails;
    // What was told of places (Told) as the view was drawn before anything moved: an estimate of their light that is the same at every step.
    const Told* once = nullptr;
    // Or lamps were pulled while the picture stands (rhea/DESIGN.md 74; gone and fresh are theirs then): what is seen is another where they change more of a
    // place's light than this part of it (0: no picture stands, or nothing of its lamps is another yet).
    float lampSeen = 0;
};
// Whether a picture stands that something has changed since.
RHEA_IN bool holds(const Settings& s) { return s.boundsAll || s.lampSeen > 0; }
// Whether a backend has the scene as it was beside the one that is (once): openIn, traceIn, stayed (async_rhea.cu).
template <class B>
struct Remembers {
    static constexpr bool is = false;
};

// What a view gives a launch: its settings, the tables in them the host's own, and each table's making (a number of its
// own: sent to the card again only where it is another). The camera its rays are made with.
struct Job {
    Settings s;
    const surface::Camera* camera = nullptr;
    U64 facingsMade = 0, skyMade = 0, guessMade = 0, plainMade = 0, softMade = 0, anglesMade = 0, toldMade = 0, stoodMade = 0, goneMade = 0;
    bool toldKept = false;  // the table before the last toldMade is of the same scene
    // The store's own light is what stands, in its place on the card (rhea/DESIGN.md 73): what the store knows is asked of that, and what things that
    // moved have changed of it (Settings::boundsAll, if any have) is asked for by rays.
    bool here = false;
};
// A launch, as the card reads it (LaunchParams::rheaStore's place).
struct Launch {
    Settings s;
    const surface::Camera* camera = nullptr;
    const Ask* asks = nullptr;
    Lit* out = nullptr;
    Met* met = nullptr;        // the asks' hits alone, here (out: none)
    unsigned* next = nullptr;  // the next point to take
    Own* own = nullptr;        // what each point's own rays tell, by a launch ahead of this one (none: not asked)
    unsigned* nextOwn = nullptr;
    Before before;  // (Settings::bounds)
    // The answers one after another as they are done, not each in its point's place (which: none), so that they can be fetched while the launch
    // is at the others (landing.h): which point each is of, how many there are, and how many of each block of 2^blockShift are written.
    // (In their points' places nearly every block had one that took ten rays, and was whole when all were.)
    unsigned* which = nullptr;
    unsigned* said = nullptr;
    unsigned* blocks = nullptr;
    unsigned count = 0, blockShift = 0;
};

// --- Both devices' atomics (the plain colours and the estimated patches are written as points are shaded) ----------------
#ifdef __CUDACC__
RHEA_IN unsigned loadOf(const unsigned* p) { return *const_cast<const volatile unsigned*>(p); }
RHEA_IN U64 loadOf(const U64* p) { return *const_cast<const volatile U64*>(p); }
RHEA_IN U64 claimOf(U64* p, U64 key) { return atomicCAS(p, 0ull, key); }
RHEA_IN unsigned nextOf(unsigned* p) { return atomicAdd(p, 1u); }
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
RHEA_IN unsigned nextOf(unsigned* p) { return __atomic_fetch_add(p, 1u, __ATOMIC_ACQ_REL); }
RHEA_IN void addTo(unsigned* p, unsigned v) { __atomic_fetch_add(p, v, __ATOMIC_ACQ_REL); }
RHEA_IN void addTo(float* p, float v) {
    float had, now;
    __atomic_load(p, &had, __ATOMIC_RELAXED);
    do now = had + v;
    while (!__atomic_compare_exchange(p, &had, &now, true, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED));
}
RHEA_IN void publish(unsigned* p, unsigned v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }
#endif

// A raster place as the camera's rays are made for it (Settings::lens).
RHEA_IN void throughLens(const Settings& s, float& x, float& y) {
    if (!s.lens) return;
    const float dx = x - s.lensAt[0], dy = y - s.lensAt[1], all = s.lensPer[0] * dx * dx + s.lensPer[1] * dx * dy + s.lensPer[2] * dy * dy;
    const float t2 = all < s.lensPast ? all : s.lensPast;
    const float f = s.lensBend[0] + t2 * (s.lensBend[1] + t2 * (s.lensBend[2] + t2 * s.lensBend[3]));
    x = s.lensAt[0] + f * dx, y = s.lensAt[1] + f * dy;
}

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
// The most of any colour: a deep blue's light counts for little as light (lum), and is seen all the same.
RHEA_IN float brings(const float* much) {
    const float a = much[0] > much[1] ? much[0] : much[1];
    return a > much[2] ? a : much[2];
}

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
RHEA_CALL void materialOf(B& backend, const surface::Ray& ray, const resume::Hit& hit, Matter& m, shade::State& st, bool closely, float medium = 1.0f) {
    clear(m);
    st = sh::State{};
    st.mediumIor = medium;  // (what it stands in bends light by: air, or another of overlapping dielectrics)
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
#ifndef __CUDACC__
// The view's camera in floats (Settings::eye) from the store's, once a view, on the processor.
inline void lookFrom(Settings& s) {
    const rheastore::View& v = s.store;
    const double(*m)[4] = v.toCamera, w = m[3][3] != 0 ? m[3][3] : 1.0;
    // Where it stands: the point that its matrix takes to the middle of its own space.
    double c[3][3], det = 0;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) {
            const int a = (i + 1) % 3, b = (i + 2) % 3, k = (j + 1) % 3, l = (j + 2) % 3;
            c[j][i] = m[a][k] * m[b][l] - m[a][l] * m[b][k];
        }
    for (int j = 0; j < 3; ++j) det += m[0][j] * c[j][0];
    for (int i = 0; i < 3; ++i) {
        double at = 0;
        for (int j = 0; j < 3; ++j) at -= m[3][j] * c[j][i], s.eye.axes[i][j] = float(m[i][j] / w);
        at = det != 0 ? at / det : 0.0;
        s.eye.at[i] = float(at), s.eye.past[i] = float(at - double(s.eye.at[i])), s.eye.focal[i] = float(v.fp[i]);
    }
    s.eye.angle = float(v.angle), s.eye.grazing = float(v.grazing), s.eye.scale = float(v.scale);
}
#endif
// --- The looks into the store ---
// As rheastore::lookupHit, means and cellColour have them, in floats: a graphics card made for games does one sum of doubles in the
// time of sixty-four of floats, and thirty divisions a cell, eight cells a size, at each surface a point's rays meet, were half of
// what a launch took (rhea/DESIGN.md 61). Where a place lies among the cells is worked out once, in whole numbers.
RHEA_IN V3 wayOf(const Settings& s, const V3& d) {  // a way as the view's camera has it
    const float(*a)[3] = s.eye.axes;
    return V3{d.x * a[0][0] + d.y * a[1][0] + d.z * a[2][0], d.x * a[0][1] + d.y * a[1][1] + d.z * a[2][1], d.x * a[0][2] + d.y * a[1][2] + d.z * a[2][2]};
}
RHEA_IN V3 cameraOf(const Settings& s, const V3& p) {  // a place
    const Eye& e = s.eye;
    return wayOf(s, V3{(p.x - e.at[0]) - e.past[0], (p.y - e.at[1]) - e.past[1], (p.z - e.at[2]) - e.past[2]});
}
RHEA_IN float stretched(const V3& n, const V3& d, float most) {  // rheastore::stretch
    const float nl = along(n, n), dl = along(d, d);
    if (!(nl > 0) || !(dl > 0)) return 1.0f;
    const float c = fabsf(along(n, d)) / (sqrtf(nl) * sqrtf(dl)), least = 1.0f / atLeast(most, 1.0f);
    return 1.0f / atLeast(c, least);
}
RHEA_IN int sizeOf(float side) { return side > 0 ? int(floorf(log2f(side))) : -60; }  // rheastore::levelOf
RHEA_IN void sidesOf(const V3& n, unsigned char out[2]) {                              // rheastore::binsOf
    const float a[3] = {fabsf(n.x), fabsf(n.y), fabsf(n.z)}, v[3] = {n.x, n.y, n.z};
    int i0 = 0;
    for (int k = 1; k < 3; ++k)
        if (a[k] > a[i0]) i0 = k;
    int i1 = (i0 + 1) % 3;
    for (int k = 0; k < 3; ++k)
        if (k != i0 && a[k] > a[i1]) i1 = k;
    out[0] = (unsigned char)(i0 * 2 + (v[i0] < 0));
    out[1] = a[i1] > 0.75f * a[i0] ? (unsigned char)(i1 * 2 + (v[i1] < 0)) : rheastore::NoBin;
}
// A place in 65536ths of a cube of a size (2 to the level); false: too far out to be told so. What lies between the middles of the
// cubes k sizes up: the lower one's number each way, and how far on toward the next.
RHEA_IN bool partsOf(const V3& p, int level, long long at[3]) {
    const double per = ldexp(65536.0, -level), x = double(p.x) * per, y = double(p.y) * per, z = double(p.z) * per;
    if (!(fabs(x) < 4e18) || !(fabs(y) < 4e18) || !(fabs(z) < 4e18)) return false;
    at[0] = (long long)floor(x), at[1] = (long long)floor(y), at[2] = (long long)floor(z);
    return true;
}
RHEA_IN void between(const long long at[3], int k, long long low[3], float part[3]) {
    const int size = 16 + k;
    const float each = 1.0f / float(1ll << size);
    for (int i = 0; i < 3; ++i) {
        const long long from = at[i] - (1ll << (size - 1));
        low[i] = from >> size, part[i] = float(from - (low[i] << size)) * each;
    }
}
// A cell's light at a place in it (d, in cells from its middle): its mean, and its slope's (rheastore::cellColour).
RHEA_IN void cellLight(const rheastore::Entry& e, const float* sums, const float d[3], float out[3]) {
    const float per = 1.0f / e.v[rheastore::VW], px = sums[0] * per, py = sums[1] * per, pz = sums[2] * per;
    for (int ch = 0; ch < 3; ++ch) out[ch] = e.v[ch] * per;
    const float xx = sums[3] * per - px * px + 0.01f, yy = sums[4] * per - py * py + 0.01f, zz = sums[5] * per - pz * pz + 0.01f;
    const float xy = sums[6] * per - px * py, xz = sums[7] * per - px * pz, yz = sums[8] * per - py * pz;
    const float a = yy * zz - yz * yz, b = xz * yz - xy * zz, c = xy * yz - xz * yy, det = xx * a + xy * b + xz * c;
    if (!(fabsf(det) > 1e-12f)) return;
    const float whole = 1.0f / det, x = (d[0] - px) * whole, y = (d[1] - py) * whole, z = (d[2] - pz) * whole;
    // (The way from its pixels' middle through the inverse of their spread, once for the three.)
    const float wx = a * x + b * y + c * z, wy = b * x + (xx * zz - xz * xz) * y + (xy * xz - xx * yz) * z,
                wz = c * x + (xy * xz - xx * yz) * y + (xx * yy - xy * xy) * z;
    for (int ch = 0; ch < 3; ++ch) {
        const float mean = out[ch], *g = sums + 9 + ch * 3;
        const float change = (g[0] * per - px * mean) * wx + (g[1] * per - py * mean) * wy + (g[2] * per - pz * mean) * wz;
        out[ch] = mean + (change < -mean ? -mean : change > mean ? mean : change);
    }
}
// The cells' means at a place (rheastore::means): its light, its colour and what it gives off.
RHEA_CALL bool cellMeans(const rheastore::View& v, const V3& p, const unsigned char bins[2], unsigned obj, int first, int levels, float out[rheastore::VW], float& conf, int& up,
                         float& learned) {
    using namespace rheastore;
    float acc[VW], have = 0;
    for (int q = 0; q < VW; ++q) acc[q] = 0;
    conf = 0, up = 0, learned = 0;
    long long at[3];
    if (!partsOf(p, first, at)) return false;
    for (int k = 0; k < levels; ++k) {
        long long low[3];
        float t[3], c[VW], weight = 0, seen = 0;
        between(at, k, low, t);
        for (int q = 0; q < VW; ++q) c[q] = 0;
        for (int corner = 0; corner < 8; ++corner) {
            const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
            const float tri = (dx ? t[0] : 1 - t[0]) * (dy ? t[1] : 1 - t[1]) * (dz ? t[2] : 1 - t[2]);
            if (!(tri > 0)) continue;
            const Entry* e = find(v.slots, v.mask, low[0] + dx, low[1] + dy, low[2] + dz, first + k, bins[0], obj);
            if (!e && bins[1] != NoBin) e = find(v.slots, v.mask, low[0] + dx, low[1] + dy, low[2] + dz, first + k, bins[1], obj);
            if (!e || !(e->v[VW] > 0)) continue;
            const float w = tri / e->v[VW];
            int from = 0;
            if (v.grads) {
                const float d[3] = {t[0] - float(dx), t[1] - float(dy), t[2] - float(dz)};
                float light[3];
                cellLight(*e, v.grads[e - v.slots].s, d, light);
                for (; from < 3; ++from) c[from] += tri * light[from];
            }
            for (int q = from; q < VW; ++q) c[q] += w * e->v[q];
            weight += tri, seen += tri * e->v[VW];
        }
        if (!(weight > 0)) continue;
        float take = (1.0f - have) * clampTo(2.0f * weight, 0.0f, 1.0f);
        if (v.smoothSamples > 0 && k + 1 < levels) take *= clampTo(seen / weight / v.smoothSamples, 0.0f, 1.0f);
        const float each = take / weight;
        for (int q = 0; q < VW; ++q) acc[q] += each * c[q];
        if (have == 0) conf = clampTo(weight, 0.0f, 1.0f), up = k, learned = seen / weight;
        have += take;
        if (have > 0.999f) break;
    }
    if (!(have > 0)) return false;
    for (int q = 0; q < VW; ++q) out[q] = acc[q] / have;
    return true;
}
// A ray's look at its first hit (rheastore::lookupHit).
RHEA_CALL void storeAt(const Settings& s, const rheastore::View& v, const V3& way, const V3& p, const V3& normal, unsigned geom, rheastore::Look& out) {
    out = rheastore::Look{};
    if (!v.slots || geom == ~0u) return;
    const V3 c = cameraOf(s, p);
    const float depth = v.kind == 2 ? sqrtf(along(c, c)) : -c.z, l = along(normal, normal);
    V3 n = l > 0 ? scaled(normal, 1.0f / sqrtf(l)) : V3{0, 0, 0};
    const V3 from = v.kind == 1 ? V3{0, 0, -1} : v.kind == 0 ? V3{c.x - s.eye.focal[0], c.y - s.eye.focal[1], c.z - s.eye.focal[2]} : c;
    if (along(wayOf(s, n), from) > 0) n = scaled(n, -1.0f);
    unsigned char bins[2];
    sidesOf(n, bins);
    const float foot = v.kind == 1 ? s.eye.angle : s.eye.angle * depth;
    const int first = sizeOf(foot * stretched(n, way, s.eye.grazing) * s.eye.scale), most = v.levels + 6;
    float m[rheastore::VW];
    if (!cellMeans(v, p, bins, v.byObject ? geom + 1 : 0u, first, v.lookupUp >= 0 && v.lookupUp + 1 < most ? v.lookupUp + 1 : most, m, out.conf, out.up, out.learned)) return;
    out.found = 1;
    for (int ch = 0; ch < 3; ++ch) out.rgb[ch] = atLeast(m[ch], 0.0f), out.albedo[ch] = atLeast(m[3 + ch], 0.0f);
}
// The store's cells at a point (ObjectStore::lookup): foot, a pixel's width there.
// share, where asked for: how far they tell of it. Whole where they are of about the size looked for, up to eight times it;
// none where all there is, is a far larger one's (a sunlit sliver of a seat, a tenth of a sample, lit the whole of it behind
// the windscreen). The rest is the estimate's (take).
RHEA_CALL float toldAt(const rheastore::View& v, const V3& p, const unsigned char bins[2], unsigned obj, float side) {
    using namespace rheastore;
    const int first = sizeOf(side);
    const float past = log2f(side) - float(first) + 3.5f;
    long long at[3];
    if (!partsOf(p, first, at)) return 0.0f;
    float have = 0;
    for (int k = 0; k < 5 && past > float(k); ++k) {
        long long low[3];
        float part[3];
        between(at, k, low, part);
        const long long x0 = low[0], y0 = low[1], z0 = low[2];
        const float tx = part[0], ty = part[1], tz = part[2];
        float there = 0;
        for (int corner = 0; corner < 8; ++corner) {
            const int dx = corner & 1, dy = corner >> 1 & 1, dz = corner >> 2 & 1;
            const Entry* e = find(v.slots, v.mask, x0 + dx, y0 + dy, z0 + dz, first + k, bins[0], obj);
            if (!e && bins[1] != NoBin) e = find(v.slots, v.mask, x0 + dx, y0 + dy, z0 + dz, first + k, bins[1], obj);
            if (e && e->v[VW] > 0) there += (dx ? tx : 1 - tx) * (dy ? ty : 1 - ty) * (dz ? tz : 1 - tz);
        }
        have += (1.0f - have) * clampTo(past - float(k), 0.0f, 1.0f) * clampTo(2.0f * there, 0.0f, 1.0f);
        if (have > 0.999f) return 1.0f;
    }
    return have;
}
RHEA_CALL bool cellsOf(const rheastore::View& v, const V3& p, const V3& n, const V3& way, float foot, unsigned obj, float out[3], float* share) {
    using namespace rheastore;
    if (!v.slots) return false;
    unsigned char bins[2];
    sidesOf(n, bins);
    const float side = foot * stretched(n, way, float(v.grazing)) * float(v.scale);
    const int first = sizeOf(side);
    const int most = v.levels + 6, levels = v.lookupUp >= 0 && v.lookupUp + 1 < most ? v.lookupUp + 1 : most;
    float m[VW], conf = 0, learned = 0;
    int up = 0;
    if (!cellMeans(v, p, bins, v.byObject ? obj : 0u, first, levels, m, conf, up, learned)) return false;
    for (int ch = 0; ch < 3; ++ch) out[ch] = m[ch] > 0 ? m[ch] : 0.0f;
    if (share) *share = (up == 0 && conf >= 0.5f) || !(side > 0) ? 1.0f : toldAt(v, p, bins, v.byObject ? obj : 0u, side);
    return true;
}
RHEA_IN bool cellsAt(const Settings& s, const V3& p, const V3& n, const V3& way, float foot, unsigned obj, float out[3], float* share = nullptr) {
    return cellsOf(s.store, p, n, way, foot, obj, out, share);
}
// An object's colour as it was seen (SeenAs): as it stood, where lamps have changed since and it was not seen again.
RHEA_IN bool seenAt(const Settings& s, const V3& p, const V3& n, const V3& way, float foot, unsigned obj, float out[3]) {
    return cellsOf(s.store, p, n, way, foot, obj, out, nullptr) || (s.stoodSeen && cellsOf(s.stood, p, n, way, foot, obj, out, nullptr));
}
// The store's light where a ray from afar came to, roughly: the one cell the point lies in, of the size asked for or up to
// eight times it. Every size and all eight cells about it looked for (cellsAt) took a few points of a launch 7 ms where the
// store had nothing, all the others waiting for them.
RHEA_CALL bool cellNear(const Settings& s, const rheastore::View& v, const V3& p, const V3& n, const V3& way, float foot, unsigned obj, float out[3]) {
    using namespace rheastore;
    if (!v.slots || !(foot > 0)) return false;
    unsigned char bins[2];
    sidesOf(n, bins);
    const int first = sizeOf(foot * stretched(n, way, s.eye.grazing) * s.eye.scale);
    long long at[3];
    if (!partsOf(p, first, at)) return false;
    for (int k = 0; k < 4; ++k) {
        const long long x = at[0] >> (16 + k), y = at[1] >> (16 + k), z = at[2] >> (16 + k);
        for (int b = 0; b < 2; ++b) {
            if (bins[b] == NoBin) continue;
            const Entry* e = find(v.slots, v.mask, x, y, z, first + k, bins[b], v.byObject ? obj : 0u);
            if (!e || !(e->v[VW] > 0)) continue;
            for (int ch = 0; ch < 3; ++ch) {
                const float c = float(e->v[ch] / e->v[VW]);
                out[ch] = finite(c) ? atLeast(c, 0.0f) : 0.0f;
            }
            return true;
        }
    }
    return false;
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
// The same without a sun it has, which is asked for by rays of its own (nextAsked).
RHEA_IN bool bareSkyAt(const Settings& s, const V3& d, float out[3]) {
    if (!s.bare.rgb) return roughSkyAt(s, d, 0.5f, out);
    texels(s.bare, 0.5f + atan2f(d.x, -d.z) / (2 * PiF), acosf(clampTo(d.y, -1.0f, 1.0f)) / PiF, out);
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
// How far it goes to a lamp: from its min shadow distance on, short of it by its clear radius, and to its max shadow distance at
// the most (async_integrator.h lightShadowSpan).
RHEA_CALL void reachTo(const lights::Light& L, float distance, Shadow& j) {
    j.near = atLeast(L.minShadowDistance, 0.0f);
    j.far = finite(distance) ? lights::HitEpsilonEnd * (distance - (L.clearRadiusFalloff > 0.0f ? 0.0f : L.clearRadius)) : Far;
    if (L.maxShadowDistance > 0.0f && L.maxShadowDistance < j.far) j.far = L.maxShadowDistance;
    j.far = atLeast(j.far, j.near);
}

// The light where the store has none (ObjectWarp::guessLight): the environment as far as it stands open, the lamps past a
// shadow ray, a third of every object's light where something stands in the way. Its rays come one at a time (nextGuess),
// so that every shadow ray of a point is sent from one place (take).
struct Guessing {
    V3 n{0, 0, 0}, a{0, 0, 0}, b{0, 0, 0};
    float sum[3] = {0, 0, 0};
    int count = 1, next = 0, blocked = 0;  // count: its rays to the sky
    unsigned set = 0;
    Guess* patch = nullptr;  // the patch it is worked out for (none: the hit's alone)
    bool on = false;
};
template <class B>
RHEA_CALL bool nextGuess(B& backend, const Settings& s, const resume::Hit& hit, Guessing& g, Shadow& j) {
    const int count = g.count;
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
        j.to = wi, j.sky = false, j.wide = false;
        reachTo(L, lh.distance, j);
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
        share = 1.0f / float(g.count);
    }
    for (int ch = 0; ch < 3; ++ch) g.sum[ch] += share * light[ch];
}
RHEA_CALL void guessDone(const Settings& s, const Guessing& g, float out[3]) {
    float mean[3], sum[3] = {g.sum[0], g.sum[1], g.sum[2]};
    // The sky alone lights the scene: what stands in the way of it is lit about as the place itself is, and gives two fifths
    // of that back (inside a car a third of every object's light, most of them out in the sun, was three times too much).
    if (g.blocked && !s.lamps)
        for (int ch = 0; ch < 3; ++ch) sum[ch] /= 1.0f - 0.4f * float(g.blocked) / float(g.count);
    else if (g.blocked && facingAt(s, 0, g.n, mean))
        for (int ch = 0; ch < 3; ++ch) sum[ch] += 0.33f * mean[ch] * float(g.blocked) / float(g.count);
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
// The hit's own patch looked for: true where its light must be worked out first (g then on, its rays to come). first: the view's own
// hit. What is met beyond it, in a mirror or behind glass, takes a quarter of the rays, sent one after another as they are: the
// picture is as good, and each place of a chain of them was 32 rays that a whole launch waited for (rhea/DESIGN.md 61).
constexpr int GuessBeyond = 8;
RHEA_CALL bool guessBegin(const Settings& s, const resume::Hit& hit, const V3& way, float foot, float wide, bool first, Patches& at, Guessing& g) {
    g = Guessing{};
    g.count = clampTo(s.guessRays, 1, first ? 256 : GuessBeyond);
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
            j.sky = false, j.wide = g.wide;
            reachTo(L, distance, j);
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
constexpr unsigned PlainLeast = 48;  // the hits a mesh's mean colours are of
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

// --- The light of what the store does not know, by a few rays a point (rhea/DESIGN.md 59) --------------------------------------
// A launch of rays alone ahead of the points' own (async_rhea.cu __raygen__rheaShadows), where no material is read. A place the
// store has nothing for sends a ray to each sun, a few to the other lamps, each as often as it would light the place with
// nothing in the way and to a place on it by chance, and a few about its normal: what comes from the sky there, and from the
// surfaces, by the store's light on them or by a lamp asked for them in turn. What they tell is added up by place (Told), fine
// and coarse, over every step: a shadow is dithered at first, as in games, and settles while it is looked at. The points' launch
// then only reads it (toldLight).
//
// Of the lamps it is how much of their light comes that is kept, not the light (Heitz, Hill and McGuire 2018, "Combining
// Analytic Direct Illumination and Stochastic Shadows"): what they would give with nothing in the way is worked out at each
// point (lampAbout), free of noise and as sharp as its surface, and only the shadows are blurred while there are few rays. How
// much comes is told by the same rays' light with nothing in the way: a place that nothing shades has all of it, whatever
// parts of a wide lamp its rays went to. (Told against lampAbout's word, a smooth body between three wide lamps was mottled.)
//
// And where the light stands that was there before lamps were moved or edited (Settings::stood; rhea/DESIGN.md 60), only what
// they changed of it is told: the same rays go to those lamps as they are and, by the same numbers, to them as they were, and
// those about a surface bring what that changed of the light they meet.
constexpr int SunKind = 32, LampKind = 64, FarKind = 96;  // each kind's own cubes (toldKey; under them, the 27 ways a face looks)
constexpr int ChangeKind = 192;                           // what the changed lamps change of the light from about a place
constexpr int RestKind = 608;                             // the light that stood there without them (beside them, in the table that stays)
constexpr float SunOff = 0.1f, LampOff = 0.06f, FarOff = 0.05f, FarChance = 2.0f;  // how far off a cube's word may be to be taken whole (shareOf, farOf)
constexpr float ChangeOff = 0.02f;                                                 // (a change is laid on light that is there, and smooth)
// The lamps asked for: the scene's, all of them; those that are another now than the light that stands knows; and these as they
// were. Each list's suns and lamps have cubes of their own, the last ones' in a table of their own. And where things moved and no lamp did, all of
// the scene's again, of which what these things change is asked (StayLamps).
enum : int { AllLamps = 0, FreshLamps = 1, GoneLamps = 2, StayLamps = 3 };
RHEA_IN int kindOf(int kind, int list) { return kind + (list == FreshLamps ? 96 : list == StayLamps ? 256 : list == GoneLamps ? 512 : 0); }
constexpr int OnceKind = 1024;  // (added to a kind: as it was told before anything moved, Settings::once)
RHEA_IN int plainKind(int kind) { return kind & (OnceKind - 1); }
RHEA_IN bool ofGone(int kind) { return plainKind(kind) >= 512; }
RHEA_IN const Told* tableOf(const Settings& s, int kind) { return kind >= OnceKind ? s.once : ofGone(kind) ? s.goneTold : s.told; }
RHEA_IN bool everyLamp(int list) { return list == AllLamps || list == StayLamps; }
constexpr float SunMost = 64, LampMost = 512, FarMost = 2048;     // those past which none are sent for it
constexpr float SunKept = 4, LampKept = 32, FarKept = 192;        // and those it starts with at the most, once something has moved
constexpr int FarSizes = 3;     // the light from about a place: by cubes of eight pixels, 32 and 128
constexpr unsigned MetBy = 4u;  // rdl2's visibility: what a surface's diffuse reflections meet
constexpr unsigned Mirrored = 64u, Through = 128u;  // and what mirror reflections and transmissions do

// Numbers by chance that spread evenly: sixteen neighbours (Settings::grain) take turns in one of Roberts' sequences, each
// sixteen from a start of their own, each step's rays after the last's.
constexpr unsigned TwoA = 0xc13fa9a9u, TwoB = 0x91e10da5u;
constexpr unsigned FourA = 0xdb4f0b91u, FourB = 0xbbe05633u, FourC = 0xa0f2ec75u, FourD = 0x89e18285u;
RHEA_IN unsigned scrambled(unsigned v) {
    v ^= v >> 16, v *= 0x7feb352du, v ^= v >> 15, v *= 0x846ca68bu, v ^= v >> 16;
    return v;
}
RHEA_IN float numberAt(unsigned seed, unsigned which, unsigned turn, unsigned by) {
    return float((scrambled(seed + which * 0x9e3779b9u) + turn * by) >> 8) * (1.0f / 16777216.0f);
}

// A place among the cubes: the finest about two pixels wide there, by the way its face looks, its object's own. wide: how many
// sizes more a face seen along itself asks for, so that a cube holds as many pixels (not the suns': their shadows' edges).
struct Place {
    long long at[3] = {0, 0, 0};  // in 65536ths of the finest (partsOf)
    int level = 0, side = 0, wide = 0;
    unsigned obj = 0;
};
RHEA_IN float footAt(const Settings& s, const V3& p) {  // a pixel's width there (placeOf)
    if (s.store.kind == 1) return s.eye.angle;
    const V3 c = cameraOf(s, p);
    return s.eye.angle * (s.store.kind == 2 ? sqrtf(along(c, c)) : -c.z);
}
// (A face as it is seen from the camera, whichever way the ray came that met it: a place is the same to all of them.)
RHEA_CALL bool placeAmong(const Settings& s, const resume::Hit& hit, Place& o) {
    const V3& n = hit.normal;
    const float size = 2.0f * footAt(s, hit.point), longer = stretched(wayOf(s, n), s.store.kind != 1 ? cameraOf(s, hit.point) : V3{0, 0, 1}, s.eye.grazing);
    if (!(size > 1e-30f) || !(size * longer < 1e30f)) return false;
    o.level = int(ceilf(log2f(size))), o.obj = hit.geom + 1;
    o.wide = int(ceilf(log2f(size * longer))) - o.level;
    o.side = (n.x > 0.35f) - (n.x < -0.35f) + 1 + 3 * ((n.y > 0.35f) - (n.y < -0.35f) + 1) + 9 * ((n.z > 0.35f) - (n.z < -0.35f) + 1);
    return partsOf(hit.point, o.level, o.at);
}
RHEA_IN const Told* toldSlot(const Settings& s, const Told* table, U64 key) {
    if (!table) return nullptr;
    unsigned i = unsigned(key >> 20) & (s.tolds - 1);
    for (int k = 0; k < 64; ++k, i = (i + 1) & (s.tolds - 1)) {
        const U64 had = loadOf(&table[i].key);
        if (had == key) return &table[i];
        if (!had) return nullptr;
    }
    return nullptr;
}
// Its slot, taken where it has none: it starts with some of what was told of it before something moved, so that a shadow
// leaves over a few steps where it was, as it comes over a few where it is.
RHEA_IN Told* toldTaken(const Settings& s, bool gone, U64 key, float kept) {
    Told* table = gone ? s.goneTold : s.told;
    unsigned* used = gone ? s.goneUsed : s.toldUsed;
    if (!table) return nullptr;
    unsigned i = unsigned(key >> 20) & (s.tolds - 1);
    for (int k = 0; k < 64; ++k, i = (i + 1) & (s.tolds - 1)) {
        Told* t = &table[i];
        U64 had = loadOf(&t->key);
        if (!had) had = claimOf(&t->key, key);
        if (had == key) return t;
        if (had) continue;
        if (used) addTo(used, 1u);
        if (const Told* was = !gone && s.before && s.keep > 0 ? toldSlot(s, s.before, key) : nullptr; was && was->much > 0) {
            const float some = s.keep * (was->much > kept ? kept / was->much : 1.0f);
            addTo(&t->much, some * was->much), addTo(&t->could, some * was->could), addTo(&t->square, some * was->square);
            for (int ch = 0; ch < 3; ++ch) addTo(&t->sum[ch], some * was->sum[ch]);
        }
        return t;
    }
    return nullptr;
}
// The cube about a place some sizes up: what rays told of it added to it, and how many have.
RHEA_IN U64 toldKey(const Place& o, int kind, int up) {
    return patchKey(o.at[0] >> (16 + up), o.at[1] >> (16 + up), o.at[2] >> (16 + up), o.level + up, o.side + plainKind(kind), o.obj);
}
RHEA_CALL void toldAdd(const Settings& s, const Place& o, int kind, int up, float much, float could, float square, const float* sum, float kept) {
    Told* t = toldTaken(s, ofGone(kind), toldKey(o, kind, up), kept);
    if (!t) return;
    addTo(&t->much, much);
    if (could != 0 && finite(could)) addTo(&t->could, could);
    if (square != 0 && finite(square)) addTo(&t->square, square);
    for (int ch = 0; ch < 3; ++ch)
        if (sum[ch] != 0 && finite(sum[ch])) addTo(&t->sum[ch], sum[ch]);
}
RHEA_CALL float toldMuch(const Settings& s, const Place& o, int kind, int up) {
    const Told* t = toldSlot(s, tableOf(s, kind), toldKey(o, kind, up));
    return t ? t->much : 0.0f;
}
// What the eight cubes of a size about a place say of it, each as much as it is near.
struct Heard {
    float much = 0, could = 0, sum[3] = {0, 0, 0}, square = 0;
    float rays = 0;  // as many would be as sure of it
};
RHEA_CALL bool toldAbout(const Settings& s, const Place& o, int kind, int up, Heard& h) {
    h = Heard{};
    long long base[3];
    float part[3], alike = 0;
    between(o.at, up, base, part);
    const Told* table = tableOf(s, kind);
    if (!table) return false;
    // (All eight asked for at once, and what is told of each lies beside its key: one wait for memory in place of eight. The store's
    // cells, over twice as large, took longer so.)
    U64 key[8], had[8];
    RHEA_EIGHT
    for (int q = 0; q < 8; ++q) key[q] = patchKey(base[0] + (q & 1), base[1] + (q >> 1 & 1), base[2] + (q >> 2 & 1), o.level + up, o.side + plainKind(kind), o.obj);
    RHEA_EIGHT
    for (int q = 0; q < 8; ++q) had[q] = loadOf(&table[unsigned(key[q] >> 20) & (s.tolds - 1)].key);
    for (int q = 0; q < 8; ++q) {
        const float w = ((q & 1) ? part[0] : 1.0f - part[0]) * ((q & 2) ? part[1] : 1.0f - part[1]) * ((q & 4) ? part[2] : 1.0f - part[2]);
        if (!(w > 1e-3f) || !had[q]) continue;
        const Told* t = had[q] == key[q] ? &table[unsigned(key[q] >> 20) & (s.tolds - 1)] : toldSlot(s, table, key[q]);
        if (!t || !(t->much > 0)) continue;
        h.much += w * t->much, h.could += w * t->could, h.square += w * t->square, alike += w * w * t->much;
        for (int ch = 0; ch < 3; ++ch) h.sum[ch] += w * t->sum[ch];
    }
    if (!(h.much > 1e-3f)) return false;
    h.rays = h.much * h.much / alike;
    return true;
}
// How much of its lamps' light comes to a place, against what is said of them (lampAbout), by a kind's cubes: from the finest of
// the sizes up (four bits each, more by wide), a size as far as it is sure (off: one deviation), all the rest by the last where
// whole. What such rays would bring with nothing in the way, against what is said, changes little from place to place: the last
// size's, which has the most of them. How far it is told.
RHEA_CALL float shareOf(const Settings& s, const Place& o, int kind, int wide, unsigned ups, int sizes, float off, bool whole, float out[3]) {
    out[0] = out[1] = out[2] = 0;
    Heard last;
    if (!toldAbout(s, o, kind, wide + int(ups >> (4 * (sizes - 1)) & 15u), last)) return 0.0f;
    const float said = last.could / last.much;
    if (!(said > 1e-6f)) return 1.0f;  // (nothing of them shines there)
    float have = 0;
    for (int k = 0; k < sizes && have < 0.999f; ++k) {
        Heard h;
        if (k + 1 == sizes) h = last;
        else if (!toldAbout(s, o, kind, wide + int(ups >> (4 * k) & 15u), h)) continue;
        if (!(h.could > 1e-6f * h.much)) continue;
        // (A few rays that all came, or none of them, are not sure yet: as if one more had come and one had not.)
        const float p = (clampTo(fabsf(lum(h.sum)) / h.could, 0.0f, 1.0f) * h.rays + 1.0f) / (h.rays + 2.0f);  // (less than nothing: what a thing that moved takes)
        const float take = (1.0f - have) * (whole && k + 1 == sizes ? 1.0f : clampTo(h.rays * off * off / (p * (1.0f - p)), 0.0f, 1.0f));
        for (int ch = 0; ch < 3; ++ch) out[ch] += take * h.sum[ch] / h.could;
        have += take;
    }
    for (int ch = 0; ch < 3; ++ch) out[ch] *= said;
    return have;
}
// The light that comes to a place from about it, the sky's and the surfaces': from the widest size down, a finer one's as far as
// its rays' differences leave it sure against all the light there (beside: the lamps'), or as it parts from the wider one's by
// more than as many of that one's rays would by chance: a wide cube before an arch has the open sky in it, one within it has not.
// (The finest one's only where it is darker: of its few rays two may find the sky by chance where one in twenty does.)
// kind: FarKind, or ChangeKind, what lamps changed of it, which may be less than nothing.
RHEA_CALL bool farOf(const Settings& s, const Place& o, float beside, float out[3], int kind = FarKind) {
    out[0] = out[1] = out[2] = 0;
    float wider = -1;  // how the wider one's rays differ (none yet)
    for (int k = FarSizes - 1; k >= 0; --k) {
        Heard h;
        if (!toldAbout(s, o, kind, o.wide + 2 + 2 * k, h)) continue;
        const float each = 1.0f / h.much, m = lum(h.sum) * each, off = (plainKind(kind) == FarKind ? FarOff : ChangeOff) * (fabsf(m) + beside);
        const float differ = atLeast(h.square * each - m * m, 0.0f) + 2.0f * m * m / h.rays;
        float take = 1;
        if (wider >= 0 && differ > 0) {
            const float apart = m - lum(out), sure = h.rays * off * off / differ;
            const float other = k || fabsf(m) < fabsf(lum(out)) ? 1.0f - FarChance * wider / (h.rays * apart * apart + 1e-12f) : 0.0f;
            take = clampTo(sure > other ? sure : other, 0.0f, 1.0f);
        }
        for (int ch = 0; ch < 3; ++ch) out[ch] += take * (h.sum[ch] * each - out[ch]);
        wider = differ;
    }
    return wider >= 0;
}

// What a lamp gives a surface about it with nothing in the way: by its middle, how large it stands there and how much of it is
// over the surface's horizon. Not to be exact: the rays are shared out by it, and what they bring is told against it. It has to
// be more than nothing wherever some of the lamp shines, and much alike from place to place. False: it gives nothing.
RHEA_IN float overHorizon(float cosine, float half) { return cosine >= half ? cosine : cosine <= -half ? 0.0f : (cosine + half) * (cosine + half) / (4.0f * half); }
RHEA_CALL bool lampAbout(const lights::Light& L, const V3& p, const V3& n, float out[3]) {
    out[0] = out[1] = out[2] = 0;
    if (L.type == lights::Env || L.hasPortal || L.rayTerminator || !(L.visibilityMask & lights::VisibleDiffuseReflection)) return false;
    if (L.type == lights::Spot || L.type == lights::Portal) {  // (their light has edges of its own: as it is, from their middle)
        const float r[3] = {0.5f, 0.5f, 0.5f};
        V3 wi{0, 0, 0};
        lights::Hit h{};
        float pdf = 0;
        if (!lights::sample(L, p, &n, r, wi, h)) return false;
        const V3 li = lights::eval(L, p, wi, h, pdf);
        const float k = pdf > 0 ? along(n, wi) / (PiF * pdf) : 0.0f;
        out[0] = li.x * k, out[1] = li.y * k, out[2] = li.z * k;
        return k > 0 && finite(lum(out)) && lum(out) > 0;
    }
    float open, half;  // the solid angle it is seen under over pi, and half the angle
    V3 to;
    if (L.type == lights::Distant) {
        to = scaled(L.direction, -1.0f), open = 2.0f * L.versineThetaMax, half = sqrtf(2.0f * L.versineThetaMax);
    } else {
        V3 middle = L.position;
        float area = L.invArea > 0 ? 1.0f / L.invArea : 0.0f, wide = 0;
        if (L.type == lights::Mesh) {
            if (!L.mesh || !L.mesh->nodeCount) return false;
            const lights::MeshNode& all = L.mesh->nodes[0];
            middle = plus(lights::rows(L.local2Render, all.center), L.position), wide = all.radius * L.scale, area *= 0.25f;
        }
        to = plus(middle, scaled(p, -1.0f));
        const float d2 = along(to, to);
        if (L.type == lights::Sphere) {
            if (d2 <= 1.0002f * L.radiusSq) {
                if (L.sidedness == lights::Regular) return false;
                to = n, open = 1.0f, half = 0.0f;  // (inside it: all about the place)
            } else {
                const float d = sqrtf(d2);
                to = scaled(to, 1.0f / d), open = L.radiusSq / d2, half = asinf(L.radius / d);
            }
        } else {
            if (!(d2 > 0) || !(area > 0)) return false;
            const float d = sqrtf(d2);
            to = scaled(to, 1.0f / d);
            float shown = 1.0f;
            if (L.type == lights::Rect || L.type == lights::Disk) {
                shown = -along(to, L.direction);
                if (L.sidedness == lights::Reverse) shown = -shown;
                else if (L.sidedness == lights::TwoSided) shown = fabsf(shown);
                if (!(shown > 0.0f)) return false;
                // (Seen along its face, by its middle: what of it is nearer is seen more openly.)
                wide = L.type == lights::Disk ? sqrtf(area / PiF) : sqrtf(L.halfWidth * L.halfWidth + L.halfHeight * L.halfHeight) * L.scale;
                shown = atLeast(shown, 0.25f * wide / (wide + d));
            } else if (L.type == lights::Cylinder) {
                const float c = along(to, L.axis);
                area /= PiF, wide = atLeast(L.actualHalfHeight, L.radius);
                shown = atLeast(sqrtf(atLeast(1.0f - c * c, 0.0f)), 0.25f * wide / (wide + d));
            }
            open = area * shown / (PiF * d2 + area), half = atan2f(wide > 0 ? wide : sqrtf(area / PiF), d);
        }
    }
    const float k = open * overHorizon(along(n, to), half < 1.0f ? half : 1.0f);
    if (!(k > 0)) return false;
    const V3 tint = L.image ? V3{0.5f, 0.5f, 0.5f} : L.type == lights::Mesh ? V3{1.0f, 1.0f, 1.0f} : L.fallback;
    out[0] = L.radiance.x * tint.x * k, out[1] = L.radiance.y * tint.y * k, out[2] = L.radiance.z * tint.z * k;
    return finite(lum(out)) && lum(out) > 0;
}

// --- What moved, about a place (rhea/DESIGN.md 73) ----------------------------------------------------------------------------
// Whether a way comes by some of the boxes before it ends.
RHEA_CALL bool comesBy(const Settings& s, unsigned from, unsigned to, const V3& o, const V3& d, float near, float far) {
    const float at[3] = {o.x, o.y, o.z}, per[3] = {1.0f / d.x, 1.0f / d.y, 1.0f / d.z};
    for (unsigned k = from; k < to; ++k) {
        const Bounds& b = s.bounds[k];
        if (b.lo[0] > b.hi[0]) continue;
        float in = near, out = far;
        for (int i = 0; i < 3; ++i) {
            // (Along a face of it: nought times no end is no number, and neither of these takes one.)
            const float p = (b.lo[i] - at[i]) * per[i], q = (b.hi[i] - at[i]) * per[i];
            in = fmaxf(in, fminf(p, q)), out = fminf(out, fmaxf(p, q));
        }
        if (in <= out) return true;
    }
    return false;
}
// A box as it stands about a place, by the ball round it: the way to its middle, the cosine and the sine of half the angle it takes up, that
// angle, how near it comes. In the ball: all about the place (cosine -1). Nothing in it: no angle.
struct Toward {
    V3 way{0, 0, 0};
    float cosine = -1.0f, sine = 0, angle = 4.0f * PiF, near = 0;
};
RHEA_CALL void towardOf(const Bounds& b, const V3& p, Toward& t) {
    t = Toward{};
    if (b.lo[0] > b.hi[0]) {
        t.angle = 0;
        return;
    }
    const V3 half{0.5f * (b.hi[0] - b.lo[0]), 0.5f * (b.hi[1] - b.lo[1]), 0.5f * (b.hi[2] - b.lo[2])};
    const V3 to{b.lo[0] + half.x - p.x, b.lo[1] + half.y - p.y, b.lo[2] + half.z - p.z};
    const float r2 = along(half, half), d2 = along(to, to);
    if (!(d2 > 1.02f * r2)) return;
    const float d = sqrtf(d2), sine2 = r2 / d2;
    t.way = scaled(to, 1.0f / d), t.sine = sqrtf(sine2), t.cosine = sqrtf(1.0f - sine2);
    t.angle = 2.0f * PiF * sine2 / (1.0f + t.cosine), t.near = d - sqrtf(r2);
}
// Whether what moved may stand, or have stood, between a place and something: the way there, half the angle it takes up, how far its far side is.
// By the ball round a box, and then by the box: grown by as much as the beam to it is wide where it leaves it, and the way alone held against that.
RHEA_CALL bool mayStand(const Settings& s, const V3& p, const V3& way, float half, float far) {
    const float c = cosf(half), q = sinf(half), spread = tanf(half), at[3] = {p.x, p.y, p.z}, d[3] = {way.x, way.y, way.z}, per[3] = {1.0f / way.x, 1.0f / way.y, 1.0f / way.z};
    for (unsigned k = 0; k < s.boundsAll; ++k) {
        const Bounds& b = s.bounds[k];
        Toward t;
        towardOf(b, p, t);
        if (!(t.angle > 0) || t.near > far) continue;
        if (half > 1.3f && t.cosine < 0) return true;
        if (t.cosine >= 0 && along(way, t.way) < c * t.cosine - q * t.sine) continue;
        if (half > 1.3f) return true;
        float end = 0;
        for (int i = 0; i < 3; ++i) end += fmaxf((b.lo[i] - at[i]) * d[i], (b.hi[i] - at[i]) * d[i]);
        end = fminf(end, far);
        if (!(end > 0)) continue;  // (behind it)
        const float more = end * spread;
        float in = 0, out = end;
        for (int i = 0; i < 3; ++i) {
            const float x = (b.lo[i] - more - at[i]) * per[i], y = (b.hi[i] + more - at[i]) * per[i];
            in = fmaxf(in, fminf(x, y)), out = fminf(out, fmaxf(x, y));
        }
        if (in <= out * 1.0001f) return true;
    }
    return false;
}
// And between it and a lamp, by the ball round that (as lampAbout has it).
RHEA_CALL bool mayStandBefore(const Settings& s, const lights::Light& L, const V3& p) {
    if (L.type == lights::Distant) return mayStand(s, p, scaled(L.direction, -1.0f), sqrtf(2.0f * L.versineThetaMax), Far);
    V3 middle = L.position;
    const float area = L.invArea > 0 ? 1.0f / L.invArea : 0.0f;
    float wide = L.type == lights::Sphere ? L.radius : L.type == lights::Rect ? sqrtf(L.halfWidth * L.halfWidth + L.halfHeight * L.halfHeight) * L.scale
                 : L.type == lights::Cylinder ? sqrtf(L.actualHalfHeight * L.actualHalfHeight + L.radius * L.radius) : sqrtf(area / PiF);
    if (L.type == lights::Mesh) {
        if (!L.mesh || !L.mesh->nodeCount) return false;
        middle = plus(lights::rows(L.local2Render, L.mesh->nodes[0].center), L.position), wide = L.mesh->nodes[0].radius * L.scale;
    }
    const V3 to = plus(middle, scaled(p, -1.0f));
    const float d2 = along(to, to);
    if (!(d2 > 1.02f * wide * wide)) return true;
    const float d = sqrtf(d2);
    return mayStand(s, p, scaled(to, 1.0f / d), asinf(wide / d), d + wide);
}
// The angle a box itself takes up there, at the most: its faces as they are seen from there, and as near as it comes. A long thin one's is a small part of
// the angle that the ball round it does.
RHEA_CALL float shownOf(const Bounds& b, const V3& p, const Toward& t) {
    const float at[3] = {p.x, p.y, p.z}, way[3] = {t.way.x, t.way.y, t.way.z};
    float near2 = 0, size[3];
    for (int i = 0; i < 3; ++i) {
        const float off = fmaxf(fmaxf(b.lo[i] - at[i], at[i] - b.hi[i]), 0.0f);
        near2 += off * off, size[i] = b.hi[i] - b.lo[i];
    }
    if (!(near2 > 0)) return 4.0f * PiF;
    float shown = 0;
    const float aside = t.cosine < 0 ? 1.0f : 1.01f * t.sine;  // (as far as the way to any of it lies off the one to its middle; in the ball any way)
    for (int i = 0; i < 3; ++i) shown += size[(i + 1) % 3] * size[(i + 2) % 3] * fminf(1.0f, fabsf(way[i]) + aside);
    return shown / near2;
}
// How much of the light from about a place may be another for what moved, of all there is to it (1); each box's share of that into parts, where asked for.
constexpr unsigned MovedMost = 16;     // the boxes, where things are and where they were
constexpr float MovedLeast = 0.01f;    // less than this is not seen: none is asked for
RHEA_CALL float mayChange(const Settings& s, const V3& p, const V3& n, float* parts) {
    float all = 0;
    for (unsigned k = 0; k < s.boundsAll && k < MovedMost; ++k) {
        Toward t;
        towardOf(s.bounds[k], p, t);
        float part = 1.0f;
        if (!(t.angle > 0)) part = 0.0f;
        else if (t.cosine >= 0) {
            // (Its light comes the more steeply, the nearer some of it is to straight over the place.)
            const float c = along(n, t.way), q = sqrtf(atLeast(1.0f - c * c, 0.0f));
            const float top = c >= t.cosine ? 1.0f : c * t.cosine + q * t.sine;
            part = top > 0 ? clampTo(fminf(t.angle, shownOf(s.bounds[k], p, t)) * top / PiF, 0.0f, 1.0f) : 0.0f;
        } else
            part = clampTo(shownOf(s.bounds[k], p, t) / PiF, 0.0f, 1.0f);
        if (parts) parts[k] = part;
        all += part;
    }
    return all;
}

// A place's lamps, asked one ray at a time: its suns, then the others by chance.
struct Asking {
    V3 at{0, 0, 0}, from{0, 0, 0}, n{0, 0, 0};
    float all[3] = {0, 0, 0}, sum = 0;  // what the others would give it with nothing in the way, and the luminances of that
    int list = AllLamps;                // of which lamps (their numbers below are places in this list)
    unsigned set = 0, sun[2] = {0, 0};
    int suns = 0, sunRays = 0, lampRays = 0, sent = 0;
    unsigned next = 0;  // the lamp looked at, and what those before it come to
    float before = 0;
};
RHEA_IN bool sunOf(const Asking& q, unsigned i) { return (q.suns > 0 && q.sun[0] == i) || (q.suns > 1 && q.sun[1] == i); }
// How many there are in a list: the scene's, and after them the sun in its environment.
RHEA_IN unsigned lampsOf(const Settings& s, int list) {
    return list == FreshLamps ? s.freshLamps : list == GoneLamps ? s.goneLamps : s.sun.half > 0 ? s.lights + 1 : s.lights;
}
// The one at a place in it, and its number among the scene's lights.
template <class B>
RHEA_IN const lights::Light& lampAt(B& backend, const Settings& s, int list, unsigned i, unsigned& number) {
    number = everyLamp(list) ? i : list == FreshLamps ? s.fresh[i] : s.goneAs[i];
    return list == GoneLamps ? s.gone[i] : backend.light(number);
}
// What it gives the place with nothing in the way.
template <class B>
RHEA_IN bool lampOf(B& backend, const Settings& s, const Asking& q, unsigned i, float out[3], bool& distant) {
    if (everyLamp(q.list) && i >= s.lights) {
        if (q.list == StayLamps && !mayStand(s, q.at, s.sun.way, s.sun.half, Far)) return false;
        const float c = overHorizon(along(q.n, s.sun.way), s.sun.half);
        for (int ch = 0; ch < 3; ++ch) out[ch] = s.sun.light[ch] * c;
        return distant = true, c > 0;
    }
    unsigned number;
    const lights::Light& L = lampAt(backend, s, q.list, i, number);
    distant = L.type == lights::Distant;
    // (Of a lamp that nothing which moved may stand before, nothing is another.)
    return L.type != lights::Env && backend.inSet(q.set, number) && lampAbout(L, q.at, q.n, out) && (q.list != StayLamps || mayStandBefore(s, L, q.at));
}
// They looked over: up to suns distant lights apart, what those would give into sunAll.
template <class B>
RHEA_CALL void lampsAbout(B& backend, const Settings& s, unsigned geom, int suns, Asking& q, float* sunAll) {
    const unsigned all = lampsOf(s, q.list);
    if (everyLamp(q.list) && !s.lamps && all == s.lights) return;
    q.set = backend.lightSet(geom);
    for (unsigned i = 0; i < all; ++i) {
        float k[3];
        bool distant = false;
        if (!lampOf(backend, s, q, i, k, distant)) continue;
        const bool sun = distant && q.suns < suns;
        if (sun) q.sun[q.suns++] = i;
        else q.sum += lum(k);
        for (int ch = 0; ch < 3; ++ch) (sun ? sunAll : q.all)[ch] += k[ch];
    }
}
// The next ray to send, and what it brings where nothing stands in its way: a sun's own light (j.sky then), or of all the other
// lamps by one of them.
template <class B>
RHEA_CALL bool nextAsked(B& backend, const Settings& s, unsigned seed, unsigned turn, Asking& q, Shadow& j) {
    while (q.sent < q.sunRays + q.lampRays) {
        const int k = q.sent++;
        const bool sun = k < q.sunRays;
        unsigned at = 0;
        float share = 1.0f, r[3];
        if (sun) {
            at = q.sun[k];
            r[0] = numberAt(seed, 1u + unsigned(k) * 2u, turn, TwoA), r[1] = numberAt(seed, 2u + unsigned(k) * 2u, turn, TwoB), r[2] = 0.5f;
        } else {
            // The lamp whose part of all their light holds this ray's number: as many rays as parts, so that a lamp that gives
            // a third of it has one of three.
            const unsigned mine = turn * unsigned(q.lampRays) + unsigned(k - q.sunRays);
            const float want = (float(k - q.sunRays) + numberAt(seed, 5u, turn, FourA)) / float(q.lampRays) * q.sum;
            float part = 0;
            for (; q.next < lampsOf(s, q.list); ++q.next, q.before += part) {
                float c[3];
                bool distant;
                part = 0;
                if (sunOf(q, q.next) || !lampOf(backend, s, q, q.next, c, distant)) continue;
                part = lum(c);
                if (q.before + part > want) break;
            }
            if (q.next >= lampsOf(s, q.list)) return false;  // (the sum's last bit)
            at = q.next, share = q.sum / part;
            r[0] = numberAt(seed, 6u, mine, FourB), r[1] = numberAt(seed, 7u, mine, FourC), r[2] = numberAt(seed, 8u, mine, FourD);
        }
        V3 wi{0, 0, 0};
        if (everyLamp(q.list) && at >= s.lights) {  // (the environment's sun: a place on its disk)
            V3 a, b;
            if (!across(s.sun.way, a, b)) continue;
            const float f = 2.0f * PiF * r[1], d = s.sun.half * sqrtf(r[0]);
            if (!surface::normalize(plus(s.sun.way, plus(scaled(a, d * cosf(f)), scaled(b, d * sinf(f)))), wi)) continue;
            const float cosine = along(q.n, wi) * share;
            if (!(cosine > 0)) continue;
            for (int ch = 0; ch < 3; ++ch) j.light[ch] = s.sun.light[ch] * cosine;
            j.to = wi, j.near = 0.0f, j.far = Far, j.sky = sun, j.wide = false;
            return true;
        }
        unsigned number;
        const lights::Light& L = lampAt(backend, s, q.list, at, number);
        lights::Hit h{};
        if (!lights::sample(L, q.at, &q.n, r, wi, h)) continue;
        float pdf = 0;
        const V3 li = lights::eval(L, q.at, wi, h, pdf);
        const float cosine = along(q.n, wi);
        if (!(pdf > 0) || !(cosine > 0) || !finite(li.x + li.y + li.z)) continue;
        const float each = share * cosine / (PiF * pdf);
        j.light[0] = li.x * each, j.light[1] = li.y * each, j.light[2] = li.z * each;
        if (!(lum(j.light) > 0) || !finite(lum(j.light))) continue;
        j.to = wi, j.sky = sun, j.wide = false;
        reachTo(L, h.distance, j);
        return true;
    }
    return false;
}

// One place's rays (ownOf).
struct Spot {
    Place place;
    Asking here, there;  // its own lamps; those of a surface one of its rays met
    V3 a{0, 0, 0}, b{0, 0, 0}, face{0, 0, 0};
    unsigned seed = 0, turn = 0;
    int farRays = 0, farSent = 0;
    bool first = true, met = false;
    bool changed = false;  // its light stands but for what lamps changed, or things that moved (Settings::stood): that alone is asked for
    float sun[3] = {0, 0, 0}, sunCame[3] = {0, 0, 0}, lampsCame[3] = {0, 0, 0};
    float sunCould = 0, lampsCould = 0;  // what came of them, had nothing been in the way (luminance)
    float far[3] = {0, 0, 0}, farMuch = 0, farSquare = 0;
    // Glass its rays go on through: the view's own on its way to the place, and one about it on its way out; where the next goes on.
    int panes = 0, past = 0;
    V3 on{0, 0, 0}, onFrom{0, 0, 0};
    float gives[3] = {0.5f, 0.5f, 0.5f};  // the place's own colour, about (its mesh's)
};
// Whether a ray goes on through what it met, and which way: glass, looked up in its material's table (angled) as the view's own
// points look it up, so that it comes to the same place.
template <class B>
RHEA_CALL bool goesOn(B& backend, const Settings& s, const surface::Ray& ray, const resume::Hit& hit, V3& on) {
    if (hit.geom >= s.angledMeshes || !s.angled[hit.geom]) return false;
    const ByAngle* table = s.angles + size_t(s.angled[hit.geom] - 1) * (2 * Angles);
    if (!(lum(table[Angles - 1].through) > 0.1f)) return false;  // (seen straight on: most meshes are told apart by this alone)
    Matter m;
    shade::State st{};
    if (!backend.surfaceState(hit, ray, st)) return false;
    angleMatter(table, st, m);
    if (m.diffused || !(lum(m.through) > 0.1f) || !some(m.on)) return false;
    on = m.on;
    return true;
}
// Whether the path tracer goes on through one more pane, met as a path's hit number depth (0: the view's own), after so many.
RHEA_IN bool oneMore(const Settings& s, int depth, int panes) { return panes < s.mirrors && (depth < s.depth || s.beyond); }
RHEA_IN const Plain* wornAt(const Settings& s, unsigned geom) { return s.worn && geom < s.plains && loadOf(&s.worn[geom].seen) ? &s.worn[geom] : nullptr; }
RHEA_IN void wornLearn(const Settings& s, unsigned geom, const Matter& m) {
    if (!s.worn || geom >= s.plains || loadOf(&s.worn[geom].seen) >= PlainLeast) return;
    Plain& p = s.worn[geom];
    for (int ch = 0; ch < 3; ++ch) addTo(&p.sum[ch], m.diffuse[ch]), addTo(&p.sum[3 + ch], m.emission[ch]);
    addTo(&p.seen, 1u);
}
// The lamps of a list looked over for it, and how many of its rays go to them: none once their cubes have been told enough.
template <class B>
RHEA_CALL void spotLamps(B& backend, const Settings& s, unsigned geom, int list, Spot& p) {
    Asking& q = p.here;
    const V3 at = q.at, from = q.from, n = q.n;
    q = Asking{};
    q.at = at, q.from = from, q.n = n, q.list = list;
    for (int ch = 0; ch < 3; ++ch) p.sun[ch] = p.sunCame[ch] = p.lampsCame[ch] = 0.0f;
    p.sunCould = p.lampsCould = 0.0f;
    lampsAbout(backend, s, geom, 2, q, p.sun);
    q.sunRays = q.suns && toldMuch(s, p.place, kindOf(SunKind, list), 0) < SunMost ? q.suns : 0;
    q.lampRays = q.sum > 0 && toldMuch(s, p.place, kindOf(LampKind, list), p.place.wide + 1) < LampMost ? s.lampRays : 0;
}
// Their rays back: added to their cubes, and the point's own kept beside it.
RHEA_CALL void spotLit(const Settings& s, const Spot& p, Own& o) {
    const Asking& q = p.here;
    const int sunKind = kindOf(SunKind, q.list), lampKind = kindOf(LampKind, q.list);
    float sun[3], lamps[3];
    for (int ch = 0; ch < 3; ++ch) {
        sun[ch] = p.sun[ch] > 0 ? p.sunCame[ch] / p.sun[ch] : 0.0f;
        lamps[ch] = q.all[ch] > 0 ? p.lampsCame[ch] / q.all[ch] : 0.0f;
        if (q.list == GoneLamps) o.goneSun[ch] = p.sun[ch], o.goneLamps[ch] = q.all[ch];
        else o.sun[ch] = p.sun[ch], o.lamps[ch] = q.all[ch], o.sunCame[ch] = sun[ch], o.lampsCame[ch] = q.lampRays ? lamps[ch] / float(q.lampRays) : 0.0f;
    }
    if (q.list != GoneLamps) o.asked |= (q.sunRays ? SunAsked : 0u) | (q.lampRays ? LampsAsked : 0u);
    // (The suns' in larger cubes too: for the rays that meet the place, toldThere.)
    if (q.sunRays)
        for (int k = 0; k < 2; ++k) toldAdd(s, p.place, sunKind, k ? p.place.wide + 2 : 0, 1.0f, p.sunCould / lum(p.sun), 0.0f, sun, SunKept);
    if (q.lampRays)
        for (int up = 0; up < 4; up += up ? 2 : 1) toldAdd(s, p.place, lampKind, p.place.wide + up, float(q.lampRays), p.lampsCould / q.sum, 0.0f, lamps, LampKept);
    // What stood there without them, by what its own rays say they gave: read about a place where they gave most of it (restOf).
    if (q.list == GoneLamps && (q.sunRays == q.suns) && (q.lampRays || !(q.sum > 0))) {
        float rest[3];
        for (int ch = 0; ch < 3; ++ch) rest[ch] = o.was[ch] - (q.sunRays ? p.sunCame[ch] : 0.0f) - (q.lampRays ? p.lampsCame[ch] / float(q.lampRays) : 0.0f);
        if (finite(lum(rest)))
            for (int k = 0; k < 2; ++k) toldAdd(s, p.place, RestKind, p.place.wide + 2 + 2 * k, 1.0f, 0.0f, 0.0f, rest, 0.0f);
    }
}
// --- What lamps that were pulled change of it (rhea/DESIGN.md 74) ---------------------------------------------------------------
// The most that a lamp gives a place however it faces, as lampAbout tells it; and no more than that is what a wall near by gives on of the lamp's light.
RHEA_CALL float lampMost(const lights::Light& L, const V3& at) {
    if (L.type == lights::Env || L.image) return Far;
    const float much = lum3(L.radiance, L.fallback);
    if (L.type == lights::Distant) return much * 2.0f * L.versineThetaMax;
    V3 middle = L.position;
    float area = L.invArea > 0 ? 1.0f / L.invArea : 0.0f, wide = 0;
    if (L.type == lights::Mesh) {
        if (!L.mesh || !L.mesh->nodeCount) return 0.0f;
        const lights::MeshNode& all = L.mesh->nodes[0];
        middle = plus(lights::rows(L.local2Render, all.center), L.position), wide = all.radius * L.scale;
    } else
        wide = L.type == lights::Sphere ? L.radius : sqrtf(area / PiF);
    const V3 to = plus(middle, scaled(at, -1.0f));
    const float far = atLeast(sqrtf(along(to, to)) - (L.type == lights::Sphere ? 0.0f : wide), 0.0f), d2 = atLeast(far * far, wide * wide);
    return !(d2 > 0) ? Far : L.type == lights::Sphere ? much * L.radiusSq / d2 : much * area / (PiF * d2);
}
// Whether they may change more of the light of a place (much) than is seen.
template <class B>
RHEA_CALL bool lampsReach(B& backend, const Settings& s, const V3& at, float much) {
    float all = 0;
    for (int list = FreshLamps;; list = GoneLamps) {
        for (unsigned i = 0; i < lampsOf(s, list); ++i) {
            unsigned number;
            all += lampMost(lampAt(backend, s, list, i, number), at);
        }
        if (all > s.lampSeen * much) return true;
        if (list == GoneLamps) return false;
    }
}
// Whether one of them is met by a way, or was.
template <class B>
RHEA_CALL bool lampsAlong(B& backend, const Settings& s, const V3& from, const V3& way, float far) {
    for (int list = FreshLamps;; list = GoneLamps) {
        for (unsigned i = 0; i < lampsOf(s, list); ++i) {
            unsigned number;
            lights::Hit h{};
            if (lights::intersect(lampAt(backend, s, list, i, number), from, nullptr, way, far, h)) return true;
        }
        if (list == GoneLamps) return false;
    }
}
// Whether a place's light is another: to the last bit where things moved (nothing is told of it else), by more than is seen where lamps were pulled.
RHEA_IN bool another(const Settings& s, const float* is, const float* was) {
    bool other = false;
    for (int ch = 0; ch < 3; ++ch)
        other = other || (s.boundsAll ? is[ch] != was[ch] : fabsf(is[ch] - was[ch]) > s.lampSeen * atLeast(fabsf(is[ch]), fabsf(was[ch])));
    return other && holds(s);
}
// --- What things that moved change of a place's light (rhea/DESIGN.md 73) -----------------------------------------------------
// Whether the light that stands at a place is its own still: not on something that moved, nor on a part that bent of something.
template <class B>
RHEA_CALL bool standsHere(B& backend, const Settings& s, const resume::Hit& hit) {
    if (!s.boundsAll || hit.geom >= s.plains || !s.moved[hit.geom]) return true;
    if constexpr (Remembers<B>::is) return backend.stayed(hit);
    return false;
}
// What comes along a way, about, in the scene as it is or as it was (once): the sky, or what the surface it meets gives of the light that stands
// there, by its mesh's mean colours. Glass on the way is gone through. Whether the way met something that moved.
template <class B>
RHEA_CALL bool comesAlong(B& backend, const Settings& s, const V3& from, const V3& way, bool once, float foot, float out[3]) {
    surface::Ray ray{};
    ray.origin = from, ray.direction = way, ray.dx = way, ray.dy = way, ray.nearT = 0.0f, ray.farT = Far, ray.mask = MetBy;
    float much[3] = {1, 1, 1}, light[3];
    bool met = false;
    out[0] = out[1] = out[2] = 0;
    for (int panes = 0;; ++panes) {
        resume::Hit hit;
        if constexpr (Remembers<B>::is) hit = backend.traceIn(ray, once);
        if (hit.geom == ~0u) {
            if (bareSkyAt(s, way, light)) put(out, light, much);
            return met;
        }
        met = met || (hit.geom < s.plains && s.moved[hit.geom]);
        if (panes < 4 && hit.geom < s.angledMeshes && s.angled[hit.geom]) {
            const ByAngle& straight = s.angles[size_t(s.angled[hit.geom] - 1) * (2 * Angles) + Angles - 1];
            if (lum(straight.through) > 0.1f) {
                for (int ch = 0; ch < 3; ++ch) much[ch] *= straight.through[ch];
                ray.origin = hit.below;
                continue;
            }
        }
        const Plain* w = wornAt(s, hit.geom);
        const float each = w ? 1.0f / float(w->seen) : 0.0f;
        for (int ch = 0; ch < 3; ++ch) light[ch] = w ? w->sum[3 + ch] * each : 0.0f;
        put(out, light, much);
        if (s.diffuses <= 0) return met;
        // (Something that moved has the light it had: by its cells where it was, by the way it faces where it is.)
        if (!cellNear(s, s.stood, hit.point, hit.normal, way, foot + 0.1f * hit.t, hit.geom + 1, light) && !facingAt(s, hit.geom + 1, hit.normal, light)) return met;
        for (int ch = 0; ch < 3; ++ch) light[ch] *= w ? clampTo(w->sum[ch] * each, 0.0f, 1.0f) : 0.3f;
        put(out, light, much);
        return met;
    }
}
// What they change of the light from about a place: its rays go to where they are and to where they were, by how much of its light each may take
// or bring, and each is asked in both scenes.
template <class B>
RHEA_CALL void farMoved(B& backend, const Settings& s, Spot& p) {
    float parts[MovedMost];
    const V3& at = p.here.at;
    const V3& n = p.here.n;
    const float all = mayChange(s, at, n, parts), foot = footAt(s, at);
    const unsigned boxes = s.boundsAll < MovedMost ? s.boundsAll : MovedMost;
    for (; p.farSent < p.farRays; ++p.farSent) {
        const unsigned mine = p.turn * unsigned(p.farRays) + unsigned(p.farSent);
        const float u = numberAt(p.seed, 9u, mine, TwoA), f = 2.0f * PiF * numberAt(p.seed, 10u, mine, TwoB);
        float want = (float(p.farSent) + numberAt(p.seed, 11u, p.turn, FourA)) / float(p.farRays) * all;
        unsigned k = 0;
        while (k + 1 < boxes && want >= parts[k]) want -= parts[k++];
        p.farMuch += 1.0f;
        Toward t;
        towardOf(s.bounds[k], at, t);
        V3 way, a, b;
        if (t.cosine < 0) {  // (all about the place: as often as its light counts)
            const float r = sqrtf(u), c = sqrtf(1.0f - u);
            way = plus(scaled(n, c), plus(scaled(p.a, r * cosf(f)), scaled(p.b, r * sinf(f))));
        } else {
            if (!(t.angle > 0) || !across(t.way, a, b)) continue;
            const float c = 1.0f - u * t.angle / (2.0f * PiF), r = sqrtf(atLeast(1.0f - c * c, 0.0f));
            way = plus(scaled(t.way, c), plus(scaled(a, r * cosf(f)), scaled(b, r * sinf(f))));
        }
        const float over = along(way, n);
        if (!(over > 0) || !(along(way, p.face) > 0)) continue;
        // (How likely that way was, by all the boxes it could have been for.)
        float likely = 0;
        for (unsigned q = 0; q < boxes; ++q) {
            if (!(parts[q] > 0)) continue;
            towardOf(s.bounds[q], at, t);
            if (t.cosine < 0) likely += parts[q] * over / PiF;
            else if (along(way, t.way) >= t.cosine) likely += parts[q] / t.angle;
        }
        likely /= all;
        const bool now = comesBy(s, 0, s.boundsNow, p.here.from, way, 0.0f, Far), once = comesBy(s, s.boundsNow, s.boundsAll, p.here.from, way, 0.0f, Far);
        if ((!now && !once) || !(likely > 0)) continue;
        // (What moved is met in neither: both end at the same place.)
        float is[3], was[3];
        const bool met = comesAlong(backend, s, p.here.from, way, !now, foot, now ? is : was);
        if (!met && !(now && once)) continue;
        if (!comesAlong(backend, s, p.here.from, way, now, foot, now ? was : is) && !met) continue;
        float came[3] = {0, 0, 0};
        const float counts = over / (PiF * likely);
        for (int ch = 0; ch < 3; ++ch) came[ch] = (is[ch] - was[ch]) * counts;
        const float l = lum(came);
        if (!finite(l)) continue;
        for (int ch = 0; ch < 3; ++ch) p.far[ch] += came[ch];
        p.farSquare += l * l;
    }
}
RHEA_CALL void spotLit(const Settings& s, const Spot& p, Own& o);
RHEA_CALL void spotDone(const Settings& s, const Spot& p, Own& o);
// All they change there: of its lamps' light, by whether each ray comes now and came then, and of the light from about it.
template <class B>
RHEA_CALL void spotMoved(B& backend, const Settings& s, Spot& p, Own& o) {
    const bool lamps = p.here.suns > 0 || p.here.sum > 0, about = s.farRays > 0 && mayChange(s, p.here.at, p.here.n, nullptr) > MovedLeast;
    if (!lamps && !about) return;
    o.asked |= MovedAsked;
    if (lamps) {
        Asking& q = p.here;
        Shadow j;
        while (nextAsked(backend, s, p.seed, p.turn, q, j)) {
            (j.sky ? p.sunCould : p.lampsCould) += lum(j.light);
            const bool now = comesBy(s, 0, s.boundsNow, q.from, j.to, j.near, j.far), once = comesBy(s, s.boundsNow, s.boundsAll, q.from, j.to, j.near, j.far);
            if (!now && !once) continue;
            // (Open past the boxes of one scene, it is open in the other, which has nothing more there. That scene first, then.)
            bool open[2] = {true, true};
            if constexpr (Remembers<B>::is)
                for (int k = 0; k < 2; ++k) {
                    const bool scene = now ? k == 1 : k == 0;
                    if (k && open[!scene] && !(now && once)) break;
                    open[scene] = backend.openIn(q.from, j.to, j.near, j.far, scene);
                }
            if (open[0] == open[1]) continue;
            for (int ch = 0; ch < 3; ++ch) (j.sky ? p.sunCame : p.lampsCame)[ch] += open[0] ? j.light[ch] : -j.light[ch];
        }
        spotLit(s, p, o);
    }
    p.farRays = about && toldMuch(s, p.place, ChangeKind, p.place.wide + 2) < FarMost ? s.farRays : 0;
    if (p.farRays) farMoved(backend, s, p);
    spotDone(s, p, o);
}
// Where a view's ray came to: whether there is anything to ask for there, and its lamps looked over.
template <class B>
RHEA_CALL bool spotBegin(B& backend, const Settings& s, const Ask& ask, const surface::Ray& ray, const resume::Hit& hit, Spot& p, Own& o) {
    if (hit.geom == ~0u || strandsAt(s, hit.geom)) return false;
    const bool estimate = (ask.how & (WantGuess | GuessOnly)) != 0;  // (all of it, whatever is known there)
    rheastore::Look look;
    float behind[3], share = 0;  // (behind glass, as the view's points look such a place up: how far cells tell of it)
    const float foot = p.panes ? footAt(s, hit.point) : 0.0f;
    if (!estimate) {
        if (p.panes) look.found = cellsOf(s.store, hit.point, hit.normal, ray.direction, foot, hit.geom + 1, behind, &share) && share >= 0.999f;
        else storeAt(s, s.store, ray.direction, hit.point, hit.normal, hit.geom, look);
        if (look.found) return false;
    }
    // (Glass, a mirror, a metal: no diffuse colour for any light to fall on.)
    if (const Plain* w = wornAt(s, hit.geom)) {
        const float seen = float(w->seen);
        if (w->seen >= PlainLeast && !(lum(w->sum) > DiffuseFrom * seen)) return false;
        for (int ch = 0; ch < 3; ++ch) p.gives[ch] = clampTo(w->sum[ch] / seen, 0.0f, 1.0f);
    }
    if (!placeAmong(s, hit, p.place)) return false;
    V3 n = hit.normal;  // toward the ray (resume::geometryHit); its mesh's own smooth one where it has one
    shade::State st{};
    if (backend.surfaceState(hit, ray, st) && some(st.N)) n = along(st.N, hit.normal) < 0 ? scaled(st.N, -1.0f) : st.N;
    p.face = hit.normal;
    if (!across(n, p.a, p.b)) return false;
    o.asked = HereAsked;
    if (!estimate && s.stood.slots && standsHere(backend, s, hit)) {
        if (p.panes) {
            look.found = cellsOf(s.stood, hit.point, hit.normal, ray.direction, foot, hit.geom + 1, look.rgb, &share) && share >= 0.999f;
            look.conf = 1.0f;
        } else
            storeAt(s, s.stood, ray.direction, hit.point, hit.normal, hit.geom, look);
        if (look.found) {
            p.changed = true, o.asked |= ChangeAsked, o.conf = look.conf, o.learned = look.learned;
            for (int ch = 0; ch < 3; ++ch) o.was[ch] = look.rgb[ch], o.sun[ch] = o.sunCame[ch] = o.lamps[ch] = o.lampsCame[ch] = o.far[ch] = o.goneSun[ch] = o.goneLamps[ch] = 0.0f;
            if (!s.boundsAll && !(s.freshLamps + s.goneLamps)) return false;  // (nothing has changed yet: the view as it stands)
        }
    }
    // (One whose light is estimated has the estimate there was, and asks for what is another as one the store knows does.)
    if (!p.changed && holds(s) && s.once && standsHere(backend, s, hit) && estimated(backend, s, hit, n, nullptr, p.panes > 0, OnceKind, look.rgb)) {
        p.changed = true, o.asked |= ChangeAsked | OnceAsked, o.conf = o.learned = 0;
        for (int ch = 0; ch < 3; ++ch) o.was[ch] = look.rgb[ch], o.sun[ch] = o.sunCame[ch] = o.lamps[ch] = o.lampsCame[ch] = o.far[ch] = o.goneSun[ch] = o.goneLamps[ch] = 0.0f;
    }
    // (Of lamps too far off or too dim to be seen in the light it has nothing is asked.)
    if (p.changed && s.lampSeen > 0 && !lampsReach(backend, s, hit.point, lum(o.was))) return false;
    const unsigned x = unsigned(atLeast(ask.x, 0.0f) / s.grain), y = unsigned(atLeast(ask.y, 0.0f) / s.grain);
    p.turn = s.turn * 16u + unsigned(0x5D7F91B36E4CA280ull >> (((y & 3u) * 4u + (x & 3u)) * 4u) & 15ull);
    p.seed = scrambled((x >> 2) * 0x9e3779b1u ^ scrambled((y >> 2) * 0x85ebca77u + 1u));
    p.here.at = hit.point, p.here.from = hit.origin, p.here.n = n;
    spotLamps(backend, s, hit.geom, !p.changed ? AllLamps : s.boundsAll ? StayLamps : FreshLamps, p);
    if (p.changed && s.boundsAll) return spotMoved(backend, s, p, o), false;
    p.farRays = toldMuch(s, p.place, p.changed ? ChangeKind : FarKind, p.place.wide + 2) < FarMost ? s.farRays : 0;
    return true;
}
// Its next ray about its normal, spread by the cosine; false: it has no more.
RHEA_CALL bool spotRay(const Settings& s, Spot& p, surface::Ray& ray) {
    (void)s;
    if (some(p.on)) {  // (through glass, the one before)
        ray = surface::Ray{};
        ray.origin = p.onFrom, ray.direction = p.on, ray.dx = p.on, ray.dy = p.on, ray.nearT = 0.0f, ray.farT = Far, ray.mask = Through;
        p.on = V3{0, 0, 0};
        return true;
    }
    if (p.first || p.farSent >= p.farRays) return false;
    p.past = 0;
    const unsigned mine = p.turn * unsigned(p.farRays) + unsigned(p.farSent++);
    const float u = numberAt(p.seed, 9u, mine, TwoA), f = 2.0f * PiF * numberAt(p.seed, 10u, mine, TwoB), r = sqrtf(u), c = sqrtf(1.0f - u);
    V3 way = plus(scaled(p.here.n, c), plus(scaled(p.a, r * cosf(f)), scaled(p.b, r * sinf(f))));
    const float under = along(way, p.face);
    if (under < 0.0f) way = plus(way, scaled(p.face, -2.0f * under));  // (under its flat face: turned back out of it)
    ray = surface::Ray{};
    ray.origin = p.here.from, ray.direction = way, ray.dx = way, ray.dy = way, ray.nearT = 0.0f, ray.farT = Far, ray.mask = MetBy;
    return true;
}
// How much of the light from about a surface it gives on, times how much of any it gives back (back): so that light which goes
// from surface to surface comes to as much as in the scene's own number of diffuse bounces, not to that of an endless number.
RHEA_IN float onward(const Settings& s, float back) {
    const float each = clampTo(back, 0.0f, 0.95f);
    float all = 0, one = 1;
    for (int k = 0; k < s.diffuses && k < 8; ++k) all += one, one *= each;
    return all > 1.0f ? 1.0f - 1.0f / all : 0.0f;
}
// The light on a surface one of them met, by what is told of that place itself, a point of the view: its suns', its lamps' and
// what comes from about it in turn (on: as much of that). By the one cube it lies in of each: many such rays are added up.
// changed: what lamps changed of that light. False: it is not told.
template <class B>
RHEA_CALL bool toldThere(B& backend, const Settings& s, const resume::Hit& hit, float on, bool changed, float out[3]) {
    Place place;
    if (!placeAmong(s, hit, place)) return false;
    const Told* far = toldSlot(s, s.told, toldKey(place, changed ? ChangeKind : FarKind, place.wide + 4));
    if (!far || !(far->much >= 32.0f)) return false;
    for (int ch = 0; ch < 3; ++ch) out[ch] = on * far->sum[ch] / far->much;
    for (int list = changed ? FreshLamps : AllLamps;; list = GoneLamps) {
        const Told* table = list == GoneLamps ? s.goneTold : s.told;
        const float sign = list == GoneLamps ? -1.0f : 1.0f;
        Asking q;
        float sun[3] = {0, 0, 0};
        q.at = hit.point, q.n = hit.normal, q.list = list;
        lampsAbout(backend, s, hit.geom, 2, q, sun);
        const Told* suns = q.suns ? toldSlot(s, table, toldKey(place, kindOf(SunKind, list), place.wide + 2)) : nullptr;
        const Told* lamps = q.sum > 0 ? toldSlot(s, table, toldKey(place, kindOf(LampKind, list), place.wide + 3)) : nullptr;
        if ((q.suns && !(suns && suns->much >= 1.0f)) || (q.sum > 0 && !(lamps && lamps->much >= 8.0f))) return false;
        for (int ch = 0; ch < 3; ++ch)
            out[ch] += sign * ((suns ? sun[ch] * suns->sum[ch] / suns->much : 0.0f) + (lamps ? q.all[ch] * lamps->sum[ch] / lamps->much : 0.0f));
        if (!changed || list == GoneLamps) break;
    }
    return finite(out[0] + out[1] + out[2]);
}
// What a ray of it met, taken into it, and the shadow rays that asks for; false: nothing to ask for there.
template <class B>
RHEA_IN bool spotTake(B& backend, const Settings& s, const Ask& ask, Spot& p, const surface::Ray& ray, const resume::Hit& hit, Own& o) {
    float came[3] = {0, 0, 0}, back[3] = {0, 0, 0};  // what this ray brings, and how much of its light the surface it met gives back
    float much = 1.0f;                               // as how much of a ray it counts
    const bool about = !p.first;
    p.met = false;
    // Glass: the view's own ray goes on through it, to the place that is seen there; and one about a place goes out through it,
    // where no lamp's shadow ray does, and has the lamps it comes to (as the path tracer's: the jar of the user's coffee maker,
    // 2026-12-30, "shadow artifacting inside"; what stands in it had no light at all, and patches of it at that).
    if (hit.geom != ~0u && (about || p.panes < s.panes) && oneMore(s, p.panes + p.past + (about ? 1 : 0), p.panes + p.past) && goesOn(backend, s, ray, hit, p.on)) {
        ++(about ? p.past : p.panes), p.onFrom = hit.below;
        return true;
    }
    if (p.first) {
        p.first = false;
        if (!spotBegin(backend, s, ask, ray, hit, p, o)) return false;
    } else if (hit.geom == ~0u) {
        if (!p.changed) bareSkyAt(s, ray.direction, came);
    } else {
        // A surface: the store's light on its colour, or what is told of that place, or, where there is neither, a lamp's by one
        // ray more; what it gets from about it in turn, as much as comes from there here (so that it is told as a part of a ray).
        // Where the light stands, what lamps changed of all that.
        float light[3];
        const Plain* w = wornAt(s, hit.geom);
        const float each = w ? 1.0f / float(w->seen) : 0.0f;
        for (int ch = 0; ch < 3; ++ch) back[ch] = w ? clampTo(w->sum[ch] * each, 0.0f, 1.0f) : 0.3f, came[ch] = w && !p.changed ? w->sum[3 + ch] * each : 0.0f;
        const float gives = lum(back), on = onward(s, gives), given = gives > 1e-3f ? on / gives : 0.0f;
        if (s.diffuses <= 0) came[0] = came[1] = came[2] = 0;  // (no light from surface to surface)
        else if ((!p.changed && (cellNear(s, s.store, hit.point, hit.normal, ray.direction, footAt(s, p.here.at) + 0.1f * hit.t, hit.geom + 1, light) ||
                                 (s.boundsAll && standsHere(backend, s, hit) && cellNear(s, s.stood, hit.point, hit.normal, ray.direction, footAt(s, p.here.at) + 0.1f * hit.t, hit.geom + 1, light)))) ||
                 toldThere(backend, s, hit, given, p.changed, light)) {
            for (int ch = 0; ch < 3; ++ch) came[ch] += back[ch] * light[ch];
        } else {
            much = 1.0f - on;
            p.met = true;
        }
    }
    if (!about || p.met) {
        // Its lamps, a list at a time: all of the scene's; or those that changed, and then the same as they were.
        Asking& q = p.met ? p.there : p.here;
        for (int list = p.changed ? FreshLamps : AllLamps;; list = GoneLamps) {
            if (p.met) {
                p.there = Asking{};
                p.there.at = hit.point, p.there.from = hit.origin, p.there.n = hit.normal, p.there.list = list;
                lampsAbout(backend, s, hit.geom, 0, p.there, nullptr);
                p.there.lampRays = p.there.sum > 0 ? 1 : 0;
            } else if (list == GoneLamps)
                spotLamps(backend, s, hit.geom, list, p);
            const float sign = list == GoneLamps ? -1.0f : 1.0f;
            Shadow j;
            while (nextAsked(backend, s, p.met ? p.seed + 101u : p.seed, p.met ? p.turn * unsigned(p.farRays) + unsigned(p.farSent) : p.turn, q, j)) {
                if (!p.met) (j.sky ? p.sunCould : p.lampsCould) += lum(j.light);
                if (!backend.visible(q.from, j.to, j.near, j.far)) continue;
                for (int ch = 0; ch < 3; ++ch) {
                    if (p.met) came[ch] += sign * back[ch] * j.light[ch];
                    else (j.sky ? p.sunCame : p.lampsCame)[ch] += j.light[ch];
                }
            }
            if (!p.met) spotLit(s, p, o);
            if (!p.changed || list == GoneLamps) break;
        }
    }
    if (about) {
        float lamps[3];
        if (p.past && !p.changed && lightsOn(backend, s, ray.origin, ray.direction, false, 0.0f, hit.geom == ~0u ? Far : hit.t, lamps))
            for (int ch = 0; ch < 3; ++ch) came[ch] += lamps[ch];
        // (Held to what the path tracer lets a path bring: a small lamp behind glass is met by few rays, and brings each a lot.)
        float brought = 0;
        for (int ch = 0; ch < 3; ++ch) brought = atLeast(brought, came[ch] * p.gives[ch]);
        if (p.past && s.most > 0 && brought > s.most)
            for (int ch = 0; ch < 3; ++ch) came[ch] *= s.most / brought;
        const float l = lum(came);
        if (finite(l)) {
            for (int ch = 0; ch < 3; ++ch) p.far[ch] += came[ch];
            p.farMuch += much, p.farSquare += l * l / much;
        }
    }
    return true;
}
// Those about it back too: added to their cubes, and the point's own kept beside it.
RHEA_CALL void spotDone(const Settings& s, const Spot& p, Own& o) {
    if (!p.farRays) return;
    o.asked |= FarAsked;
    for (int ch = 0; ch < 3; ++ch) o.far[ch] = p.farMuch > 0 ? p.far[ch] / p.farMuch : 0.0f;
    for (int k = 0; k < FarSizes; ++k) toldAdd(s, p.place, p.changed ? ChangeKind : FarKind, p.place.wide + 2 + 2 * k, p.farMuch, 0.0f, p.farSquare, p.far, FarKept);
}
template <class B>
RHEA_IN void ownOf(B& backend, const Settings& s, const surface::Ray& camera, const Ask& ask, Own& o) {
    Spot p;
    surface::Ray ray = camera;
    o = Own{};
    if (ask.how & Sure) return;
    do {
        const resume::Hit hit = backend.trace(ray);
        if (!spotTake(backend, s, ask, p, ray, hit, o)) return;
    } while (spotRay(s, p, ray));
    spotDone(s, p, o);
}
// The light the lamps of a list give a place, by their cubes. sun, lamps: what they would give it with nothing in the way; own:
// what its own rays brought (none: it sent none, seen in a reflection or not looked for; its neighbours' then). once: OnceKind, or 0. False: not told.
RHEA_CALL bool lampsTold(const Settings& s, const Place& place, int list, const float* sun, const float* lamps, const Own* own, float out[3], int once = 0) {
    // (Of what it asked for itself there is always something; of what it did not, nothing told is not nothing there.)
    float bySun[3] = {0, 0, 0}, byLamps[3] = {0, 0, 0};
    if (lum(sun) > 0) {
        // (Its own ray's answer where its cubes are not sure yet: the dither. One without a ray by the larger ones.)
        const bool mine = own && (own->asked & SunAsked);
        const float have = shareOf(s, place, kindOf(SunKind, list) + once, 0, 0x0u, 1, SunOff, false, bySun);
        float rest[3] = {0, 0, 0};
        if (mine)
            for (int ch = 0; ch < 3; ++ch) rest[ch] = own->sunCame[ch];
        else if (have < 0.999f && !(shareOf(s, place, kindOf(SunKind, list) + once, place.wide, 0x2u, 1, SunOff, true, rest) > 0)) return false;
        for (int ch = 0; ch < 3; ++ch) bySun[ch] += (1.0f - have) * rest[ch];
    }
    if (lum(lamps) > 0 && !(shareOf(s, place, kindOf(LampKind, list) + once, place.wide, 0x310u, 3, LampOff, true, byLamps) > 0)) {
        if (!own || !(own->asked & LampsAsked)) return false;
        for (int ch = 0; ch < 3; ++ch) byLamps[ch] = own->lampsCame[ch];
    }
    for (int ch = 0; ch < 3; ++ch) out[ch] = sun[ch] * bySun[ch] + lamps[ch] * byLamps[ch];
    return true;
}
// A list's lamps over a place, with nothing in their way.
template <class B>
RHEA_IN void lampsOver(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, int list, float sun[3], float lamps[3]) {
    Asking q;
    sun[0] = sun[1] = sun[2] = 0;
    q.at = hit.point, q.n = some(smooth) ? smooth : hit.normal, q.list = list;
    if (along(q.n, hit.normal) < 0) q.n = scaled(q.n, -1.0f);
    lampsAbout(backend, s, hit.geom, 2, q, sun);
    for (int ch = 0; ch < 3; ++ch) lamps[ch] = q.all[ch];
}
// The light of a place that has been told of: what its suns and its lamps would give it, as far as it comes, and what comes
// from about it. own, once: as in lampsTold. rays: by how many that went about its normal there and beside it, facing as it does (where asked for).
template <class B>
RHEA_CALL bool toldLight(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, const Own* own, float out[3], float* rays = nullptr, int once = 0) {
    Place place;
    if (!s.tolds || !placeAmong(s, hit, place)) return false;
    if (rays) *rays = toldMuch(s, place, FarKind + once, place.wide + 2);
    float sun[3], lamps[3], far[3];
    if (own && (own->asked & (HereAsked | ChangeAsked)) != HereAsked) own = nullptr;
    if (own)
        for (int ch = 0; ch < 3; ++ch) sun[ch] = own->sun[ch], lamps[ch] = own->lamps[ch];
    else {
        if (!(toldMuch(s, place, FarKind + once, place.wide + 4) > 0)) return false;
        lampsOver(backend, s, hit, smooth, AllLamps, sun, lamps);
    }
    if (!lampsTold(s, place, AllLamps, sun, lamps, own, out, once)) return false;
    if (!farOf(s, place, atLeast(lum(out), 0.0f), far, FarKind + once)) {
        if (!own || !(own->asked & FarAsked)) return false;
        for (int ch = 0; ch < 3; ++ch) far[ch] = own->far[ch];
    }
    for (int ch = 0; ch < 3; ++ch) {
        const float light = out[ch] + far[ch];
        out[ch] = finite(light) ? atLeast(light, 0.0f) : 0.0f;
    }
    return true;
}
// That estimate as a picture takes it. beyond: for what is met in a mirror or behind glass.
template <class B>
RHEA_CALL bool estimated(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, const Own* own, bool beyond, int once, float out[3]) {
    float rays = 0;
    if (!toldLight(backend, s, hit, smooth, own, out, beyond ? &rays : nullptr, once)) return false;
    if (beyond && rays < 24.0f) {
        // (A few rays tell of little: where a wheel's rim turns away from the eye two or three came to nothing, and were black dots along it. Under a third of
        // its object's own light by the way it faces, that counts as six more; it is no lighter than that third for it.)
        float usual[3];
        if (facingAt(s, hit.geom + 1, hit.normal, usual) && lum(out) < 0.33f * lum(usual))
            for (int ch = 0; ch < 3; ++ch) out[ch] += 6.0f / (rays + 6.0f) * (atLeast(0.33f * usual[ch], out[ch]) - out[ch]);
    }
    return true;
}
// The light that stood at a place without the lamps that changed: it less theirs, which are gone. Where they gave most of it what is
// left is little beside what the store's cells are off by there, and was specks once they had moved on: the mean about the place then,
// over cubes of 8 pixels, or of 32 where it was nearly all theirs.
RHEA_CALL void restOf(const Settings& s, const Place& place, const float* was, const float* gone, float out[3]) {
    for (int ch = 0; ch < 3; ++ch) out[ch] = was[ch] - gone[ch];
    const float all = lum(was), theirs = all > 1e-6f ? lum(gone) / all : 0.0f;
    if (theirs > 0.25f)
        for (int k = 0; k < 2; ++k) {
            Heard h;
            if (!toldAbout(s, place, RestKind, place.wide + 2 + 2 * k, h) || !(h.rays >= 4.0f)) continue;
            const float take = clampTo((theirs - (k ? 0.7f : 0.25f)) * (k ? 5.0f : 4.0f), 0.0f, 1.0f);
            for (int ch = 0; ch < 3; ++ch) out[ch] += take * (h.sum[ch] / h.much - out[ch]);
        }
    for (int ch = 0; ch < 3; ++ch) out[ch] = atLeast(out[ch], 0.0f);
}
// Whether what moved may have changed the light of a place that has none of the store's: what is worked out for it is another at each drawing, and
// a tenth of it is less than that.
template <class B>
RHEA_CALL bool mayTouch(B& backend, const Settings& s, const resume::Hit& hit) {
    if (hit.geom < s.plains && s.moved[hit.geom]) return true;
    if (mayChange(s, hit.point, hit.normal, nullptr) > 0.1f) return true;
    float sun[3], lamps[3];
    lampsOver(backend, s, hit, V3{0, 0, 0}, StayLamps, sun, lamps);
    return lum(sun) > 0 || lum(lamps) > 0;
}
// Whether lamps that were pulled are to be seen in the broad reflections of a place, or were, by more than so much (least): the most that each could add.
template <class B>
RHEA_CALL bool lampsGlint(B& backend, const Settings& s, const shade::State& st, float least) {
    const sh::Bsdf& bsdf = backend.bsdf();
    const sh::Slice slice{st.Ng, st.wo, sh::AllLobeTypes, false, true, st.entering};
    float all = 0;
    for (unsigned k = 0; k < bsdf.topCount; ++k) {
        const unsigned record = bsdf.top[k];
        const sh::Lobe& lobe = sh::topLobe(bsdf, k);
        if (!(lobe.type & sh::Glossy) || !(lobe.type & sh::Reflection)) continue;
        float u = 0, v = 0;
        sh::lobeRoughness(bsdf, record, u, v);
        if (!(0.5f * (u + v) > s.glint)) continue;
        const sh::Color much = lobeWhole(bsdf, record, slice);
        const float whole = 0.2126f * much.x + 0.7152f * much.y + 0.0722f * much.z;
        if (!(whole > 0.004f)) continue;
        for (int list = FreshLamps;; list = GoneLamps) {
            for (unsigned i = 0; i < lampsOf(s, list); ++i) {
                unsigned number;
                const lights::Light& L = lampAt(backend, s, list, i, number);
                Lamp lamp;
                float out[3];
                lampIn(lobe, st, whole, L, lamp);
                // (Of one that is not told of so, all that it gives there, as a lobe's middle might show it.)
                if (lamp.most < Far) all += lamp.most;
                else if (lampAbout(L, st.P, st.N, out)) all += whole * lum(out) / atLeast(0.5f * (u + v), 0.05f);
            }
            if (list == GoneLamps) break;
        }
        if (all > least) return true;
    }
    return false;
}
// --- The ways a point's light came along (Trails) ------------------------------------------------------------------------------
RHEA_IN unsigned& trailOf(const Trails& t, const Ask& ask, unsigned at) { return t.last[ask.how & OfGrid ? t.first + at : unsigned(ask.y) * t.wide + unsigned(ask.x)]; }
// Whether nothing that moved has to do with what a point shows: none of it is, or was, on one of those ways, nor may stand between what they came to and
// a lamp there, or change more of the light from about that than is looked at (movedLight).
template <class B>
RHEA_CALL bool stays(B& backend, const Settings& s, const Ask& ask, unsigned at) {
    unsigned k = s.trails.last ? trailOf(s.trails, ask, at) : 0u;
    if (!k) return false;
    for (; k; k = s.trails.legs[k - 1].next) {
        const Leg& g = s.trails.legs[k - 1];
        const V3 from{g.from[0], g.from[1], g.from[2]}, to{g.to[0], g.to[1], g.to[2]}, n{g.n[0], g.n[1], g.n[2]};
        const bool past = g.geom == ~0u;
        if (s.lampSeen > 0) {
            // (By the eye's own way a lamp is drawn over the picture, not met. What shows lamps in a broad reflection is looked at wherever they reach.)
            V3 way = past ? to : plus(to, scaled(from, -1.0f));
            const float far = past ? Far : sqrtf(along(way, way));
            if (g.next && surface::normalize(way, way) && lampsAlong(backend, s, from, way, far)) return false;
            if (g.lit != 0 && lampsReach(backend, s, to, g.lit < 0 ? 0.0f : g.lit)) return false;
            continue;
        }
        // (A little further than it came: what it met may itself have moved, and lies on the face of its box at the least.)
        if (comesBy(s, 0, s.boundsAll, from, past ? to : plus(to, scaled(from, -1.0f)), 0.0f, past ? Far : 1.0001f)) return false;
        if (g.lit == 0) continue;
        if (mayChange(s, to, n, nullptr) > MovedLeast) return false;
        Asking q;
        float sun[3] = {0, 0, 0};
        q.at = to, q.n = n, q.list = StayLamps;
        lampsAbout(backend, s, g.geom, 2, q, sun);
        if (q.suns || q.sum > 0) return false;
    }
    return true;
}
// The light that stood at a place, and what things that moved have changed of it since (changedLight's other half). Where that is not told (a place
// seen in a mirror alone) it has the light it had. Whether they may stand, or have stood, between it and a lamp.
template <class B>
RHEA_CALL bool movedLight(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, const Own* own, const float* was, float out[3]) {
    for (int ch = 0; ch < 3; ++ch) out[ch] = was[ch];
    if (own && !(own->asked & MovedAsked)) return false;
    float sun[3], lamps[3], by[3], far[3];
    if (own)
        for (int ch = 0; ch < 3; ++ch) sun[ch] = own->sun[ch], lamps[ch] = own->lamps[ch];
    else
        lampsOver(backend, s, hit, smooth, StayLamps, sun, lamps);
    Place place;
    const bool near = lum(sun) > 0 || lum(lamps) > 0;
    if (!s.tolds || !placeAmong(s, hit, place)) return near;
    if (near && lampsTold(s, place, StayLamps, sun, lamps, own, by))
        for (int ch = 0; ch < 3; ++ch) out[ch] += by[ch];
    if (mayChange(s, hit.point, some(smooth) && along(smooth, hit.normal) > 0 ? smooth : hit.normal, nullptr) > MovedLeast) {
        if (farOf(s, place, atLeast(lum(was), 0.0f), far, ChangeKind)) {
            for (int ch = 0; ch < 3; ++ch) out[ch] += far[ch];
        } else if (own && (own->asked & FarAsked))
            for (int ch = 0; ch < 3; ++ch) out[ch] += own->far[ch];
    }
    for (int ch = 0; ch < 3; ++ch) out[ch] = finite(out[ch]) ? atLeast(out[ch], 0.0f) : was[ch];
    return near;
}
// The light that stood at a place (was), and what lamps have changed of it since: they as they are now in the place of them as
// they were, and what that changes of the light from about it. Where that is not told (a surface seen in a mirror alone, hair),
// as much of them comes now as came then. (Things that moved: movedLight, and what it says.)
template <class B>
RHEA_CALL bool changedLight(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, const Own* own, const float* was, float out[3]) {
    if (s.boundsAll) return movedLight(backend, s, hit, smooth, own, was, out);
    float sun[2][3], lamps[2][3], light[2][3], far[3] = {0, 0, 0};
    if (own)
        for (int ch = 0; ch < 3; ++ch) sun[0][ch] = own->sun[ch], lamps[0][ch] = own->lamps[ch], sun[1][ch] = own->goneSun[ch], lamps[1][ch] = own->goneLamps[ch];
    else
        for (int k = 0; k < 2; ++k) lampsOver(backend, s, hit, smooth, k ? GoneLamps : FreshLamps, sun[k], lamps[k]);
    Place place;
    const bool placed = s.tolds && placeAmong(s, hit, place);
    if (placed && lampsTold(s, place, FreshLamps, sun[0], lamps[0], own, light[0]) && lampsTold(s, place, GoneLamps, sun[1], lamps[1], nullptr, light[1])) {
        restOf(s, place, was, light[1], out);
        for (int ch = 0; ch < 3; ++ch) out[ch] += light[0][ch];
        if (!farOf(s, place, atLeast(lum(out), 0.0f), far, ChangeKind) && own && (own->asked & FarAsked))
            for (int ch = 0; ch < 3; ++ch) far[ch] = own->far[ch];
    } else {
        for (int k = 0; k < 2; ++k)
            for (int ch = 0; ch < 3; ++ch) light[k][ch] = sun[k][ch] + lamps[k][ch];
        const float then = lum(light[1]), came = then > 1e-6f ? clampTo(lum(was) / then, 0.0f, 1.0f) : 1.0f;
        for (int ch = 0; ch < 3; ++ch) out[ch] = was[ch] + came * (light[0][ch] - light[1][ch]);
    }
    for (int ch = 0; ch < 3; ++ch) {
        const float light1 = out[ch] + far[ch];
        out[ch] = finite(light1) ? atLeast(light1, 0.0f) : was[ch];
    }
    return false;
}
// The same for a picture that stands: as it was where lamps that were pulled do not reach, or change less of it than is seen.
template <class B>
RHEA_CALL bool lightNow(B& backend, const Settings& s, const resume::Hit& hit, const V3& smooth, const Own* own, const float* was, float out[3]) {
    const bool reached = !(s.lampSeen > 0) || lampsReach(backend, s, hit.point, lum(was)), near = reached && changedLight(backend, s, hit, smooth, own, was, out);
    if (s.lampSeen > 0 && !(reached && another(s, out, was)))
        for (int ch = 0; ch < 3; ++ch) out[ch] = was[ch];
    return near;
}

// A way still to follow: how much of its light reaches the point, how wide it is where it starts and how it spreads, the
// reflections and the surfaces of glass it may still go through.
struct Inside {
    unsigned of[2] = {0, 0};  // what a way is inside of (overlapAt): a mesh that wears each, counted from one, and in the top four bits how often it went in
};
struct Way {
    V3 from, way;
    float much[3];
    unsigned mask;
    float foot, cone;
    int bounces, panes;
    Inside inside;
};
// Overlapping dielectrics by their priorities, as the path tracer has them (dielectric_core.h; the kit's Dielectric Priority): water that reaches into its glass
// ends where that begins. Whether a hit is among them; then whether there is no surface here (none: the way goes straight on), what it stands in bends
// light by (medium), and what a way through it is inside of (past). Two at the most are kept.
template <class B>
RHEA_IN auto overlapsIn(const B& backend, int) -> decltype(bool(backend.overlapping())) { return backend.overlapping(); }
template <class B>
RHEA_IN bool overlapsIn(const B&, long) { return false; }
template <class B>
RHEA_CALL bool overlapAt(B& backend, const resume::Hit& hit, bool entering, const Inside& now, Inside& past, bool& none, float& medium) {
    constexpr unsigned Mesh = (1u << 28) - 1u;
    unsigned id = 0, ids[2] = {0, 0};
    int priority = 0;
    float ior = 1.0f;
    if (!backend.dielectricOf(hit.geom, id, priority, ior)) return false;
    dielectric::List list = dielectric::empty();
    for (int k = 0; k < 2; ++k) {
        int of = 0;
        float bends = 1.0f;
        if (now.of[k] && backend.dielectricOf((now.of[k] & Mesh) - 1u, ids[k], of, bends)) list.e[k] = dielectric::Entry{ids[k], of, bends, now.of[k] >> 28};
    }
    if (priority <= 0 && dielectric::highest(list) < 0) return false;
    const dielectric::Step step = dielectric::step(list, id, priority, ior, entering);
    none = step.falseHit, medium = step.mediumIor, past = Inside{};
    int at = 0;
    for (int k = 0; k < 4 && at < 2; ++k) {
        const dielectric::Entry& e = step.next.e[k];
        if (!e.count) continue;
        const unsigned mesh = e.id == id ? hit.geom + 1u : (e.id == ids[0] ? now.of[0] : now.of[1]) & Mesh;
        past.of[at++] = mesh | (e.count < 15u ? e.count : 15u) << 28;
    }
    return true;
}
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
//
// A launch lasts as long as its longest point's rays, one after another: with glass left out, the 50,000 points of the coffee
// maker's details took 5 ms in place of 14, for a few in its jar that sent 22 and more. So a point is held to sixteen (Most), those
// that bring the most of its light first, and beyond the view's own hit one that would bring less than a fiftieth is not sent (Least).
// (With ten the plate under that jar, which is seen with fourteen, had none of the light on the glass before it.)
struct Point {
    enum { Room = 8, Most = 16, Fan = 5 };  // the ways waiting at once; the rays followed beside the broad reflection's; those of a broad one behind glass
    static constexpr float Least = 0.02f, Faint = 0.15f;
    Ask ask;
    Lit o;
    Way now, ways[Room];
    int waiting = 0, traced = 0;
    int spreads = 0, spread = 0, open = 0;  // the broad reflection's rays: in all, sent, gone out of the scene
    unsigned rays = 0, matters = 0, shadows = 0;
    bool first = true, broadRay = false;
    unsigned touched = 0;  // Touched, Mirrors, Near
    unsigned last = 0;     // its last leg (Trails), counted from one
    bool lost = false;     // and there was no room for one of them
    float rest[3] = {0, 0, 0}, met[3] = {0, 0, 0};
    V3 back{0, 0, 0}, face{0, 0, 0}, from{0, 0, 0}, at{0, 0, 0};
    float rough = 0, foot = 0;
    const Own* own = nullptr;  // what its own rays told, ahead of it
};
RHEA_IN void begin(Point& p, const Ask& ask, const Own* own = nullptr) {
    p = Point{};
    p.ask = ask, p.own = own;
}
RHEA_IN void push(Point& p, const Way& w, float least = 1e-4f) {
    if (p.waiting < Point::Room && lum(w.much) > least) p.ways[p.waiting++] = w;
}
// A way that its light came along, kept (Leaves). n: how what it met faces, as its light is looked for there; lit: as Leg's.
RHEA_CALL void leave(const Settings& s, Point& p, const surface::Ray& ray, const resume::Hit& hit, const V3& n, float lit) {
    const Trails& t = s.trails;
    const unsigned at = t.legs && !p.lost ? nextOf(t.used) : ~0u;
    if (at >= t.most) {
        p.lost = true;
        return;
    }
    Leg& g = t.legs[at];
    const V3 to = hit.geom == ~0u ? ray.direction : hit.point;
    g.from[0] = ray.origin.x, g.from[1] = ray.origin.y, g.from[2] = ray.origin.z, g.to[0] = to.x, g.to[1] = to.y, g.to[2] = to.z;
    g.n[0] = n.x, g.n[1] = n.y, g.n[2] = n.z, g.geom = hit.geom, g.lit = lit, g.next = p.last, p.last = at + 1;
}
// A way out over the lobe of a broad reflection: with so much of it nearer the mirror's own way (u), turned about that by so many golden angles.
RHEA_CALL bool lobeWay(const V3& back, const V3& face, float rough, float u, float at, V3& way) {
    V3 a, b;
    if (!across(back, a, b)) return false;
    const float wideAt = 2.0f * atanf(rough * rough * sqrtf(u / (1.0f - u))), t = wideAt < 1.5f ? wideAt : 1.5f, f = Golden * at;
    way = plus(scaled(back, cosf(t)), plus(scaled(a, sinf(t) * cosf(f)), scaled(b, sinf(t) * sinf(f))));
    const float under = along(way, face);
    if (under < 0.02f) {  // into the surface: turned back out of it
        way = plus(way, scaled(face, 0.04f - 2.0f * (under < 0 ? under : 0.0f)));
        if (!surface::normalize(way, way)) return false;
    }
    return true;
}
// The broad reflection's next ray (ObjectWarp::spread): over the lobe, one of the sixteen phases.
RHEA_CALL bool spreadWay(const Settings& s, Point& p) {
    const int q = p.spread++, count = p.spreads;
    const bool phased = s.wide > 0;
    const float at = phased ? float(q) * 16.0f + float(p.ask.how & PhaseBits) : float(q);
    const float u = phased ? (at + 0.5f) / (16.0f * float(count)) : count > 1 ? (float(q) + 0.5f) / float(count) : 0.0f;
    V3 way;
    if (!lobeWay(p.back, p.face, p.rough, u, at, way)) return false;
    Way& w = p.now;
    w.from = p.from, w.way = way, w.mask = Mirrored, w.foot = p.foot, w.cone = coneOf(p.rough) / sqrtf(float(count)), w.bounces = 0, w.panes = 0, w.inside = Inside{};
    w.much[0] = w.much[1] = w.much[2] = 1.0f;
    return true;
}
// The point's next ray; false: it has no more.
RHEA_CALL bool nextRay(const Settings& s, Point& p, surface::Ray& ray) {
    for (;;) {
        if (p.waiting > 0 && p.traced < Point::Most) {
            int next = 0;
            for (int k = 1; k < p.waiting; ++k)
                if (lum(p.ways[k].much) > lum(p.ways[next].much)) next = k;
            p.now = p.ways[next], p.ways[next] = p.ways[--p.waiting], p.broadRay = false, ++p.traced;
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
    const V3 c = cameraOf(s, hit.point);
    const float depth = s.store.kind == 2 ? sqrtf(along(c, c)) : -c.z;
    if (!surface::normalize(hit.normal, p.face)) p.face = scaled(ray.direction, -1.0f);
    if (along(p.face, ray.direction) > 0) p.face = scaled(p.face, -1.0f);
    p.foot = s.store.kind == 1 ? s.eye.angle : s.eye.angle * depth, p.from = hit.origin, p.at = hit.point;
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
                          const float* fit, const float* glint, const Inside& past, Point& p) {
    Lit& o = p.o;
    const bool found = look.found != 0;
    const unsigned obj = hit.geom + 1;
    o.flags = found ? Found | Seen : 0u, o.conf = look.conf, o.learned = look.learned;
    if (strandsAt(s, hit.geom)) o.flags |= Guessed;  // (what it fades into is its fit below: no estimate is to be asked for)
    if (guessed) o.fit[0] = fit[0], o.fit[1] = fit[1], o.fit[2] = fit[2], o.flags |= Guessed;
    else if (!facingAt(s, obj, p.face, o.fit))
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
        if (const Facing* f = m.under ? facingOf(s, obj | SeenAs) : nullptr; f && f->kept && (seenAt(s, hit.point, p.face, ray.direction, p.foot, obj | SeenAs, e) || facingAt(s, obj | SeenAs, p.face, e)))
            for (int ch = 0; ch < 3; ++ch) p.rest[ch] += here * e[ch];
        o.flags |= Seen, o.conf = 1.0f;
    }
    Way w;
    w.foot = p.foot, w.bounces = s.bounces;
    if (here < 1.0f) {  // partly there: what lies straight behind it shows through
        w.from = hit.below, w.way = ray.direction, w.mask = ray.mask, w.cone = 0.002f, w.panes = s.panes, w.inside = past;
        w.much[0] = w.much[1] = w.much[2] = 1.0f - here;
        push(p, w);
    }
    if (s.panes > 0 && lum(m.through) > 0.004f && some(m.on)) {
        w.from = hit.below, w.way = m.on, w.mask = Through, w.cone = atLeast(coneOf(m.throughRough), 0.005f), w.panes = s.panes - 1, w.inside = past;
        for (int ch = 0; ch < 3; ++ch) w.much[ch] = share * m.through[ch];
        push(p, w);
    }
    if (some(m.back)) {
        if (lum(m.mirror[0].k) > 0.004f) {
            w.from = hit.origin, w.way = m.back, w.mask = Mirrored, w.cone = atLeast(coneOf(m.mirror[0].rough), 0.01f), w.panes = s.panes, w.inside = Inside{};
            for (int ch = 0; ch < 3; ++ch) w.much[ch] = share * m.mirror[0].k[ch];
            push(p, w);
        }
        if (lum(m.mirror[1].k) > 0.004f && !beside)
            p.spreads = clampTo(s.spread * clampTo(int((p.ask.how >> MoreShift) & MoreBits), 1, 4), 1, 64), p.back = m.back, p.rough = m.mirror[1].rough;
    }
}
// What a ray sent on met: its surface's own light and what it glows with into the point, and the ways it goes on.
template <class B>
RHEA_CALL void nextParts(B& backend, const Settings& s, const resume::Hit& hit, const Matter& m, const float* light, bool lit, float wide, const Inside& past, Point& p) {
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
    } else if (const Facing* f = m.under ? facingOf(s, obj | SeenAs) : nullptr; f && f->kept && (seenAt(s, hit.point, hit.normal, w.way, wide, obj | SeenAs, e) || facingAt(s, obj | SeenAs, hit.normal, e)))
        put(out, e, much);
    Way to;
    to.mask = w.mask, to.foot = wide, to.inside = past;
    if (partly) {
        to.from = hit.below, to.way = w.way, to.cone = w.cone, to.bounces = w.bounces, to.panes = w.panes - 1;
        for (int ch = 0; ch < 3; ++ch) to.much[ch] = w.much[ch] * (1.0f - here);
        push(p, to, Point::Least);
    }
    if (w.panes > 0 && lum(m.through) > 0.01f && some(m.on)) {
        to.from = hit.below, to.way = m.on, to.cone = w.cone + coneOf(m.throughRough), to.bounces = w.bounces, to.panes = w.panes - 1;
        for (int ch = 0; ch < 3; ++ch) to.much[ch] = much[ch] * m.through[ch];
        push(p, to, Point::Least);
    }
    // (A paint or a metal is its reflections alone: a ray for them however faint. The scuttle behind the windscreen had the
    // open sky where the finished picture has the mirror hanging over it.)
    const float least = m.diffused || partly || lum(m.through) > 0.01f ? 0.1f : 0.01f;
    to.inside = w.inside;
    for (int q = 0; q < 2; ++q) {
        const Mirror& k = m.mirror[q];
        const float share = lum(k.k);
        if (!(share > 0.01f)) continue;
        to.cone = w.cone + coneOf(k.rough), to.from = hit.origin, to.way = m.back;
        const bool inside = w.panes < s.panes && share > 0.5f && w.panes > 0;  // (a ray that cannot leave glass goes on inside it)
        if (inside || (w.bounces > 0 && share > least)) {
            to.bounces = inside ? w.bounces : w.bounces - 1, to.panes = inside ? w.panes - 1 : w.panes;
            for (int ch = 0; ch < 3; ++ch) to.much[ch] = much[ch] * k.k[ch];
            if (q == 1 && !inside && w.mask == Through && brings(to.much) > 0.05f && p.waiting + Point::Fan <= Point::Room) {
                // A broad one of what is seen through glass: by five ways over it, the same for each pixel. By one alone, whatever stood in that was all of
                // the reflection: a steering wheel took the blue out of the flaked paint of the dashboard behind a windscreen.
                for (int ch = 0; ch < 3; ++ch) to.much[ch] *= 1.0f / Point::Fan;
                to.cone *= 1.0f / sqrtf(float(Point::Fan));
                for (int n = 0; n < Point::Fan; ++n)
                    if (lobeWay(m.back, hit.normal, k.rough, (float(n) + 0.5f) / Point::Fan, float(n), to.way)) push(p, to, Point::Least / Point::Fan);
            } else
                push(p, to, Point::Least);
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
        // (A way that comes by where something is that moved, or was. One that brings a hundredth of what is seen does not count.)
        if (s.boundsAll && (p.broadRay || lum(p.now.much) > 0.01f || brings(p.now.much) > 0.03f) && comesBy(s, 0, s.boundsAll, p.now.from, p.now.way, 0.0f, hit.geom == ~0u ? Far : hit.t))
            p.touched |= p.broadRay ? Touched : Touched | Mirrors, p.o.flags &= ~Stood;
        if (s.lampSeen > 0 && !p.broadRay && (lum(p.now.much) > 0.01f || brings(p.now.much) > 0.03f) && p.now.cone <= coneOf(s.glint) &&
            lampsAlong(backend, s, p.now.from, p.now.way, hit.geom == ~0u ? Far : hit.t))
            p.touched |= Touched | Mirrors, p.o.flags &= ~Stood;
        float* out = p.broadRay ? p.met : p.rest;
        if (s.lamps && p.now.cone <= coneOf(s.glint) && lightsOn(backend, s, p.now.from, p.now.way, false, 0.0f, hit.geom == ~0u ? Far : hit.t, light)) put(out, light, p.now.much);
        if (hit.geom == ~0u) {
            if (p.broadRay) ++p.open;
            else if (skyAlong(backend, s, p.now.from, p.now.way, p.now.cone, light)) put(out, light, p.now.much);
        }
    }
    if (hit.geom == ~0u) {
        if (p.ask.how & Leaves) leave(s, p, ray, hit, V3{0, 0, 0}, 0.0f);
        return;
    }
    if (!first && !p.broadRay && lum(p.now.much) > 0.05f && !standsHere(backend, s, hit)) p.touched |= Moving;
    const unsigned obj = hit.geom + 1;
    rheastore::Look look;
    if (first) {
        placeOf(s, ray, hit, p, lifted);
        wide = p.foot;
        // (What moved itself, whatever it is made of: one that only glows has no light of its own to tell by, and would stay where it has been.)
        if (!standsHere(backend, s, hit)) p.touched |= Touched;
    } else
        wide = p.now.foot + p.now.cone * hit.t;
    const bool only = first && (p.ask.how & GuessOnly);
    Matter m;
    shade::State st;
    bool known = false, guess = only, beside = false;
    // (Its light stands there but for what lamps changed, Settings::stood: that light, and its own rays' word of the change.)
    bool stands = false;
    float was[3] = {0, 0, 0};
    const Own* changes = nullptr;
    bool glinted = false;
    Glinting glints;
    const int more = clampTo(int((p.ask.how >> MoreShift) & MoreBits), 1, 4);
    float glint[3] = {0, 0, 0}, medium = 1.0f;
    Inside past;
    if (!only && overlapsIn(backend, 0)) {
        st = sh::State{};
        const Inside now = first ? Inside{} : p.now.inside;
        bool none = false;
        if (!backend.surfaceState(hit, ray, st) || !overlapAt(backend, hit, st.entering, now, past, none, medium)) past = now, medium = 1.0f;
        else if (none && !first && !p.broadRay) {
            if (p.ask.how & Leaves) leave(s, p, ray, hit, V3{0, 0, 0}, 0.0f);
            Way w = p.now;
            w.from = hit.below, w.way = ray.direction, w.foot = wide, w.inside = past;
            return push(p, w, 0.0f);
        }
    }
    if (!only) {
        // By its mesh's mean colours: what a broad reflection gathers, and what brings little of the point's light (Faint: what paint, or a
        // pane, shows of the paving). To read a material with maps is the most a ray can cost, and a launch waits for each that does: of the
        // 24 ms of the car's details 17 were for them, nearly all of it in reflections, where every ray meets another one.
        const bool plain = !first && (p.broadRay ? p.rough >= s.plainFrom : lum(p.now.much) < Point::Faint);
        if (medium != 1.0f || (!angled(backend, s, ray, hit, first, m, st) && (!plain || !plainOf(s, hit, ray.direction, m)))) {
            materialOf(backend, ray, hit, m, st, first && !flakedAt(s, obj), medium), ++p.matters;
            if (plain) plainLearn(s, hit.geom, m);
        }
        if (!m.undone) wornLearn(s, hit.geom, m);
        if (first) {
            if (m.undone) {
                p.o.flags = Undone;
                return;
            }
            // (What asked for its light ahead because the store has none there needs no second look, the longest there is.)
            if (!p.own || !(p.own->asked & HereAsked) || (p.ask.how & WantGuess)) storeAt(s, s.store, ray.direction, hit.point, hit.normal, hit.geom, look);
            known = look.found != 0;
            if (!known && s.stood.slots && m.diffused) {
                if (p.own && (p.own->asked & (ChangeAsked | OnceAsked)) == ChangeAsked) {
                    changes = p.own, stands = true, look.conf = p.own->conf, look.learned = p.own->learned;
                    for (int ch = 0; ch < 3; ++ch) was[ch] = p.own->was[ch];
                } else if (standsHere(backend, s, hit)) {
                    storeAt(s, s.stood, ray.direction, hit.point, hit.normal, hit.geom, look);
                    stands = look.found != 0;
                    for (int ch = 0; ch < 3; ++ch) was[ch] = look.rgb[ch];
                }
            }
            guess = ((!known && !stands) || (p.ask.how & WantGuess)) && m.diffused && s.guessRays > 0 && s.first && !strandsAt(s, hit.geom);
            if (stands) {
                if (lightNow(backend, s, hit, st.N, changes, was, light)) p.touched |= Near;
                for (int ch = 0; ch < 3; ++ch) look.rgb[ch] = light[ch];
                look.found = 1, known = true;
                if (another(s, light, was)) p.touched |= Touched;
            }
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
            if (!known && s.stood.slots && standsHere(backend, s, hit) && (stands = cellsOf(s.stood, hit.point, hit.normal, p.now.way, wide, obj, was, &told)))
                p.touched |= lightNow(backend, s, hit, st.N, nullptr, was, light) ? Near : 0u, known = true;
            if (stands && another(s, light, was)) p.touched |= Touched;
            guess = (!known || told < 0.999f) && s.guessRays > 0 && !strandsAt(s, hit.geom);
        }
    }
    if (p.ask.how & Leaves) {
        const float much = !(m.diffused || glints.on) ? 0.0f : atLeast(known ? lum(first ? look.rgb : light) : 0.0f, 1e-20f);
        leave(s, p, ray, hit, !some(st.N) ? hit.normal : along(st.N, hit.normal) < 0 ? scaled(st.N, -1.0f) : st.N, glints.on ? -much : much);
    }
    // (Asked for ahead, by rays alone: the light of such a place is there to be read. In a view that stands the estimate there was, and what moved changes
    // of it: made anew at each step it is another each time, and came out as a change: the seats behind the windscreen shimmered, a wall behind glass had
    // blocks of light on it.)
    float ahead[3], before[3];
    bool once = false;
    if (guess && holds(s) && s.once && standsHere(backend, s, hit)) {
        const Own* by = first && p.own && (p.own->asked & OnceAsked) ? p.own : nullptr;
        if (by)
            for (int ch = 0; ch < 3; ++ch) before[ch] = by->was[ch];
        once = by || estimated(backend, s, hit, st.N, nullptr, !first, OnceKind, before);
        if (once) {
            if (lightNow(backend, s, hit, st.N, by, before, ahead)) p.touched |= Near;
            if (another(s, ahead, before)) p.touched |= Touched;
        }
    }
    if (s.boundsAll && guess && !once && !only && !(p.touched & Touched) && mayTouch(backend, s, hit)) p.touched |= Touched;
    if (s.lampSeen > 0 && guess && !once && !only && lampsReach(backend, s, hit.point, 0.0f)) p.touched |= Touched;
    bool glinting = glints.on && s.lampSeen > 0;
    Patches at;
    Guessing g;
    const bool asked = once || (guess && s.tolds && estimated(backend, s, hit, st.N, first ? p.own : nullptr, !first, 0, ahead));
    const bool work = guess && !asked && guessBegin(s, hit, ray.direction, first ? p.foot : p.now.foot, wide, first, at, g);
    // Every shadow ray of the point: its lamps' glints, then the light of a place the store does not know.
    Shadow j;
    while ((glints.on && (nextGlint(backend, s, st, hit, p.ask.how & PhaseBits, more, beside, glints, j) || (glints.on = false))) || (g.on && nextGuess(backend, s, hit, g, j))) {
        const bool open = backend.visible(hit.origin, j.to, j.near, j.far);
        ++p.shadows;
        if (s.boundsAll && glints.on && !glinted && comesBy(s, 0, s.boundsAll, hit.origin, j.to, j.near, j.far)) glinted = true;
        if (!glints.on) guessTake(s, g, j, open);
        else if (open)
            for (int ch = 0; ch < 3; ++ch) {
                if (!j.wide) glint[ch] += j.light[ch];
                else if (!beside && p.o.tint[ch] > 0) p.o.wide[ch] += j.light[ch] / p.o.tint[ch];
            }
    }
    // (The lamps that were pulled, in its broad reflections, or as they were in them.)
    if (glinting) glinted = lampsGlint(backend, s, st, !first || !known ? 0.0f : 0.01f * (0.2126f * look.rgb[0] * m.diffuse[0] + 0.7152f * look.rgb[1] * m.diffuse[1] + 0.0722f * look.rgb[2] * m.diffuse[2]));
    if (glinted) p.touched |= Touched;
    if (guess) {
        float own[3], fit[3];
        if (work) guessDone(s, g, own);
        if (asked) fit[0] = ahead[0], fit[1] = ahead[1], fit[2] = ahead[2];
        else guessEnd(s, at, g, work ? own : nullptr, fit);
        const float keep = !first && known ? told : 0.0f;
        for (int ch = 0; ch < 3; ++ch) light[ch] = fit[ch] + keep * (light[ch] - fit[ch]);
        known = true;
    }
    if (only) p.o.fit[0] = light[0], p.o.fit[1] = light[1], p.o.fit[2] = light[2], p.o.flags = Guessed;
    else if (first) {
        firstParts(s, ray, hit, m, look, beside, guess, light, glint, past, p);
        // (Not where nothing changed: a pixel beside it takes no ray of its own to see.)
        if (stands && (s.freshLamps + s.goneLamps || (changes && (changes->asked & MovedAsked)))) p.o.flags |= Kept;
        if (holds(s) && !glinted && (stands ? !guess : once)) {
            p.o.flags |= Stood;
            for (int ch = 0; ch < 3; ++ch) (stands ? p.o.fit : p.o.lit)[ch] = stands ? was[ch] : before[ch];
        }
    }
    else nextParts(backend, s, hit, m, light, known, wide, past, p);
}
// Its parts put together. at: its place in the call.
template <class B>
RHEA_CALL void finish(B& backend, const Settings& s, Point& p, unsigned at = 0) {
    Lit& o = p.o;
    if ((p.ask.how & Leaves) && s.trails.last) trailOf(s.trails, p.ask, at) = p.lost ? 0u : p.last;
    if (p.spreads > 0) {
        float sky[3] = {0, 0, 0};
        if (p.open) skyAlong(backend, s, p.at, p.back, coneOf(p.rough), sky);
        for (int ch = 0; ch < 3; ++ch) o.wide[ch] += (p.met[ch] + float(p.open) * sky[ch]) / float(p.spreads);
    }
    for (int ch = 0; ch < 3; ++ch) {
        o.add[ch] = finite(p.rest[ch]) ? atLeast(p.rest[ch], 0.0f) : 0.0f;
        o.wide[ch] = finite(o.wide[ch]) ? atLeast(o.wide[ch], 0.0f) : 0.0f;
    }
    if (!p.touched) o.flags &= ~Stood;
    o.flags |= p.touched | (p.rays < RaysBits ? p.rays : RaysBits) << RaysShift | (p.matters < MatterBits ? p.matters : MatterBits) << MatterShift | (p.shadows < 255u ? p.shadows : 255u) << ShadowShift;
}
template <class B>
RHEA_IN void shadePoint(B& backend, const Settings& s, const surface::Ray& camera, const Ask& ask, Lit& o, const Own* own = nullptr, unsigned at = 0) {
    Point p;
    begin(p, ask, own);
    surface::Ray ray = camera;
    do {
        const resume::Hit hit = backend.trace(ray);
        take(backend, s, p, ray, hit);
    } while (nextRay(s, p, ray));
    finish(backend, s, p, at);
    o = p.o;
}

}  // namespace xpu2::interactive::rhealight
