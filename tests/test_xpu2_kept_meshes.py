# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's kept tessellations on the disk (xpu2/interactive/kept_meshes.h; the user, 2026-12-30: "yes try compressing the prepared meshes"):
packed, and read back as they were; those of 0.6.6 read as well, and packed while the session rests; one that is not whole is known for it."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include "packed_runs.h"
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <exception>
#include <filesystem>
#include <fstream>
#include <functional>
#include <future>
#include <map>
#include <mutex>
#include <random>
#include <set>
#include <sstream>
#include <thread>
namespace xpu2::interactive::cpu {
struct V3 { float x, y, z; };
struct Tri { unsigned a, b, c; };
struct Attr { unsigned key, at; };
struct MeshData {  // as much of cpu_scene.h's as the files hold, or as is asked of a mesh before it is kept
    std::string name, displacementKey;
    std::vector<V3> positions, normals, dpds, dpdt;
    std::vector<Tri> triangles;
    std::vector<float> uvs, primData;
    std::vector<Attr> prims;
    std::vector<unsigned> polyVertices;
    std::vector<std::vector<V3>> steps;
    float worldToObject[12] = {};
    unsigned normalRate = 0, uvRate = 0, points = 0, curveBasis = 0;
    bool instanced = false, gate = false;
    double madeSeconds = 5;
};
static std::filesystem::path folder;
inline std::filesystem::path geometryCacheFolder() { return folder; }
struct GeometryCacheCounts {
    std::atomic<unsigned> reused{0}, saved{0};
    std::atomic<size_t> reusedBytes{0};
    std::mutex lock;
    std::set<std::filesystem::path> broken;
};
inline GeometryCacheCounts& geometryCacheCounts() { static GeometryCacheCounts c; return c; }
#include "mesh_shapes.h"
inline MeshShapes& meshShapes() { static MeshShapes s; return s; }
#include "kept_meshes.h"
}
using namespace xpu2::interactive::cpu;
namespace fs = std::filesystem;
static int wrong = 0;
static void need(bool v, const std::string& what) { if (!v) { std::printf("WRONG: %s\n", what.c_str()); ++wrong; } }

static std::shared_ptr<MeshData> sheet(const std::string& name, unsigned side, unsigned seed) {
    auto m = std::make_shared<MeshData>();
    std::mt19937 chance(seed);
    m->name = name, m->displacementKey = "3:Noise" + std::to_string(seed) + ";", m->normalRate = 2 + seed % 2, m->uvRate = 3, m->instanced = seed % 3 == 0;
    for (float& v : m->worldToObject) v = float(chance()) * 1e-9f;
    const unsigned row = side + 1;
    for (unsigned y = 0; y < row; ++y) for (unsigned x = 0; x < row; ++x) {
        m->positions.push_back({float(x) * .01f, float(chance() % 1000) * 1e-5f, float(y) * .01f});
        m->normals.push_back({float(chance() % 100) * 1e-4f, 1, 0});
        m->uvs.push_back(float(x) / float(side)), m->uvs.push_back(float(y) / float(side));
        if (seed % 2) m->dpds.push_back({1, 0, float(x)}), m->dpdt.push_back({0, 1, float(y)}); }
    for (unsigned y = 0; y < side; ++y) for (unsigned x = 0; x < side; ++x) {
        const unsigned a = y * row + x;
        m->triangles.push_back({a, a + 1, a + row}), m->triangles.push_back({a + 1, a + row + 1, a + row});
        for (unsigned c : {a, a + 1, a + row, a + 1, a + row + 1, a + row}) m->primData.push_back(float(c % row) * .1f), m->primData.push_back(float(c / row) * .1f);
        for (unsigned c : {a, a + 1, a + row + 1, a + row}) m->polyVertices.push_back(c); }
    m->prims = {{seed, 0}, {seed + 1, 12}};
    return m;
}
template <class T> static bool alike(const std::vector<T>& a, const std::vector<T>& b) { return a.size() == b.size() && (a.empty() || !std::memcmp(a.data(), b.data(), a.size() * sizeof(T))); }
static bool same(const MeshData& a, const MeshData& b) {
    return alike(a.positions, b.positions) && alike(a.triangles, b.triangles) && alike(a.normals, b.normals) && alike(a.uvs, b.uvs) && alike(a.prims, b.prims) &&
           alike(a.primData, b.primData) && alike(a.polyVertices, b.polyVertices) && alike(a.dpds, b.dpds) && alike(a.dpdt, b.dpdt) && a.normalRate == b.normalRate &&
           a.uvRate == b.uvRate && a.instanced == b.instanced && !std::memcmp(a.worldToObject, b.worldToObject, sizeof a.worldToObject); }
