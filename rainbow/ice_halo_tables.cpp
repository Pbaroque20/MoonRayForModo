// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Ice halos, worked out once: how randomly oriented hexagonal ice crystals scatter sunlight at each angle, per colour
// channel, for a range of crystal shapes, written in the rain table's format (rainbow_phase.h reads it; RAINBOW1). The
// 22 degree halo comes from light through prism faces 60 degrees apart, the 46 degree halo from a prism face and a
// basal face 90 degrees apart; both are rings about the sun, so with the crystals tumbling the light depends on the
// scattering angle alone, as rain's does, and every engine renders it with rain's code.
//
// Geometric optics (the crystals, tens to hundreds of micrometres, are many wavelengths across): rays from a direction
// drawn uniformly over the sphere enter a fixed crystal where its silhouette is, each face by its projected area; at
// every face the ray is reflected or refracted by the unpolarized Fresnel factor (chosen at random by it, so each ray
// keeps its whole weight), totally reflected past the critical angle, until it leaves. Ice's index by wavelength (a
// Cauchy fit through Warren & Brandt 2008: 1.3194 at 400 nm, 1.3094 at 589 nm, 1.3069 at 700 nm). As much light again
// is diffracted about the crystal into a narrow forward peak: half the scattering, taken out with the geometric light
// within the peak angle of the forward direction (delta-M), the share kept as rain's table keeps it.
//
// The table's "radius" axis is the crystal's shape here: its length over its width (c/2a), log-spaced from thin plates
// (0.05) to long columns (10); a volume's mix of shapes is drawn from it as rain's sizes are.
//
// Build: g++ -O2 -fopenmp -std=c++17 ice_halo_tables.cpp -o ice_halo_tables ; run: ice_halo_tables out.bin [shapes] [rays]
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

static const double PI = 3.14159265358979323846;

