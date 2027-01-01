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
#include "async_step.cu"
#include "wide_light.h"
#include "display_lut.h"
static void run(void (*kernel)(Args), size_t threads, const Args& a) { for (size_t k = 0; k < threads; ++k) blockIdx.x = unsigned(k), kernel(a); }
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
int main(int, char** given) {
    broad(), paint(given[1]), view();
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
        made = re.findall(r'__global__ void (\w+)\(Args a\)', text(XPU2 / 'async_step.cu'))
        host = text(XPU2 / 'step_card.h')
        names = re.search(r'names\[Kernels\] = \{(.*?)\};', host, re.S).group(1)
        self.assertEqual(sorted(made), sorted(re.findall(r'"(\w+)"', names)))
        kinds = re.search(r'enum Kernel \{(.*?)Kernels \};', host, re.S).group(1)
        # (In one order: a kernel's place among the names is its number.)
        self.assertEqual(['step' + k for k in re.findall(r'\w+', kinds)], re.findall(r'"(\w+)"', names))

    def test_all_of_its_memory_is_given_back_where_the_card_is_full(self):
        host = text(XPU2 / 'step_card.h')
        kept = re.search(r'    B (gridAsks,.*?);', host, re.S).group(1)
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
        self.assertLess(session.index('rheaView.home();'), session.index('// Said for every scene sent while it holds'))


if __name__ == '__main__':
    unittest.main()