static fs::path at(const std::string& key) { return folder / (key + ".x2g"); }
static std::string bytes(const fs::path& p) { std::ifstream f(p, std::ios::binary); return {std::istreambuf_iterator<char>(f), {}}; }
static void put(const fs::path& p, const std::string& v) { std::ofstream f(p, std::ios::binary | std::ios::trunc); f.write(v.data(), std::streamsize(v.size())); }
static unsigned form(const std::string& key) { const std::string v = bytes(at(key)); unsigned f = 0; if (v.size() >= 8) std::memcpy(&f, v.data() + 4, 4); return f; }
// A file as 0.6.6 wrote it, by hand.
static std::string before(const MeshData& m) {
    std::string v; const auto raw = [&](const void* p, size_t n) { v.append(static_cast<const char*>(p), n); };
    const auto array = [&](const auto& a) { const unsigned long long n = a.size(); raw(&n, 8); raw(a.data(), a.size() * sizeof a[0]); };
    const unsigned head[5] = {0x58324743u, 1u, m.normalRate, m.uvRate, m.instanced ? 1u : 0u};
    raw(head, sizeof head), raw(m.worldToObject, sizeof m.worldToObject);
    array(m.positions), array(m.triangles), array(m.normals), array(m.uvs), array(m.prims), array(m.primData), array(m.polyVertices), array(m.dpds), array(m.dpdt), array(m.displacementKey);
    return v; }
static std::shared_ptr<MeshData> load(const std::string& key, bool* broken = nullptr) {
    KeptReads reads;
    auto m = loadGeometry(key, "of " + key, reads);
    try { reads.finish(); } catch (const KeptBroken&) { if (broken) *broken = true; return nullptr; }
    return m; }
// What was given to the writer so far is done, and the folder looked over after it.
static void settle() { for (int k = 0; k < 2; ++k) { std::promise<void> done; cacheWrite([&] { done.set_value(); }); done.get_future().wait(); } }
static bool halves() { for (const auto& e : fs::directory_iterator(folder)) if (e.path().extension() == ".part") return true; return false; }

// The small ones of a scene in one file (KeptBundle): read from there where their own files are gone, each as it was.
static void bundle() {
    _wputenv_s(L"XPU2_SESSION_FILES_NOTE", (folder / "scene.files").c_str());
    std::vector<std::shared_ptr<MeshData>> meshes; std::vector<std::pair<std::string, uint64_t>> small; const auto name = [](unsigned k) { return "part" + std::to_string(k); };
    for (unsigned k = 0; k < 30; ++k) { meshes.push_back(sheet("p", 2 + k * 3, 500 + k)); if (k % 4) saveGeometry(name(k), meshes.back()); else put(at(name(k)), before(*meshes.back())); }
    settle(); const fs::path place = KeptBundle::place(), aside = folder / "aside";
    for (unsigned k = 0; k < 30; ++k) small.emplace_back(name(k), fs::file_size(at(name(k))));
    KeptBundle::write({small.begin(), small.begin() + 5}); need(!fs::exists(place), "none for five of them");
    KeptBundle::write(small); need(fs::exists(place), "one file for thirty");
    const std::string whole = bytes(place); fs::last_write_time(place, fs::file_time_type::clock::now() - std::chrono::hours(5)); const auto when = fs::last_write_time(place);
    KeptBundle::write(small); need(fs::last_write_time(place) == when, "not written where it is there");
    // One of them spoiled in it: known, the bundle let go of, and that mesh read from its own file.
    { std::string v = whole; const size_t at7 = v.size() - 3000; v[at7] = char(v[at7] ^ 64); put(place, v); }
    fs::create_directories(aside); for (unsigned k = 0; k < 29; ++k) fs::rename(at(name(k)), aside / name(k));   // (the last mesh, the largest, is where the byte is)
    bool broken = false; need(!load(name(29), &broken) && broken && !fs::exists(place) && fs::exists(at(name(29))), "a spoiled one is known, its own file left");
    { const auto r = load(name(29)); need(r && same(*r, *meshes[29]), "and read from its own file"); }
    for (int turn = 0; turn < 3; ++turn) { KeptReads reads; std::vector<std::shared_ptr<MeshData>> r; for (unsigned k = 0; k < 29; ++k) r.push_back(loadGeometry(name(k), "p", reads));
        reads.finish(); for (unsigned k = 0; k < 29; ++k) need(r[k] && same(*r[k], *meshes[k]), "from the bundle " + std::to_string(k)); }
    keptBundle().letGo(); need(!load(name(3)), "let go of: its own file, which is gone");
    for (unsigned k = 0; k < 29; ++k) fs::rename(aside / name(k), at(name(k)));
    { const auto r = load(name(3)); need(r && same(*r, *meshes[3]), "and there again"); }
    // Lists that are not whole say so.
    for (size_t n : {size_t(0), size_t(11), size_t(40), whole.size() - 1}) { put(place, whole.substr(0, n)); std::ifstream f(place, std::ios::binary); std::vector<std::pair<std::string, uint64_t>> in;
        need(!KeptBundle::list(f, n, in), "cut short at " + std::to_string(n)); }
    put(place, "x"), KeptBundle::write(small); need(bytes(place) == whole, "made anew");
    fs::remove(at(name(4))), fs::remove(place), KeptBundle::write(small); need(!fs::exists(place) && !halves(), "not made where one of them is gone");
    _wputenv_s(L"XPU2_SESSION_FILES_NOTE", L"");
}

