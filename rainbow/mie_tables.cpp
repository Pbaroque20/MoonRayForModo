// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// The rainbow's optics, worked out once: how a water drop scatters sunlight at each angle, per colour channel, for a
// range of drop sizes (Lorenz-Mie theory, exact for a sphere), written as the table rainbow_phase.h reads.
//
// For each drop radius (log-spaced, averaged over a small band of radii so neighbouring entries blend smoothly) and
// each wavelength from 380 to 780 nm (water's index by Daimon & Masumura 2007, 20 C), the Mie amplitudes S1, S2 give
// the unpolarized intensity at each scattering angle. The spectrum at each angle, weighed by a daylight sun (a 6504 K
// black body, the white of linear Rec.709), goes through the CIE 1931 colour matching functions (Wyman, Sloan and
// Shirley's fit) to XYZ and to linear Rec.709; each channel is then a phase function of its own (it integrates to 1
// over the sphere), negatives clipped. The diffraction peak a few hundredths of a degree around the forward direction
// is taken out (delta-M): it is light going on as it was, which a renderer sees as transmission; the share taken out
// is kept so the renderer scatters that much less.
//
// Build: g++ -O2 -fopenmp -std=c++17 mie_tables.cpp -o mie_tables ; run: mie_tables out.bin [sizes below rain, 13] [waves]
//
// Haze (dwFogVolume's Particles; the user, 2026-12-16: coloured haze and sunsets): mie_tables out.bin haze:<material>
// [waves], material dust, smoke, salt or sulfate, each its refractive index (n + ik, the visible's, one for every
// wavelength), 24 radii from 0.02 to 5 micrometres. Its table (RAINBOW2) also holds, per radius and channel, the
// extinction efficiency (Q_ext, daylight-weighted: the haze's colour seen through it, the sun reddened by fine
// particles) and the albedo (Q_sca over Q_ext: what absorbing smoke and dust take); each wavelength's phase is weighed
// by how much it scatters (Q_sca).
#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

using cd = std::complex<double>;
static const double PI = 3.14159265358979323846;

// Water's refractive index at 20 C, wavelength in micrometres (Daimon & Masumura 2007, four-term Sellmeier).
static double waterIndex(double um) {
    const double A[4] = {5.684027565e-1, 1.726177391e-1, 2.086189578e-2, 1.130748688e-1};
    const double B[4] = {5.101829712e-3, 1.821153936e-2, 2.620722293e-2, 1.069792721e1};
    const double l2 = um * um;
    double n2 = 1.0;
    for (int i = 0; i < 4; ++i) n2 += A[i] * l2 / (l2 - B[i]);
    return std::sqrt(n2);
}

// CIE 1931 2-degree colour matching functions, Wyman, Sloan & Shirley 2013 multi-lobe fit, wavelength in nm.
static double g(double x, double mu, double s1, double s2) {
    const double t = (x - mu) / (x < mu ? s1 : s2);
    return std::exp(-0.5 * t * t);
}
static void cmf(double nm, double& X, double& Y, double& Z) {
    X = 1.056 * g(nm, 599.8, 37.9, 31.0) + 0.362 * g(nm, 442.0, 16.0, 26.7) - 0.065 * g(nm, 501.1, 20.4, 26.2);
    Y = 0.821 * g(nm, 568.8, 46.9, 40.5) + 0.286 * g(nm, 530.9, 16.3, 31.1);
    Z = 1.217 * g(nm, 437.0, 11.8, 36.0) + 0.681 * g(nm, 459.0, 26.0, 13.8);
}
// A black body's relative spectral radiance (Planck), wavelength in nm.
static double planck(double nm, double kelvin) {
    const double l = nm * 1e-9, c1 = 3.741771852e-16, c2 = 1.438776877e-2;
    return c1 / (l * l * l * l * l * (std::exp(c2 / (l * kelvin)) - 1.0));
}

