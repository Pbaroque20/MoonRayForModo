// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The radiance cache on disk (rhea/object_warp.h ObjectStore::save / load, file form 3): a store's cells written and read
// back with the records beside them, its view-dependent light (Extra) and the sparse cache's slopes (Grad), each cell
// found again by its key with the same bytes. Built by rhea/tools/build_store_cache_test.py; prints JSON lines, exits
// non-zero on a failed check.
#include "object_warp.h"

#include <cmath>
#include <cstdio>
#include <cstring>

namespace rhea {
struct StoreTest {
    static int run() {
        int failed = 0;
        auto check = [&](const char* name, bool ok) {
            std::printf("{\"check\": \"%s\", \"ok\": %s}\n", name, ok ? "true" : "false");
            if (!ok) ++failed;
        };
        ObjectStore a;
        a.op.sparse = true, a.op.byObject = true;
        const int n = 300;
        for (int k = 0; k < n; ++k) {
            surface::V3 p{float(k) * 0.37f, float(k % 17) * 0.21f, float(k % 5) * 1.3f};
            auto& e = a.light.slot(p, k % 4, k % 6, std::uint32_t(k % 3));
            for (int q = 0; q < ObjectStore::NB; ++q) e.v[q] = float(k * 10 + q) * 0.125f;
            const size_t at = a.light.last;
            for (int q = 0; q < ObjectStore::NV - ObjectStore::NB; ++q) a.light.more(at).v[q] = float(k + q) * 0.5f;
            for (int q = 0; q < 18; ++q) a.light.slope(at).s[q] = float(k) * 0.01f + float(q);
            if (k % 7 == 0) {
                auto& f = a.fine.slot(p, (k % 4) - 1, k % 6, std::uint32_t(k % 3));
                for (int q = 0; q < ObjectStore::NB; ++q) f.v[q] = float(k + q);
            }
        }
        std::FILE* f = std::tmpfile();
        check("saved", f && a.save(f));
        if (!f) return 1;
        std::rewind(f);
        ObjectStore b;
        b.op = a.op;
        check("loaded", b.load(f));
        std::fclose(f);
        check("same cell counts", b.light.used == a.light.used && b.fine.used == a.fine.used);
        check("extras and slopes kept", b.light.extras.size() == b.light.slots.size() && b.light.grads.size() == b.light.slots.size());
        check("no slopes made for the albedo table", b.fine.grads.empty() && b.fine.extras.empty());
        bool same = true;
        for (const ObjectStore::Table* t : {&a.light, &a.fine})
            for (size_t i = 0; i < t->slots.size(); ++i) {
                const auto& e = t->slots[i];
                if (!e.full) continue;
                const ObjectStore::Table& u = t == &a.light ? b.light : b.fine;
                const auto* g = u.find(e.x, e.y, e.z, e.level, e.bin, e.obj);
                if (!g || std::memcmp(g->v, e.v, sizeof e.v) != 0) {
                    same = false;
                    continue;
                }
                const size_t j = size_t(g - u.slots.data());
                if (t == &a.light && (std::memcmp(&u.extras[j], &t->extras[i], sizeof t->extras[i]) != 0 ||
                                      std::memcmp(&u.grads[j], &t->grads[i], sizeof t->grads[i]) != 0))
                    same = false;
            }
        check("every cell back with its sums, extras and slopes", same);
        // A store that never learned slopes (sparse off) is written without them, and reads back without them.
        ObjectStore c;
        surface::V3 p{1, 2, 3};
        c.light.slot(p, 0, 0, 0).v[ObjectStore::VW] = 1;
        std::FILE* g = std::tmpfile();
        check("dense saved", g && c.save(g));
        if (!g) return 1;
        std::rewind(g);
        ObjectStore d;
        check("dense loaded", d.load(g));
        std::fclose(g);
        check("dense has no slopes", d.light.grads.empty() && d.light.used == 1);

        // SHaRC-style learning (ObjectStore::addPoints, DESIGN.md 49): a path vertex the picture never showed is found by
        // a lookup where it lies, its light as recorded. A pinhole camera at the origin looking down -z, 64 x 64 pixels.
        surface::Camera cam{};
        cam.type = surface::CameraPerspective;
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) cam.cameraToRender.m[i][j] = cam.camera2Render.m[i][j] = cam.render2World.m[i][j] = float(i == j);
        const float raster[4][4] = {{1.0f / 32, 0, 0, 0}, {0, -1.0f / 32, 0, 0}, {0, 0, 1, 0}, {-1, 1, 0, 1}};
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) cam.rasterToCamera.m[i][j] = raster[i][j];
        View view;
        check("points: the test camera", view.init(cam, 64, 64));
        ObjectStore s;
        xpu2::interactive::rheapoints::Point pts[2] = {};
        const float L[3] = {0.5f, 0.25f, 0.125f};
        pts[0].p[0] = 0.3f, pts[0].p[1] = -0.2f, pts[0].p[2] = -5.0f;
        pts[0].n[2] = 1.0f;
        for (int k = 0; k < 3; ++k) pts[0].L[k] = L[k];
        pts[0].obj = 4;
        pts[1] = pts[0];
        pts[1].L[1] = std::nanf("");  // not finite: left out
        check("points: one taken, the broken one left out", s.addPoints(view, pts, 2, 1.0f) == 1 && s.pointsAdded == 1);
        float rgb[3] = {0, 0, 0}, confidence = 0;
        const surface::V3 at{pts[0].p[0], pts[0].p[1], pts[0].p[2]};
        const double foot = ObjectStore::footprint(view, ObjectStore::pixelAngle(view), 5.0);
        const bool found = s.lookup(at, D3{0, 0, 1}, D3{0.3, -0.2, -5.0}, foot, rgb, confidence);
        bool close = found;
        for (int k = 0; k < 3; ++k) close = close && std::fabs(rgb[k] - L[k]) <= 1e-3f * (L[k] + 1e-3f);
        check("points: found where it lies, its light as recorded", close);
        // Behind the camera (no depth): sized by its distance, still taken.
        pts[0].p[2] = 5.0f;
        check("points: one behind the camera taken too", s.addPoints(view, pts, 1, 1.0f) == 1);

