# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rainbows in rain for MoonRay: volumes that scatter by a table per colour channel (MoonRay Source Override "Rainbows in
rain", MOONRAY_MODO_RAINBOW).

MoonRay's volumes scatter by one Henyey-Greenstein lobe, the same for red, green and blue. A rainbow is the opposite:
water drops send red out at 42.3 degrees from the point opposite the sun and violet at 40.6, so the phase must differ by
channel. A RainVolume (native-port/volumes/ModoRain) mixes its drops' scattering from a Mie table
(rainbow/rainbow_phase.h) and sets it in the shading library's registry (native-port/modo_rainbow.h). This makes the
volume integrator use it:

- pbr/core/VolumePhase.h: the phase is Henyey-Greenstein mixed with a rainbow table by the rain's share of the
  scattering; eval() gives a colour, pdf() the mixture's density, sample() draws from the table or the lobe by that
  share, weight() is eval / pdf (exactly 1 where there is no rain, so other volumes render as they did);
- pbr/integrator/VolumeProperties.h: each march step keeps its rain's table and share;
- pbr/integrator/PathIntegratorVolume.cc: evalVolumeShaders finds each volume's table (the registry), gives the rain's
  share of the scattering (SUM: its share of the scattering; MAX and RND: the chosen volume's) and the other volumes'
  anisotropy over their own scattering; every phase evaluation takes the colour, and every sampled scattering
  direction weighs the path by weight().

- PathIntegratorVolume.cc again: an iridescent cloud's phase is chosen at each step by the point (modo_rainbow::at),
  its droplets growing with depth into the cloud (rainbow/cloud_depth.h).

With MOONRAY_MODO_RAINBOW=0 no RainVolume sets a table, and every volume scatters as MoonRay's source has it.

Run on the upstream tree before building; it can be run again (each step checks it is done)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'
CHANGED = []


def write(path, text):
    if path.is_file() and path.read_text(encoding='utf-8') == text:
        return
    path.write_text(text, encoding='utf-8', newline='\n')
    CHANGED.append(path)


def edit(text, old, new, count=1, what=''):
    if new in text and old not in text:
        return text
    if text.count(old) != count:
        raise SystemExit('%s: %r is there %d times, not %d' % (what, old[:80], text.count(old), count))
    return text.replace(old, new)


# ---- VolumePhase ------------------------------------------------------------------------------------------------
PHASE = PBR / 'core/VolumePhase.h'
phase = PHASE.read_text(encoding='utf-8')
if 'modo_rainbow' not in phase:
    phase = edit(phase, '#include <scene_rdl2/common/math/Vec3.h>\n',
                 '#include <scene_rdl2/common/math/Vec3.h>\n#include <scene_rdl2/common/math/Color.h>\n\n'
                 '// Modo: rainbows in rain (tools/port_rainbow.py, MOONRAY_MODO_RAINBOW).\n#include "modo_rainbow.h"\n', what='VolumePhase')
    phase = edit(phase, '''    explicit VolumePhase(float g): mG(g) {}

    float eval(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {''',
                 '''    // Modo: with a rain's table (rainbow/rainbow_phase.h) and its share of the scattering, the phase is the lobe
    // mixed with the table by that share, per colour channel (tools/port_rainbow.py).
    explicit VolumePhase(float g, const ::rainbow::View* rainbow = nullptr, float rainbowShare = 0.0f):
        mG(g),
        mRainbow(rainbow && rainbowShare > 0.0f ? rainbow : nullptr),
        mShare(mRainbow ? scene_rdl2::math::min(1.0f, rainbowShare) : 0.0f) {}

    // The phase per colour channel.
    scene_rdl2::math::Color eval(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {
        const float lobe = evalLobe(wo, wi);
        if (!mRainbow) {
            return scene_rdl2::math::Color(lobe);
        }
        float rgb[3];
        mRainbow->eval(-scene_rdl2::math::dot(wo, wi), rgb);
        const float rest = (1.0f - mShare) * lobe;
        return scene_rdl2::math::Color(rest + mShare * rgb[0], rest + mShare * rgb[1], rest + mShare * rgb[2]);
    }

    // A sampled direction's weight, eval / pdf: 1 where the lobe alone was sampled (MoonRay's phase is sampled
    // perfectly), the table's colour over the mixture's density where there is rain.
    scene_rdl2::math::Color weight(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {
        if (!mRainbow) {
            return scene_rdl2::math::Color(1.0f);
        }
        const float p = pdf(wo, wi);
        return p > 0.0f && scene_rdl2::math::isfinite(p) ? eval(wo, wi) / p : scene_rdl2::math::Color(0.0f);
    }

private:
    float evalLobe(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {''', what='VolumePhase')
    phase = edit(phase, '''    scene_rdl2::math::Vec3f sample(const scene_rdl2::math::Vec3f& wo, float u1, float u2) const {
        if (scene_rdl2::math::abs(mG) <= 1e-3f) {''',
                 '''public:
    scene_rdl2::math::Vec3f sample(const scene_rdl2::math::Vec3f& wo, float u1, float u2) const {
        if (mRainbow) {
            // The table by the rain's share, around the direction the light travels (-wo); else the lobe.
            if (u1 < mShare) {
                const float d[3] = {-wo.x, -wo.y, -wo.z};
                float out[3];
                mRainbow->sample(d, scene_rdl2::math::min(u1 / mShare, 0.99999994f), u2, out);
                return scene_rdl2::math::Vec3f(out[0], out[1], out[2]);
            }
            u1 = scene_rdl2::math::min((u1 - mShare) / (1.0f - mShare), 0.99999994f);
        }
        if (scene_rdl2::math::abs(mG) <= 1e-3f) {''', what='VolumePhase')
    phase = edit(phase, '''    float pdf(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {
        return eval(wo, wi);
    }

private:
    float mG;''', '''    float pdf(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {
        const float lobe = evalLobe(wo, wi);
        if (!mRainbow) {
            return lobe;
        }
        return (1.0f - mShare) * lobe + mShare * mRainbow->pdf(-scene_rdl2::math::dot(wo, wi));
    }

private:
    float mG;
    const ::rainbow::View* mRainbow;
    float mShare;''', what='VolumePhase')
    write(PHASE, phase)

# ---- VolumeProperties -------------------------------------------------------------------------------------------
PROPS = PBR / 'integrator/VolumeProperties.h'
props = PROPS.read_text(encoding='utf-8')
if 'mModoRainbow' not in props:
    props = edit(props, 'namespace moonray {\nnamespace pbr {\n',
                 'namespace rainbow { struct View; }\n\nnamespace moonray {\nnamespace pbr {\n', what='VolumeProperties')
    props = edit(props, '''    float mG;
    float mTStart;''', '''    float mG;
    // Modo: the step's rain table and the rain's share of its scattering (tools/port_rainbow.py).
    const ::rainbow::View* mModoRainbow = nullptr;
    float mModoRainbowShare = 0.0f;
    float mTStart;''', what='VolumeProperties')
    write(PROPS, props)

# ---- The integrator ---------------------------------------------------------------------------------------------
VOLUME = PBR / 'integrator/PathIntegratorVolume.cc'
text = VOLUME.read_text(encoding='utf-8')
if 'modoRainbowShare' not in text:
    what = 'PathIntegratorVolume.cc'
    # evalVolumeShaders: each volume's table, the rain's share, the other volumes' anisotropy over their own scattering.
    text = edit(text, '''        scene_rdl2::math::Color* sigmaSh, float* surfaceOpacityThreshold, float* g,
        scene_rdl2::math::Color* emission, int* volumeIdSampled, float rayVolumeDepth)
{''', '''        scene_rdl2::math::Color* sigmaSh, float* surfaceOpacityThreshold, float* g,
        scene_rdl2::math::Color* emission, int* volumeIdSampled, float rayVolumeDepth,
        const ::rainbow::View** modoRainbow = nullptr, float* modoRainbowShare = nullptr)
{''', what=what)
    text = edit(text, '''    scene_rdl2::math::Color sigmaTSum(0.f);

    float maxSigmaTLum = scene_rdl2::math::neg_inf;
''', '''    scene_rdl2::math::Color sigmaTSum(0.f);

    float maxSigmaTLum = scene_rdl2::math::neg_inf;

    // Modo: rainbows in rain (tools/port_rainbow.py). The rain volumes' tables (RainVolume, modo_rainbow.h): the one
    // that scatters most of them, and their scattering; the volume chosen (MAX, RND) takes its own.
    const ::rainbow::View* modoRbView = nullptr;
    float modoRbScatter = 0.0f, modoRbBest = -1.0f;
    const ::rainbow::View** modoRbs = nullptr;
    if (modoRainbow && overlapMode == VolumeOverlapMode::RND) {
        modoRbs = arena->allocArray<const ::rainbow::View*>(volumeRegionsCount);
    }
    auto modoFinish = [&](bool chosen) {
        if (!modoRainbow) {
            return;
        }
        *modoRainbow = nullptr;
        *modoRainbowShare = 0.0f;
        if (!modoRbView) {
            return;
        }
        if (chosen) {
            *modoRainbow = modoRbView;
            *modoRainbowShare = 1.0f;
            return;
        }
        const float all = scene_rdl2::math::luminance(*sigmaS);
        if (!(all > 0.0f)) {
            return;
        }
        *modoRainbow = modoRbView;
        *modoRainbowShare = scene_rdl2::math::min(1.0f, modoRbScatter / all);
        // The others' lobe: their anisotropy over their own scattering (a rain volume gives none).
        const float rest = all - modoRbScatter;
        *g = rest > 1e-12f ? scene_rdl2::math::luminance(anisotropy) / rest : 0.0f;
    };
''', what=what)
    text = edit(text, '''        const scene_rdl2::rdl2::VolumeShader* volumeShader = sampleInfo.getShader();
        bool isCutout = enableCutouts && volumeShader->isCutout();
''', '''        const scene_rdl2::rdl2::VolumeShader* volumeShader = sampleInfo.getShader();
        bool isCutout = enableCutouts && volumeShader->isCutout();
        const ::rainbow::View* modoRb = modoRainbow && !isCutout ? shading::modo_rainbow::of(volumeShader) : nullptr;
        if (modoRbs) {
            modoRbs[i] = modoRb;
        }
''', what=what)
    # MAX: the chosen volume's table.
    text = edit(text, '''                        anisotropy = scatter * volumeShader->anisotropy(shadingTls, state);
                    } else {
                        *sigmaT = scene_rdl2::math::Color(0.f);
                        *sigmaTh = sigmaTLocal;''', '''                        anisotropy = scatter * volumeShader->anisotropy(shadingTls, state);
                        modoRbView = modoRb;
                    } else {
                        modoRbView = nullptr;
                        *sigmaT = scene_rdl2::math::Color(0.f);
                        *sigmaTh = sigmaTLocal;''', what=what)
    # SUM: each rain's scattering.
    text = edit(text, '''                    anisotropy += scatter * volumeShader->anisotropy(shadingTls, state);
                } else {
                    *sigmaTh += sigmaTLocal;''', '''                    anisotropy += scatter * volumeShader->anisotropy(shadingTls, state);
                    if (modoRb) {
                        const float modoL = scene_rdl2::math::luminance(scatter);
                        modoRbScatter += modoL;
                        if (modoL > modoRbBest) {
                            modoRbBest = modoL;
                            modoRbView = modoRb;
                        }
                    }
                } else {
                    *sigmaTh += sigmaTLocal;''', what=what)
    # RND: the chosen volume's (the first, in a vacuum).
    text = edit(text, '''            *volumeIdSampled = volumeIds[0];
            *g = scene_rdl2::math::luminance(anisotropy);
            float normalization = scene_rdl2::math::luminance(*sigmaS);
            if (normalization > 0.0f) {
                *g /= normalization;
            }
            return;''', '''            *volumeIdSampled = volumeIds[0];
            *g = scene_rdl2::math::luminance(anisotropy);
            float normalization = scene_rdl2::math::luminance(*sigmaS);
            if (normalization > 0.0f) {
                *g /= normalization;
            }
            modoRbView = modoRbs ? modoRbs[0] : nullptr;
            modoFinish(true);
            return;''', what=what)
    text = edit(text, '''        *surfaceOpacityThreshold = surfaceOpacityThresholds[volIdx];
        *volumeIdSampled = volumeIds[volIdx];
    }

    *g = scene_rdl2::math::luminance(anisotropy);
    float normalization = scene_rdl2::math::luminance(*sigmaS);
    if (normalization > 0.0f) {
        *g /= normalization;
    }
}''', '''        *surfaceOpacityThreshold = surfaceOpacityThresholds[volIdx];
        *volumeIdSampled = volumeIds[volIdx];
        modoRbView = modoRbs ? modoRbs[volIdx] : nullptr;
    }

    *g = scene_rdl2::math::luminance(anisotropy);
    float normalization = scene_rdl2::math::luminance(*sigmaS);
    if (normalization > 0.0f) {
        *g /= normalization;
    }
    modoFinish(overlapMode != VolumeOverlapMode::SUM);
}''', what=what)
    # The march steps keep their rain.
    calls = list(re.finditer(r'(\n(?P<ind>[ \t]+)float g;\n)(?P<body>(?:(?!\n[ \t]+float g;\n).)*?&g, emissions, &volumeIdSampled, (?P<depth>rayVolumeDepth|-1)\);\n'
                             r'(?:(?!volumeProperties\[marchingStepsCount\+\+\]).)*?volumeProperties\[marchingStepsCount\+\+\] = VolumeProperties\((?P<args>[^;]*?)\);\n)', text, re.S))
    if len(calls) != 3:
        raise SystemExit('%s: %d march steps made, not 3' % (what, len(calls)))
    for m in reversed(calls):
        ind = m.group('ind')
        block = m.group(0)
        block = block.replace('\n%sfloat g;\n' % ind,
                              '\n%sfloat g;\n%sconst ::rainbow::View* modoRainbow = nullptr;  // Modo: the step\'s rain (tools/port_rainbow.py)\n'
                              '%sfloat modoRainbowShare = 0.0f;\n' % (ind, ind, ind), 1)
        block = block.replace('&g, emissions, &volumeIdSampled, %s);' % m.group('depth'),
                              '&g, emissions, &volumeIdSampled, %s, &modoRainbow, &modoRainbowShare);' % m.group('depth'), 1)
        end = block.rindex(');\n') + 3
        tail = block[end:]
        last = block[:end]
        step = re.search(r'\n([ \t]+)volumeProperties\[marchingStepsCount\+\+\]', last).group(1)
        last += ('%svolumeProperties[marchingStepsCount - 1].mModoRainbow = modoRainbow;\n'
                 '%svolumeProperties[marchingStepsCount - 1].mModoRainbowShare = modoRainbowShare;\n' % (step, step))
        text = text[:m.start()] + last + tail + text[m.end():]
    # Every phase from a march step takes its rain.
    text = edit(text, 'VolumePhase(vp.mG)', 'VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare)', count=5, what=what)
    # Phase values are colours.
    text = edit(text, '                float ph = phaseFunction.eval(-ray.dir, lWi);',
                '                const scene_rdl2::math::Color ph = phaseFunction.eval(-ray.dir, lWi);', what=what)
    text = edit(text, '        float ph = VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare).eval(-ray.dir, scatterDir);',
                '        const scene_rdl2::math::Color ph = VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare).eval(-ray.dir, scatterDir);', what=what)
    text = edit(text, '                float ph = phase.eval(-scatterRay.dir, wi);',
                '                const scene_rdl2::math::Color ph = phase.eval(-scatterRay.dir, wi);', what=what)
    text = edit(text, '                float ph = VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare).eval(wo, wi);',
                '                const scene_rdl2::math::Color ph = VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare).eval(wo, wi);', what=what)
    # The first scattering's direction, weighed where the rain's table drew it.
    text = edit(text, '''        scene_rdl2::math::Vec3f scatterDir = VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare).sample(-ray.dir, up[0], up[1]);
''', '''        const VolumePhase modoFirst(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare);
        scene_rdl2::math::Vec3f scatterDir = modoFirst.sample(-ray.dir, up[0], up[1]);
        {
            // Modo: a rain's phase is not sampled perfectly (tools/port_rainbow.py): eval / pdf, per channel.
            const scene_rdl2::math::Color modoWeight = modoFirst.weight(-ray.dir, scatterDir);
            throughput *= modoWeight;
            deepThroughput *= modoWeight;
        }
''', what=what)
    # The later scatterings: each step's rain, and the same weight.
    text = edit(text, '''                &newSurfaceTransmittance, &newG, nullptr, &volumeIdSampled, -1);
            VolumePhase phase(newG * ci);''', '''                &newSurfaceTransmittance, &newG, nullptr, &volumeIdSampled, -1, &modoNewRainbow, &modoNewShare);
            VolumePhase phase(newG * ci, modoNewRainbow, modoNewShare);''', what=what)
    text = edit(text, '''            int volumeIdSampled;
            float rndVar = 0.f;
            if (mVolumeOverlapMode == VolumeOverlapMode::RND) {
                freePathSamples2.getSample(&rndVar, 0);
            }
''', '''            int volumeIdSampled;
            float rndVar = 0.f;
            if (mVolumeOverlapMode == VolumeOverlapMode::RND) {
                freePathSamples2.getSample(&rndVar, 0);
            }
            const ::rainbow::View* modoNewRainbow = nullptr;  // Modo: this step's rain (tools/port_rainbow.py)
            float modoNewShare = 0.0f;
''', what=what)
    text = edit(text, '''            scatterDir = phase.sample(-scatterRay.dir, up[0], up[1]);
            volumeDepth++;''', '''            scatterDir = phase.sample(-scatterRay.dir, up[0], up[1]);
            {
                // Modo: a rain's phase is not sampled perfectly (tools/port_rainbow.py).
                const scene_rdl2::math::Color modoWeight = phase.weight(-scatterRay.dir, scatterDir);
                throughput *= modoWeight;
                deepThroughput *= modoWeight;
            }
            volumeDepth++;''', what=what)
    write(VOLUME, text)

# ---- The rain as an overlay (Infinite Depth, Hide Drops: rainbow/rain_overlay.h) ----------------------------------
# A RainVolume drawn as an overlay is no medium; every ray crossing its curtain gains the bow's light, once, here, where
# each ray's volumes are integrated (scalar and vectorised alike), with the path's throughput: camera rays and
# reflections show it, and the volume's early return for a ray through no medium does not skip it.
overlay_text = VOLUME.read_text(encoding='utf-8')
if 'modo_rainbow::addOverlays' not in overlay_text:
    overlay_text = edit(overlay_text, '''    // Set the proper ray mask. If lobeType is 0,
''', '''    // Modo: rain curtains drawn as overlays (tools/port_rainbow.py, rainbow/rain_overlay.h). A ray given their light
    // counts as one that met a volume, or a ray that goes on to a surface would leave it out.
    bool modoOverlaid = false;
    if (shading::modo_rainbow::enabled()) {
        const float modoO[3] = {ray.org.x, ray.org.y, ray.org.z}, modoD[3] = {ray.dir.x, ray.dir.y, ray.dir.z};
        float modoBow[3] = {0.0f, 0.0f, 0.0f};
        if (shading::modo_rainbow::addOverlays(modoO, modoD, ray.tfar, modoBow)) {
            radiance += pv.pathThroughput * scene_rdl2::math::Color(modoBow[0], modoBow[1], modoBow[2]);
            modoOverlaid = true;
        }
    }

    // Set the proper ray mask. If lobeType is 0,
''', what='overlay')
    overlay_text = edit(overlay_text, '''        volumeRayState.getCurrentVolumeRegions().isVacuum()) {
        return false;
    }''', '''        volumeRayState.getCurrentVolumeRegions().isVacuum()) {
        return modoOverlaid;
    }''', what='overlay')
    overlay_text = edit(overlay_text, '''    if (marchingStepsCount == 0) {
        return false;
    }''', '''    if (marchingStepsCount == 0) {
        return modoOverlaid;
    }''', what='overlay')
    write(VOLUME, overlay_text)

# Iridescent clouds (the user, 2026-12-16): a cloud's droplets grow with depth into it, from small at its edges to
# larger in its core (RainVolume's edge_drop_radius, rainbow/cloud_depth.h), so each point takes the phase of its own
# droplets: corona colours that change across the cloud. The registry (modo_rainbow::at) picks it by the point; any
# other rain volume gets back the phase it had. (A first version picked it by the extinction there: taken out.)
CLOUD_OLD = '''        if (modoRb) {
            // Modo: an iridescent cloud's droplets by its density here (tools/port_rainbow.py).
            modoRb = shading::modo_rainbow::at(volumeShader, modoRb, scene_rdl2::math::luminance(sigmaTLocal));
            if (modoRbs) {
                modoRbs[i] = modoRb;
            }
        }
'''
CLOUD_NEW = '''        if (modoRb) {
            // Modo: an iridescent cloud's droplets by depth into it here (tools/port_rainbow.py).
            const scene_rdl2::math::Vec3f modoP = state.getP();
            const float modoAt[3] = {modoP.x, modoP.y, modoP.z};
            modoRb = shading::modo_rainbow::at(volumeShader, modoRb, modoAt);
            if (modoRbs) {
                modoRbs[i] = modoRb;
            }
        }
'''
cloud_text = VOLUME.read_text(encoding='utf-8')
if CLOUD_OLD in cloud_text:
    cloud_text = cloud_text.replace(CLOUD_OLD, CLOUD_NEW)
    write(VOLUME, cloud_text)
elif 'modo_rainbow::at(' not in cloud_text:
    cloud_text = edit(cloud_text, '''        scene_rdl2::math::Color sigmaTLocal = extinction;
''', '''        scene_rdl2::math::Color sigmaTLocal = extinction;
''' + CLOUD_NEW, what='cloud')
    write(VOLUME, cloud_text)

# ---- VolumePhase again: oriented ice crystals ------------------------------------------------------------------
# dwIceCloud's Crystal Orientation (the user, 2026-12-16: sundogs, the circumzenithal arc, tangent arcs): settled
# crystals scatter the sun's light by direction, not by the scattering angle alone (rainbow::View::evalDirections, its
# light travelling along -wi and leaving along wo). The table's own phase where there are none, as before.
PHASE_OLD = '''        mRainbow->eval(-scene_rdl2::math::dot(wo, wi), rgb);'''
PHASE_NEW = '''        const float travel[3] = {-wi.x, -wi.y, -wi.z}, leave[3] = {wo.x, wo.y, wo.z};
        mRainbow->evalDirections(travel, leave, rgb);'''
oriented_text = PHASE.read_text(encoding='utf-8')
if PHASE_OLD in oriented_text:
    write(PHASE, oriented_text.replace(PHASE_OLD, PHASE_NEW))
elif 'evalDirections' not in oriented_text:
    raise SystemExit('VolumePhase.h: the rainbow phase evaluation was not found')

for path in CHANGED:
    print('changed', path.relative_to(ROOT))
if not CHANGED:
    print('already ported')