// Mie amplitudes for size parameter x and index m (Bohren & Huffman's BHMIE): a_n, b_n.
static void mieCoefficients(double x, cd m, std::vector<cd>& a, std::vector<cd>& b) {
    const int nstop = int(x + 4.0 * std::cbrt(x) + 2.0);
    const cd y = m * x;
    const int nmx = int(std::max(double(nstop), std::abs(y))) + 16;
    std::vector<cd> D(size_t(nmx) + 1);
    D[size_t(nmx)] = 0.0;
    for (int n = nmx; n > 1; --n) {
        const double en = n;
        D[size_t(n) - 1] = en / y - 1.0 / (D[size_t(n)] + en / y);
    }
    a.assign(size_t(nstop) + 1, 0.0), b.assign(size_t(nstop) + 1, 0.0);
    double psi0 = std::cos(x), psi1 = std::sin(x), chi0 = -std::sin(x), chi1 = std::cos(x);
    cd xi1(psi1, -chi1);
    for (int n = 1; n <= nstop; ++n) {
        const double en = n;
        const double psi = (2.0 * en - 1.0) * psi1 / x - psi0;
        const double chi = (2.0 * en - 1.0) * chi1 / x - chi0;
        const cd xi(psi, -chi);
        const cd da = D[size_t(n)] / m + en / x, db = m * D[size_t(n)] + en / x;
        a[size_t(n)] = (da * psi - psi1) / (da * xi - xi1);
        b[size_t(n)] = (db * psi - psi1) / (db * xi - xi1);
        psi0 = psi1, psi1 = psi, chi0 = chi1, chi1 = chi, xi1 = cd(psi1, -chi1);
    }
}

