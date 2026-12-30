// SPDX-License-Identifier: Apache-2.0
// The block of words lens_trace.h traces, written from a lens helios.h has set up: XPU2's scene reader
// (xpu2/interactive/cpu_scene.h) and MoonLightIPR's (moonlightipr/session) make one. Host code alone, in double precision
// up to the words themselves. The lens is read as helios.h's profiles have it, whichever of them it is.
#pragma once
#include "helios.h"
#include "lens_trace.h"
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <vector>

namespace lenstrace {

// lens_trace.h follows helios.h by hand, and nothing would say it no longer does: a term more in a surface, or a setting
// more of a filter or of the lens, stops the build here until it is traced there, written by make and compared by same.
static_assert(sizeof(helios::Surface) == 5 * sizeof(double) && sizeof(helios::Plate) == 88 && sizeof(helios::Options) == 440,
              "vintage/helios.h has something vintage/lens_trace.h does not trace");
static_assert(int(Lens::MaxPlates) == helios::maxPlates && sizeof(Lens) % 4 == 0 && sizeof(Surface) == 16, "vintage/lens_trace.h's block");

struct Table {
    helios::Options options;  // what it was made from, as asked for (helios.h clamps its own copy)
    double unit = 0;          // the millimetres in one of the scene's units
    std::vector<std::uint32_t> words;
    // The same lens with every ray through the middle band's glass and carrying all three colours, for the quick pictures of
    // a drag's steps: with a ray or less a pixel, one band a ray showed the scene in red, green and blue dots. Empty for a lens
    // without dispersion, whose rays carry all three as it is.
    std::vector<std::uint32_t> plain;
    // The same two with nothing on the glass or in a filter that turns light aside: for realtime's pictures, which have what haze, dust
    // and filters do worked out from the picture itself (rhea/lens_glow.h). Empty for a lens that has nothing of the kind.
    std::vector<std::uint32_t> clear, clearPlain;
    const std::vector<std::uint32_t>& rays(bool together, bool clean = false) const {
        if (clean && !clear.empty()) return together && !clearPlain.empty() ? clearPlain : clear;
        return together && !plain.empty() ? plain : words;
    }
    // A lens's block made that: its haze and dust, its filters' diffusion, and what goes back and forth between their glass and what is
    // behind them. Whether it had any.
    static bool wiped(Lens& lens) {
        bool any = lens.haze.cover > 0.0f || lens.dust.cover > 0.0f;
        lens.haze.cover = lens.dust.cover = 0.0f;
        for (int i = 0; i < lens.plates; ++i) {
            Plate& plate = lens.plate[i];
            any = any || plate.diffusion.cover > 0.0f || plate.ghosts > 0;
            plate.diffusion.cover = 0.0f, plate.ghosts = 0;
        }
        return any;
    }

    const Lens& lens() const { return *reinterpret_cast<const Lens*>(words.data()); }

    static bool same(const helios::Options& a, const helios::Options& b) {
        if (a.fstop != b.fstop || a.focus != b.focus || a.rotation != b.rotation || a.haze != b.haze || a.dust != b.dust ||
            a.dispersion != b.dispersion || a.exposure != b.exposure || a.model != b.model || a.compensation != b.compensation ||
            a.hoodLength != b.hoodLength || a.hoodRear != b.hoodRear || a.hoodFront != b.hoodFront || a.plateCount != b.plateCount)
            return false;
        for (int i = 0; i < a.plateCount; ++i) {
            const helios::Plate &p = a.plates[i], &q = b.plates[i];
            if (p.diffusion != q.diffusion || p.diffusionProfile != q.diffusionProfile || p.thickness != q.thickness || p.spacing != q.spacing ||
                p.reflection != q.reflection || p.ghosts != q.ghosts || p.diameter != q.diameter || p.depth != q.depth)
                return false;
            for (int c = 0; c < 3; ++c)
                if (p.transmission[c] != q.transmission[c]) return false;
        }
        return true;
    }