        // An item moved (ObjectStore::moveObject, DESIGN.md 53): its object's light found where it now is, not where it was.
        {
            ObjectStore mv;
            mv.op.byObject = true;
            pts[0].p[2] = -5.0f;
            check("move: its light learnt", mv.addPoints(view, pts, 1, 1.0f) == 1);
            float got[3] = {0, 0, 0}, conf = 0;
            check("move: found before, where it was", mv.lookup(at, D3{0, 0, 1}, D3{0.3, -0.2, -5.0}, foot, got, conf, nullptr, -1, 4));
            // Turned a quarter about y (its normal +z to +x) and moved 2 along x.
            const double m[4][3] = {{0, 0, -1}, {0, 1, 0}, {1, 0, 0}, {2, 0, 0}};
            check("move: cells carried", mv.moveObject(4, m) >= 1 && mv.movedCells >= 1);
            const surface::V3 now{float(-5.0 + 2.0), -0.2f, -0.3f};  // (0.3, -0.2, -5) m: (-5 + 2, -0.2, -0.3)
            bool there = mv.lookup(now, D3{1, 0, 0}, D3{-3.0, -0.2, -0.3}, foot, got, conf, nullptr, -1, 4);
            for (int k = 0; k < 3; ++k) there = there && std::fabs(got[k] - L[k]) <= 1e-3f * (L[k] + 1e-3f);
            check("move: found where it now is, facing where it now faces, its light as learnt", there);
            check("move: not where it was", !mv.lookup(at, D3{0, 0, 1}, D3{0.3, -0.2, -5.0}, foot, got, conf, nullptr, -1, 4));
            check("move: another object's cells left alone", mv.moveObject(5, m) == 0);
        }

        // SHaRC's table on the card (rhea_store_core.h, DESIGN.md 50), its arithmetic run here: a vertex inserted for the
        // test camera is found by a hit's lookup where the store has nothing (an empty table), its light as inserted.
        using namespace xpu2::interactive;
        std::vector<rheastore::SharcCell> cells(1024, rheastore::SharcCell{});
        std::vector<rheastore::Entry> empty(16, rheastore::Entry{});
        rheastore::SharcInsert ins{};
        ins.cells = cells.data(), ins.mask = cells.size() - 1;
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) ins.toCamera[i][j] = view.toCamera[i][j];
        const D3 fp = view.focal();
        ins.fp[0] = fp.x, ins.fp[1] = fp.y, ins.fp[2] = fp.z;
        ins.angle = ObjectStore::pixelAngle(view), ins.scale = 2, ins.grazing = 8, ins.kind = 0, ins.byObject = 0, ins.levels = 4;
        const float sp[3] = {0.3f, -0.2f, -5.0f}, sn[3] = {0, 0, 1};
        rheastore::sharcInsert(ins, sp, sn, L, 4);
        rheastore::sharcInsert(ins, sp, sn, L, 4);
        size_t used = 0;
        for (const auto& c : cells) used += c.key ? 1 : 0;
        check("sharc: its cells made (four sizes)", used == 4);
        rheastore::View sv;
        sv.slots = empty.data(), sv.mask = empty.size() - 1;
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) sv.toCamera[i][j] = view.toCamera[i][j];
        sv.fp[0] = fp.x, sv.fp[1] = fp.y, sv.fp[2] = fp.z;
        sv.angle = ins.angle, sv.scale = 2, sv.grazing = 8, sv.levels = 4, sv.lookupUp = 5;
        sv.sharc = cells.data(), sv.sharcMask = cells.size() - 1;
        const float sdir[3] = {0.3f, -0.2f, -5.0f};
        rheastore::Look look;
        rheastore::lookupHit(sv, sdir, sp, sn, 3u, look);
        bool near = look.found != 0;
        for (int k = 0; k < 3; ++k) near = near && std::fabs(look.rgb[k] - L[k]) <= 1e-3f * (L[k] + 1e-3f);
        check("sharc: found by a hit's lookup where the store has nothing, its light as inserted", near);
        bool diffuse = true;
        for (int k = 0; k < 3; ++k) diffuse = diffuse && look.diffuse[k] == look.rgb[k];
        check("sharc: its light the diffuse part too (the vector look's)", diffuse);
        sv.sharc = nullptr;
        rheastore::lookupHit(sv, sdir, sp, sn, 3u, look);
        check("sharc: none without the table", look.found == 0);
        // Step 3 (DESIGN.md 51): a path ends on a cell only as full as asked (two inserts: weight 2).
        float ended[3] = {0, 0, 0};
        bool endsAt2 = rheastore::sharcLookupPoint(ins, sp, sn, 4u, 2.0f, ended);
        for (int k = 0; k < 3; ++k) endsAt2 = endsAt2 && std::fabs(ended[k] - L[k]) <= 1e-5f;
        check("sharc: a path ends on a cell of the weight asked, its light", endsAt2);
        check("sharc: not on one less full than asked", !rheastore::sharcLookupPoint(ins, sp, sn, 4u, 3.0f, ended));
        return failed;
    }
};
}  // namespace rhea

int main() { return rhea::StoreTest::run() ? 1 : 0; }
