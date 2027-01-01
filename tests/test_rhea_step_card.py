# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A view drawn by Rhea on the graphics card (xpu2/interactive/async_step.cu, step_card.h; rhea/DESIGN.md 71). Its kernels are plain CUDA: with that
language's own words taken away they are C++, and run here one thread after another, on a made-up picture and against the processor's own ways."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
#define __device__
#define __global__
#define __forceinline__ inline
struct Dim { unsigned x, y, z; };
static Dim blockIdx{0, 0, 0}, blockDim{1, 1, 1}, threadIdx{0, 0, 0};
static unsigned atomicAdd(unsigned* p, unsigned v) { const unsigned had = *p; *p += v; return had; }
static float atomicAdd(float* p, float v) { const float had = *p; *p += v; return had; }
static unsigned __float_as_uint(float v) { unsigned u; std::memcpy(&u, &v, 4); return u; }
static float __uint_as_float(unsigned u) { float v; std::memcpy(&v, &u, 4); return v; }
static int __float_as_int(float v) { int u; std::memcpy(&u, &v, 4); return u; }
static float __int_as_float(int u) { float v; std::memcpy(&v, &u, 4); return v; }
static int atomicMin(int* p, int v) { const int had = *p; *p = std::min(had, v); return had; }
static int atomicMax(int* p, int v) { const int had = *p; *p = std::max(had, v); return had; }
#include "async_step.cu"
#include "wide_light.h"
#include "display_lut.h"
template <class T>
static void run(void (*kernel)(T), size_t threads, const T& a) { for (size_t k = 0; k < threads; ++k) blockIdx.x = unsigned(k), kernel(a); }
static int bad = 0;
static void expect(bool right, const char* what) { if (!right) ++bad, std::printf("WRONG: %s\n", what); }

// The smoothing of broad reflections: rhea/wide_light.h's numbers.
static void broad() {
    const int gw = 61, gh = 47, passes = 4;
    std::mt19937 at(7);
    std::uniform_real_distribution<float> u(0.0f, 1.0f);
    rhea::WideLight wide;
    wide.lay(gw, gh, passes);
    std::vector<Four> ways(gw * gh), roughs(gw * gh), light[2];
    light[0].resize(gw * gh), light[1].resize(gw * gh);
    for (int j = 0; j < gh; ++j)
        for (int i = 0; i < gw; ++i) {
            const size_t k = size_t(j) * gw + i;
            const unsigned obj = u(at) < 0.1f ? 0u : 1u + unsigned(i / 23);
            const float turned = 0.3f * u(at), back[3] = {0.8f * std::sin(turned + i * 0.01f), std::cos(turned), 0.2f}, rough = 0.1f + 0.5f * u(at) * (i % 2), w = 0.2f + 0.002f * i, rgb[3] = {u(at), u(at), 5 * u(at)};
            if (!obj) { wide.none(i, j); continue; }
            wide.set(i, j, obj, back, rough, w, rgb);
            const float l = std::sqrt(back[0] * back[0] + back[1] * back[1] + back[2] * back[2]), alpha = std::clamp(rough * rough, 0.01f, 0.6f);
            ways[k] = Four{back[0] / l, back[1] / l, back[2] / l, 1}, roughs[k] = Four{rough, w, -0.5f / (alpha * alpha), __uint_as_float(obj)}, light[0][k] = Four{rgb[0], rgb[1], rgb[2], 0};
        }
    wide.smooth(passes, [](int rows, const auto& each) { for (int j = 0; j < rows; ++j) each(size_t(j)); });
    Args a;
    a.gw = gw, a.gh = gh, a.ways = ways.data(), a.roughs = roughs.data(), a.broad[0] = light[0].data(), a.broad[1] = light[1].data();
    for (a.pass = 0; a.pass < unsigned(passes); ++a.pass) run(stepBroad, gw * gh, a);
    float most = 0;
    for (int j = 0; j < gh; ++j)
        for (int i = 0; i < gw; ++i) {
            const size_t k = size_t(j) * gw + i;
            if (!__float_as_uint(roughs[k].w)) continue;
            const float is[3] = {light[passes & 1][k].x, light[passes & 1][k].y, light[passes & 1][k].z};
            for (int c = 0; c < 3; ++c) most = std::max(most, std::fabs(is[c] - wide.light[c][wide.at(i, j)]));
        }
    std::printf("broad light: at most %.2g apart\n", most);
    expect(most < 2e-3f, "the broad light smoothed");
}

// The display's table: DisplayTable::row's bytes.
static void paint(const char* file) {
    const unsigned n = 33, w = 64, h = 40;
    {
        std::FILE* f = std::fopen(file, "wb");
        const float k = 20, top = 16;
        std::fwrite("MLT1", 1, 4, f), std::fwrite(&n, 4, 1, f), std::fwrite(&k, 4, 1, f), std::fwrite(&top, 4, 1, f);
        for (unsigned b = 0; b < n; ++b)
            for (unsigned g = 0; g < n; ++g)
                for (unsigned r = 0; r < n; ++r) {
                    const unsigned char c[4] = {(unsigned char)(r * 255 / (n - 1)), (unsigned char)(255 - g * 200 / (n - 1)), (unsigned char)((b * b + r) * 255 / ((n - 1) * n)), 255};
                    std::fwrite(c, 1, 4, f);
                }
        std::fclose(f);
    }
    DisplayTable table;
    expect(table.load(file), "a table read");
    std::mt19937 at(3);
    std::uniform_real_distribution<float> u(-6.0f, 5.0f);
    std::vector<Four> picture(w * h);
    std::vector<float> rgb(w * h * 3);
    for (size_t i = 0; i < picture.size(); ++i) {
        for (int c = 0; c < 3; ++c) rgb[i * 3 + c] = i % 37 == 0 ? (c ? -1.0f : std::nanf("")) : std::exp2(u(at));
        picture[i] = Four{rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2], 1};
    }
    std::vector<unsigned> drawn(w * h), held(n * n * n);
    std::memcpy(held.data(), table.colors(), held.size() * 4);
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.drawn = drawn.data(), a.table = held.data(), a.tableSize = n, a.tableK = table.shaper(), a.tableStep = table.across() * float(n - 1);
    run(stepPaint, w * h, a);
    int most = 0;
    std::vector<unsigned char> row(w * 4);
    for (unsigned y = 0; y < h; ++y) {
        table.row(&rgb[y * w * 3], 3, w, row.data());
        const unsigned char* is = reinterpret_cast<const unsigned char*>(&drawn[(h - 1 - y) * w]);
        for (unsigned k = 0; k < w * 4; ++k) most = std::max(most, std::abs(int(is[k]) - int(row[k])));
    }
    std::printf("display: at most %d of 255 apart\n", most);
    expect(most <= 1, "the display's table");
}