// Unpolarized scattered intensity (|S1|^2 + |S2|^2) / 2 at each cosine.
static void mieIntensity(const std::vector<cd>& a, const std::vector<cd>& b, const std::vector<double>& mu, std::vector<double>& out) {
    const int N = int(a.size()) - 1;
    out.assign(mu.size(), 0.0);
    for (size_t k = 0; k < mu.size(); ++k) {
        const double u = mu[k];
        double pim1 = 0.0, pi = 1.0;
        cd S1 = 0.0, S2 = 0.0;
        for (int n = 1; n <= N; ++n) {
            const double en = n;
            const double tau = en * u * pi - (en + 1.0) * pim1;
            const double f = (2.0 * en + 1.0) / (en * (en + 1.0));
            S1 += f * (a[size_t(n)] * pi + b[size_t(n)] * tau);
            S2 += f * (a[size_t(n)] * tau + b[size_t(n)] * pi);
            const double pin = ((2.0 * en + 1.0) * u * pi - (en + 1.0) * pim1) / en;
            pim1 = pi, pi = pin;
        }
        out[k] = 0.5 * (std::norm(S1) + std::norm(S2));
    }
}

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: mie_tables out.bin [radii] [wavelengths] | mie_tables out.bin haze:<dust|smoke|salt|sulfate> [wavelengths]\n");
        return 2;
    }
    // Haze: its material's index and its sizes (0.02 to 5 micrometres).
    const bool haze = argc > 2 && std::strncmp(argv[2], "haze:", 5) == 0;
    cd hazeIndex(1.5, 0.0);
    if (haze) {
        const std::string kind = argv[2] + 5;
        // The visible's refractive index: mineral dust (d'Almeida's), biomass-burning smoke (brown carbon), sea salt,
        // and sulfate (volcanic or industrial, ammonium sulfate).
        if (kind == "dust") hazeIndex = cd(1.53, 0.008);
        else if (kind == "smoke") hazeIndex = cd(1.55, 0.04);
        else if (kind == "salt") hazeIndex = cd(1.50, 1e-8);
        else if (kind == "sulfate") hazeIndex = cd(1.43, 1e-8);
        else {
            std::fprintf(stderr, "unknown haze: %s\n", kind.c_str());
            return 2;
        }
    }
    // Rain's sizes (16 from 0.025 to 1 mm, log-spaced) and, at the same spacing below them, cloud and fog droplets down
    // to about 1 micrometre (13 more): their glory about the point opposite the sun and their corona about the sun.
    const int rain = 16, below = !haze && argc > 2 ? std::atoi(argv[2]) : 13;
    const int radii = haze ? 24 : rain + below;
    const int waves = argc > 3 ? std::atoi(argv[3]) : 101;
    const double rMax = haze ? 0.005 : 1.0, rMin = haze ? 0.00002 : 0.025 * std::pow(1.0 / 0.025, -double(below) / (rain - 1));  // millimetres
    const int sub = 5;                      // radii averaged within each entry's band
    const double peak = 0.25;               // degrees: rain's diffraction peak taken out below it (delta-M)
    // Scattering angles (degrees): coarse where the light changes slowly, fine around the bows (120 to 150), and finer
    // still where the small drops' rings are, the corona (0 to 15) and the glory (170 to 180). Every angle of the
    // rain-only table (0.05 to 2, then 0.25) is still one, so rain reads as it did.
    std::vector<double> deg;
    for (int i = 0; i < 1500; ++i) deg.push_back(0.01 * i);                   // 0 to 14.99
    for (int i = 0; i < 420; ++i) deg.push_back(15.0 + 0.25 * i);             // 15 to 119.75
    for (int i = 0; i < 1500; ++i) deg.push_back(120.0 + 0.02 * i);           // 120 to 149.98
    for (int i = 0; i < 80; ++i) deg.push_back(150.0 + 0.25 * i);             // 150 to 169.75
    for (int i = 0; i <= 1000; ++i) deg.push_back(std::min(170.0 + 0.01 * i, 180.0));  // 170 to 180
    std::vector<double> mu(deg.size());
    for (size_t k = 0; k < deg.size(); ++k) mu[k] = std::cos(deg[k] * PI / 180.0);
    const size_t A = deg.size();
    // Linear Rec.709 from XYZ, and the sun's white through the same path (each channel of a flat phase is 1).
    const double M[3][3] = {{3.2404542, -1.5371385, -0.4985314}, {-0.9692660, 1.8760108, 0.0415560}, {0.0556434, -0.2040259, 1.0572252}};
    std::vector<double> wl(static_cast<size_t>(waves)), w3(static_cast<size_t>(waves) * 3);
    double white[3] = {0, 0, 0};
    for (int i = 0; i < waves; ++i) {
        const double nm = 380.0 + 400.0 * i / (waves - 1);
        wl[size_t(i)] = nm;
        double X, Y, Z;
        cmf(nm, X, Y, Z);
        const double s = planck(nm, 6504.0);
        for (int c = 0; c < 3; ++c) {
            w3[size_t(i) * 3 + c] = s * (M[c][0] * X + M[c][1] * Y + M[c][2] * Z);
            white[c] += w3[size_t(i) * 3 + c];
        }
    }
    std::vector<float> table(static_cast<size_t>(radii) * 3 * A), removed(static_cast<size_t>(radii) * 3), centre(static_cast<size_t>(radii));
    // Haze's extinction efficiency and albedo, per radius and channel.
    std::vector<float> extinction(static_cast<size_t>(radii) * 3, 1.0f), albedo(static_cast<size_t>(radii) * 3, 1.0f);
    for (int r = 0; r < radii; ++r) {
        const double t0 = double(r) / std::max(1, radii - 1);
        const double rc = rMin * std::pow(rMax / rMin, t0);
        const double half = 0.5 * std::log(rMax / rMin) / std::max(1, radii - 1);
        centre[size_t(r)] = float(rc);
        std::vector<double> rgb(3 * A, 0.0);
        // Each wavelength (and radius in the band) is its own task: the slow part, summed after.
        std::vector<std::vector<double>> part(size_t(waves) * sub);
        std::vector<double> qext(size_t(waves) * sub, 0.0), qsca(size_t(waves) * sub, 0.0);
#pragma omp parallel for schedule(dynamic)
        for (int job = 0; job < waves * sub; ++job) {
            const int i = job / sub, s = job % sub;
            const double radius = rc * std::exp(half * (2.0 * (s + 0.5) / sub - 1.0));  // mm
            const double um = wl[size_t(i)] * 1e-3;
            const double x = 2.0 * PI * (radius * 1e3) / um;
            std::vector<cd> a, b;
            mieCoefficients(x, haze ? hazeIndex : cd(waterIndex(um), 1e-9), a, b);
            std::vector<double> I;
            mieIntensity(a, b, mu, I);
            // This wavelength's phase function: the intensity over its integral on the sphere, which Mie theory gives
            // exactly (k^2 times the scattering cross-section: 2 pi sum (2n+1)(|a_n|^2 + |b_n|^2)); the narrow
            // diffraction spike the angles do not resolve is in it, so what they miss is the forward peak. Weighed by
            // the drop's cross-section (radius squared) within the band.
            double total = 0.0, ext = 0.0;
            for (size_t n = 1; n < a.size(); ++n) {
                total += (2.0 * n + 1.0) * (std::norm(a[n]) + std::norm(b[n]));
                ext += (2.0 * n + 1.0) * (a[n] + b[n]).real();
            }
            qsca[size_t(job)] = 2.0 / (x * x) * total, qext[size_t(job)] = 2.0 / (x * x) * ext;
            total *= 2.0 * PI;
            // Haze: each wavelength's phase weighed by how much it scatters (a fine particle's blue far more than its red).
            const double strength = haze ? qsca[size_t(job)] : 1.0;
            for (double& v : I) v = v / total * radius * radius * strength;
            part[size_t(job)] = std::move(I);
        }
        double weight = 0.0;
        for (int s = 0; s < sub; ++s) {
            const double radius = rc * std::exp(half * (2.0 * (s + 0.5) / sub - 1.0));
            weight += radius * radius;
        }
        for (int job = 0; job < waves * sub; ++job) {
            const int i = job / sub;
            for (size_t k = 0; k < A; ++k)
                for (int c = 0; c < 3; ++c) rgb[k * 3 + c] += part[size_t(job)][k] * w3[size_t(i) * 3 + c] / (white[c] * weight);
        }
        if (haze) {
            // Each channel's extinction efficiency (daylight through the channel's response, the band's sizes by their
            // cross-section) and albedo.
            for (int c = 0; c < 3; ++c) {
                double e = 0.0, s = 0.0, wsum = 0.0;
                for (int job = 0; job < waves * sub; ++job) {
                    const int i = job / sub, sb = job % sub;
                    const double radius = rc * std::exp(half * (2.0 * (sb + 0.5) / sub - 1.0));
                    const double wt = std::max(0.0, w3[size_t(i) * 3 + c]) * radius * radius;
                    e += wt * qext[size_t(job)], s += wt * qsca[size_t(job)], wsum += wt;
                }
                extinction[size_t(r) * 3 + c] = float(e / std::max(1e-300, wsum));
                albedo[size_t(r) * 3 + c] = float(std::clamp(s / std::max(1e-300, e), 0.0, 1.0));
            }
        }
        // Negatives (colours past Rec.709) clipped; the diffraction peak taken out; each channel made whole again. A
        // cloud droplet's peak is its corona, several degrees wide (the first dark ring near 0.61 wavelength / radius):
        // below rain's sizes only its core is taken out, the cut shrinking with the radius (0.01 degrees at 1 um).
        const double cut = rc >= 0.025 ? peak : peak * rc / 0.025;
        for (int c = 0; c < 3; ++c) {
            double all = 0.0, kept = 0.0;
            for (size_t k = 0; k + 1 < A; ++k) {
                const double t1 = deg[k] * PI / 180.0, t2 = deg[k + 1] * PI / 180.0;
                const double v1 = std::max(0.0, rgb[k * 3 + c]), v2 = std::max(0.0, rgb[(k + 1) * 3 + c]);
                const double piece = 0.5 * (v1 * std::sin(t1) + v2 * std::sin(t2)) * (t2 - t1) * 2.0 * PI;
                all += piece;
                if (deg[k] >= cut) kept += piece;
            }
            // Each wavelength's phase integrates to 1 over the sphere and the channel's weights to 1, so what the
            // angles past the peak hold is the share scattered; the rest is the forward peak (and clipped colour).
            (void)all;
            removed[size_t(r) * 3 + c] = float(std::clamp(1.0 - kept, 0.0, 1.0));
            for (size_t k = 0; k < A; ++k) {
                const double v = deg[k] < cut ? 0.0 : std::max(0.0, rgb[k * 3 + c]) / kept;
                table[(size_t(r) * 3 + c) * A + k] = float(v);
            }
        }
        std::fprintf(stderr, "radius %.4f mm: peak share %.3f %.3f %.3f\n", rc, removed[size_t(r) * 3], removed[size_t(r) * 3 + 1],
                     removed[size_t(r) * 3 + 2]);
    }
    FILE* f = std::fopen(argv[1], "wb");
    if (!f) return 1;
    const char magic[8] = {'R', 'A', 'I', 'N', 'B', 'O', 'W', haze ? '2' : '1'};
    const std::uint32_t head[2] = {std::uint32_t(radii), std::uint32_t(A)};
    std::fwrite(magic, 1, 8, f);
    std::fwrite(head, 4, 2, f);
    std::vector<float> angles(deg.begin(), deg.end());
    std::fwrite(angles.data(), 4, A, f);
    std::fwrite(centre.data(), 4, centre.size(), f);
    std::fwrite(removed.data(), 4, removed.size(), f);
    std::fwrite(table.data(), 4, table.size(), f);
    if (haze) {
        std::fwrite(extinction.data(), 4, extinction.size(), f);
        std::fwrite(albedo.data(), 4, albedo.size(), f);
    }
    std::fclose(f);
    return 0;
}
