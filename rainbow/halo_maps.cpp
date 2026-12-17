// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Oriented ice crystals' halos, worked out once (the user, 2026-12-16: sundogs, the circumzenithal arc and tangent
// arcs). Randomly tumbling crystals give rings about the sun (ice_halo_tables.cpp); crystals that settle as they fall
// do not: flat plates float with their faces level (sundogs either side of the sun, the circumzenithal arc high above
// it, the sun pillar, the parhelic circle), long columns with their axes level (the upper and lower tangent arcs, the
// supralateral arc). What they scatter depends on the sun's height above the horizon, not on the scattering angle
// alone, so each map here is the light scattered into every direction of the sky for one sun height: by the
// direction's elevation (1 degree) and its azimuth from the sun's (1 degree, 0 to 180: the two sides alike), each
// colour channel a density over the sphere (per steradian) that integrates to 1. Maps are made every 3 degrees of the
// sun's elevation from 0 to 90, for three wobbles (how far the crystals tilt from level: a Gaussian of 1, 4 or 12
// degrees; sundogs are sharp with little wobble, pillars want more), for plates and for columns.
//
// The crystals' optics are ice_halo_tables.cpp's (its crystal, its tracer, ice's index, the colour matching), included
// below as they are. Rays from the sun meet a crystal of random spin about its axis, its axis tilted by the wobble; the
// light within a degree of going on as it was is the forward peak (with the diffracted half), kept as the share the
// renderer leaves unscattered, as the rain table's.
//
// File (HALOMAP1, little-endian): magic[8]; u32 kinds, wobbles, suns, elevations, azimuths; f32 wobble[wobbles],
// sun[suns] (degrees); f32 shape[kinds] (c/2a); then for each kind, wobble and sun: f32 removed[3], then the map as
// f16, elevation major (from -90 up), azimuth, channel. A renderer reads only the maps of its sun.
//
// Build: g++ -O2 -fopenmp -std=c++17 halo_maps.cpp -o halo_maps ; run: halo_maps out.bin [rays per map, 20000000]
#define main ice_halo_tables_main
#include "ice_halo_tables.cpp"
#undef main

static std::uint16_t half(float f) {
    std::uint32_t x;
    std::memcpy(&x, &f, 4);
    const std::uint32_t sign = (x >> 16) & 0x8000u;
    int e = int((x >> 23) & 0xff) - 127 + 15;
    std::uint32_t m = x & 0x7fffffu;
    if (e <= 0) return std::uint16_t(sign);  // too small: zero
    if (e >= 31) return std::uint16_t(sign | 0x7bffu);  // too large: the largest
    m += 0x1000u;  // rounded
    if (m & 0x800000u) m = 0, ++e;
    if (e >= 31) return std::uint16_t(sign | 0x7bffu);
    return std::uint16_t(sign | (std::uint32_t(e) << 10) | (m >> 13));
}

// A unit vector at elevation el and azimuth az (radians): z up, the sun's azimuth 0 along +x.
static V direction(double el, double az) { return {std::cos(el) * std::cos(az), std::cos(el) * std::sin(az), std::sin(el)}; }

