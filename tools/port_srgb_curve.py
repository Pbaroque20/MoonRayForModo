# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An 8-bit texture turned linear by the sRGB curve in MoonRay, as Modo, MoonLightIPR and the kit's own conversion do.

MoonRay's Image Map and UDIM textures (BasicTexture, UdimTexture), with gamma on or auto and an 8-bit file, raise each
filtered red, green and blue to a power of 2.2 (ImageMap.json: "a power of 2.2 will be applied"). Modo reads an sRGB
image by the sRGB curve: a straight line below 0.04045 and a 2.4 power above. The two differ most in the dark: 60/255
reads 0.0415 by the power and 0.0452 by the curve, 9% darker; 200/255 reads 0.586 and 0.577. Since the kit keeps 8-bit
sRGB images 8-bit for MoonRay (the Source Override eight_bit_textures, 2026-11-28) every such image went through the
power; before, the kit made them 32-bit float by the curve. The processing soak's checker beneath an EasyGrad, whose
gradient multiplies a step of its input six and a half times, put MoonRay's and XPU2's colours 0.07 off Modo's
(2026-12-02).

Unless MoonRay is started with MOONRAY_MODO_SRGB_CURVE=0 (the plugin's preference off; unset is on), those four places
use the sRGB curve instead. Off, the power of 2.2, as MoonRay has it. XPU2 does the same (texture_core.h, Binding gamma
2). Running it again changes nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHADING = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/shading'

HEADER = SHADING / 'ModoSrgbCurve.h'
HEADER_TEXT = '''// Modo: an 8-bit texture turned linear by the sRGB curve, not a power of 2.2 (tools/port_srgb_curve.py).
#pragma once

#include <cmath>
#include <cstdlib>

namespace moonray {
namespace shading {

/// True unless MoonRay was started with MOONRAY_MODO_SRGB_CURVE=0. Read once.
inline bool modoSrgbCurve()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_SRGB_CURVE");
        return !value || value[0] != '0';
    }();
    return on;
}

/// One filtered 8-bit channel made linear: the sRGB curve (switch on) or MoonRay's power of 2.2; 0 at and below 0.
/// XPU2's texture_core.h (srgbToLinear) computes the same, step for step.
inline float modoEightBitLinear(float value)
{
    if (!(value > 0.0f)) {
        return 0.0f;
    }
    if (!modoSrgbCurve()) {
        return powf(value, 2.2f);
    }
    return value <= 0.04045f ? value * (1.0f / 12.92f) : powf((value + 0.055f) * (1.0f / 1.055f), 2.4f);
}

} // namespace shading
} // namespace moonray
'''

INCLUDE = ('#include <moonray/rendering/texturing/sampler/TextureSampler.h>\n',
           '#include <moonray/rendering/texturing/sampler/TextureSampler.h>\n'
           '#include <moonray/rendering/shading/ModoSrgbCurve.h>\n')

BASIC_EDITS = [
    INCLUDE,
    ('''            if (mIspc.mApplyGamma && mIspc.mIs8bit) { // actually INVERSE gamma
                tmp[0] = tmp[0] > 0.0f ? powf(tmp[0], 2.2f) : 0.0f;
                tmp[1] = tmp[1] > 0.0f ? powf(tmp[1], 2.2f) : 0.0f;
                tmp[2] = tmp[2] > 0.0f ? powf(tmp[2], 2.2f) : 0.0f;''',
     '''            if (mIspc.mApplyGamma && mIspc.mIs8bit) { // actually INVERSE gamma
                // Modo: the sRGB curve unless MOONRAY_MODO_SRGB_CURVE=0 (tools/port_srgb_curve.py).
                tmp[0] = modoEightBitLinear(tmp[0]);
                tmp[1] = modoEightBitLinear(tmp[1]);
                tmp[2] = modoEightBitLinear(tmp[2]);'''),
    ('''        if (tx->mApplyGamma && tx->mIs8bit) { // actually INVERSE gamma
            result[0] = pow(result[0], 2.2f);
            result[1] = pow(result[1], 2.2f);
            result[2] = pow(result[2], 2.2f);''',
     '''        if (tx->mApplyGamma && tx->mIs8bit) { // actually INVERSE gamma
            // Modo: the sRGB curve unless MOONRAY_MODO_SRGB_CURVE=0 (tools/port_srgb_curve.py). Off: MoonRay's power
            // of 2.2 here, which this path took of a negative value too.
            if (modoSrgbCurve()) {
                result[0] = modoEightBitLinear(result[0]);
                result[1] = modoEightBitLinear(result[1]);
                result[2] = modoEightBitLinear(result[2]);
            } else {
            result[0] = pow(result[0], 2.2f);
            result[1] = pow(result[1], 2.2f);
            result[2] = pow(result[2], 2.2f);
            }'''),
]

UDIM_EDITS = [
    INCLUDE,
    ('''            if (mIspc.mApplyGamma && mIspc.mIs8bit) {
                tmp[0] = tmp[0] > 0.0f ? powf(tmp[0], 2.2f) : 0.0f;
                tmp[1] = tmp[1] > 0.0f ? powf(tmp[1], 2.2f) : 0.0f;
                tmp[2] = tmp[2] > 0.0f ? powf(tmp[2], 2.2f) : 0.0f;''',
     '''            if (mIspc.mApplyGamma && mIspc.mIs8bit) {
                // Modo: the sRGB curve unless MOONRAY_MODO_SRGB_CURVE=0 (tools/port_srgb_curve.py).
                tmp[0] = modoEightBitLinear(tmp[0]);
                tmp[1] = modoEightBitLinear(tmp[1]);
                tmp[2] = modoEightBitLinear(tmp[2]);'''),
    ('''        if (tx->mApplyGamma && tx->mIs8bit) {
            result[0] = result[0] > 0.0f ? powf(result[0], 2.2f) : 0.0f;
            result[1] = result[1] > 0.0f ? powf(result[1], 2.2f) : 0.0f;
            result[2] = result[2] > 0.0f ? powf(result[2], 2.2f) : 0.0f;''',
     '''        if (tx->mApplyGamma && tx->mIs8bit) {
            // Modo: the sRGB curve unless MOONRAY_MODO_SRGB_CURVE=0 (tools/port_srgb_curve.py).
            result[0] = modoEightBitLinear(result[0]);
            result[1] = modoEightBitLinear(result[1]);
            result[2] = modoEightBitLinear(result[2]);'''),
]


def patch(path, edits):
    raw = path.read_bytes().decode('utf-8')
    ending = '\r\n' if '\r\n' in raw else '\n'  # each file keeps its own line endings
    text = raw.replace('\r\n', '\n')
    before = text
    for old, new in edits:
        if new in text:
            continue
        if text.count(old) != 1:
            raise SystemExit('%s: expected one match for %r' % (path.name, old.splitlines()[0]))
        text = text.replace(old, new, 1)
    if text != before:
        path.write_bytes(text.replace('\n', ending).encode('utf-8'))
        return True
    return False


def main():
    changed = []
    if not HEADER.is_file() or HEADER.read_text(encoding='utf-8') != HEADER_TEXT:
        HEADER.write_text(HEADER_TEXT, encoding='utf-8', newline='\n')
        changed.append(HEADER.name)
    for path, edits in ((SHADING / 'BasicTexture.cc', BASIC_EDITS), (SHADING / 'UdimTexture.cc', UDIM_EDITS)):
        if patch(path, edits):
            changed.append(path.name)
    print('changed: ' + (', '.join(changed) if changed else 'nothing (already ported)'))


if __name__ == '__main__':
    main()