// A made-up view: a ball with a checkered coat before a wall that leans away, and nothing beside them. Each place's light is known, so that the
// picture can be held against one with 64 places looked at in each pixel.
struct World {
    unsigned w, h;
    float moved = 0;
    int at(float x, float y, float& depth, F3& n, float rgb[3]) const {  // 0 nothing, 1 the ball, 2 the wall
        const float u = (x - moved - 0.45f * w) / (0.3f * h), v = (y - 0.5f * h) / (0.3f * h), r2 = u * u + v * v;
        if (r2 < 1) {
            const float z = std::sqrt(1 - r2);
            depth = 5 - z, n = {u, v, z};
            const bool dark = (int(std::floor(u * 4)) + int(std::floor(v * 4))) & 1;
            for (int c = 0; c < 3; ++c) rgb[c] = (dark ? 0.1f : 0.7f) * (0.3f + 0.7f * std::max(0.0f, 0.5f * u + 0.5f * v + 0.7f * z));
            return 1;
        }
        if (x > 0.15f * w) {
            depth = 9 + x / w, n = {0, 0, 1};
            for (int c = 0; c < 3; ++c) rgb[c] = 0.2f + 0.3f * y / h + 0.05f * c;
            return 2;
        }
        rgb[0] = 0.05f, rgb[1] = 0.1f, rgb[2] = 0.9f;
        return 0;
    }
};
static void view() {
    World world{157, 118};
    Args a;
    a.w = world.w, a.h = world.h, a.step = 4, a.gw = (a.w - 1) / 4 + 2, a.gh = (a.h - 1) / 4 + 2, a.cw = a.gw - 1, a.ch = a.gh - 1;
    for (int k = 0; k < 3; ++k) a.axes[k][k] = 1;
    a.jump = 0.03f, a.crease = 0.8f, a.contrast = 0.12f, a.edgeCrease = 0.9f, a.edgeContrast = 0.04f, a.fades = 1, a.reach = 6, a.soft = 1, a.guesses = 1;
    for (int k = 0; k <= a.reach; ++k) a.fade[k] = std::exp(-0.5f * (k / 2.7f) * (k / 2.7f));
    const size_t nodes = a.gw * a.gh, cells = a.cw * a.ch, pixels = a.w * a.h;
    // (A camera at the middle that looks down -z: a place's point lies at its depth along a ray that is straight enough to stand for it.)
    const auto meets = [&](const Ask& q) {
        Met m;
        float depth, rgb[3];
        F3 n{0, 0, 0};
        if (const int what = world.at(q.x, q.y, depth, n, rgb)) m.obj = unsigned(what), m.w = 1 / depth, m.n[0] = n.x, m.n[1] = n.y, m.n[2] = n.z;
        return m;
    };
    const auto light = [&](const Ask& q) {
        Lit l;
        float depth, rgb[3];
        F3 n;
        const int what = world.at(q.x, q.y, depth, n, rgb);
        if (!what) return l;
        l.geom = unsigned(what - 1), l.point[2] = -depth, l.normal[0] = n.x, l.normal[1] = n.y, l.normal[2] = n.z;
        l.conf = 1, l.flags = rhealight::Seen | rhealight::Found, l.lit[0] = l.lit[1] = l.lit[2] = 1;
        for (int c = 0; c < 3; ++c) l.mul[c] = rgb[c];
        return l;
    };
    std::vector<Ask> asks(std::max(nodes, pixels * 4));
    std::vector<Lit> grid(nodes), lit(pixels);
    std::vector<Node> nodesAre(nodes);
    std::vector<Four> ways(nodes), roughs(nodes), broad[2], picture(pixels, Four{-9, -9, -9, -9}), facing(pixels), mixed(pixels);
    std::vector<float> fades[2], behind;
    std::vector<unsigned> list(std::max(nodes, pixels)), shows(pixels), edges(pixels), lost(pixels * 4), lostSky(pixels * 4), behindAt(cells);
    std::vector<Soft> softs(nodes);
    std::vector<unsigned char> cell(cells), kinds(nodes), nearBy(cells);
    std::vector<unsigned short> cellRanks(cells), ranks = {0, 3, 1};
    for (auto& b : broad) b.resize(nodes);
    for (auto& f : fades) f.resize(nodes);
    step::Counts counts;
    a.asks = asks.data(), a.gridLit = grid.data(), a.nodes = nodesAre.data(), a.ways = ways.data(), a.roughs = roughs.data(), a.broad[0] = broad[0].data(), a.broad[1] = broad[1].data();
    a.fadeAt[0] = fades[0].data(), a.fadeAt[1] = fades[1].data(), a.list = list.data(), a.softs = softs.data(), a.cells = cell.data(), a.kinds = kinds.data(), a.nearCells = nearBy.data();
    a.cellRanks = cellRanks.data(), a.ranks = ranks.data(), a.rankCount = 3, a.rankLast = 4, a.picture = a.bare = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.edges = edges.data();
    a.lost = lost.data(), a.lostSky = lostSky.data(), a.mixed = mixed.data(), a.counts = &counts;
    run(stepAsks, nodes, a);
    std::vector<char> asked(nodes);
    for (size_t k = 0; k < nodes; ++k) {
        grid[k] = light(asks[k]);
        for (size_t o = 0; o < nodes; ++o)
            if (placeOf(a, unsigned(o)) == k) asked[k] = 1, expect(asks[k].x == float(xOf(a, unsigned(o))) + 0.5f && asks[k].y == float(yOf(a, unsigned(o))) + 0.5f, "a node's place");
    }
    expect(std::count(asked.begin(), asked.end(), 1) == long(nodes), "every node asked for once");
    run(stepNodes, nodes, a);
    for (a.pass = 0; a.pass < 4; ++a.pass) run(stepBroad, nodes, a);
    for (a.pass = 0; a.pass < 2; ++a.pass) run(stepFade, nodes, a);
    run(stepShares, nodes, a);
    expect(!counts.unseen && !counts.guesses && !counts.undone && !counts.noRay, "all of it seen");
    a.pass = 4;
    run(stepColours, nodes, a), run(stepCells, cells, a), run(stepNear, cells, a);
    // The details in any order, and the environment's blocks.
    std::vector<step::Detail> details;
    size_t points = 0, smoothCells = 0;
    unsigned blocks = 0;
    for (unsigned c = unsigned(cells); c-- > 0;) {
        const unsigned x0 = c % a.cw * 4, y0 = c / a.cw * 4;
        if (cell[c] & step::CellSky) behindAt[c] = ++blocks;
        if (x0 >= a.w || y0 >= a.h) { expect(!cell[c], "nothing past the picture"); continue; }
        if (!(cell[c] & step::CellBits)) { ++smoothCells; continue; }
        details.push_back({c, unsigned(points)}), points += size_t(std::min(4u, a.w - x0)) * std::min(4u, a.h - y0);
    }
    behind.resize(size_t(blocks) * 16 * 3);
    for (size_t k = 0; k < behind.size(); ++k) behind[k] = k % 3 == 0 ? 0.05f : k % 3 == 1 ? 0.1f : 0.9f;
    a.behindAt = behindAt.data(), a.behind = behind.data(), a.details = details.data(), a.count = unsigned(details.size());
    std::fill(asks.begin(), asks.end(), Ask{-1, -1, 0});
    run(stepDetails, details.size() * 16, a);
    std::vector<char> once(pixels);
    for (size_t k = 0; k < points; ++k) {
        expect(asks[k].x >= 0 && !once[size_t(asks[k].y) * a.w + size_t(asks[k].x)]++, "each of a detail's pixels asked for once");
        lit[k] = light(asks[k]);
    }
    expect(asks[points].x < 0, "and no more");
    std::vector<unsigned> kept(pixels, 77u);
    a.lit = lit.data(), a.count = unsigned(points), a.kept = kept.data();
    run(stepSmooth, pixels, a), run(stepLay, points, a);
    const std::vector<Four> first = picture;
    for (const Four& p : picture) expect(p.x >= 0, "a pixel with a colour");
    std::vector<float> skies(size_t(counts.skyless) * 3, 0.0f);
    expect(points > pixels / 20 && smoothCells > cells / 4, "some of it smooth, some of it not");
    // How far the outlines' pixels are from a fine picture's (the coat's checks are no outline: a texture's edge, a ray a pixel).
    const auto apart = [&](const std::vector<Four>& of) {
        double sum = 0;
        for (unsigned e = 0; e < counts.edges; ++e) {
                const unsigned x = edges[e] % a.w, y = edges[e] / a.w;
                float want[3] = {0, 0, 0};
                for (int s = 0; s < 64; ++s) {
                    float depth, rgb[3];
                    F3 n;
                    world.at(x + (s % 8 + 0.5f) / 8, y + (s / 8 + 0.5f) / 8, depth, n, rgb);
                    for (int c = 0; c < 3; ++c) want[c] += rgb[c] / 64;
                }
                const Four& p = of[y * a.w + x];
                sum += std::pow(p.x - want[0], 2) + std::pow(p.y - want[1], 2) + std::pow(p.z - want[2], 2);
        }
        return std::sqrt(sum / double(counts.edges * 3));
    };
    const std::vector<Four> rough = picture;
    // Its outlines.
    std::vector<step::Beside> beside(4 * 25);
    a.rays = 4, a.beside = beside.data();
    for (int k = 0; k < 4; ++k) {
        a.px[k] = std::fmod(0.5f + 0.7548776662f * (k + 1), 1.0f), a.py[k] = std::fmod(0.5f + 0.5698402910f * (k + 1), 1.0f);
        int put[2] = {0, 9};
        for (int dy = -2; dy <= 2; ++dy)
            for (int dx = -2; dx <= 2; ++dx) {
                const float ax = dx + 0.5f - a.px[k], ay = dy + 0.5f - a.py[k];
                beside[k * 25 + put[std::max(std::abs(dx), std::abs(dy)) > 1]++] = {0.1f * (ax * ax + ay * ay), dx, dy};
            }
        const auto nearer = [](const step::Beside& p, const step::Beside& q) { return p.far < q.far; };
        std::sort(&beside[k * 25], &beside[k * 25 + 9], nearer), std::sort(&beside[k * 25 + 9], &beside[k * 25] + 25, nearer);
    }
    run(stepOutlines, pixels, a);
    a.count = counts.edges;
    run(stepOutlineAsks, size_t(counts.edges) * 4, a);
    std::vector<Met> met(size_t(counts.edges) * 4);
    for (size_t k = 0; k < met.size(); ++k) {
        float depth, rgb[3];
        F3 n{0, 0, 0};
        if (const int what = world.at(asks[k].x, asks[k].y, depth, n, rgb)) met[k].obj = unsigned(what), met[k].w = 1 / depth, met[k].n[0] = n.x, met[k].n[1] = n.y, met[k].n[2] = n.z;
    }
    a.met = met.data();
    run(stepOutlined, counts.edges, a);
    expect(!counts.lost && !counts.lostSky, "every ray's surface is beside it here");
    run(stepOutlinesIn, counts.edges, a);
    const double before = apart(rough), after = apart(picture);
    std::printf("view: %zu smooth cells, %zu points, %u pixels on outlines; those %.4f from a fine picture's, %.4f once smoothed\n", smoothCells, points, counts.edges, before, after);
    expect(counts.edges > 150 && counts.edges < pixels / 8, "outlines where there are some");
    expect(after < 0.6 * before && after < 0.06, "nearer to a fine picture's");  // (four places a pixel, for its sixty-four)
    // The same view again, its answers kept (a Render Boolean pulled): with nothing another nothing is shaded, and with the ball a little to the
    // side its edges alone are, here where the store knows all.
    const std::vector<Ask> gridAsks = [&] { std::vector<Ask> v(nodes); a.asks = v.data(); run(stepAsks, nodes, a); return v; }();
    const std::vector<Ask> every = [&] { std::vector<Ask> v(asks.size(), Ask{-1, -1, 0}); a.asks = v.data(), a.count = unsigned(details.size()); run(stepDetails, details.size() * 16, a); v.resize(points); return v; }();
    for (const float by : {0.0f, 2.0f}) {
        world.moved = by, counts = step::Counts{};
        std::vector<Met> metGrid(nodes), metAll(points);
        for (size_t k = 0; k < nodes; ++k) metGrid[k] = meets(gridAsks[k]);
        for (size_t k = 0; k < points; ++k) metAll[k] = meets(every[k]);
        a.asks = asks.data(), a.allAsks = gridAsks.data(), a.met = metGrid.data();
        run(stepStood, nodes, a);
        const unsigned others = counts.asked;
        for (unsigned k = 0; k < others; ++k) lit[k] = light(asks[k]);
        a.count = others;
        run(stepTaken, others, a);
        size_t wrong = 0;
        for (size_t k = 0; k < nodes; ++k) wrong += light(gridAsks[k]).geom != grid[k].geom;
        a.allAsks = every.data(), a.met = metAll.data(), a.count = unsigned(points), a.bare = a.picture = picture.data();
        picture = first;
        run(stepStand, points, a);
        const unsigned more = counts.askedMore;
        for (unsigned k = 0; k < more; ++k) lit[k] = light(asks[k]);
        a.count = more;
        run(stepLay, more, a);
        size_t off = 0;
        for (size_t k = 0; k < points; ++k) {
            const Lit l = light(every[k]);
            const Four& is = picture[size_t(every[k].y) * a.w + size_t(every[k].x)];
            off += l.geom != ~0u && shows[size_t(every[k].y) * a.w + size_t(every[k].x)] != l.geom + 1;
            (void)is;
        }
        std::printf("kept, moved by %.0f: %u of %zu nodes shaded again, %u of %zu points\n", by, others, nodes, more, points);
        expect(!wrong && !off, "what stands shows what it did");
        if (by == 0) expect(!others && !more, "nothing shaded where nothing is another");
        else expect(others && others < nodes / 2 && more && more < points, "some of it shaded again");
    }
    // In numbers.
    std::vector<float> home(pixels * 5);
    a.home = home.data();
    run(stepHome, pixels, a);
    expect(home[0] == picture[0].x && home[3] == picture[0].w && home[4] == -1.0f, "home");
}
// A view laid on the picture that was there (rhea/DESIGN.md 73).
static void laid() {
    const unsigned w = 40, h = 24, n = w * h;
    std::mt19937 at(11);
    std::uniform_real_distribution<float> u(0.01f, 2.0f);
    std::vector<Four> picture(n), facing(n), onto(n);
    std::vector<unsigned> shows(n), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n), was(3 * n);
    std::vector<unsigned char> other(n, 9), moved = {0, 1, 2}, touched(n, 1);  // the first stands, the second moved, the third bent
    step::Counts counts;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 3, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data();
    std::vector<float> tones(4 * 6);
    a.tones = tones.data();
    for (unsigned p = 0; p < n; ++p) {
        picture[p] = Four{u(at), u(at), u(at), 1}, facing[p] = Four{u(at), u(at), u(at), u(at)}, shows[p] = p % w < 30 ? 1u : 3u;
        for (int c = 0; c < 3; ++c) under[3 * p + c] = u(at);
    }
    run(stepWas, n, a);
    run(stepOnto, n, a);
    bool same = !counts.others && !counts.shifted;
    for (unsigned p = 0; p < n; ++p) same = same && !other[p] && onto[p].x == under[3 * p] && onto[p].y == under[3 * p + 1] && onto[p].z == under[3 * p + 2];
    expect(same, "with nothing another, the picture to the bit");
    for (size_t k = 0; k < under.size(); ++k) under[k] = 0.85f * was[k];  // (the picture darker than Rhea's from here on)
    tones.assign(tones.size(), 0.0f), run(stepWas, n, a);
    const auto pixel = [&](unsigned x, unsigned y) { return y * w + x; };
    const Four before = picture[pixel(5, 5)];
    picture[pixel(5, 5)].x *= 0.25f;                                                    // a shadow on it
    picture[pixel(9, 5)].y += 3.0f;                                                     // the light it kept out
    picture[pixel(13, 5)].z = std::nextafter(picture[pixel(13, 5)].z, 9.0f);            // next to nothing
    shows[pixel(20, 12)] = 2;                                                           // what moved is there now
    facing[pixel(35, 5)].x += 1e-3f;                                                    // a part that bent of the third
    picture[pixel(2, 20)].x *= 0.5f, touched[pixel(2, 20)] = 0;                         // an estimate, another at each drawing: nothing moved near it
    picture[pixel(6, 20)].x = 20.0f, touched[pixel(6, 20)] = 3;                         // what moved, seen in a mirror now
    touched[pixel(10, 20)] = 3 | step::TouchedMaybe;                                    // and where it may be, between the places looked at
    run(stepOnto, n, a);
    expect(onto[pixel(5, 5)].x == under[3 * pixel(5, 5)] * picture[pixel(5, 5)].x / before.x && onto[pixel(5, 5)].y == under[3 * pixel(5, 5) + 1] && other[pixel(5, 5)] == 2, "darker in the same measure");
    expect(std::fabs(onto[pixel(9, 5)].y - under[3 * pixel(9, 5) + 1] - 3.0f) < 1e-5f && other[pixel(9, 5)] == 2, "brighter by as much");
    expect(other[pixel(13, 5)] == 1, "what is not seen is known all the same");
    expect(!other[pixel(2, 20)] && onto[pixel(2, 20)].x == under[3 * pixel(2, 20)], "the picture's own where nothing came near");
    expect(other[pixel(6, 20)] == 2 && std::fabs(onto[pixel(6, 20)].x - 17.0f) < 0.1f, "a reflection that is clearly another is Rhea's, as light as the picture");
    expect(other[pixel(10, 20)] == 2 && onto[pixel(10, 20)].x == under[3 * pixel(10, 20)], "and one that may be is XPU2's to look at");
    unsigned about = 0, others = 0;
    for (unsigned p = 0; p < n; ++p) {
        const int dx[2] = {int(p % w) - 20, int(p % w) - 35}, dy[2] = {int(p / w) - 12, int(p / w) - 5};
        const bool near = (std::abs(dx[0]) <= 1 && std::abs(dy[0]) <= 1) || (std::abs(dx[1]) <= 1 && std::abs(dy[1]) <= 1);
        const float tone = p == pixel(20, 12) ? 1.0f : 0.85f;  // (of what has come from nowhere nothing tells how light it is)
        if (near) ++about, expect(other[p] == 2 && std::fabs(onto[p].x - tone * picture[p].x) < 0.01f * picture[p].x && std::fabs(onto[p].z - tone * picture[p].z) < 0.01f * picture[p].z, "Rhea's own where another place is seen, and beside it, as light as the picture");
        others += other[p] == 2;
    }
    expect(about == 18 && others == 22 && counts.others == 22 && counts.shifted == 1, "and nowhere else");
}
// What a thing had hidden behind a pane, a seat and the dark beside it, in the tone that the picture has them in and not in Rhea's; and that thing where it is.
static void tones() {
    const unsigned w = 80, h = 40, n = w * h;
    std::vector<Four> picture(n), facing(n, Four{0, 0, 1, 1}), onto(n);
    std::vector<unsigned> shows(n, 1), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n), was(3 * n), all(3 * 6);
    std::vector<unsigned char> other(n), moved = {0, 1}, touched(n);
    step::Counts counts;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 2, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data(), a.tones = all.data();
    const float seat[3] = {0.3f, 0.4f, 0.6f}, dark[3] = {0.04f, 0.05f, 0.09f}, bar[3] = {0.8f, 0.85f, 0.7f};
    const auto draw = [&](unsigned from, bool finished) {
        for (unsigned p = 0; p < n; ++p) {
            const unsigned x = p % w;
            const bool in = x >= from && x < from + 7;
            const float hers = in ? 0.9f : x < 40 ? 0.5f : 0.05f;
            picture[p] = Four{hers, hers, hers, 1};
            if (finished) for (int k = 0; k < 3; ++k) under[3 * p + k] = (in ? bar : x < 40 ? seat : dark)[k];
        }
    };
    draw(20, true), run(stepWas, n, a), draw(50, false);
    for (unsigned p = 0; p < n; ++p) touched[p] = (p % w >= 20 && p % w < 27) || (p % w >= 50 && p % w < 57) ? 3 : 0;
    run(stepOnto, n, a);
    float most = 0;
    for (unsigned y = 0; y < h; ++y)
        for (unsigned x = 20; x < 27; ++x) {
            const Four o = onto[y * w + x];
            most = std::max({most, std::fabs(o.x / seat[0] - 1), std::fabs(o.y / seat[1] - 1), std::fabs(o.z / seat[2] - 1)});
        }
    std::printf("a seat seen again: at most %.3f off its tone; the bar that hid it %.2f %.2f %.2f\n", most, onto[20 * w + 53].x, onto[20 * w + 53].y, onto[20 * w + 53].z);
    expect(most < 0.06f, "in the picture's tone");
    expect(onto[20 * w + 53].x > 0.45f && onto[20 * w + 53].x < 1.0f && onto[20 * w + 10].x == under[3 * (20 * w + 10)], "and what has come there");
}
// What comes to light of a thing that nothing alike is seen of: lighter or darker as all of it was, by a quarter at the most, and of no other colour.
static void uncovered() {
    const unsigned w = 60, h = 30, n = w * h;
    std::vector<Four> picture(n, Four{0.4f, 0.2f, 0.05f, 1}), facing(n, Four{0, 0, 1, 1}), onto(n);  // (the rim of a plate, and something on it)
    std::vector<unsigned> shows(n), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n), was(3 * n), all(3 * 6);
    std::vector<unsigned char> other(n), moved = {0, 1}, touched(n);
    step::Counts counts;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 2, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data(), a.tones = all.data();
    for (unsigned p = 0; p < n; ++p) shows[p] = p % w < 12 ? 1u : 2u, under[3 * p] = 0.56f, under[3 * p + 1] = 0.34f, under[3 * p + 2] = 0.055f;
    run(stepWas, n, a);
    for (unsigned p = 0; p < n; ++p)
        if (p % w >= 12) shows[p] = 1, picture[p] = Four{0.4f, 0.004f, 0.004f, 1};  // (red: the light that comes through what had stood there)
    run(stepOnto, n, a);
    int wrong = 0;
    for (unsigned y = 0; y < h; ++y)
        for (unsigned x = 30; x < w; ++x) {
            const Four c = onto[y * w + x];
            wrong += std::fabs(c.x - 0.5f) > 1e-4f || std::fabs(c.y - 0.005f) > 1e-5f || std::fabs(c.z - 0.005f) > 1e-5f;
        }
    expect(!wrong, "a quarter lighter, and as red as it is");
}
// Through a lens with depth of field: about what moved and is out of focus the picture is another as far as that is blurred, now or where it was, and no farther.
static void blurred() {
    const unsigned w = 90, h = 50, n = w * h;
    std::vector<Four> picture(n, Four{0.4f, 0.4f, 0.4f, 1}), facing(n, Four{0, 0, 1, 0.1f}), onto(n);  // (a wall 10 m away, sharp at 4 m)
    std::vector<unsigned> shows(n, 1), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n, 0.3f), was(3 * n), all(3 * 6), deep(n), spread[2] = {std::vector<float>(n), std::vector<float>(n)};
    std::vector<unsigned char> other(n), moved = {0, 1}, touched(n);
    step::Counts counts;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 2, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data(), a.tones = all.data();
    a.blur = 24.0f, a.sharp = 0.25f, a.wasDeep = deep.data(), a.spread[0] = spread[0].data(), a.spread[1] = spread[1].data();
    const auto thing = [&](unsigned x, unsigned y, float w1) { for (unsigned j = y; j < y + 3; ++j) for (unsigned i = x; i < x + 3; ++i) shows[j * w + i] = 2, facing[j * w + i].w = w1; };
    const auto wall = [&](unsigned x, unsigned y) { for (unsigned j = y; j < y + 3; ++j) for (unsigned i = x; i < x + 3; ++i) shows[j * w + i] = 1, facing[j * w + i].w = 0.1f; };
    thing(20, 20, 0.5f);  // 2 m away: blurred over 24 x 0.25, 6 pixels
    run(stepWas, n, a);
    wall(20, 20), thing(65, 20, 0.375f);  // and 2.67 m away now: 3 pixels
    for (a.pass = 0; a.pass < 3; ++a.pass) run(stepSpread, n, a);
    run(stepOnto, n, a);
    int wrong = 0, near = 0;
    for (int y = 0; y < int(h); ++y)
        for (int x = 0; x < int(w); ++x) {
            const auto from = [&](int at, float far) { const int dx = std::max({at - x, x - at - 2, 0}), dy = std::max({20 - y, y - 22, 0}); return float(dx * dx + dy * dy) < (far + 1.5f) * (far + 1.5f); };
            const bool about = from(20, 6) || from(65, 3);
            near += about, wrong += about != (other[size_t(y) * w + x] == 2);
        }
    expect(!wrong && near > 250, "as far about a thing as it is blurred");
    a.blur = 0;
    run(stepOnto, n, a);
    int sharp = 0;
    for (const unsigned char o : other) sharp += o == 2;
    expect(sharp == 50, "a pixel about it where all is sharp");
}
// And what it uncovers is as far out of focus as the picture about it is, the thing itself sharp; the edge of a shadow as soft as what it falls on.
static void uncoveredSoft() {
    const unsigned w = 120, h = 60, n = w * h;
    std::vector<Four> picture(n), facing(n, Four{0, 0, 1, 0.1f}), onto(n);  // (a wall in stripes two pixels wide, 10 m away, sharp at 4 m: 3.6 pixels)
    std::vector<unsigned> shows(n, 1), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n, 0.5f), was(3 * n), all(3 * 6), deep(n), spread[2] = {std::vector<float>(n), std::vector<float>(n)};
    std::vector<unsigned char> other(n), moved = {0, 1}, touched(n);
    step::Counts counts;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 2, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data(), a.tones = all.data();
    a.blur = 24.0f, a.sharp = 0.25f, a.wasDeep = deep.data(), a.spread[0] = spread[0].data(), a.spread[1] = spread[1].data();
    const auto stripes = [&](unsigned x, unsigned) { const float v = x / 2 % 2 ? 1.0f : 0.0f; return Four{v, v, v, 1}; };
    for (unsigned y = 0; y < h; ++y) for (unsigned x = 0; x < w; ++x) picture[y * w + x] = stripes(x, y);
    const auto thing = [&](unsigned x0, bool is) {
        for (unsigned y = 25; y < 35; ++y) for (unsigned x = x0; x < x0 + 10; ++x) {
            const unsigned p = y * w + x;
            shows[p] = is ? 2 : 1, facing[p].w = is ? 0.25f : 0.1f, picture[p] = is ? Four{(x + y) % 2 ? 0.9f : 0.1f, 0, 0, 1} : stripes(x, y);
        }
    };
    thing(20, true);
    run(stepWas, n, a);
    thing(20, false), thing(80, true);
    // (and a shadow over the right of the wall, its edge at 60)
    for (unsigned y = 0; y < h; ++y) for (unsigned x = 60; x < 75; ++x) { Four& c = picture[y * w + x]; c.x *= 0.5f, c.y *= 0.5f, c.z *= 0.5f, touched[y * w + x] = 1; }
    for (a.pass = 0; a.pass < 3; ++a.pass) run(stepSpread, n, a);
    run(stepOnto, n, a);
    float rough = 0, sharp = 0;
    for (unsigned y = 27; y < 33; ++y)
        for (unsigned x = 22; x < 27; ++x) rough = std::max(rough, std::fabs(onto[y * w + x].x - 0.5f));
    for (unsigned y = 27; y < 33; ++y)
        for (unsigned x = 82; x < 87; ++x) sharp = std::max(sharp, std::fabs(onto[y * w + x].x - onto[y * w + x + 1].x));
    expect(rough < 0.2f, "what a thing uncovers is as blurred as the picture about it");
    expect(sharp > 0.6f, "and the thing is sharp");
    // (.5 before it, .25 in it, and between them no step larger than a third of that from one pixel to the next)
    const auto at = [&](unsigned x) { float v = 0; for (unsigned y = 5; y < 15; ++y) v += onto[y * w + x].x; return v / 10; };
    float step_ = 0;
    for (unsigned x = 52; x < 68; ++x) step_ = std::max(step_, std::fabs(at(x + 1) - at(x)));
    expect(std::fabs(at(50) - 0.5f) < 0.01f && std::fabs(at(68) - 0.25f) < 0.04f, "a shadow out of focus is as dark as it was");
    expect(step_ < 0.09f, "and its edge soft");
    if (step_ >= 0.09f || rough >= 0.2f) { std::printf("step %.3f rough %.3f:", step_, rough); for (unsigned x = 48; x < 76; ++x) std::printf(" %.2f", at(x)); std::printf("\n"); }
}
// A lamp pulled (rhea/DESIGN.md 74) over a wall with a fine pattern, which the picture has a fifth darker than hers, all along: the shadow that was there goes
// and another comes, in the picture's tone and with its pattern; where the lamp does not reach the picture stays; and the lamp itself, seen before the wall.
static void pulled() {
    const unsigned w = 160, h = 60, n = w * h;
    std::vector<Four> picture(n), facing(n, Four{0, 0, 1, 0.1f}), onto(n), ball(8 * 8);
    std::vector<unsigned> shows(n, 1), wasShows(n), wasFaces(n);
    std::vector<float> under(3 * n), was(3 * n), all(3 * 4);
    std::vector<unsigned char> other(n), moved = {0}, touched(n), lamps(n);
    std::vector<float> spread[2] = {std::vector<float>(n), std::vector<float>(n)};
    step::Counts counts;
    step::Lamp seen;
    Args a;
    a.w = w, a.h = h, a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.under = under.data(), a.was = was.data(), a.wasShows = wasShows.data();
    a.wasFaces = wasFaces.data(), a.moved = moved.data(), a.meshes = 1, a.onto = onto.data(), a.other = other.data(), a.counts = &counts, a.touched = touched.data(), a.tones = all.data();
    a.wasLamp = lamps.data(), a.lamps = &seen, a.lampCount = 1, a.spread[0] = spread[0].data(), a.spread[1] = spread[1].data();
    for (Four& c : ball) c = Four{5, 5, 5, 2.0f};  // (a lamp two metres away)
    seen.seen = ball.data();
    const auto grain = [&](unsigned x, unsigned y) { const unsigned k = (x * 7919u + y * 104729u) * 2654435761u; return 0.9f + 0.2f * float(k >> 16 & 1023u) / 1023.0f; };
    // Light from the lamp on the left two thirds; a shadow eight pixels wide, in hers with hard edges, in the picture with soft ones.
    const auto lit = [&](unsigned x, unsigned from, float soft) {
        if (x >= 110) return 0.3f;
        const float in = soft > 0 ? std::min(1.0f, std::max(0.0f, std::max(float(from) - x, float(x) - from - 7) / soft)) : x >= from && x < from + 8 ? 0.0f : 1.0f;
        return 0.3f + 0.3f * in;
    };
    const auto lampAt = [&](unsigned x) { seen.x0 = x, seen.x1 = x + 8, seen.y0 = 4, seen.y1 = 12; };
    const auto draws = [&](unsigned shadow, unsigned lampX) {
        lampAt(lampX);
        for (unsigned y = 0; y < h; ++y)
            for (unsigned x = 0; x < w; ++x) {
                const float v = 0.5f * lit(x, shadow, 0) + (x >= lampX && x < lampX + 8 && y >= 4 && y < 12 ? 5.0f : 0.0f);
                picture[y * w + x] = Four{v, v, v, 1};
            }
    };
    draws(30, 20);
    for (unsigned y = 0; y < h; ++y)
        for (unsigned x = 0; x < w; ++x)
            for (int k = 0; k < 3; ++k) {
                const int dx = std::max({20 - int(x), int(x) - 27, 0}), dy = std::max({4 - int(y), int(y) - 11, 0});
                const float far = std::sqrt(float(dx * dx + dy * dy));
                under[3 * (y * w + x) + k] = 0.8f * grain(x, y) * 0.5f * lit(x, 30, 3) + (far <= 1 ? 5.0f : 0.3f * std::exp(-far / 3));
            }
    run(stepWas, n, a);
    draws(70, 60);
    a.pulled = 1;
    for (unsigned p = 0; p < n; ++p) touched[p] = p % w < 110 ? 1 : 0;
    for (a.pass = 0; a.pass < 3; ++a.pass) run(stepSpread, n, a);
    run(stepOnto, n, a);
    float halo = 0;
    for (unsigned y = 1; y < 16; ++y)
        for (unsigned x = 8; x < 29; ++x) halo = std::max(halo, std::fabs(onto[y * w + x].x / 0.24f - 1));
    std::printf("where the lamp was the wall is off by %.3f\n", halo);
    expect(halo < 0.12f, "nothing is left of the lamp, nor of its halo");
    float off = 0, far = 0, ghost = 0;
    for (unsigned x = 4; x < 104; ++x) {
        float mean = 0;
        for (unsigned y = 28; y < 58; ++y) mean += onto[y * w + x].x / 30.0f;
        const float apart = std::fabs(mean / (0.4f * lit(x, 70, 0)) - 1);
        float& to = x >= 24 && x < 44 ? ghost : x >= 66 && x < 82 ? far : off;
        to = std::max(to, apart);
    }
    std::printf("a lamp pulled: off by %.3f, about its shadows by %.3f; the lamp %.2f, where it was %.2f\n", off, far, onto[8 * w + 64].x, onto[8 * w + 24].x);
    expect(off < 0.04f, "what the lamp lights is in the picture's tone");
    expect(far < 0.1f, "and so is its shadow");
    std::printf("of the shadow that was there %.3f is left\n", ghost);
    expect(ghost < 0.08f, "nothing much is left of the shadow that was there");
    bool same = true;
    for (unsigned y = 0; y < h; ++y)
        for (unsigned x = 110; x < w; ++x) same = same && onto[y * w + x].x == under[3 * (y * w + x)] && !other[y * w + x];
    expect(same, "the picture stays where the lamp does not reach");
    expect(onto[8 * w + 64].x == picture[8 * w + 64].x && onto[8 * w + 24].x < 0.4f, "the lamp itself is where it is now alone");
}
// What a mirror or glass shows by single rays: a lone dark pixel of it takes the mean of those beside it, one of a surface with a colour of its own stays.
static void specks() {
    const unsigned w = 12, h = 6, n = w * h;
    std::vector<Four> bare(n, Four{0.6f, 0.6f, 0.6f, 1}), picture(n), facing(n, Four{0, 0, 1, 1});
    std::vector<unsigned> shows(n, 1);
    std::vector<unsigned char> clear(n, 1);
    Args a;
    a.w = w, a.h = h, a.bare = bare.data(), a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.clear = clear.data();
    const auto dark = [&](unsigned x, unsigned y) { bare[y * w + x] = Four{0.01f, 0.02f, 0.03f, 1}; return y * w + x; };
    const unsigned lone = dark(2, 2), line = dark(6, 1), solid = dark(9, 4), edge = dark(0, 0);
    dark(6, 2), dark(6, 3), clear[solid] = 0;
    const unsigned patch = dark(4, 4);
    dark(5, 4), dark(4, 5), dark(5, 5);
    run(stepOver, n, a);
    expect(picture[lone].x == 0.6f && picture[line].z == 0.6f, "a lone one, and a line of them, as light as what lies beside");
    expect(picture[solid].x == 0.01f && picture[edge].x == 0.01f && picture[patch].y == 0.02f, "and no other");
}
// A shadow that moves over a wall with a faint pattern, drawn on the finished picture of that wall: the picture with the shadow on it, and the pattern as it
// was. A narrow one is followed pixel by pixel wherever it lies, along the grid's rows between two of them as well; a wide one along its edge. trails: and
// what it has nothing to do with is not shaded again (Args::trails), till it comes there, and once more when it has gone on.
static void shadow(bool trails) {
    for (const int shape : {0, 1, 2}) {  // a narrow one aslant, a narrow one along the rows, half the wall
        Args a;
        a.w = 251, a.h = 247, a.step = 4, a.gw = (a.w - 1) / 4 + 2, a.gh = (a.h - 1) / 4 + 2, a.cw = a.gw - 1, a.ch = a.gh - 1;
        for (int k = 0; k < 3; ++k) a.axes[k][k] = 1;
        a.jump = 0.03f, a.crease = 0.8f, a.contrast = 0.12f;
        const size_t nodes = a.gw * a.gh, cells = a.cw * a.ch, pixels = a.w * a.h;
        const auto wall = [](unsigned x, unsigned y, int c) { return 0.4f + 0.02f * float((x * 7 + y * 13) % 5) + 0.1f * c; };
        float by = 0;
        const auto away = [&](float x, float y) { return shape == 0 ? std::fabs(0.8f * x - 0.6f * y - 30.0f - by) : shape == 1 ? std::fabs(y - 122.5f - by) : std::max(0.0f, y - 100.0f - by); };
        bool moved = false;
        size_t stood = 0;
        const auto light = [&](const Ask& q) {
            Lit l;
            if ((q.how & rhealight::MayStay) && shape != 2 && away(q.x, q.y) >= 9) return ++stood, l.flags = rhealight::Same, l;
            l.geom = 0, l.point[2] = -5, l.normal[2] = 1, l.conf = 1, l.flags = rhealight::Seen | rhealight::Found;
            const bool dark = moved && away(q.x, q.y) < (shape == 2 ? 1.0f : 0.8f);
            if (moved) l.flags |= rhealight::Stood | (dark ? rhealight::Touched : 0u) | (shape == 2 || away(q.x, q.y) < 9 ? rhealight::Near : 0u);
            for (int c = 0; c < 3; ++c) l.mul[c] = wall(unsigned(q.x), unsigned(q.y), c), l.fit[c] = 2, l.lit[c] = dark ? 0.6f : 2.0f;
            return l;
        };
        std::vector<Ask> gridAsks(nodes), asks(pixels);
        std::vector<Lit> grid(nodes), lit(pixels);
        std::vector<Node> nodesAre(nodes);
        std::vector<Four> bare(pixels), picture(pixels), facing(pixels), onto(pixels);
        std::vector<float> fade(nodes), was(3 * pixels), under(3 * pixels);
        std::vector<unsigned> shows(pixels), wasShows(pixels), wasFaces(pixels), behindAt(cells), kept(pixels);
        std::vector<unsigned char> cell(cells), kinds(nodes), touched(pixels), other(pixels), stays = {0};
        std::vector<unsigned short> cellRanks(cells), ranks = {0, 0};
        std::vector<float> tones(2 * 6);
        a.tones = tones.data();
        step::Counts counts;
        a.gridLit = grid.data(), a.nodes = nodesAre.data(), a.fadeAt[0] = fade.data(), a.cells = cell.data(), a.kinds = kinds.data(), a.cellRanks = cellRanks.data(), a.ranks = ranks.data(), a.rankCount = 2;
        a.bare = bare.data(), a.picture = picture.data(), a.facing = facing.data(), a.shows = shows.data(), a.counts = &counts, a.behindAt = behindAt.data(), a.touched = touched.data();
        a.was = was.data(), a.wasShows = wasShows.data(), a.wasFaces = wasFaces.data(), a.under = under.data(), a.onto = onto.data(), a.other = other.data(), a.moved = stays.data(), a.meshes = 1;
        a.glass = 1, a.slopeMost = 1;  // (a lens before it that lets half of it through)
        for (auto& k : a.through) k[0] = k[1] = k[2] = 0.5f;
        a.asks = gridAsks.data(), run(stepAsks, nodes, a);
        for (size_t p = 0; p < pixels; ++p)
            for (int c = 0; c < 3; ++c) under[3 * p + c] = wall(unsigned(p % a.w), unsigned(p / a.w), c);
        size_t points = 0;
        if (trails) a.kept = kept.data();
        for (const int turn : {0, 1, 2, 3}) {
            const bool second = turn;
            moved = second, by = turn == 2 ? 31.0f : turn == 3 ? 33.0f : 0.0f, counts = step::Counts{}, a.trails = trails ? 1 + second : 0, stood = 0;
            a.asks = gridAsks.data(), run(stepStays, nodes, a);
            for (size_t k = 0; k < nodes; ++k) {
                expect(bool(gridAsks[k].how & rhealight::Leaves) == (trails && !second) && bool(gridAsks[k].how & rhealight::OfGrid) == trails, "how the grid is asked for");
                if (const Lit l = light(gridAsks[k]); l.flags != rhealight::Same) grid[k] = l;  // (else what it was lies there)
            }
            run(stepNodes, nodes, a), run(stepShares, nodes, a), run(stepColours, nodes, a), run(stepCells, cells, a);
            std::vector<step::Detail> details;
            points = 0;
            for (unsigned c = 0; c < cells; ++c) {
                const unsigned x0 = c % a.cw * 4, y0 = c / a.cw * 4;
                if (x0 >= a.w || y0 >= a.h || !(cell[c] & step::CellBits)) continue;
                details.push_back({c, unsigned(points)}), points += size_t(std::min(4u, a.w - x0)) * std::min(4u, a.h - y0);
            }
            a.asks = asks.data(), a.details = details.data(), a.count = unsigned(details.size());
            run(stepDetails, details.size() * 16, a);
            for (size_t k = 0; k < points; ++k) lit[k] = light(asks[k]);
            a.lit = lit.data(), a.count = unsigned(points);
            run(stepSmooth, pixels, a), run(stepLay, points, a), run(stepOver, pixels, a);
            second ? run(stepOnto, pixels, a) : run(stepWas, pixels, a);
            if (!second) {
                expect(!points, "a faint pattern is no detail");
                continue;
            }
            size_t off = 0, told = 0, dark = 0;
            for (size_t p = 0; p < pixels; ++p) {
                const float x = float(p % a.w) + 0.5f, y = float(p / a.w) + 0.5f;
                const bool in = away(x, y) < (shape == 2 ? 1.0f : 0.8f);
                const float want = under[3 * p] * (in ? 0.3f : 1.0f);
                dark += in, off += std::fabs(onto[p].x - want) > 0.002f * want, told += in && other[p] != 2;
            }
            std::printf("a shadow on a wall: %zu of its %zu pixels not as they should be, %zu asked for one by one, %u nodes near, %zu stayed\n", off, dark, points, counts.beside, stood);
            expect(!off && !told, "the picture with the shadow on it");
            expect(points >= 250 && points < pixels / 8, "and no more asked for than it takes");
            expect((counts.beside > step::NearMost) == (shape == 2), "a narrow one's is near few places");
            expect(trails && shape != 2 ? stood > 0.7 * nodes : !stood, "what it has nothing to do with stays");
        }
    }
}
// The boxes round what bent of a mesh.
static void bent() {
    const unsigned count = 5000;
    std::mt19937 at(5);
    std::uniform_real_distribution<float> u(-3.0f, 3.0f);
    std::vector<float> now(9 * count), was;
    std::vector<unsigned> triangles(3 * count);
    for (float& v : now) v = u(at);
    for (unsigned k = 0; k < 3 * count; ++k) triangles[k] = k;
    was = now;
    for (unsigned k = 1200; k < 1900; ++k) now[9 * k + 4] += 0.5f;  // (a corner of each of these)
    std::vector<int> least(step::BentRuns * 12);
    std::vector<rhealight::Bounds> is(step::BentRuns), had(step::BentRuns);
    step::Bent a;
    a.now = now.data(), a.was = was.data(), a.triangles = triangles.data(), a.count = count, a.least = least.data(), a.boxNow = is.data(), a.boxWas = had.data();
    run(stepBentNone, step::BentRuns * 12, a), run(stepBent, count, a), run(stepBentSaid, step::BentRuns * 2, a);
    for (unsigned r = 0; r < step::BentRuns; ++r) {
        float lo[2][3], hi[2][3];
        for (auto* v : {lo[0], lo[1]}) std::fill_n(v, 3, 1e30f);
        for (auto* v : {hi[0], hi[1]}) std::fill_n(v, 3, -1e30f);
        for (unsigned k = 1200; k < 1900; ++k)
            if (size_t(k) * step::BentRuns / count == r)
                for (int c = 0; c < 9; ++c) {
                    lo[0][c % 3] = std::min(lo[0][c % 3], now[9 * k + c]), hi[0][c % 3] = std::max(hi[0][c % 3], now[9 * k + c]);
                    lo[1][c % 3] = std::min(lo[1][c % 3], was[9 * k + c]), hi[1][c % 3] = std::max(hi[1][c % 3], was[9 * k + c]);
                }
        for (int q = 0; q < 2; ++q) {
            const rhealight::Bounds& b = q ? had[r] : is[r];
            if (lo[q][0] > hi[q][0]) { expect(b.lo[0] > b.hi[0], "no box round what lies where it lay"); continue; }
            for (int i = 0; i < 3; ++i) expect(b.lo[i] < lo[q][i] && b.lo[i] > lo[q][i] - 0.01f && b.hi[i] > hi[q][i] && b.hi[i] < hi[q][i] + 0.01f, "a box round a run of what bent");
        }
    }
}
int main(int, char** given) {
    broad(), paint(given[1]), view(), laid(), tones(), uncovered(), blurred(), uncoveredSoft(), pulled(), specks(), shadow(false), shadow(true), bent();
    std::printf("%s\n", bad ? "BAD" : "ALL RIGHT");
    return bad != 0;
}
'''


def text(path):
    return path.read_text(encoding='utf-8')


class Kernels(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'no compiler here')
    def test_what_they_make(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'check.cc', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-mavx', '-mno-fma', '-I', str(XPU2), '-I', str(ROOT / 'rhea'), '-I', str(ROOT / 'moonlightipr/session'), str(source), '-o', str(program)],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-4000:])
            done = subprocess.run([str(program), str(Path(folder) / 'table.mlt')], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertIn('ALL RIGHT', done.stdout)


class Wired(unittest.TestCase):
    def test_every_kernel_is_asked_for_by_its_name(self):
        made = re.findall(r'__global__ void (\w+)\((?:Args|step::Bent) a\)', text(XPU2 / 'async_step.cu'))
        host = text(XPU2 / 'step_card.h')
        names = re.search(r'names\[Kernels\] = \{(.*?)\};', host, re.S).group(1)
        self.assertEqual(sorted(made), sorted(re.findall(r'"(\w+)"', names)))
        kinds = re.search(r'enum Kernel \{(.*?)Kernels \};', host, re.S).group(1)
        # (In one order: a kernel's place among the names is its number.)
        self.assertEqual(['step' + k for k in re.findall(r'\w+', kinds)], re.findall(r'"(\w+)"', names))

    def test_all_of_its_memory_is_given_back_where_the_card_is_full(self):
        host = text(XPU2 / 'step_card.h')
        kept = ', '.join(re.search(r'    B (%s,.*?);' % first, host, re.S).group(1) for first in ('gridAsks', 'underOn'))
        names = re.sub(r'(\w+)\[2\]', r'\1[0], \1[1]', kept)
        given = re.search(r'return \{(&gridAsks.*?)\};', host, re.S).group(1)
        self.assertEqual(sorted(re.findall(r'[\w\[\]]+', names)), sorted(re.findall(r'&([\w\[\]]+)', given)))
        self.assertIn('noRoom = true', host)

    def test_it_ships_and_is_no_shader(self):
        session, build = text(XPU2 / 'xpu2_session.cc'), text(XPU2 / 'build_session.py')
        self.assertIn('folder / "step" / "async_step.ptx"', session)
        self.assertEqual(build.count("'step/async_step.ptx'"), 2)  # copied beside the program, and in its record
        # (The mark of what OptiX has compiled is made of its programs alone: these kernels have nobody compile shaders again.)
        mark = session[session.index('ShaderStamp shaderStamp('):session.index('fs::path shaderMark(')]
        self.assertNotIn('p.step', mark)
        self.assertNotIn('optix', text(XPU2 / 'async_step.cu').lower().replace('compiled by optix', ''))

    def test_what_the_processor_reads_is_brought_home_first(self):
        realtime = text(ROOT / 'rhea/rhea_realtime.h')
        for name in ('void layDepths()', 'double doubted()', 'std::vector<unsigned> unknownSamples(', 'void dumpPhaseOne('):
            body = realtime[realtime.index(name):]
            self.assertIn('home();', body[:body.index('\n    }\n')], name)
        # XPU2's frame folds the last picture in on threads of its own: home before it begins.
        session = text(XPU2 / 'xpu2_session.cc')
        self.assertLess(session.index('rheaView.home(), rheaView.layAhead();'), session.index('// Said for every scene sent while it holds'))


if __name__ == '__main__':
    unittest.main()
