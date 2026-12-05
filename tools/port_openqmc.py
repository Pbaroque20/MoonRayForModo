# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenQMC sampling in MoonRay's scalar, vector and XPU modes (the Source Override MOONRAY_MODO_OPENQMC, on unless it
is 0): the integrator's samples from OpenQMC's shuffled, Owen-scrambled Sobol sequence (OpenQMC 0.7.1, Apache-2.0),
the arithmetic in native-port/modo_openqmc.h and its vector twin modo_openqmc.isph, which XPU2 shares.

MoonRay draws its first bounce from one sequence the whole pixel shares (a sample's index is the pixel sample times
the lobe's count, its sequence id leaves the pixel sample out: "one shared sequence for depth 0"), but each deeper
bounce from a sequence of each pixel sample's own (the subpixel index in its id, its index restarting at 0), so past the
first bounce a pixel's samples are not spread against each other; past 3 bounces it draws plain random numbers. With
the switch on:
  - every IntegratorSample draw (C++ IntegratorSample::getSample, the vector getSample of SequenceID.isph) comes from
    OpenQMC: the domain MoonRay's sequence id hashed with the draw's dimensions, the index its sample number, at every
    depth (no random fallback);
  - every bounce takes the first bounce's shared sequence (PathIntegratorUtil.cc and .ispc's spIndex and resume, the
    volume samplers' highQuality branches), so a pixel's samples are spread at each bounce, as MoonLightIPR's OpenQMC
    sampling spreads them. Branches of a path keep sequences of their own (MoonRay's sequenceID counts them).
The pixel, lens and time samples stay MoonRay's (its PMJ02 tables, already a progressive multi-jittered sequence).
Off: MoonRay as it is. Running it again changes nothing. Rebuild librendering_rndr (the pbr objects) afterwards."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'
SAMPLER = PBR / 'sampler'
INTEGRATOR = PBR / 'integrator'
MARK = 'tools/port_openqmc.py'
SEED = '0x6f716d00u'   # 'oqm' and the draw's dimensions: OpenQMC's domains apart from MoonRay's own hash seeds


UNDO = '--undo' in __import__('sys').argv


def edit(path, changes):
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    text = raw.replace('\r\n', '\n')
    if UNDO:
        # Each edit taken back, its text being unique; the other overrides' edits in the same files are left alone.
        if MARK not in text:
            print('not applied', path.name)
            return
        for old, new, count in changes:
            found = text.count(new)
            if found != count:
                raise SystemExit('%s: expected %d of %r to undo, found %d' % (path.name, count, new[:80], found))
            text = text.replace(new, old)
        if MARK in text:
            raise SystemExit('%s: a mark of the port is left after undoing it' % path.name)
        path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
        print('undone', path.name)
        return
    if MARK in text:
        print('already applied', path.name)
        return
    for old, new, count in changes:
        found = text.count(old)
        if found != count:
            raise SystemExit('%s: expected %d of %r, found %d' % (path.name, count, old[:80], found))
        text = text.replace(old, new)
    path.write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('patched', path.name)


def copy(source, target):
    if UNDO:
        if target.is_file():
            target.unlink()
            print('removed', target.name)
        return
    text = source.read_text(encoding='utf-8')
    if not target.is_file() or target.read_text(encoding='utf-8') != text:
        target.write_text(text, encoding='utf-8', newline='\n')
        print('wrote', target.name)


CPP_DRAW = '''{
    // Modo: OpenQMC sampling (tools/port_openqmc.py): every draw from OpenQMC's Owen-scrambled Sobol sequence, the
    // sequence id hashed with the draw's dimensions as its domain, the sample number its index; at every depth.
    if (modoOpenQmc()) {
        modoOqmcDraw(mSequenceID.getHash(%s + Dims), mSampleNumber++, int(Dims), returnValue);
        return;
    }
''' % SEED


def vector_draw(dims):
    body = ('modoOqmcDraw(SequenceID_getHash(is.mSequenceID, %s + %du), is.mSampleNumber, %d, v);' % (SEED, dims, dims))
    take = 'data = v[0];' if dims == 1 else ' '.join('data[%d] = v[%d];' % (k, k) for k in range(dims))
    return ('{\n    // Modo: OpenQMC sampling (tools/port_openqmc.py), as IntegratorSample::getSample draws it.\n'
            '    if (gModoOpenQmc) {\n        varying float v[%d];\n        %s\n        %s\n        ++is.mSampleNumber;\n'
            '        return;\n    }\n' % (dims, body, take))


def vector_signature(dims):
    data = 'varying float& data' if dims == 1 else 'varying float data[%d]' % dims
    return ('inline void\ngetSample(varying IntegratorSample%dD& is,\n          %s,\n          varying uint32_t depth,\n'
            '          const uniform FrameState& fs)\n{\n' % (dims, data))


def main():
    copy(ROOT / 'native-port/modo_openqmc.h', SAMPLER / 'ModoOpenQmc.h')
    copy(ROOT / 'native-port/modo_openqmc.isph', SAMPLER / 'ModoOpenQmc.isph')

    edit(SAMPLER / 'IntegratorSample.h', [
        ('#include "SlidingWindowCache.h"\n', '#include "SlidingWindowCache.h"\n#include "ModoOpenQmc.h"  // ' + MARK + '\n', 1),
        ('inline void IntegratorSample<Dims>::getSample(float returnValue[Dims], unsigned depth) const\n{\n',
         'inline void IntegratorSample<Dims>::getSample(float returnValue[Dims], unsigned depth) const\n' + CPP_DRAW, 1),
    ])

    edit(SAMPLER / 'SequenceID.isph', [
        ('#include "Sampling.isph"\n', '#include "Sampling.isph"\n#include "ModoOpenQmc.isph"  // ' + MARK + '\n', 1),
    ] + [(vector_signature(d), vector_signature(d)[:-2] + vector_draw(d), 1) for d in (1, 2, 3)])

    edit(SAMPLER / 'Sampling.ispc', [
        ('export void PBR_quadraticBSplineWarp(',
         '// Modo: OpenQMC sampling\'s switch for vector code (' + MARK + '), set by Sampler.cc as MoonRay starts.\n'
         'uniform bool gModoOpenQmc = false;\n\nexport void\nPBR_setModoOpenQmc(uniform bool on)\n{\n    gModoOpenQmc = on;\n}\n\n'
         'export void PBR_quadraticBSplineWarp(', 1),
    ])

    edit(SAMPLER / 'Sampler.cc', [
        ('#include "Sampler.h"\n',
         '#include "Sampler.h"\n#include "ModoOpenQmc.h"  // ' + MARK + '\n#include <moonray/rendering/pbr/sampler/Sampling_ispc_stubs.h>\n'
         '\nnamespace {\n// Modo: OpenQMC sampling\'s switch handed to vector code once, as MoonRay loads (' + MARK + ').\n'
         'const bool sModoOpenQmcSet = (ispc::PBR_setModoOpenQmc(modoOpenQmc()), true);\n}\n', 1),
    ])

    shared = '(pv.nonMirrorDepth == 0 || modoOpenQmc()) ? 0 : sp.mSubpixelIndex;  // ' + MARK
    edit(INTEGRATOR / 'PathIntegratorUtil.cc', [
        ('(pv.nonMirrorDepth == 0) ? 0 : sp.mSubpixelIndex;', shared, 2),
        ('        if (pv.nonMirrorDepth == 0) {\n            samplesSoFar = sp.mSubpixelIndex * lobeSampleCount;',
         '        if (pv.nonMirrorDepth == 0 || modoOpenQmc()) {\n            samplesSoFar = sp.mSubpixelIndex * lobeSampleCount;', 1),
        ('            if (pv.nonMirrorDepth == 0) {\n                lightFilterSamples.resume(sidFilter, samplesSoFar);',
         '            if (pv.nonMirrorDepth == 0 || modoOpenQmc()) {\n                lightFilterSamples.resume(sidFilter, samplesSoFar);', 1),
        ('    if (pv.nonMirrorDepth == 0) {\n        samplesSoFar = sp.mSubpixelIndex * lightSampleCount;',
         '    if (pv.nonMirrorDepth == 0 || modoOpenQmc()) {\n        samplesSoFar = sp.mSubpixelIndex * lightSampleCount;', 1),
        ('        if (pv.nonMirrorDepth == 0) {\n            lightFilterSamples.resume(sidFilter, samplesSoFar);',
         '        if (pv.nonMirrorDepth == 0 || modoOpenQmc()) {\n            lightFilterSamples.resume(sidFilter, samplesSoFar);', 1),
    ])

    vshared = '(pv.nonMirrorDepth == 0 || gModoOpenQmc) ? 0 : sp.mSubpixelIndex;  // ' + MARK
    edit(INTEGRATOR / 'PathIntegratorUtil.ispc', [
        ('(pv.nonMirrorDepth == 0) ? 0 : sp.mSubpixelIndex;', vshared, 2),
        ('        if (pv.nonMirrorDepth == 0) {\n            const int samplesSoFar = sp.mSubpixelIndex * lobeSampleCount;',
         '        if (pv.nonMirrorDepth == 0 || gModoOpenQmc) {\n            const int samplesSoFar = sp.mSubpixelIndex * lobeSampleCount;', 1),
        ('    if (pv.nonMirrorDepth == 0) {\n        const int samplesSoFar = sp.mSubpixelIndex * lightSampleCount;',
         '    if (pv.nonMirrorDepth == 0 || gModoOpenQmc) {\n        const int samplesSoFar = sp.mSubpixelIndex * lightSampleCount;', 1),
    ])

    for name, branches in (('VolumeEmissionBsdfSampler.h', 2), ('VolumeEmissionLightSampler.h', 3),
                           ('VolumeScatterEventSampler.h', 1), ('VolumeScatteringSampler.h', 1)):
        changes = [('if (highQuality) {', 'if (highQuality || modoOpenQmc()) {  // ' + MARK, branches)]
        if name == 'VolumeScatterEventSampler.h':
            changes.append(('int subpiexelIndex = highQuality ? 0 : sp.mSubpixelIndex;',
                            'int subpiexelIndex = (highQuality || modoOpenQmc()) ? 0 : sp.mSubpixelIndex;', 1))
        edit(INTEGRATOR / name, changes)


if __name__ == '__main__':
    main()
