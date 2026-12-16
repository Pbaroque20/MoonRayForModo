// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// OpenQMC sampling in XPU2 (MOONRAY_MODO_OPENQMC; MoonRay's own port was paused and never shipped: MoonRay keeps its sampler).
//
// The integrator's samples drawn from OpenQMC's shuffled, Owen-scrambled Sobol sequence: OpenQMC 0.7.1 (Apache-2.0,
// vendored in moonlightipr/third_party/openqmc), its oqmc::shuffledScrambledSobol, pcg and helpers, written out here as
// plain 32-bit integer arithmetic so that MoonRay's scalar code, its vector code (modo_openqmc.isph, the same steps) and
// both XPU2 lanes draw the same numbers; tests/test_openqmc_port.py checks them bit for bit against OpenQMC's own
// headers. A draw is a domain (a 32-bit key: MoonRay's sequence id hashed with the sample's dimensions) and an index
// (the sample number along that sequence); indices past 2^16 move to a domain of their own, as OpenQMC's State64Bit does.
//
// (No standard headers but stdint.h and stdlib.h; NVRTC compiles it for XPU2's card.)
#pragma once

#if defined(__CUDACC_RTC__)
typedef unsigned int modo_oqmc_u32;
#else
#include <stdint.h>
#include <stdlib.h>
typedef uint32_t modo_oqmc_u32;
#endif

#if defined(__CUDACC__) || defined(__CUDACC_RTC__)
#define MODO_OQMC_HD __host__ __device__
#else
#define MODO_OQMC_HD
#endif

#if !defined(__CUDACC_RTC__)
/// True unless MoonRay or XPU2 was started with MOONRAY_MODO_OPENQMC=0 (the plugin's preference off). Read once.
inline bool modoOpenQmc()
{
    static const bool on = [] {
        const char *value = getenv("MOONRAY_MODO_OPENQMC");
        return !value || value[0] != '0';
    }();
    return on;
}
#endif

// pcg (oqmc/pcg.h).
MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcPcgTransition(modo_oqmc_u32 state)
{
    return state * 747796405u + 2891336453u;
}

MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcPcgOutput(modo_oqmc_u32 state)
{
    state ^= state >> (4u + (state >> 28));
    state *= 277803737u;
    state ^= state >> 22;
    return state;
}

// reverse.h, permute.h, rotate.h.
MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcReverse32(modo_oqmc_u32 value)
{
    value = ((value & 0xaaaaaaaau) >> 1) | ((value & 0x55555555u) << 1);
    value = ((value & 0xccccccccu) >> 2) | ((value & 0x33333333u) << 2);
    value = ((value & 0xf0f0f0f0u) >> 4) | ((value & 0x0f0f0f0fu) << 4);
    value = ((value & 0xff00ff00u) >> 8) | ((value & 0x00ff00ffu) << 8);
    return (value >> 16) | (value << 16);
}

MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcLaineKarras(modo_oqmc_u32 value, modo_oqmc_u32 seed)
{
    value ^= value * 0x3d20adeau;
    value += seed;
    value *= (seed >> 16) | 1u;
    value ^= value * 0x05526c56u;
    value ^= value * 0x53a22864u;
    return value;
}

MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcRotateBytes(modo_oqmc_u32 value, int distance)
{
    const modo_oqmc_u32 d = modo_oqmc_u32(distance * 8);
    return (value >> (d & 31u)) | (value << ((0u - d) & 31u));
}

// owen.h: sobolReversedIndex's scalar path, its four dimensions' direction numbers.
MODO_OQMC_HD inline modo_oqmc_u32 modoOqmcSobolReversed(modo_oqmc_u32 index16, int dimension)
{
    if (dimension == 0) return modoOqmcReverse32(index16) >> 16;
    const modo_oqmc_u32 directions[3][16] = {
        {0xffffu, 0x5555u, 0x3333u, 0x1111u, 0x0f0fu, 0x0505u, 0x0303u, 0x0101u,
         0x00ffu, 0x0055u, 0x0033u, 0x0011u, 0x000fu, 0x0005u, 0x0003u, 0x0001u},
        {0xaa09u, 0x7706u, 0x3903u, 0x1601u, 0x09aau, 0x0677u, 0x0339u, 0x0116u,
         0x00a3u, 0x0071u, 0x003au, 0x0017u, 0x0009u, 0x0006u, 0x0003u, 0x0001u},
        {0xa0c3u, 0x4041u, 0x302du, 0x101eu, 0x0b67u, 0x079au, 0x02a4u, 0x011bu,
         0x00c9u, 0x0045u, 0x002eu, 0x001fu, 0x000au, 0x0004u, 0x0003u, 0x0001u},
    };
    modo_oqmc_u32 sample = 0;
    for (int i = 0; i < 16; ++i) {
        if (index16 & (1u << i)) sample ^= directions[dimension - 1][i];
    }
    return sample;
}

/// oqmc::shuffledScrambledSobol<dims> (dims 1 to 4): the index shuffled by the seed, each dimension's Sobol value
/// Owen-scrambled by the seed's bytes, as 32-bit values.
MODO_OQMC_HD inline void modoOqmcShuffledScrambledSobol(modo_oqmc_u32 index, modo_oqmc_u32 seed, int dims, modo_oqmc_u32 *sample)
{
    index = modoOqmcLaineKarras(modoOqmcReverse32(index), seed);
    for (int i = 0; i < dims; ++i) {
        modo_oqmc_u32 v = modoOqmcSobolReversed(index >> 16, i);
        v = modoOqmcLaineKarras(v, modoOqmcRotateBytes(seed, i));
        sample[i] = modoOqmcReverse32(v);
    }
}

/// oqmc::uintToFloat: [0, 1), never 1.
MODO_OQMC_HD inline float modoOqmcToFloat(modo_oqmc_u32 value)
{
    const float f = float(value) * 2.3283064365386962890625e-10f;
    return f < 0.999999940395355224609375f ? f : 0.999999940395355224609375f;
}

/// A draw of dims values (1 to 4) in [0, 1): the domain's key and the sample's index along it. The key is turned into
/// OpenQMC's pattern id as a domain is (State64Bit::newDomain); an index past 2^16 adds its high part as another domain.
MODO_OQMC_HD inline void modoOqmcDraw(modo_oqmc_u32 key, modo_oqmc_u32 index, int dims, float *out)
{
    modo_oqmc_u32 pattern = modoOqmcPcgTransition(key);
    if (index >> 16) pattern = modoOqmcPcgTransition(pattern + (index >> 16));
    modo_oqmc_u32 bits[4];
    modoOqmcShuffledScrambledSobol(index & 0xffffu, modoOqmcPcgOutput(pattern), dims, bits);
    for (int i = 0; i < dims; ++i) out[i] = modoOqmcToFloat(bits[i]);
}
