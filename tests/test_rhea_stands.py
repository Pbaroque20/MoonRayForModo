# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The light that stands while things in the view are pulled (xpu2/interactive/rhea_light_core.h spotMoved, farMoved, movedLight; rhea/DESIGN.md 73):
a floor whose light the store knows, and a plate over it that moves. What the plate changes is told by rays through both scenes, and nowhere else is
anything asked for. The program's own arithmetic, run on the processor."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SHADOWS = (ROOT / 'tests/test_rhea_shadows.py').read_text(encoding='utf-8')
CHECK = r'''
@HEAD@
// The floor, and the plate as it is and as it was.
struct Plate { float x = 0, z = 0, top = 1, half = 0.5f; };
struct Room {
    std::vector<lights::Light> all;
    Plate is, was;
    mutable size_t rays = 0;
    const lights::Light& light(unsigned i) const { return all[i]; }
    unsigned lightSet(unsigned) const { return 0; }
    bool inSet(unsigned, unsigned) const { return true; }
    bool surfaceState(const resume::Hit&, const surface::Ray&, shade::State&) const { return false; }
    resume::Hit in(const surface::Ray& r, const Plate& plate) const {
        ++rays;
        resume::Hit h;
        float best = 1e30f;
        for (int k = 0; k < 2; ++k) {
            const float y = k ? plate.top : 0.0f, t = (y - r.origin.y) / r.direction.y;
            if (!(t > 1e-4f) || !(t < best)) continue;
            const V3 p{r.origin.x + t * r.direction.x, y, r.origin.z + t * r.direction.z};
            if (k ? std::fabs(p.x - plate.x) > plate.half || std::fabs(p.z - plate.z) > plate.half : std::fabs(p.x) > 50 || std::fabs(p.z) > 50) continue;
            best = t, h.geom = unsigned(k), h.t = t, h.point = p, h.normal = V3{0, r.direction.y < 0 ? 1.0f : -1.0f, 0}, h.origin = V3{p.x, p.y + h.normal.y * 1e-4f, p.z};
        }
        return h;
    }
    bool open(const V3& o, const V3& d, float far, const Plate& plate) const {
        surface::Ray r{};
        r.origin = o, r.direction = d;
        const resume::Hit h = in(r, plate);
        return h.geom == ~0u || h.t >= far;
    }
    resume::Hit trace(const surface::Ray& r) const { return in(r, is); }
    resume::Hit traceIn(const surface::Ray& r, bool once) const { return in(r, once ? was : is); }
    bool visible(const V3& o, const V3& d, float, float far) const { return open(o, d, far, is); }
    bool openIn(const V3& o, const V3& d, float, float far, bool once) const { return open(o, d, far, once ? was : is); }
    bool stayed(const resume::Hit&) const { return false; }
};
namespace xpu2::interactive::rhealight {
template <>
struct Remembers<Room> {
    static constexpr bool is = true;
};
}  // namespace xpu2::interactive::rhealight
static rl::Bounds boxOf(const Plate& p) { return {{p.x - p.half - 1e-4f, p.top - 1e-4f, p.z - p.half - 1e-4f}, {p.x + p.half + 1e-4f, p.top + 1e-4f, p.z + p.half + 1e-4f}}; }
// How much of a plain sky a plate hides from a place on the floor.
static double hides(const V3& p, const Plate& plate) {
    double sum = 0;
    const int Side = 40;
    for (int i = 0; i < Side; ++i)
        for (int k = 0; k < Side; ++k) {
            const double x = plate.x + plate.half * (2 * (i + 0.5) / Side - 1) - p.x, z = plate.z + plate.half * (2 * (k + 0.5) / Side - 1) - p.z, d2 = x * x + z * z + double(plate.top) * plate.top;
            sum += double(plate.top) * plate.top / (d2 * d2) * 4 * plate.half * plate.half / (Side * Side) / 3.14159265358979;
        }
    return sum;
}
// The boxes: no way that comes by one is missed, and nothing that could stand before a lamp is.
static void boxes() {
    int wrong = 0, met = 0, missed = 0, told = 0, all = 0;
    for (int t = 0; t < 4000; ++t) {
        rl::Bounds b[3];
        for (rl::Bounds& o : b)
            for (int i = 0; i < 3; ++i) o.lo[i] = U(-4, 4), o.hi[i] = o.lo[i] + U(0.05f, 2);
        if (t % 7 == 0) b[1].lo[0] = 1, b[1].hi[0] = -1;  // (nothing in it)
        rl::Settings s{};
        s.bounds = b, s.boundsNow = 1, s.boundsAll = 3;
        const V3 p{U(-6, 6), U(-6, 6), U(-6, 6)};
        V3 d = way();
        if (t % 5 == 0) d = V3{0, t % 2 ? 1.0f : -1.0f, 0};
        else if (t % 2) {  // (toward some place in one of them)
            const rl::Bounds& o = b[t % 3];
            const V3 to{U(o.lo[0], o.hi[0]) - p.x, U(o.lo[1], o.hi[1]) - p.y, U(o.lo[2], o.hi[2]) - p.z};
            const float l = std::sqrt(dot3(to, to));
            d = V3{to.x / l, to.y / l, to.z / l};
        }
        const float far = t % 3 ? 1e30f : U(0.5f, 8);
        for (unsigned from = 0, to = 1; to <= 3; from = to, to = 3) {
            bool is = false;
            for (unsigned k = from; k < to; ++k) {
                if (b[k].lo[0] > b[k].hi[0]) continue;
                double in = 0, out = far;
                bool by = true;
                for (int i = 0; i < 3; ++i) {
                    const double o = (&p.x)[i], w = (&d.x)[i];
                    if (w == 0) { by = by && o >= b[k].lo[i] && o <= b[k].hi[i]; continue; }
                    const double q = (b[k].lo[i] - o) / w, r = (b[k].hi[i] - o) / w;
                    in = std::max(in, std::min(q, r)), out = std::min(out, std::max(q, r));
                }
                is = is || (by && in <= out * (1 - 1e-6));
            }
            met += is, wrong += is && !rl::comesBy(s, from, to, p, d, 0, far);
            if (to == 3) break;
        }
        // A lamp of some size: a way to any place on it that comes by a box.
        lights::Light L = lamp(t % 2 ? unsigned(lights::Sphere) : unsigned(lights::Rect));
        const V3 n = way();
        bool crossed = false;
        for (int k = 0; k < 60; ++k) {
            const float r[3] = {U(), U(), U()};
            V3 wi;
            lights::Hit h{};
            if (!lights::sample(L, p, &n, r, wi, h)) continue;
            crossed = crossed || rl::comesBy(s, 0, 3, p, wi, 0, h.distance * 0.9999f);
        }
        const bool may = rl::mayStandBefore(s, L, p);
        ++all, told += may, missed += crossed && !may;
    }
    std::printf("boxes met %d wrong %d lamps %d told %d missed %d\n", met, wrong, all, told, missed);
}
// The light from about a place that the plate takes and gives back, against the sum over it.
static void about() {
    Room b;
    b.is = Plate{0.5f, 0.2f, 1, 0.5f}, b.was = Plate{-0.9f, 0, 0.7f, 0.6f};
    std::vector<float> sky(4 * 4 * 3, 1.0f);
    const unsigned char moved[2] = {0, 1};
    const rl::Bounds box[2] = {boxOf(b.is), boxOf(b.was)};
    rl::Settings s{};
    s.bare.rgb = sky.data(), s.bare.w = s.bare.h = 4, s.bounds = box, s.boundsNow = 1, s.boundsAll = 2, s.moved = moved, s.plains = 2, s.diffuses = 4, s.eye.angle = 1e-3f, s.store.kind = 1;
    double off = 0, most = 0, noise = 0;
    int count = 0;
    for (float x = -3; x <= 3; x += 0.5f)
        for (float z = -2; z <= 2; z += 1.0f) {
            const V3 at{x, 0, z}, up{0, 1, 0};
            rl::Spot p;
            p.here.at = at, p.here.from = V3{x, 1e-4f, z}, p.here.n = p.face = up;
            rl::across(up, p.a, p.b);
            p.seed = unsigned(count) * 977u, p.farRays = 4;
            const int Turns = 3000;
            for (int t = 0; t < Turns; ++t) p.turn = unsigned(t), p.farSent = 0, rl::farMoved(b, s, p);
            const double want = hides(at, b.was) - hides(at, b.is), got = p.far[1] / p.farMuch, each = std::sqrt(std::max(0.0, double(p.farSquare / p.farMuch) - got * got));
            off += std::fabs(got - want), most = std::max(most, std::fabs(got - want)), noise += each, ++count;
            const double could = hides(at, b.was) + hides(at, b.is);
            if (rl::mayChange(s, at, up, nullptr) < could * 0.999) std::printf("TOO LITTLE at %.1f %.1f: %.4f for %.4f\n", x, z, rl::mayChange(s, at, up, nullptr), could);
        }
    std::printf("about %d off %.5f most %.5f each %.4f\n", count, off / count, most, noise / count);
}
// The whole of it: the store's light on the floor with the plate where it was, and what a few rays a point make of it where the plate is now. Not known: of a
// floor the store has nothing of, its light is estimated, once, as the view is drawn before the plate moves (Settings::once).
static void stands(bool known) {
    at.seed(73);
    Room b;
    lights::Light sun{}, one{}, far{};
    const float l = std::sqrt(0.3f * 0.3f + 1 + 0.2f * 0.2f);
    for (lights::Light* L : {&sun, &one, &far}) L->fallback = V3{1, 1, 1}, L->visibilityMask = ~0u, L->spread = 1, L->sidedness = lights::Regular;
    sun.type = lights::Distant, sun.radiance = V3{100, 100, 100}, sun.direction = V3{-0.3f / l, -1 / l, -0.2f / l}, frame(sun, 1), sunLike(sun, 0.05f);
    one.type = far.type = lights::Sphere, one.direction = far.direction = V3{0, 0, 1};
    one.radiance = V3{60, 60, 60}, one.position = V3{1.5f, 2.5f, 0}, frame(one, 0.3f), ball(one, 0.3f);
    far.radiance = V3{400, 400, 400}, far.position = V3{0, 0.5f, 30}, frame(far, 0.5f), ball(far, 0.5f);  // (no plate comes before this one)
    b.all = {sun, one, far};
    b.is = b.was = Plate{-0.6f, 0, 1, 0.4f};
    const int W = 72;
    const float eye = 8, wide = 6.0f / W;
    std::vector<float> sky(4 * 4 * 3, 0.5f);
    const auto light = [&](const V3& p, int many, const Plate& plate) {
        double sum = 0.5 * (1 - hides(p, plate));
        const V3 n{0, 1, 0}, from{p.x, 1e-4f, p.z};
        for (const lights::Light& L : b.all)
            for (int k = 0; k < many; ++k) {
                const float r[3] = {(k + U()) / many, U(), U()};
                V3 wi;
                lights::Hit h{};
                float pdf = 0;
                if (!lights::sample(L, p, &n, r, wi, h)) continue;
                const V3 li = lights::eval(L, p, wi, h, pdf);
                if (pdf > 0 && dot3(n, wi) > 0 && b.open(from, wi, h.distance * 0.999f, plate)) sum += dot3(n, wi) * li.x / (3.14159265 * pdf) / many;
            }
        return sum;
    };
    rl::Settings s{};
    s.lamps = 3, s.lights = 3, s.guessRays = 24, s.first = 1, s.diffuses = 4, s.plains = 2;
    s.bare.rgb = sky.data(), s.bare.w = s.bare.h = 4;
    s.store.kind = 0, s.store.angle = wide / eye, s.store.scale = 1, s.store.levels = 4;
    const double m[4][4] = {{1, 0, 0, 0}, {0, 0, 1, 0}, {0, -1, 0, 0}, {0, 0, -eye, 1}};
    std::memcpy(s.store.toCamera, m, sizeof m);
    rl::lookFrom(s);
    std::vector<rheastore::Entry> cells(1u << 16);
    const int level = rheastore::levelOf(wide * 1.0);
    const double size = std::ldexp(1.0, level), up[3] = {0, 1, 0};
    unsigned char bins[2];
    rheastore::binsOf(up, bins);
    for (int z = int(-3.6 / size); z < int(3.6 / size); ++z)
        for (int x = int(-3.6 / size); x < int(3.6 / size); ++x) {
            const float v = float(light(V3{float((x + 0.5) * size), 0, float((z + 0.5) * size)}, 48, b.was));
            for (int y = -1; y < 1; ++y) {
                unsigned long long i = rheastore::hashOf(x, y, z, level, bins[0], 0) & (cells.size() - 1);
                while (cells[i].full) i = (i + 1) & (cells.size() - 1);
                rheastore::Entry& e = cells[i];
                e.x = x, e.y = y, e.z = z, e.level = short(level), e.bin = bins[0], e.full = 1;
                for (int ch = 0; ch < 3; ++ch) e.v[ch] = v;
                e.v[rheastore::VW] = 1;
            }
        }
    if (known) s.stood = s.store, s.stood.slots = cells.data(), s.stood.mask = cells.size() - 1;
    std::vector<rl::Told> told(1u << 17), before, once;
    std::vector<float> first(W * W, -1.0f);
    unsigned used = 0;
    s.told = told.data(), s.tolds = unsigned(told.size()), s.toldUsed = &used, s.lampRays = 4, s.farRays = 4, s.grain = 1;
    std::vector<rl::Own> own(W * W);
    auto camera = [&](int x, int y) {
        const V3 to{(x + 0.5f - W / 2) * wide, 0, (y + 0.5f - W / 2) * wide};
        const float d = std::sqrt(to.x * to.x + eye * eye + to.z * to.z);
        surface::Ray r{};
        r.origin = V3{0, eye, 0}, r.direction = V3{to.x / d, -eye / d, to.z / d}, r.farT = 1e30f, r.mask = 1;
        return r;
    };
    const unsigned char moved[2] = {0, 1};
    rl::Bounds box[2];
    const auto step = [&](const char* name, float x, bool any) {
        b.is.x = x, box[0] = boxOf(b.is), box[1] = boxOf(b.was);
        s.bounds = box, s.moved = moved, s.boundsNow = any ? 1 : 0, s.boundsAll = any ? 2 : 0;
        before = told, s.before = known ? before.data() : nullptr, s.keep = 0.5f;
        if (!known && any && !s.once) once = told, s.once = once.data();
        std::fill(told.begin(), told.end(), rl::Told{}), used = 0, ++s.turn;
        b.rays = 0;
        for (int k = 0; k < W * W; ++k) rl::ownOf(b, s, camera(k % W, k / W), rl::Ask{k % W + 0.5f, k / W + 0.5f, 0u}, own[k]);
        const double rays = double(b.rays) / (W * W);
        double err = 0, is = 0, got = 0, stale = 0;
        int count = 0, still = 0, wrong = 0, other = 0, untold = 0;
        for (int y = 1; y < W; y += 3)
            for (int x1 = 1; x1 < W; x1 += 3) {
                const resume::Hit hit = b.trace(camera(x1, y));
                if (hit.geom != 0) continue;
                const rl::Own& o = own[size_t(y) * W + x1];
                float out[3], was[3] = {o.was[0], o.was[1], o.was[2]};
                const double now = light(hit.point, 160, b.is), then = light(hit.point, 160, b.was);
                if (known) rl::changedLight(b, s, hit, hit.normal, &o, was, out);
                else {  // (as a point takes it: the estimate there was, by its own asking or by the table, and what is another of it)
                    const rl::Own* by = any && (o.asked & rl::OnceAsked) ? &o : nullptr;
                    if (!by && !rl::estimated(b, s, hit, hit.normal, any ? nullptr : &o, false, any ? rl::OnceKind : 0, was)) { ++untold; continue; }
                    if (any) rl::movedLight(b, s, hit, hit.normal, by, was, out);
                    else std::copy(was, was + 3, out);
                    float& kept = first[size_t(y) * W + x1];
                    other += any && kept >= 0 && kept != was[1];
                    if (any) kept = was[1];
                }
                // (An estimate by a few rays is off by itself: what has changed of it is what counts.)
                const double want = known ? now : was[1] + now - then, had = known ? double(was[1]) : want - (now - then);
                ++count, is += now, got += known ? out[1] : out[1] - was[1] + then, err += (out[1] - want) * (out[1] - want), stale += (had - want) * (had - want);
                if (out[0] == was[0] && out[1] == was[1]) ++still, wrong += std::fabs(now - then) > 0.06 * then;
            }
        if (!known) std::printf("guess_%s_other %d guess_%s_untold %d guess_", name, other, name, untold);
        const char* of = known ? "" : "guess_";
        std::printf("%s_points %d %s%s_light %.4f %s%s_off %.4f %s%s_stale %.4f %s%s_still %.3f %s%s_wrong %d %s%s_rays %.2f\n", name, count, of, name, got / is, of, name,
                    std::sqrt(err * count) / is, of, name, std::sqrt(stale * count) / is, of, name, double(still) / count, of, name, wrong, of, name, rays);
    };
    step("none", -0.6f, false), step("same", -0.6f, true), step("near", -0.4f, true), step("on", 0.0f, true), step("held", 0.0f, true), step("far", 1.4f, true), step("back", -0.6f, true), step("home", -0.6f, true);
}
// The ways a view's points are lit along, kept before anything moves (Trails): the floor as an eye over it sees it, and as a mirror beside that shows it. A
// point that stays sees the same place by both, the lamps' every ray there comes as it came, and the sky over it is as open.
static void trails() {
    at.seed(91);
    Room b;
    lights::Light sun{}, one{};
    for (lights::Light* L : {&sun, &one}) L->fallback = V3{1, 1, 1}, L->visibilityMask = ~0u, L->spread = 1, L->sidedness = lights::Regular;
    const float l = std::sqrt(0.3f * 0.3f + 1 + 0.2f * 0.2f);
    sun.type = lights::Distant, sun.radiance = V3{100, 100, 100}, sun.direction = V3{-0.3f / l, -1 / l, -0.2f / l}, frame(sun, 1), sunLike(sun, 0.05f);
    one.type = lights::Sphere, one.direction = V3{0, 0, 1}, one.radiance = V3{60, 60, 60}, one.position = V3{2.5f, 2.5f, 1}, frame(one, 0.2f), ball(one, 0.2f);
    b.all = {sun, one};
    b.was = Plate{-0.6f, 0, 0.3f, 0.06f};
    const unsigned char moved[2] = {0, 1};
    rl::Settings s{};
    s.lamps = s.lights = 2, s.plains = 2, s.moved = moved, s.diffuses = 4;
    const int W = 64;
    std::vector<unsigned> last(2 * W * W);
    std::vector<rl::Leg> legs(size_t(W) * W * 4);
    unsigned used = 0;
    s.trails = {last.data(), legs.data(), &used, unsigned(legs.size()), unsigned(W), unsigned(W * W)};
    const auto ray = [&](int k, int which) {  // the eye's, and what a mirror shows of the floor somewhere else
        const V3 from = which ? V3{2, 1.5f, -2} : V3{0, 8, 0}, to{(k % W + 0.5f - W / 2) * 6.0f / W * (which ? 0.7f : 1), 0, (k / W + 0.5f - W / 2) * 6.0f / W};
        const V3 d{to.x - from.x, to.y - from.y, to.z - from.z};
        const float far = std::sqrt(dot3(d, d));
        surface::Ray r{};
        r.origin = from, r.direction = k % 11 == 5 && which ? V3{0, 1, 0} : V3{d.x / far, d.y / far, d.z / far}, r.farT = 1e30f, r.mask = 1;  // (some of them out into the sky)
        return r;
    };
    b.is = b.was;
    for (int k = 0; k < W * W; ++k) {
        rl::Point p;
        p.ask = rl::Ask{k % W + 0.5f, k / W + 0.5f, rl::Leaves | (k & 1 ? rl::OfGrid : 0u)};
        for (int which = 0; which < 2; ++which) {
            const surface::Ray r = ray(k, which);
            const resume::Hit hit = b.trace(r);
            rl::leave(s, p, r, hit, hit.normal, hit.geom != ~0u ? 1.0f : 0.0f);
        }
        rl::trailOf(s.trails, p.ask, unsigned(k)) = p.last;
    }
    rl::Bounds box[2];
    int stay = 0, all = 0, astray = 0;
    for (const float x : {-0.6f, -0.5f, 0.0f, 0.9f, 2.2f}) {
        b.is.x = x, box[0] = boxOf(b.is), box[1] = boxOf(b.was), s.bounds = box, s.boundsNow = 1, s.boundsAll = 2;
        for (int k = 0; k < W * W; ++k) {
            ++all;
            if (!rl::stays(b, s, rl::Ask{k % W + 0.5f, k / W + 0.5f, rl::MayStay | (k & 1 ? rl::OfGrid : 0u)}, unsigned(k))) continue;
            ++stay;
            bool same = true;
            for (int which = 0; which < 2; ++which) {
                const resume::Hit now = b.trace(ray(k, which)), then = b.traceIn(ray(k, which), true);
                same = same && now.geom == then.geom && now.t == then.t;
                if (now.geom == ~0u || !same) continue;
                same = std::fabs(hides(now.point, b.is) - hides(now.point, b.was)) < 0.005;
                const V3 n{0, 1, 0};
                for (const lights::Light& L : b.all)
                    for (int q = 0; q < 12; ++q) {
                        const float r[3] = {U(), U(), U()};
                        V3 wi;
                        lights::Hit h{};
                        if (lights::sample(L, now.point, &n, r, wi, h)) same = same && b.openIn(now.origin, wi, 0, h.distance * 0.999f, false) == b.openIn(now.origin, wi, 0, h.distance * 0.999f, true);
                    }
            }
            astray += !same;
        }
    }
    s.boundsNow = s.boundsAll = 0;
    int still = 0;
    for (int k = 0; k < W * W; ++k) still += rl::stays(b, s, rl::Ask{k % W + 0.5f, k / W + 0.5f, rl::MayStay | (k & 1 ? rl::OfGrid : 0u)}, unsigned(k));
    std::printf("trails legs %u of_all %d stay %d astray %d untouched %.3f\n", used, all, stay, astray, double(still) / (W * W));
}
// A lamp pulled while the picture stands (rhea/DESIGN.md 74), of three over the same floor: the light it gave taken out of what the store has, and what it gives
// where it is now put in. dim: one so weak that nobody would see it, for which no ray is sent and nothing is another.
static void pulled(bool dim) {
    at.seed(dim ? 75 : 74);
    Room b;
    lights::Light sun{}, one{}, far{};
    const float l = std::sqrt(0.3f * 0.3f + 1 + 0.2f * 0.2f);
    for (lights::Light* L : {&sun, &one, &far}) L->fallback = V3{1, 1, 1}, L->visibilityMask = ~0u, L->spread = 1, L->sidedness = lights::Regular;
    sun.type = lights::Distant, sun.radiance = V3{100, 100, 100}, sun.direction = V3{-0.3f / l, -1 / l, -0.2f / l}, frame(sun, 1), sunLike(sun, 0.05f);
    one.type = far.type = lights::Sphere, one.direction = far.direction = V3{0, 0, 1};
    const float much = dim ? 0.02f : 60.0f;
    one.radiance = V3{much, much, much}, one.position = V3{1.5f, 2.5f, 0}, frame(one, 0.3f), ball(one, 0.3f);
    far.radiance = V3{400, 400, 400}, far.position = V3{0, 0.5f, 30}, frame(far, 0.5f), ball(far, 0.5f);
    const std::vector<lights::Light> then = {sun, one, far};
    b.all = then, b.is = b.was = Plate{-0.6f, 0, 1, 0.4f};
    const int W = 72;
    const float eye = 8, wide = 6.0f / W;
    std::vector<float> sky(4 * 4 * 3, 0.5f);
    const auto light = [&](const V3& p, int many, const std::vector<lights::Light>& lamps) {
        double sum = 0.5 * (1 - hides(p, b.is));
        const V3 n{0, 1, 0}, from{p.x, 1e-4f, p.z};
        for (const lights::Light& L : lamps)
            for (int k = 0; k < many; ++k) {
                const float r[3] = {(k + U()) / many, U(), U()};
                V3 wi;
                lights::Hit h{};
                float pdf = 0;
                if (!lights::sample(L, p, &n, r, wi, h)) continue;
                const V3 li = lights::eval(L, p, wi, h, pdf);
                if (pdf > 0 && dot3(n, wi) > 0 && b.open(from, wi, h.distance * 0.999f, b.is)) sum += dot3(n, wi) * li.x / (3.14159265 * pdf) / many;
            }
        return sum;
    };
    rl::Settings s{};
    s.lamps = 3, s.lights = 3, s.guessRays = 24, s.first = 1, s.diffuses = 4, s.plains = 2;
    s.bare.rgb = sky.data(), s.bare.w = s.bare.h = 4;
    s.store.kind = 0, s.store.angle = wide / eye, s.store.scale = 1, s.store.levels = 4;
    const double m[4][4] = {{1, 0, 0, 0}, {0, 0, 1, 0}, {0, -1, 0, 0}, {0, 0, -eye, 1}};
    std::memcpy(s.store.toCamera, m, sizeof m);
    rl::lookFrom(s);
    std::vector<rheastore::Entry> cells(1u << 16);
    const int level = rheastore::levelOf(wide * 1.0);
    const double size = std::ldexp(1.0, level), up[3] = {0, 1, 0};
    unsigned char bins[2];
    rheastore::binsOf(up, bins);
    for (int z = int(-3.6 / size); z < int(3.6 / size); ++z)
        for (int x = int(-3.6 / size); x < int(3.6 / size); ++x) {
            const float v = float(light(V3{float((x + 0.5) * size), 0, float((z + 0.5) * size)}, 48, then));
            for (int y = -1; y < 1; ++y) {
                unsigned long long i = rheastore::hashOf(x, y, z, level, bins[0], 0) & (cells.size() - 1);
                while (cells[i].full) i = (i + 1) & (cells.size() - 1);
                rheastore::Entry& e = cells[i];
                e.x = x, e.y = y, e.z = z, e.level = short(level), e.bin = bins[0], e.full = 1;
                for (int ch = 0; ch < 3; ++ch) e.v[ch] = v;
                e.v[rheastore::VW] = 1;
            }
        }
    s.stood = s.store, s.stood.slots = cells.data(), s.stood.mask = cells.size() - 1;
    std::vector<rl::Told> told(1u << 17), before, gone(1u << 17);
    unsigned used = 0, goneUsed = 0;
    s.told = told.data(), s.tolds = unsigned(told.size()), s.toldUsed = &used, s.lampRays = 4, s.farRays = 4, s.grain = 1;
    s.gone = &then[1], s.goneTold = gone.data(), s.goneUsed = &goneUsed, s.goneAs[0] = s.fresh[0] = 1;
    std::vector<rl::Own> own(W * W);
    auto camera = [&](int x, int y) {
        const V3 to{(x + 0.5f - W / 2) * wide, 0, (y + 0.5f - W / 2) * wide};
        const float d = std::sqrt(to.x * to.x + eye * eye + to.z * to.z);
        surface::Ray r{};
        r.origin = V3{0, eye, 0}, r.direction = V3{to.x / d, -eye / d, to.z / d}, r.farT = 1e30f, r.mask = 1;
        return r;
    };
    std::vector<unsigned> last(2 * W * W);
    std::vector<rl::Leg> legs(size_t(W) * W * 2);
    unsigned ways = 0;
    s.trails = {last.data(), legs.data(), &ways, unsigned(legs.size()), unsigned(W), unsigned(W * W)};
    const auto step = [&](const char* name, float x, float y) {
        const bool any = x != 1.5f || y != 2.5f;
        b.all[1].position = V3{x, y, 0}, frame(b.all[1], 0.3f), ball(b.all[1], 0.3f);
        s.goneLamps = s.freshLamps = any ? 1 : 0, s.lampSeen = any ? 0.005f : 0.0f;
        before = told, s.before = before.data(), s.keep = 0.5f;
        std::fill(told.begin(), told.end(), rl::Told{}), used = 0, ++s.turn, b.rays = 0;
        for (int k = 0; k < W * W; ++k) rl::ownOf(b, s, camera(k % W, k / W), rl::Ask{k % W + 0.5f, k / W + 0.5f, 0u}, own[k]);
        const double rays = double(b.rays) / (W * W);
        double err = 0, is = 0, got = 0, stale = 0;
        int count = 0, same = 0, wrong = 0, stays = 0, astray = 0;
        for (int yy = 1; yy < W; yy += 3)
            for (int xx = 1; xx < W; xx += 3) {
                const surface::Ray ray = camera(xx, yy);
                const resume::Hit hit = b.trace(ray);
                if (hit.geom != 0) continue;
                const int k = yy * W + xx;
                const rl::Own& o = own[size_t(k)];
                float out[3], was[3] = {o.was[0], o.was[1], o.was[2]};
                const double now = light(hit.point, 160, b.all), had = light(hit.point, 160, then);
                if (any) rl::lightNow(b, s, hit, hit.normal, &o, was, out);
                else {
                    std::copy(was, was + 3, out);
                    rl::Point p;
                    p.ask = rl::Ask{xx + 0.5f, yy + 0.5f, rl::Leaves};
                    rl::leave(s, p, ray, hit, hit.normal, was[1]), rl::trailOf(s.trails, p.ask, unsigned(k)) = p.last;
                }
                ++count, is += now, got += out[1], err += (out[1] - now) * (out[1] - now), stale += (had - now) * (had - now);
                const bool other = rl::another(s, out, was);
                same += !other, wrong += !other && std::fabs(now - had) > 0.06 * had;
                if (any && rl::stays(b, s, rl::Ask{xx + 0.5f, yy + 0.5f, rl::MayStay}, unsigned(k))) ++stays, astray += std::fabs(now - had) > 0.03 * had || other;
            }
        const char* of = dim ? "dim_" : "lamp_";
        std::printf("%s%s_light %.4f %s%s_off %.4f %s%s_stale %.4f %s%s_same %.3f %s%s_wrong %d %s%s_rays %.2f %s%s_stays %.3f %s%s_astray %d\n", of, name, got / is, of, name, std::sqrt(err * count) / is, of, name,
                    std::sqrt(stale * count) / is, of, name, double(same) / count, of, name, wrong, of, name, rays, of, name, double(stays) / count, of, name, astray);
    };
    step("none", 1.5f, 2.5f), step("near", 1.3f, 2.5f), step("on", 0.2f, 2.0f), step("away", -2.0f, 2.5f), step("home", 1.5f, 2.5f);
}
// Water that reaches into the wall of its glass (Dielectric Priority: the glass 1, the water 2), followed through by the meshes that a way keeps.
struct Vessel {
    bool dielectricOf(unsigned geom, unsigned& id, int& priority, float& ior) const {
        static const unsigned ids[4] = {0, 640, 0, 1280};  // (two meshes of the glass, the first material there is)
        static const int first[4] = {1, 2, 1, 0};
        static const float bends[4] = {1.5f, 1.33f, 1.5f, 1.8f};
        if (geom > 3) return false;
        return id = ids[geom], priority = first[geom], ior = bends[geom], true;
    }
};
static void overlaps() {
    Vessel v;
    int wrong = 0;
    rl::Inside now;
    const auto meets = [&](unsigned geom, bool entering, bool among, bool none, float medium, int inside) {
        resume::Hit h;
        h.geom = geom;
        rl::Inside past;
        bool nothing = false;
        float bends = 1.0f;
        const bool is = rl::overlapAt(v, h, entering, now, past, nothing, bends);
        int held = 0;
        for (const unsigned o : past.of) held += int(o >> 28);
        wrong += is != among || (is && (nothing != none || bends != medium || held != inside));
        if (is) now = past;
    };
    meets(3, true, false, false, 1, 0);      // a plain thing in the air is none of them
    meets(0, true, true, false, 1.0f, 1);    // into the glass
    meets(1, true, true, true, 1.5f, 2);     // the water begins in its wall: nothing is seen of that
    meets(0, false, true, false, 1.33f, 1);  // out of the glass, into the water that is there already
    meets(2, true, true, false, 1.33f, 2);   // into the far wall, of another mesh of that glass
    meets(1, false, true, true, 1.5f, 1);    // the water ends in it
    meets(2, false, true, false, 1.0f, 0);   // and out
    meets(1, true, true, false, 1.0f, 1), meets(3, true, true, false, 1.33f, 1);  // a plain thing in water stands in that
    std::printf("overlaps %d\n", wrong);
}
int main() {
    boxes(), about(), stands(true), stands(false), trails(), pulled(false), pulled(true), overlaps();
    return 0;
}
'''