struct V {
    double x, y, z;
};
static V operator+(V a, V b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static V operator*(V a, double s) { return {a.x * s, a.y * s, a.z * s}; }
static double dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V unit(V a) { return a * (1.0 / std::sqrt(dot(a, a))); }

// Ice's refractive index, wavelength in nm.
static double iceIndex(double nm) { return 1.3008 + 2969.0 / (nm * nm); }

// CIE 1931 2-degree colour matching functions (Wyman, Sloan & Shirley 2013), and a black body: as mie_tables.cpp.
static double g(double x, double mu, double s1, double s2) {
    const double t = (x - mu) / (x < mu ? s1 : s2);
    return std::exp(-0.5 * t * t);
}
static void cmf(double nm, double& X, double& Y, double& Z) {
    X = 1.056 * g(nm, 599.8, 37.9, 31.0) + 0.362 * g(nm, 442.0, 16.0, 26.7) - 0.065 * g(nm, 501.1, 20.4, 26.2);
    Y = 0.821 * g(nm, 568.8, 46.9, 40.5) + 0.286 * g(nm, 530.9, 16.3, 31.1);
    Z = 1.217 * g(nm, 437.0, 11.8, 36.0) + 0.681 * g(nm, 459.0, 26.0, 13.8);
}
static double planck(double nm, double kelvin) {
    const double l = nm * 1e-9, c1 = 3.741771852e-16, c2 = 1.438776877e-2;
    return c1 / (l * l * l * l * l * (std::exp(c2 / (l * kelvin)) - 1.0));
}

// A hexagonal prism of circumradius 1 and half-length h about the z axis: six prism faces and two basal ones, each a
// plane dot(n, p) = d with n outward.
struct Crystal {
    V n[8];
    double d[8], area[8];
    double h;
    explicit Crystal(double shape) : h(shape) {
        const double apothem = std::sqrt(3.0) / 2.0;
        for (int k = 0; k < 6; ++k) {
            const double a = PI / 3.0 * k;
            n[k] = {std::cos(a), std::sin(a), 0.0};
            d[k] = apothem;
            area[k] = 1.0 * 2.0 * h;  // side 1 by length 2h
        }
        n[6] = {0, 0, 1}, n[7] = {0, 0, -1};
        d[6] = d[7] = h;
        area[6] = area[7] = 1.5 * std::sqrt(3.0);  // a regular hexagon of side 1
    }
    bool inside(V p, double eps) const {
        for (int i = 0; i < 8; ++i)
            if (dot(n[i], p) > d[i] + eps) return false;
        return true;
    }
    // A point drawn uniformly on face i.
    V pointOn(int i, std::mt19937_64& rng) const {
        std::uniform_real_distribution<double> u(0.0, 1.0);
        if (i < 6) {
            const V c = n[i] * d[i];
            const V along = {-n[i].y, n[i].x, 0.0};  // the face's horizontal edge direction, length 1 across
            return c + along * (u(rng) - 0.5) + V{0, 0, 1} * ((u(rng) * 2.0 - 1.0) * h);
        }
        for (;;) {
            const V p = {(u(rng) * 2.0 - 1.0), (u(rng) * 2.0 - 1.0) * std::sqrt(3.0) / 2.0, i == 6 ? h : -h};
            bool in = true;
            for (int k = 0; k < 6 && in; ++k) in = dot(n[k], p) <= d[k] + 1e-12;
            if (in) return p;
        }
    }
};

// Unpolarized Fresnel reflectance from index n1 to n2 at incidence cosine ci; 1 where totally reflected.
static double fresnel(double n1, double n2, double ci, double& ct) {
    const double s2 = (n1 / n2) * (n1 / n2) * std::max(0.0, 1.0 - ci * ci);
    if (s2 >= 1.0) return 1.0;
    ct = std::sqrt(1.0 - s2);
    const double rs = (n1 * ci - n2 * ct) / (n1 * ci + n2 * ct), rp = (n2 * ci - n1 * ct) / (n2 * ci + n1 * ct);
    return 0.5 * (rs * rs + rp * rp);
}

// One ray through the crystal: its way out, or false where it did not get out within the bounces allowed.
static bool trace(const Crystal& c, double m, V in, std::mt19937_64& rng, V& out) {
    std::uniform_real_distribution<double> u(0.0, 1.0);
    // The face it meets, by projected area, and where.
    double w[8], total = 0.0;
    for (int i = 0; i < 8; ++i) total += (w[i] = c.area[i] * std::max(0.0, -dot(c.n[i], in)));
    double pick = u(rng) * total;
    int face = 0;
    while (face < 7 && pick > w[face]) pick -= w[face++];
    V p = c.pointOn(face, rng), d = in, nrm = c.n[face];
    bool inside = false;
    for (int bounce = 0; bounce < 40; ++bounce) {
        // The normal against the ray: entering, the outward normal; leaving, it turned in.
        const double ci = std::fabs(dot(d, nrm));
        const V facing = inside ? nrm * -1.0 : nrm;  // points back the way the ray came
        const double n1 = inside ? m : 1.0, n2 = inside ? 1.0 : m;
        double ct = 0.0;
        const double R = fresnel(n1, n2, ci, ct);
        if (u(rng) < R) {
            d = unit(d + facing * (2.0 * ci));  // reflected
            if (!inside) {
                out = d;
                return true;
            }
        } else {
            const double eta = n1 / n2;
            d = unit(d * eta + facing * (eta * ci - ct));  // refracted
            inside = !inside;
            if (!inside) {
                out = d;
                return true;
            }
        }
        // Inside: the next face along the ray.
        double best = 1e30;
        int next = -1;
        for (int i = 0; i < 8; ++i) {
            const double dn = dot(d, c.n[i]);
            if (dn <= 1e-12) continue;
            const double t = (c.d[i] - dot(c.n[i], p)) / dn;
            if (t > 1e-9 && t < best) best = t, next = i;
        }
        if (next < 0) return false;
        p = p + d * best;
        nrm = c.n[next];
    }
    return false;
}

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: ice_halo_tables out.bin [shapes] [rays per shape and wavelength]\n");
        return 1;
    }
    const int shapes = argc > 2 ? std::atoi(argv[2]) : 12;
    const long long rays = argc > 3 ? std::atoll(argv[3]) : 4000000;
    const double sMin = 0.05, sMax = 10.0;
    const int waves = 31, sub = 3;
    const double peak = 0.25;  // degrees: the forward peak taken out below it
    // Angles: every 0.05 degrees (the halos' inner edges are sharp).
    const double step = 0.05;
    const int A = int(180.0 / step) + 1;
    std::vector<double> deg(A);
    for (int k = 0; k < A; ++k) deg[k] = std::min(180.0, k * step);
    const double M[3][3] = {{3.2404542, -1.5371385, -0.4985314}, {-0.9692660, 1.8760108, 0.0415560}, {0.0556434, -0.2040259, 1.0572252}};
    std::vector<double> wl(waves), w3(size_t(waves) * 3);
    double white[3] = {0, 0, 0};
    for (int i = 0; i < waves; ++i) {
        const double nm = 400.0 + 300.0 * i / (waves - 1);
        wl[i] = nm;
        double X, Y, Z;
        cmf(nm, X, Y, Z);
        const double s = planck(nm, 6504.0);
        for (int c = 0; c < 3; ++c) {
            w3[size_t(i) * 3 + c] = s * (M[c][0] * X + M[c][1] * Y + M[c][2] * Z);
            white[c] += w3[size_t(i) * 3 + c];
        }
    }
    std::vector<float> table(size_t(shapes) * 3 * A), removed(size_t(shapes) * 3), centre(shapes);
    for (int r = 0; r < shapes; ++r) {
        const double t0 = double(r) / std::max(1, shapes - 1);
        const double sc = sMin * std::pow(sMax / sMin, t0);
        const double half = 0.5 * std::log(sMax / sMin) / std::max(1, shapes - 1);
        centre[r] = float(sc);
        // Per wavelength, the share of light leaving in each angle bin (bins centred on the angles).
        std::vector<std::vector<double>> part(static_cast<size_t>(waves));
#pragma omp parallel for schedule(dynamic)
        for (int i = 0; i < waves; ++i) {
            std::vector<double> hist(A, 0.0);
            std::mt19937_64 rng(0x9E3779B97F4A7C15ull ^ (std::uint64_t(r) << 32) ^ std::uint64_t(i));
            std::uniform_real_distribution<double> u(0.0, 1.0);
            const double m = iceIndex(wl[i]);
            long long got = 0;
            for (int s = 0; s < sub; ++s) {
                const Crystal c(sc * std::exp(half * (2.0 * (s + 0.5) / sub - 1.0)));
                for (long long k = 0; k < rays / sub; ++k) {
                    const double z = 2.0 * u(rng) - 1.0, a = 2.0 * PI * u(rng), q = std::sqrt(std::max(0.0, 1.0 - z * z));
                    const V in = {q * std::cos(a), q * std::sin(a), z};
                    V out;
                    if (!trace(c, m, in, rng, out)) continue;
                    const double th = std::acos(std::clamp(dot(in, out), -1.0, 1.0)) * 180.0 / PI;
                    hist[size_t(std::min(A - 1, int(th / step + 0.5)))] += 1.0;
                    ++got;
                }
            }
            for (double& v : hist) v /= double(std::max(1ll, got));
            part[size_t(i)] = std::move(hist);
        }
        // Each angle's share, spectrally weighed into the channels, as a density over the sphere (per steradian).
        std::vector<double> share(size_t(A) * 3, 0.0);
        for (int i = 0; i < waves; ++i)
            for (int k = 0; k < A; ++k)
                for (int c = 0; c < 3; ++c) share[size_t(k) * 3 + c] += part[size_t(i)][k] * w3[size_t(i) * 3 + c] / white[c];
        for (int c = 0; c < 3; ++c) {
            // The geometric light within the peak goes with the diffracted half; the rest, as a density, made whole.
            double geometricPeak = 0.0, kept = 0.0;
            std::vector<double> density(A, 0.0);
            for (int k = 0; k < A; ++k) {
                const double lo = std::max(0.0, deg[k] - step / 2) * PI / 180.0, hi = std::min(180.0, deg[k] + step / 2) * PI / 180.0;
                const double solid = 2.0 * PI * (std::cos(lo) - std::cos(hi));
                const double v = share[size_t(k) * 3 + c];
                if (deg[k] < peak) geometricPeak += v;
                else kept += v, density[k] = solid > 0 ? v / solid : 0.0;
            }
            // Of all the light the crystal scatters, half diffracted (forward) and half by geometric optics.
            removed[size_t(r) * 3 + c] = float(0.5 + 0.5 * geometricPeak);
            // The density kept integrates to 1 over the sphere, linear between the angles as the renderer reads it.
            double integral = 0.0;
            for (int k = 1; k < A; ++k) {
                const double t1 = deg[k - 1] * PI / 180.0, t2 = deg[k] * PI / 180.0;
                integral += 0.5 * (density[k - 1] * std::sin(t1) + density[k] * std::sin(t2)) * (t2 - t1) * 2.0 * PI;
            }
            for (int k = 0; k < A; ++k) table[(size_t(r) * 3 + c) * A + k] = float(integral > 0 ? density[k] / integral : 0.0);
            (void)kept;
        }
        std::fprintf(stderr, "shape %.3f: forward share %.3f %.3f %.3f\n", sc, removed[size_t(r) * 3], removed[size_t(r) * 3 + 1],
                     removed[size_t(r) * 3 + 2]);
    }
    FILE* f = std::fopen(argv[1], "wb");
    if (!f) return 1;
    const char magic[8] = {'R', 'A', 'I', 'N', 'B', 'O', 'W', '1'};
    const std::uint32_t head[2] = {std::uint32_t(shapes), std::uint32_t(A)};
    std::fwrite(magic, 1, 8, f);
    std::fwrite(head, 4, 2, f);
    std::vector<float> angles(deg.begin(), deg.end());
    std::fwrite(angles.data(), 4, A, f);
    std::fwrite(centre.data(), 4, centre.size(), f);
    std::fwrite(removed.data(), 4, removed.size(), f);
    std::fwrite(table.data(), 4, table.size(), f);
    std::fclose(f);
    return 0;
}