int main(int, char** argv) {
    folder = fs::u8path(argv[1]);
    fs::create_directories(folder);
    bundle();
    // Kept: packed, a good deal smaller, and read back as it was.
    for (unsigned side : {1u, 9u, 300u}) {
        const std::string key = "new" + std::to_string(side); const auto m = sheet(key, side, side);
        saveGeometry(key, m), settle();
        need(form(key) == GeometryFilePacked, key + " is packed"); const auto r = load(key); need(r && same(*r, *m), key + " as it was");
        if (side == 300) need(bytes(at(key)).size() * 2 < before(*m).size(), "half as large at the most"); }
    // Kept by 0.6.6: read, left alone while the session works, and packed while it rests. What a session that was ended left half
    // written goes in time.
    const auto big = sheet("big", 700, 4);
    put(at("old"), before(*big)), put(folder / "yesterday.part", "x"), put(folder / "now.part", "x");
    fs::last_write_time(folder / "yesterday.part", fs::file_time_type::clock::now() - std::chrono::hours(20));
    auto held = load("old"); need(held && same(*held, *big), "0.6.6's as it was"); settle();
    need(bytes(at("old")) == before(*big), "0.6.6's left alone"); need(!fs::exists(folder / "yesterday.part") && fs::exists(folder / "now.part"), "halves of yesterday go");
    fs::remove(folder / "now.part");
    // A command that comes stops it in the middle; the next rest has it done.
    atRest(true); std::this_thread::sleep_for(std::chrono::milliseconds(15)); atRest(false); settle();
    need(form("old") == GeometryFilePlain && bytes(at("old")) == before(*big) && !halves(), "stopped by a command, as it was");
    atRest(true), settle(), atRest(false);
    need(form("old") == GeometryFilePacked && !halves(), "packed at rest"); { const auto r = load("old"); need(r && same(*r, *big), "packed at rest, as it was"); }
    { std::lock_guard<std::mutex> g(plainMeshes().lock); need(plainMeshes().left.empty(), "nothing left to pack"); }
    // One the scene has let go of stays as it is; one that two meshes have is written once.
    const auto small = sheet("small", 40, 6);
    put(at("gone"), before(*small)), put(at("two"), before(*small)); load("gone"); { const auto a = load("two"), b = load("two"); atRest(true), settle(), atRest(false); }
    need(form("gone") == GeometryFilePlain && form("two") == GeometryFilePacked, "the one let go of stays"); { const auto r = load("two"); need(r && same(*r, *small), "two's"); }
    // Another session wrote it anew after its head was read: it is read as what it is now.
    { KeptReads reads; auto k = std::make_shared<KeptMesh>(); k->mesh = std::make_shared<MeshData>(); k->path = at("two"), k->key = "two", k->plain = true; const auto m = k->mesh;
      reads.add(k); reads.finish(); need(alike(m->positions, small->positions) && alike(m->primData, small->primData), "written anew meanwhile"); }
    // A session that ends while it writes: all of it there, as 0.6.6 wrote it where there was no time for packing, and soon.
    std::vector<std::shared_ptr<MeshData>> many; for (unsigned k = 0; k < 12; ++k) many.push_back(sheet("end" + std::to_string(k), 200 + k, k)), saveGeometry("end" + std::to_string(k), many[k]);
    finishGeometryCache(); unsigned plain = 0;
    for (unsigned k = 0; k < 12; ++k) { const std::string key = "end" + std::to_string(k); if (form(key) == GeometryFilePlain) ++plain, need(bytes(at(key)) == before(*many[k]), key + " is 0.6.6's file");
        const auto r = load(key); need(r && same(*r, *many[k]), key + " as it was"); }
    need(plain >= 6 && !halves(), "a session that ends does not wait for packing"); std::printf("ended with %u of 12 plain\n", plain);
    // A scene's: many at once, of both forms.
    for (unsigned k = 0; k < 40; ++k) { many.push_back(sheet("m", 3 + k * 5, 100 + k)); const std::string key = "scene" + std::to_string(k);
        if (k % 3) saveGeometry(key, many.back()); else put(at(key), before(*many.back())); }
    settle();
    for (int turn = 0; turn < 6; ++turn) { KeptReads reads; std::vector<std::shared_ptr<MeshData>> r; for (unsigned k = 0; k < 40; ++k) r.push_back(loadGeometry("scene" + std::to_string(k), "s", reads));
        reads.finish(); for (unsigned k = 0; k < 40; ++k) need(r[k] && same(*r[k], *many[12 + k]), "a scene's mesh " + std::to_string(k)); }
    // Not whole: cut short, its end never written (noughts), or spoiled in one bit of what its arrays are. Known, let go of, and not asked for again.
    saveGeometry("frail", small), settle(); const std::string whole = bytes(at("frail")); unsigned known = 0, unharmed = 0; std::mt19937 chance(3);
    const auto test = [&](const std::string& v, bool must, const std::string& what) {
        geometryCacheCounts().broken.clear(); put(at("frail"), v); bool broken = false; const auto r = load("frail", &broken);
        if (!r) { ++known; if (broken) need(!fs::exists(at("frail")) && geometryCacheCounts().broken.count(at("frail")) == 1 && !loadGeometry("frail", "s", *std::make_unique<KeptReads>()), "let go of"); }
        else { ++unharmed; need(!must && same(*r, *small), what); } };
    for (size_t n = 0; n < whole.size(); n += 1 + n / 12) { test(whole.substr(0, n), true, "cut short at " + std::to_string(n)); test(whole.substr(0, n) + std::string(whole.size() - n, '\0'), true, "noughts from " + std::to_string(n)); }
    for (size_t n = 1; n < 40; ++n) test(whole.substr(0, whole.size() - n), true, "cut short by " + std::to_string(n)), test(whole.substr(0, whole.size() - n) + std::string(n, '\0'), true, "the last " + std::to_string(n) + " noughts");
    for (int turn = 0; turn < 200; ++turn) { std::string v = whole; const size_t n = size_t(KeptHead) + chance() % (v.size() - size_t(KeptHead)); v[n] = char(v[n] ^ (1 << chance() % 8)); test(v, false, "spoiled at " + std::to_string(n)); }
    std::printf("known %u, unharmed %u\n", known, unharmed); need(known > 350 && unharmed < 60, "most are known");
    geometryCacheCounts().broken.clear(); put(at("frail"), whole); { const auto r = load("frail"); need(r && same(*r, *small), "whole again"); }
    finishGeometryCache(); need(!halves(), "no halves left");
    std::printf(wrong ? "%d wrong\n" : "all as they were\n", wrong); return wrong ? 1 : 0;
}
'''


@unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'Requires the toolchain')
class KeptMeshes(unittest.TestCase):
    def test_the_files(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'kept.cc', Path(folder) / 'kept.exe'
            source.write_text(PROGRAM, encoding='utf-8', newline='\n')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(SOURCE), str(source), '-o', str(program), '-lzstd'],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            ran = subprocess.run([str(program), str(Path(folder) / 'cache')], env=env, capture_output=True, text=True, timeout=400)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-500:])
            self.assertIn('all as they were', ran.stdout)
            if os.environ.get('MOONRAY_TEST_SAYS'): print(ran.stdout)


class Session(unittest.TestCase):
    def test_a_mesh_kept_before_is_found_still(self):
        # The key's version is the tessellation's, not the file's form: with that in it every mesh kept so far would be made again.
        self.assertIn('constexpr uint32_t GeometryCacheVersion = 1u;', (SOURCE / 'kept_meshes.h').read_text(encoding='utf-8'))
        scene = (SOURCE / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('const uint32_t version=GeometryCacheVersion;k.add(&version,4);', scene[scene.index('inline std::string geometryKey('):][:600])

    def test_it_packs_a_second_after_its_picture_and_until_a_command(self):
        session = (SOURCE / 'xpu2_session.cc').read_text(encoding='utf-8')
        done, rest, over, read = (session.index(words) for words in ('event(complete ? "DONE" : "CANCELED", id);', 'if (tick == 50) cpu::atRest(true);', 'cpu::atRest(false);',
                                                                    'std::string mode_, delta, full;'))
        self.assertLess(done, rest)
        self.assertLess(rest, over)
        self.assertLess(over, read)
        self.assertIn('for (int tick = 0; !waiting(); ++tick) {', session[done:rest])

    def test_it_is_linked_with_zstandard(self):
        for name in ('build_session.py', 'build_async.py'):
            self.assertIn("'-lzstd'", (SOURCE / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