    // The table for these settings: the one held where it has them (a camera that moves, or a scene read again), another
    // else. Setting a lens up takes some milliseconds, its falloff's correction tenths of a second. Throws what
    // helios::Lens::setup does.
    static std::shared_ptr<const Table> of(const helios::Options& options, double unit, const std::shared_ptr<const Table>& held) {
        if (held && held->unit == unit && same(held->options, options)) return held;
        auto made = std::make_shared<Table>();
        made->options = options;
        made->unit = unit;
        made->words = make(options, unit);
        made->plain = together(made->words);
        made->clear = made->words;
        if (wiped(*reinterpret_cast<Lens*>(made->clear.data()))) made->clearPlain = together(made->clear);
        else made->clear.clear();
        return made;
    }

private:
    static std::vector<std::uint32_t> together(std::vector<std::uint32_t> words) {
        Lens lens;
        std::memcpy(&lens, words.data(), sizeof lens);
        if (lens.bands == 1) return {};
        // The arrays that have a row for each band: the middle one's, taken for the first.
        lens.bands = 1;
        lens.ratios += lens.count;
        lens.chief += lens.fields + 1;
        if (lens.correction) lens.correction += lens.fields + 1;
        std::memcpy(words.data(), &lens, sizeof lens);
        return words;
    }
    static std::vector<std::uint32_t> make(const helios::Options& options, double unit) {
        helios::Lens set;
        set.setup(options);
        const helios::Options& opt = set.opt;
        const helios::Profile& design = *set.design;
        constexpr int fields = helios::Lens::fields, bins = 4096;
        // The d line's glass (helios.h's fourth) for a lens without dispersion; the three bands' with it.
        const int bands = opt.dispersion ? 3 : 1, first = opt.dispersion ? 0 : 3;
        const double front = design.surfaces[0].z;

        Lens lens;
        std::memset(&lens, 0, sizeof lens);
        std::vector<float> arrays;
        auto next = [&] { return int(sizeof(Lens) / 4 + arrays.size()); };
        auto put = [&](double v) { arrays.push_back(float(v)); };

        lens.count = design.count;
        lens.split = design.split;
        lens.bands = bands;
        lens.fields = fields;
        lens.bins = bins;
        lens.unit = float(unit);
        lens.focal = float(design.focal);
        lens.sensor = float(set.sensor);
        lens.back = float(design.length() - front + set.sensor);
        lens.stop = float(design.stopZ - design.surfaces[std::min(design.split, design.count - 1)].z);
        lens.barrel = float(set.barrel * set.barrel);
        lens.apothem = float(set.apothem);
        lens.blades = opt.fstop <= design.wide ? 0 : design.blades / 2;
        static_assert(int(Lens::MaxBlades) == sizeof set.bladeX / sizeof set.bladeX[0], "vintage/lens_trace.h's iris");
        for (int i = 0; i < lens.blades; ++i) {
            lens.bladeX[i] = float(set.bladeX[i]);
            lens.bladeY[i] = float(set.bladeY[i]);
        }
        lens.reach = 25.0f;  // helios::Lens::pupilSample's
        lens.perField = float(fields / design.fieldRadius);
        const double ref = opt.exposure ? 2.0 : opt.fstop;
        lens.gain = float(design.transmission * 4 * ref * ref / (set.sensor * set.sensor));

        lens.surfaces = next();
        for (int i = 0; i < design.count; ++i) {
            put(i + 1 < design.count ? design.surfaces[i + 1].z - design.surfaces[i].z : 0.0);
            put(1 / design.surfaces[i].r);
            put(design.surfaces[i].quartic);
            put(design.clearRadius[i] * design.clearRadius[i]);
        }
        lens.ratios = next();
        for (int b = 0; b < bands; ++b)
            for (int i = 0; i < design.count; ++i) put(set.glass[first + b].index[i] / (i ? set.glass[first + b].index[i - 1] : 1.0));
        lens.chief = next();
        for (int b = 0; b < bands; ++b)
            for (int i = 0; i <= fields; ++i) put(set.chief[first + b][i]);
        if (opt.compensation > 0) {
            lens.correction = next();
            for (int b = 0; b < bands; ++b)
                for (int i = 0; i <= fields; ++i) put(set.correction[first + b][i]);
        }

        // A kind of particle's tables, once however many filters hold it: the mean of the three colours' cumulative phases
        // (a row's: its efficiencies, then the sum up to each bin's end) and each colour's share of it in each bin.
        struct Written {
            const void* rows;
            int cdf, shares;
        };
        std::vector<Written> written;
        auto particles = [&](const double (*rows)[bins + 2], double cover) {
            Particles p;
            std::memset(&p, 0, sizeof p);
            p.cover = float(cover);
            for (int c = 0; c < 3; ++c) {
                p.extinction[c] = float(rows[c][0]);
                p.scattering[c] = float(rows[c][1]);
            }
            if (!(cover > 0)) return p;
            for (const Written& w : written)
                if (w.rows == rows) {
                    p.cdf = w.cdf;
                    p.shares = w.shares;
                    return p;
                }
            auto upTo = [&](int c, int i) { return i ? rows[c][i + 1] : 0.0; };
            auto mean = [&](int i) { return (upTo(0, i) + upTo(1, i) + upTo(2, i)) / 3; };
            p.cdf = next();
            for (int i = 0; i <= bins; ++i) put(mean(i));
            p.shares = next();
            for (int i = 0; i < bins; ++i) {
                const double mass = mean(i + 1) - mean(i);
                for (int c = 0; c < 3; ++c) put(mass > 0 ? (upTo(c, i + 1) - upTo(c, i)) / mass : 1.0);
            }
            if (!lens.angles) {
                lens.angles = next();
                for (int i = 0; i <= bins; ++i) {
                    const double half = std::sin(helios::pi * i * i / (2.0 * bins * bins));
                    put(2 * half * half);
                }
            }
            written.push_back({rows, p.cdf, p.shares});
            return p;
        };
        lens.haze = particles(helios::mie, opt.haze);
        lens.dust = particles(helios::mie + 3, opt.dust);

        // A diameter's radius squared, 0 for none.
        auto clear = [](double diameter) { return diameter > 0 ? std::max(float(0.25 * diameter * diameter), 1.0e-30f) : 0.0f; };
        lens.plates = opt.plateCount;
        for (int i = 0; i < opt.plateCount; ++i) {
            const helios::Plate& from = opt.plates[i];
            Plate& to = lens.plate[i];
            to.bare = !from.thickness && !from.diameter && opt.plateCount == 1 && !opt.hoodLength;
            const bool returns = i == 0 || (opt.plates[i - 1].thickness > 0 && opt.plates[i - 1].reflection > 0);
            to.ghosts = !from.ghosts || from.thickness == 0 || from.reflection == 0 ? 0 : returns ? 2 : 1;
            to.thickness = float(from.thickness);
            to.reflection = float(from.reflection);
            to.bore = clear(from.diameter);
            to.rear = float(set.rearZ[i] - front);
            to.lip = float(set.lipZ[i] - front);
            to.diffusion = particles(helios::diffuserMie + 3 * from.diffusionProfile, from.diffusion);
            for (int c = 0; c < 3; ++c) {
                to.transmission[c] = float(from.transmission[c]);
                to.absorb[c] = float(std::min(-std::log(std::max(from.transmission[c], 1.0e-300)), 1.0e4));
            }
        }
        if (opt.hoodLength > 0) {
            lens.hoodRear = float(set.hoodZ - front);
            lens.hoodMouth = float(set.hoodZ - opt.hoodLength - front);
            lens.hoodRearClear = clear(opt.hoodRear);
            lens.hoodMouthClear = clear(opt.hoodFront);
        }

        lens.words = next();
        std::vector<std::uint32_t> words(std::size_t(lens.words));
        std::memcpy(words.data(), &lens, sizeof lens);
        std::memcpy(words.data() + sizeof lens / 4, arrays.data(), arrays.size() * 4);
        return words;
    }
};

}  // namespace lenstrace
