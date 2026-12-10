// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// Checks of rainbow_phase.h on a table (tests/test_rainbow_phase.py builds and runs it): each channel's mixed phase is
// a density (integrates to 1), sample() draws by pdf(), the weight eval()/pdf() is finite and averages to 1 per
// channel, and the bows are where rain puts them. Prints one "key value" line each.
#include "rainbow_phase.h"

#include <cstdio>
#include <random>

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    rainbow::Table table;
    if (!table.load(argv[1])) {
        std::printf("error %s\n", table.error.c_str());
        return 1;
    }
    const double radius = argc > 2 ? std::atof(argv[2]) : 0.5, spread = argc > 3 ? std::atof(argv[3]) : 0.3;
    rainbow::Mixer mix;
    if (!mix.make(table, radius, spread)) return 1;
    const rainbow::View v = mix.view();
    // Integrals over the sphere, finely in cos theta.
    const int N = 400000;
    double integral[3] = {0, 0, 0}, pdfIntegral = 0;
    for (int i = 0; i < N; ++i) {
        const float c = -1.0f + 2.0f * (i + 0.5f) / N;
        float p[3];
        v.eval(c, p);
        for (int ch = 0; ch < 3; ++ch) integral[ch] += p[ch] * 2.0 * 3.14159265358979 * (2.0 / N);
        pdfIntegral += v.pdf(c) * 2.0 * 3.14159265358979 * (2.0 / N);
    }
    std::printf("integral %.4f %.4f %.4f\n", integral[0], integral[1], integral[2]);
    std::printf("pdf_integral %.4f\n", pdfIntegral);
    std::printf("keep %.4f %.4f %.4f\n", mix.keep[0], mix.keep[1], mix.keep[2]);
    // Draws: the mean weight per channel (1 if the weight is eval / pdf of the drawn density), and the share of draws
    // that land in the primary bow's band against what pdf() says.
    std::mt19937 rng(7);
    std::uniform_real_distribution<float> U(0.0f, 1.0f);
    const float d[3] = {0.0f, 0.0f, 1.0f};
    const int M = 2000000;
    double weight[3] = {0, 0, 0}, inBand = 0, worst = 0;
    for (int i = 0; i < M; ++i) {
        float w[3];
        v.sample(d, U(rng), U(rng), w);
        const float c = w[2];
        const float pd = v.pdf(c);
        float p[3];
        v.eval(c, p);
        if (pd > 0)
            for (int ch = 0; ch < 3; ++ch) {
                weight[ch] += p[ch] / pd;
                worst = std::max(worst, double(p[ch] / pd));
            }
        const double deg = std::acos(double(c)) * 180.0 / 3.14159265358979;
        if (deg > 136.0 && deg < 140.0) inBand += 1;
    }
    double expected = 0;
    for (int i = 0; i < N; ++i) {
        const float c = -1.0f + 2.0f * (i + 0.5f) / N;
        const double deg = std::acos(double(c)) * 180.0 / 3.14159265358979;
        if (deg > 136.0 && deg < 140.0) expected += v.pdf(c) * 2.0 * 3.14159265358979 * (2.0 / N);
    }
    std::printf("mean_weight %.4f %.4f %.4f\n", weight[0] / M, weight[1] / M, weight[2] / M);
    std::printf("largest_weight %.3f\n", worst);
    std::printf("band_share %.5f %.5f\n", inBand / M, expected);
    // The bows: where each channel peaks, in degrees from the point opposite the sun.
    auto peak = [&](double lo, double hi, int ch) {
        double best = -1, at = 0;
        for (double a = lo; a <= hi; a += 0.01) {
            float p[3];
            v.eval(float(std::cos((180.0 - a) * 3.14159265358979 / 180.0)), p);
            if (p[ch] > best) best = p[ch], at = a;
        }
        return at;
    };
    std::printf("primary %.2f %.2f %.2f\n", peak(38, 44, 0), peak(38, 44, 1), peak(38, 44, 2));
    std::printf("secondary %.2f %.2f %.2f\n", peak(48, 56, 0), peak(48, 56, 1), peak(48, 56, 2));
    float in[3], dark[3], bow[3];
    v.eval(float(std::cos((180.0 - 35.0) * 3.14159265358979 / 180.0)), in);
    v.eval(float(std::cos((180.0 - 46.0) * 3.14159265358979 / 180.0)), dark);
    v.eval(float(std::cos((180.0 - peak(38, 44, 0)) * 3.14159265358979 / 180.0)), bow);
    std::printf("inside_bow_band_bow %.5f %.5f %.5f\n", in[0], dark[0], bow[0]);
    return 0;
}