class Stands(unittest.TestCase):
    """What the program says, by name."""
    said = {}

    @classmethod
    def setUpClass(cls):
        if not COMPILER.is_file():
            raise unittest.SkipTest('no compiler here')
        # (The lamps and the ways of the shadows' own test.)
        head = SHADOWS.split("CHECK = r'''")[1].split('struct Lamps {')[0]
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'stands.cc', Path(folder) / 'stands.exe'
            source.write_text(CHECK.replace('@HEAD@', head), encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            built = re.search(r'\[str\(COMPILER\)(.*?)str\(source\)', SHADOWS, re.S).group(1)
            flags = [eval(f, {'ROOT': ROOT, 'XPU2': XPU2, 'str': str}) for f in re.split(r',\s*(?![^()]*\))', built) if f.strip()]
            made = subprocess.run([str(COMPILER), *flags, str(source), '-o', str(program)], env=env, capture_output=True, text=True)
            assert made.returncode == 0, made.stderr[-4000:]
            done = subprocess.run([str(program)], env=env, capture_output=True, text=True, timeout=240)
            assert done.returncode == 0, (done.returncode, done.stdout[-2000:])
        cls.text = done.stdout
        cls.said = {name: float(value) for name, value in re.findall(r'(\w+) (-?[\d.]+)', done.stdout)}

    def test_no_way_by_a_box_is_missed(self):
        self.assertGreater(self.said['met'], 500)
        self.assertEqual((self.said['wrong'], self.said['missed']), (0, 0), self.text)
        self.assertLess(self.said['told'], 0.8 * self.said['lamps'])

    def test_the_sky_it_hides_and_gives_back(self):
        self.assertNotIn('TOO LITTLE', self.text)
        self.assertLess(self.said['most'], 0.004, self.text)

    def test_the_light_follows_the_plate(self):
        said = self.said
        for name in ('none', 'same'):
            self.assertEqual(said[name + '_still'], 1.0, (name, self.text))
        # (Back where it was, what it changed leaves over a few steps: Settings::keep.)
        self.assertLess(said['home_off'], 0.6 * said['back_off'] + 0.002, self.text)
        for name in ('near', 'on', 'held', 'far'):
            self.assertAlmostEqual(said[name + '_light'], 1, delta=0.02, msg=(name, self.text))
            self.assertLess(said[name + '_off'], 0.5 * said[name + '_stale'] + 0.003, (name, self.text))
            self.assertEqual(said[name + '_wrong'], 0, (name, self.text))

    def test_an_estimate_stands_too(self):
        said = self.said
        self.assertEqual(said['guess_same_still'], 1.0, self.text)
        for name in ('near', 'on', 'held', 'far', 'back'):
            self.assertEqual((said['guess_%s_other' % name], said['guess_%s_untold' % name]), (0, 0), (name, self.text))
            self.assertEqual(said['guess_%s_wrong' % name], 0, (name, self.text))
            self.assertAlmostEqual(said['guess_%s_light' % name], 1, delta=0.03, msg=(name, self.text))
        for name in ('near', 'on', 'held', 'far'):
            self.assertLess(said['guess_%s_off' % name], 0.6 * said['guess_%s_stale' % name] + 0.003, (name, self.text))
        # (What is asked for anew of a floor that stands is what it is of one the store knows.)
        self.assertLess(said['guess_near_rays'], said['near_rays'] + 1, self.text)

    def test_water_ends_where_its_glass_begins(self):
        self.assertEqual(self.said['overlaps'], 0, self.text)

    def test_what_stays_shows_what_it_did(self):
        self.assertEqual((self.said['astray'], self.said['untouched']), (0, 1), self.text)
        self.assertTrue(0.6 < self.said['stay'] / self.said['of_all'] < 0.99, self.text)

    def test_the_light_follows_a_lamp(self):
        said = self.said
        self.assertEqual((said['lamp_none_same'], said['lamp_home_same']), (1, 1), self.text)
        for name in ('near', 'on', 'away'):
            self.assertAlmostEqual(said['lamp_%s_light' % name], 1, delta=0.03, msg=(name, self.text))
            self.assertLess(said['lamp_%s_off' % name], 0.5 * said['lamp_%s_stale' % name] + 0.01, (name, self.text))
            self.assertEqual((said['lamp_%s_wrong' % name], said['lamp_%s_astray' % name]), (0, 0), (name, self.text))

    def test_a_lamp_too_dim_to_be_seen_asks_for_nothing(self):
        for name in ('near', 'on', 'away'):
            self.assertEqual((self.said['dim_%s_same' % name], self.said['dim_%s_stays' % name]), (1, 1), (name, self.text))
            self.assertLess(self.said['dim_%s_rays' % name], 1.4, (name, self.text))

    def test_nothing_is_asked_where_nothing_may_be_another(self):
        # The view's own ray a point, and what is asked for the plate itself, which a tenth of them see.
        self.assertLess(self.said['none_rays'], 1.4)
        self.assertLess(self.said['near_rays'], 6)


if __name__ == '__main__':
    unittest.main()
