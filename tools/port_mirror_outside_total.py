# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Mirror and refraction bounces past Total bounces (max_depth): one direction followed.

MoonRay ends a path's indirect lighting once its ray depth reaches max_depth (PathIntegrator.cc computeRadianceRecurse,
PathIntegratorBundled.ispc), and the ray depth counts every bounce, a pass through smooth glass or a mirror included.
Total (4 unless changed) so cut glass off before Mirror / Refraction (max_mirror_depth) did: a ray through a glass
teapot crosses four surfaces to pass one wall and out the far side, and more at its base, where it ended inside the
glass, black. Raising Mirror / Refraction alone changed nothing (a tester, 2026-11-29: rays "dying midway into the
volume even though ray traversal / bounces are set to high"). Raising Total too made glass slow: MoonRay follows every
lobe at every hit (BsdfSampler: at least one sample a lobe), so a path through glass doubles, reflection and refraction,
at each surface.

Unless MoonRay is started with MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL=0 (the plugin's preference off; unset is on), a path
that has reached Total goes on through mirror and refraction lobes alone, up to Mirror / Refraction, and at each such
hit follows one of them, chosen at random in proportion to what it carries (the luminance of its sample's throughput),
its throughput divided by that chance: the same picture on average, a little noisier deep in the glass, one ray a
bounce. Diffuse and glossy bounces stop at Total as before; before Total nothing changes. Off, as MoonRay has it.

The first version of this override (2026-11-29, the same day, never released) left mirror bounces out of Total and
followed every lobe: 2.2 s -> 21.8 s at Mirror / Refraction 8 on four nested glass spheres, and no end at 16. This tool
takes its edits back out where it finds them."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HEADER = PBR / 'core/ModoMirrorDepth.h'
HEADER_TEXT = '''// Modo: mirror and refraction bounces past Total bounces, one direction followed (tools/port_mirror_outside_total.py).
#pragma once

#include <cstdint>
#include <cstdlib>

namespace moonray {
namespace pbr {

/// True unless MoonRay was started with MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL=0. Read once.
inline bool modoMirrorOutsideTotal()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL");
        return !value || value[0] != '0';
    }();
    return on;
}

/// A number in [0, 1) for the choice of a direction past Total, from the pixel, its sample, the depth and the path's
/// sequence: the same in every run. PathIntegratorMultiSampler.ispc has the same function.
inline float modoLobePick(uint32_t pixel, int subpixel, int depth, uint32_t sequence)
{
    uint32_t h = pixel * 0x9E3779B1u;
    h ^= (static_cast<uint32_t>(subpixel) + 0x7F4A7C15u) * 0x85EBCA77u;
    h ^= (static_cast<uint32_t>(depth) + 1u) * 0xC2B2AE3Du;
    h ^= sequence * 0x27D4EB2Fu;
    h ^= h >> 16; h *= 0x7FEB352Du; h ^= h >> 15; h *= 0x846CA68Bu; h ^= h >> 16;
    return static_cast<float>(h >> 8) * (1.0f / 16777216.0f);
}

} // namespace pbr
} // namespace moonray
'''

# The first version's edits, taken back out (first: what it made; second: MoonRay's own text).
UNDO = {
    'integrator/PathIntegrator.cc': [(
        '''    // Modo: Total bounces counts the bounces off other lobes than mirror and refraction ones, which Mirror / Refraction
    // limits alone (tools/port_mirror_outside_total.py).
    const int modoTotalDepth = modoMirrorOutsideTotal() ? pv.nonMirrorDepth : ray.getDepth();
    if ((mBsdfSamples > 0) && (modoTotalDepth < mMaxDepth) && lobe) {
''',
        '''    if ((mBsdfSamples > 0) && (ray.getDepth() < mMaxDepth) && lobe) {
''')],
    'integrator/PathIntegratorBundled.ispc': [(
        '''        // Modo: Total bounces counts the bounces off other lobes than mirror and refraction ones, which Mirror /
        // Refraction limits alone (tools/port_mirror_outside_total.py).
        const varying int modoTotalDepth = CPP_modoMirrorOutsideTotal() ? pv.nonMirrorDepth : rayDepth;
        varying bool doIndirect = (this->mBsdfSamples > 0  &&  modoTotalDepth < this->mMaxDepth);
''',
        '''        varying bool doIndirect = (this->mBsdfSamples > 0  &&  rayDepth < this->mMaxDepth);
''')],
}

# The first version's C entry point for the ISPC code, under its own comment, taken out (this version adds its own).
UNDO['integrator/PathIntegratorUtil.cc'] = [(
    """
// Modo: mirror and refraction bounces outside Total bounces' switch (tools/port_mirror_outside_total.py).
int
CPP_modoMirrorOutsideTotal()
{
    return modoMirrorOutsideTotal() ? 1 : 0;
}
""", "")]
UNDO['integrator/PathIntegratorUtil.h'] = [(
    """
// Modo: mirror and refraction bounces outside Total bounces' switch (tools/port_mirror_outside_total.py)
int CPP_modoMirrorOutsideTotal();
""", "")]
UNDO['integrator/PathIntegrator.isph'] = [(
    """
// Modo: mirror and refraction bounces outside Total bounces' switch (tools/port_mirror_outside_total.py)
extern "C" uniform int
CPP_modoMirrorOutsideTotal();
""", "")]

SCALAR_INCLUDE_OLD = '''#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>
#include "BsdfSampler.h"
'''
SCALAR_DEPTH_OLD = '''    if ((mBsdfSamples > 0) && (ray.getDepth() < mMaxDepth) && lobe) {
        if (pv.diffuseDepth < mMaxDiffuseDepth) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_DIFFUSE);
        if (pv.glossyDepth  < mMaxGlossyDepth ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_GLOSSY);
        if (pv.mirrorDepth  < mMaxMirrorDepth ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_MIRROR);
        if (pv.hairDepth    < mMaxHairDepth   ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_SURFACE_SIDES);
    }
    bool doIndirect = (indirectFlags != shading::BsdfLobe::Type::NONE);
'''
SCALAR_DEPTH_NEW = '''    if ((mBsdfSamples > 0) && (ray.getDepth() < mMaxDepth) && lobe) {
        if (pv.diffuseDepth < mMaxDiffuseDepth) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_DIFFUSE);
        if (pv.glossyDepth  < mMaxGlossyDepth ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_GLOSSY);
        if (pv.mirrorDepth  < mMaxMirrorDepth ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_MIRROR);
        if (pv.hairDepth    < mMaxHairDepth   ) setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_SURFACE_SIDES);
    } else if (modoMirrorOutsideTotal() && (mBsdfSamples > 0) && (mMaxDepth > 0) && lobe &&
               pv.mirrorDepth < mMaxMirrorDepth) {
        // Modo: past Total, on through mirror and refraction lobes alone, one of them followed
        // (PathIntegratorMultiSampler.cc, tools/port_mirror_outside_total.py).
        setFlag(indirectFlags, shading::BsdfLobe::Type::ALL_MIRROR);
    }
    bool doIndirect = (indirectFlags != shading::BsdfLobe::Type::NONE);
'''

MS_INCLUDE_OLD = '''#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>
'''
MS_INCLUDE_NEW = '''#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>
#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>
'''
MS_PICK_OLD = '''    // Trace bsdf sample continuation rays. We accumulate both direct and
    // indirect lighting contributions accordingly
    int s = 0;
'''
MS_PICK_NEW = '''    // Modo: past Total, one mirror or refraction direction followed, chosen in proportion to what it carries, its
    // throughput divided by its chance (tools/port_mirror_outside_total.py).
    const bool modoPastTotal = modoMirrorOutsideTotal() && parentRay.getDepth() >= mMaxDepth;
    int modoChosen = -1;
    float modoScale = 1.0f;
    if (modoPastTotal) {
        float whole = 0.0f;
        for (int l = 0, t = 0; l < bSampler.getLobeCount(); ++l) {
            const shading::BsdfLobe *held = bSampler.getLobe(l);
            const bool follows = held->matchesFlags(indirectFlags) && held->matchesFlags(shading::BsdfLobe::ALL_MIRROR);
            for (int i = 0; i < bSampler.getLobeSampleCount(l); ++i, ++t) {
                if (follows && !bsmp[t].isInvalid()) {
                    whole += scene_rdl2::math::max(scene_rdl2::math::luminance(bsmp[t].tIndirect), 0.0f);
                }
            }
        }
        if (whole > 0.0f) {
            float pick = modoLobePick(sp.mPixel, sp.mSubpixelIndex, parentRay.getDepth(), sequenceID) * whole;
            for (int l = 0, t = 0; l < bSampler.getLobeCount(); ++l) {
                const shading::BsdfLobe *held = bSampler.getLobe(l);
                const bool follows = held->matchesFlags(indirectFlags) && held->matchesFlags(shading::BsdfLobe::ALL_MIRROR);
                for (int i = 0; i < bSampler.getLobeSampleCount(l); ++i, ++t) {
                    if (!follows || bsmp[t].isInvalid()) {
                        continue;
                    }
                    const float part = scene_rdl2::math::max(scene_rdl2::math::luminance(bsmp[t].tIndirect), 0.0f);
                    if (part <= 0.0f) {
                        continue;
                    }
                    if (modoChosen < 0 || pick >= 0.0f) {
                        modoChosen = t;
                        modoScale = whole / part;
                    }
                    pick -= part;
                }
            }
        }
    }

    // Trace bsdf sample continuation rays. We accumulate both direct and
    // indirect lighting contributions accordingly
    int s = 0;
'''
MS_SKIP_OLD = '''            if (!doIndirect) {
                continue;
            }

            // Check transparency threshold
            float newAccumOpacity;
'''
MS_SKIP_NEW = '''            if (!doIndirect) {
                continue;
            }
            // Modo: past Total, only the chosen mirror or refraction direction (tools/port_mirror_outside_total.py).
            if (modoPastTotal && mirrorLobe && s != modoChosen) {
                continue;
            }

            // Check transparency threshold
            float newAccumOpacity;
'''
MS_SCALE_OLD = '''            PathVertex pv;
            pv.pathThroughput = bsmp[s].tIndirect;
'''
MS_SCALE_NEW = '''            PathVertex pv;
            pv.pathThroughput = bsmp[s].tIndirect;
            if (s == modoChosen) {
                pv.pathThroughput *= modoScale;   // Modo: divided by its chance (tools/port_mirror_outside_total.py)
            }
'''

ISPC_PICK_FN_OLD = '''// This is a modified version of addIndirectOrDirectVisibleContributions,
// which is altered to handle bundling.
'''
ISPC_PICK_FN_NEW = '''// Modo: ModoMirrorDepth.h's modoLobePick, the same numbers (tools/port_mirror_outside_total.py).
inline varying float
modoLobePick(varying uint32_t pixel, varying int subpixel, varying int depth, varying uint32_t sequence)
{
    varying uint32_t h = pixel * 0x9E3779B1u;
    h ^= ((varying uint32_t)subpixel + 0x7F4A7C15u) * 0x85EBCA77u;
    h ^= ((varying uint32_t)depth + 1u) * 0xC2B2AE3Du;
    h ^= sequence * 0x27D4EB2Fu;
    h ^= h >> 16; h *= 0x7FEB352Du; h ^= h >> 15; h *= 0x846CA68Bu; h ^= h >> 16;
    return (varying float)(h >> 8) * (1.0f / 16777216.0f);
}

// This is a modified version of addIndirectOrDirectVisibleContributions,
// which is altered to handle bundling.
'''
ISPC_PICK_OLD = '''    // Trace bsdf sample continuation rays. We accumulate either direct or
    // indirect lighting contributions accordingly
'''
ISPC_PICK_NEW = '''    // Modo: past Total, one mirror or refraction direction followed, chosen in proportion to what it carries, its
    // throughput divided by its chance (tools/port_mirror_outside_total.py).
    const varying bool modoPastTotal = CPP_modoMirrorOutsideTotal() != 0 && parentRay.ext.depth >= this->mMaxDepth;
    varying int modoChosen = -1;
    varying float modoScale = 1.0f;
    if (modoPastTotal) {
        varying float whole = 0.0f;
        for (uniform int l = 0; l < BsdfSampler_getLobeCount(&bSampler); ++l) {
            const varying BsdfLobe * uniform held = BsdfSampler_getLobe(&bSampler, l);
            if (!isActive(held)) {
                continue;
            }
            const varying bool follows = BsdfLobe_matchesFlags(held, indirectFlags) &&
                                         BsdfLobe_matchesFlags(held, BSDF_LOBE_TYPE_ALL_MIRROR);
            const varying int count = BsdfSampler_getLobeSampleCount(&bSampler, l);
            const uniform int first = bSampler.mLobeToSampleIndex[l];
            for (uniform int i = 0; i < reduce_max(count); ++i) {
                if (i < count && follows && !BsdfSample_isInvalid(&bsmp[first + i])) {
                    whole += max(luminance(bsmp[first + i].tIndirect), 0.0f);
                }
            }
        }
        if (whole > 0.0f) {
            varying float pick = modoLobePick(sp.mPixel, sp.mSubpixelIndex, parentRay.ext.depth, sequenceID) * whole;
            for (uniform int l = 0; l < BsdfSampler_getLobeCount(&bSampler); ++l) {
                const varying BsdfLobe * uniform held = BsdfSampler_getLobe(&bSampler, l);
                if (!isActive(held)) {
                    continue;
                }
                const varying bool follows = BsdfLobe_matchesFlags(held, indirectFlags) &&
                                             BsdfLobe_matchesFlags(held, BSDF_LOBE_TYPE_ALL_MIRROR);
                const varying int count = BsdfSampler_getLobeSampleCount(&bSampler, l);
                const uniform int first = bSampler.mLobeToSampleIndex[l];
                for (uniform int i = 0; i < reduce_max(count); ++i) {
                    if (i < count && follows && !BsdfSample_isInvalid(&bsmp[first + i])) {
                        const varying float part = max(luminance(bsmp[first + i].tIndirect), 0.0f);
                        if (part > 0.0f) {
                            if (modoChosen < 0 || pick >= 0.0f) {
                                modoChosen = first + i;
                                modoScale = whole / part;
                            }
                            pick -= part;
                        }
                    }
                }
            }
        }
    }

    // Trace bsdf sample continuation rays. We accumulate either direct or
    // indirect lighting contributions accordingly
'''
ISPC_SKIP_OLD = '''            snapshotLaneUtilization(pbrTls->mStatistics, STATS_VEC_INDIRECT_D);
            if (!doIndirect) {
                continue;
            }
'''
ISPC_SKIP_NEW = '''            snapshotLaneUtilization(pbrTls->mStatistics, STATS_VEC_INDIRECT_D);
            if (!doIndirect) {
                continue;
            }
            // Modo: past Total, only the chosen mirror or refraction direction (tools/port_mirror_outside_total.py).
            if (modoPastTotal && mirrorLobe && s != modoChosen) {
                continue;
            }
'''
ISPC_SCALE_OLD = '''            pv.pathThroughput = currSamp->tIndirect;
'''
ISPC_SCALE_NEW = '''            pv.pathThroughput = currSamp->tIndirect;
            if (s == modoChosen) {
                pv.pathThroughput = pv.pathThroughput * modoScale;   // Modo: divided by its chance
            }
'''
BUNDLED_DEPTH_OLD = '''            Flags_set(&indirectFlags, (doIndirect  ?
                    BSDF_LOBE_TYPE_ALL_SURFACE_SIDES :  BSDF_LOBE_TYPE_NONE));
        }
'''
BUNDLED_DEPTH_NEW = '''            Flags_set(&indirectFlags, (doIndirect  ?
                    BSDF_LOBE_TYPE_ALL_SURFACE_SIDES :  BSDF_LOBE_TYPE_NONE));
        } else if (CPP_modoMirrorOutsideTotal() != 0 && this->mBsdfSamples > 0 && this->mMaxDepth > 0 &&
                   pv.mirrorDepth < this->mMaxMirrorDepth) {
            // Modo: past Total, on through mirror and refraction lobes alone, one of them followed
            // (PathIntegratorMultiSampler.ispc, tools/port_mirror_outside_total.py).
            Flags_set(&indirectFlags, BSDF_LOBE_TYPE_MIRROR);
            Flags_set(&indirectFlags, BSDF_LOBE_TYPE_ALL_SURFACE_SIDES);
            doIndirect = true;
        }
'''

# The switch's C entry point for the ISPC code (PathIntegratorUtil), as the first version had it.
UTIL_INCLUDE_OLD = '''#include <moonray/rendering/pbr/core/ModoGlassAlpha.h>
'''
UTIL_INCLUDE_NEW = '''#include <moonray/rendering/pbr/core/ModoGlassAlpha.h>
#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>
'''
UTIL_DEFINE_OLD = '''CPP_modoGlassAlpha()
{
    return modoGlassAlpha() ? 1 : 0;
}
'''
UTIL_DEFINE_NEW = '''CPP_modoGlassAlpha()
{
    return modoGlassAlpha() ? 1 : 0;
}

// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py).
int
CPP_modoMirrorOutsideTotal()
{
    return modoMirrorOutsideTotal() ? 1 : 0;
}
'''
UTIL_DECLARE_OLD = '''int CPP_modoGlassAlpha();
'''
UTIL_DECLARE_NEW = '''int CPP_modoGlassAlpha();

// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
int CPP_modoMirrorOutsideTotal();
'''
ISPH_DECLARE_OLD = '''extern "C" uniform int
CPP_modoGlassAlpha();
'''
ISPH_DECLARE_NEW = '''extern "C" uniform int
CPP_modoGlassAlpha();

// Modo: mirror and refraction bounces past Total bounces' switch (tools/port_mirror_outside_total.py)
extern "C" uniform int
CPP_modoMirrorOutsideTotal();
'''
SCALAR_HEADER_OLD = '''#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>
#include <moonray/rendering/pbr/core/DeepBuffer.h>
'''
SCALAR_HEADER_NEW = '''#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>
#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>
#include <moonray/rendering/pbr/core/DeepBuffer.h>
'''

EDITS = {
    'integrator/PathIntegrator.cc': [(SCALAR_HEADER_OLD, SCALAR_HEADER_NEW, 1), (SCALAR_DEPTH_OLD, SCALAR_DEPTH_NEW, 1)],
    'integrator/PathIntegratorMultiSampler.cc': [(MS_INCLUDE_OLD, MS_INCLUDE_NEW, 1), (MS_PICK_OLD, MS_PICK_NEW, 1),
                                                 (MS_SKIP_OLD, MS_SKIP_NEW, 1), (MS_SCALE_OLD, MS_SCALE_NEW, 1)],
    'integrator/PathIntegratorUtil.cc': [(UTIL_INCLUDE_OLD, UTIL_INCLUDE_NEW, 1), (UTIL_DEFINE_OLD, UTIL_DEFINE_NEW, 1)],
    'integrator/PathIntegratorUtil.h': [(UTIL_DECLARE_OLD, UTIL_DECLARE_NEW, 1)],
    'integrator/PathIntegrator.isph': [(ISPH_DECLARE_OLD, ISPH_DECLARE_NEW, 1)],
    'integrator/PathIntegratorMultiSampler.ispc': [(ISPC_PICK_FN_OLD, ISPC_PICK_FN_NEW, 1), (ISPC_PICK_OLD, ISPC_PICK_NEW, 1),
                                                   (ISPC_SKIP_OLD, ISPC_SKIP_NEW, 1), (ISPC_SCALE_OLD, ISPC_SCALE_NEW, 1)],
    'integrator/PathIntegratorBundled.ispc': [(BUNDLED_DEPTH_OLD, BUNDLED_DEPTH_NEW, 1)],
}


def endings(text, *parts):
    crlf = '\r\n' in text
    return [p.replace('\n', '\r\n') if crlf else p for p in parts]


def patch_text(name, text, edits):
    for old, new, count in edits:
        o, n = endings(text, old, new)
        if n in text:
            continue
        if text.count(o) != count:
            raise RuntimeError('Mirror depth anchor missing or ambiguous in %s: %r' % (name, old[:80]))
        text = text.replace(o, n)
    return text


def main():
    header = HEADER_TEXT.replace('\n', '\r\n')
    if not HEADER.exists() or HEADER.read_bytes().decode('utf-8') != header:
        HEADER.write_bytes(header.encode('utf-8'))
        print('wrote', HEADER.relative_to(PBR))
    for name in sorted(set(EDITS) | set(UNDO)):
        source = PBR / name
        text = source.read_bytes().decode('utf-8')
        patched = text
        for made, own in UNDO.get(name, ()):
            m, o = endings(patched, made, own)
            patched = patched.replace(m, o)
        # The first version included the header after ModoShadowCatcher.h directly; this one keeps its own line.
        if name == 'integrator/PathIntegrator.cc':
            first, plain = endings(patched, '#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>\n#include <moonray/rendering/pbr/core/ModoMirrorDepth.h>\n#include <moonray/rendering/pbr/core/DeepBuffer.h>\n',
                                   '#include <moonray/rendering/pbr/core/ModoShadowCatcher.h>\n#include <moonray/rendering/pbr/core/DeepBuffer.h>\n')
            patched = patched.replace(first, plain)
        patched = patch_text(name, patched, EDITS.get(name, ()))
        if patched != text:
            source.write_bytes(patched.encode('utf-8'))
            print('patched', name)
        else:
            print('already in', name)


if __name__ == '__main__':
    main()