// A frame whose z is a: crystal to world.
struct Frame {
    V x, y, z;
};
static V cross(V a, V b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
static Frame frameAbout(V a, double spin) {
    const V up = std::fabs(a.z) < 0.9 ? V{0, 0, 1} : V{1, 0, 0};
    const V u = unit(cross(up, a)), v = cross(a, u);
    const double c = std::cos(spin), s = std::sin(spin);
    return {u * c + v * s, v * c + u * (-s), a};
}
static V toCrystal(const Frame& f, V w) { return {dot(w, f.x), dot(w, f.y), dot(w, f.z)}; }
static V toWorld(const Frame& f, V c) { return f.x * c.x + f.y * c.y + f.z * c.z; }

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: halo_maps out.bin [rays per map]\n");
        return 1;
    }
    const long long rays = argc > 2 ? std::atoll(argv[2]) : 20000000;
    const int kinds = 2, wobbles = 3, suns = 31, E = 181, Z = 181, waves = 31;
    const float shapes[kinds] = {0.1f, 3.0f};  // thin plates, long columns (c/2a)
    const float wobble[wobbles] = {1.0f, 4.0f, 12.0f};
    std::vector<float> sun(suns);
    for (int s = 0; s < suns; ++s) sun[size_t(s)] = 3.0f * s;
    const double M[3][3] = {{3.2404542, -1.5371385, -0.4985314}, {-0.9692660, 1.8760108, 0.0415560}, {0.0556434, -0.2040259, 1.0572252}};
    std::vector<double> wl(waves), w3(size_t(waves) * 3);
    double white[3] = {0, 0, 0};
    for (int i = 0; i < waves; ++i) {
        const double nm = 400.0 + 300.0 * i / (waves - 1);
        wl[size_t(i)] = nm;
        double X, Y, Zc;
        cmf(nm, X, Y, Zc);
        const double s = planck(nm, 6504.0);
        for (int c = 0; c < 3; ++c) {
            w3[size_t(i) * 3 + c] = s * (M[c][0] * X + M[c][1] * Y + M[c][2] * Zc);
            white[c] += w3[size_t(i) * 3 + c];
        }
    }
    // Each bin's solid angle (both sides of the sun: azimuth folded).
    std::vector<double> solid(size_t(E) * Z);
    for (int e = 0; e < E; ++e) {
        const double lo = std::max(-90.0, e - 90.0 - 0.5) * PI / 180.0, hi = std::min(90.0, e - 90.0 + 0.5) * PI / 180.0;
        for (int z = 0; z < Z; ++z) {
            const double width = ((z == 0 || z == Z - 1) ? 0.5 : 1.0) * PI / 180.0;
            solid[size_t(e) * Z + z] = 2.0 * width * (std::sin(hi) - std::sin(lo));
        }
    }
    FILE* f = std::fopen(argv[1], "wb");
    if (!f) return 1;
    const char magic[8] = {'H', 'A', 'L', 'O', 'M', 'A', 'P', '1'};
    const std::uint32_t head[5] = {kinds, wobbles, std::uint32_t(suns), E, Z};
    std::fwrite(magic, 1, 8, f);
    std::fwrite(head, 4, 5, f);
    std::fwrite(wobble, 4, wobbles, f);
    std::fwrite(sun.data(), 4, suns, f);
    std::fwrite(shapes, 4, kinds, f);
    const int threads = 64;  // independent streams, summed: the same file whatever the machine
    for (int k = 0; k < kinds; ++k)
        for (int w = 0; w < wobbles; ++w)
            for (int s = 0; s < suns; ++s) {
                const double sunEl = std::min(89.9, double(sun[size_t(s)])) * PI / 180.0;
                const V toSun = direction(sunEl, 0.0), in = toSun * -1.0;  // light travels away from the sun
                const double sigma = wobble[w] * PI / 180.0;
                std::vector<std::vector<double>> part(threads, std::vector<double>(size_t(E) * Z * 3, 0.0));
                std::vector<double> forward(size_t(threads) * 3, 0.0), all(size_t(threads) * 3, 0.0);
#pragma omp parallel for schedule(dynamic)
                for (int t = 0; t < threads; ++t) {
                    std::mt19937_64 rng(0x5DEECE66Dull ^ (std::uint64_t(k) << 48) ^ (std::uint64_t(w) << 40) ^ (std::uint64_t(s) << 32) ^ std::uint64_t(t));
                    std::uniform_real_distribution<double> u(0.0, 1.0);
                    std::normal_distribution<double> gauss(0.0, 1.0);
                    const Crystal crystal(shapes[k]);
                    std::vector<double>& hist = part[size_t(t)];
                    for (long long r = 0; r < rays / threads; ++r) {
                        const int i = std::min(waves - 1, int(u(rng) * waves));
                        // The crystal's axis: plates' level faces (axis up), columns' level axis (any azimuth); each
                        // tilted by the wobble, a Gaussian about level in a random direction.
                        const double tilt = sigma * gauss(rng), tiltAz = 2.0 * PI * u(rng);
                        V axis;
                        if (k == 0) {
                            axis = unit(V{std::sin(tilt) * std::cos(tiltAz), std::sin(tilt) * std::sin(tiltAz), std::cos(tilt)});
                        } else {
                            const double az = 2.0 * PI * u(rng);
                            axis = unit(V{std::cos(az) * std::cos(tilt), std::sin(az) * std::cos(tilt), std::sin(tilt)});
                        }
                        const Frame fr = frameAbout(axis, 2.0 * PI * u(rng));
                        V out;
                        if (!trace(crystal, iceIndex(wl[size_t(i)]), toCrystal(fr, in), rng, out)) continue;
                        out = toWorld(fr, out);
                        const double el = std::asin(std::clamp(out.z, -1.0, 1.0)) * 180.0 / PI;
                        const double az = std::fabs(std::atan2(out.y, out.x)) * 180.0 / PI;
                        const bool peak = dot(out, in) > std::cos(PI / 180.0);
                        for (int c = 0; c < 3; ++c) {
                            const double v = w3[size_t(i) * 3 + c] / white[c] * waves;
                            all[size_t(t) * 3 + c] += v;
                            if (peak) forward[size_t(t) * 3 + c] += v;
                            else hist[(size_t(std::clamp(int(el + 90.5), 0, E - 1)) * Z + size_t(std::clamp(int(az + 0.5), 0, Z - 1))) * 3 + c] += v;
                        }
                    }
                }
                std::vector<double> sum(size_t(E) * Z * 3, 0.0);
                double fw[3] = {0, 0, 0}, total[3] = {0, 0, 0};
                for (int t = 0; t < threads; ++t) {
                    for (size_t b = 0; b < sum.size(); ++b) sum[b] += part[size_t(t)][b];
                    for (int c = 0; c < 3; ++c) fw[c] += forward[size_t(t) * 3 + c], total[c] += all[size_t(t) * 3 + c];
                }
                // Colours past Rec.709 (a channel's weight is negative at some wavelengths: a deep red bin's blue) clipped,
                // as mie_tables.cpp clips them.
                for (double& v : sum) v = std::max(0.0, v);
                float removed[3];
                std::vector<std::uint16_t> map(size_t(E) * Z * 3);
                for (int c = 0; c < 3; ++c) {
                    // Half the light is diffracted forward; of the geometric half, what stays within a degree.
                    removed[c] = float(0.5 + 0.5 * (total[c] > 0 ? fw[c] / total[c] : 0.0));
                    double kept = 0.0;
                    for (size_t b = 0; b < size_t(E) * Z; ++b) kept += sum[b * 3 + size_t(c)];
                    for (size_t b = 0; b < size_t(E) * Z; ++b)
                        map[b * 3 + size_t(c)] = half(float(kept > 0 ? sum[b * 3 + size_t(c)] / kept / solid[b] : 0.0));
                }
                std::fwrite(removed, 4, 3, f);
                std::fwrite(map.data(), 2, map.size(), f);
                std::fprintf(stderr, "%s wobble %.0f sun %.0f: forward share %.3f\n", k == 0 ? "plates" : "columns", wobble[w], sun[size_t(s)],
                             removed[1]);
            }
    std::fclose(f);
    return 0;
}
