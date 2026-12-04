# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Thin glass lets light through to the shadows it casts.

MoonRay's shadow rays stop at any surface but one less than wholly present (presence shadows, accumulateRayPresence):
glass casts as dark a shadow as paint, and what lights a surface under glass comes only by bounced light, which never
finds a small light and which DwaBaseMaterial takes through glass only with Casts Caustics on. A watch's thin crystal
over its dial left the dial dark (a tester, 2026-11-29; Octane's "alpha shadows" lets light through such glass).

Unless MoonRay is started with MOONRAY_MODO_THIN_GLASS_SHADOWS=0 (the plugin's preference off; unset is on), a shadow ray
that meets a material with Thin Geometry on (DwaBaseMaterial's thin_geometry: a sheet of glass, no inside) takes it as
present only as far as it does not let light through: its presence times 1 - transmission x the luminance of its
transmission colour x (1 - metallic), the transmission and colours as set (not through a map). The light keeps its own
colour, as presence keeps it. Only the shadow rays MoonRay sends through presence (a light with presence shadows, or the
scene's Presence Shadows) take this road; the plugin turns presence shadows on where the scene has such glass
(presence_shadows.py). Solid glass (thin_geometry off) is as before: it bends light, which a shadow ray cannot follow.
Off, as MoonRay has it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HELPER_OLD = '''void
accumulateRayPresence(pbr::TLState *pbrTls,
'''
HELPER_NEW = '''// Modo: thin glass in shadows (tools/port_thin_glass_shadows.py). True unless MoonRay was started with
// MOONRAY_MODO_THIN_GLASS_SHADOWS=0. Read once.
static bool
modoThinGlassShadows()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_THIN_GLASS_SHADOWS");
        return !value || value[0] != '0';
    }();
    return on;
}

// Modo: how much of a shadow a material with Thin Geometry casts: 1 - transmission x the luminance of its transmission
// colour x (1 - metallic); 1 for any other (tools/port_thin_glass_shadows.py). Each material class's attributes are
// looked up once a thread; their values are read at each hit, so that a change to the material is seen.
static float
modoThinGlassOpacity(const scene_rdl2::rdl2::Material *material)
{
    namespace r = scene_rdl2::rdl2;
    struct Keys {
        const r::SceneClass *sceneClass = nullptr;
        bool valid = false;
        r::AttributeKey<r::Bool> thin;
        r::AttributeKey<r::Float> transmission;
        r::AttributeKey<r::Rgb> colour;
        bool hasColour = false;
        r::AttributeKey<r::Float> metallic;
        bool hasMetallic = false;
    };
    thread_local Keys held[8];
    thread_local int next = 0;
    const r::SceneClass *sceneClass = &material->getSceneClass();
    Keys *keys = nullptr;
    for (Keys &k : held) {
        if (k.sceneClass == sceneClass) {
            keys = &k;
            break;
        }
    }
    if (!keys) {
        keys = &held[next];
        next = (next + 1) % 8;
        *keys = Keys();
        keys->sceneClass = sceneClass;
        try {
            const r::Attribute *thin = sceneClass->getAttribute("thin_geometry");
            const r::Attribute *transmission = sceneClass->getAttribute("transmission");
            if (thin->getType() == r::TYPE_BOOL && transmission->getType() == r::TYPE_FLOAT) {
                keys->thin = r::AttributeKey<r::Bool>(*thin);
                keys->transmission = r::AttributeKey<r::Float>(*transmission);
                keys->valid = true;
            }
        } catch (...) {
            keys->valid = false;
        }
        if (keys->valid) {
            try {
                const r::Attribute *colour = sceneClass->getAttribute("transmission_color");
                if (colour->getType() == r::TYPE_RGB) {
                    keys->colour = r::AttributeKey<r::Rgb>(*colour);
                    keys->hasColour = true;
                }
            } catch (...) {}
            try {
                const r::Attribute *metallic = sceneClass->getAttribute("metallic");
                if (metallic->getType() == r::TYPE_FLOAT) {
                    keys->metallic = r::AttributeKey<r::Float>(*metallic);
                    keys->hasMetallic = true;
                }
            } catch (...) {}
        }
    }
    if (!keys->valid || !material->get(keys->thin)) {
        return 1.0f;
    }
    float through = scene_rdl2::math::clamp(material->get(keys->transmission), 0.0f, 1.0f);
    if (keys->hasColour) {
        const r::Rgb colour = material->get(keys->colour);
        through *= scene_rdl2::math::clamp(0.2126f * colour.r + 0.7152f * colour.g + 0.0722f * colour.b, 0.0f, 1.0f);
    }
    if (keys->hasMetallic) {
        through *= 1.0f - scene_rdl2::math::clamp(material->get(keys->metallic), 0.0f, 1.0f);
    }
    return 1.0f - through;
}

void
accumulateRayPresence(pbr::TLState *pbrTls,
'''
PRESENCE_OLD = '''            float presence = shading::presence(material, shadingTls, shading::State(&isect));

            if (allowStochasticPresence) {
'''
PRESENCE_NEW = '''            float presence = shading::presence(material, shadingTls, shading::State(&isect));
            // Modo: thin glass lets light through (tools/port_thin_glass_shadows.py).
            if (modoThinGlassShadows()) {
                presence *= modoThinGlassOpacity(material);
            }

            if (allowStochasticPresence) {
'''

EDITS = {
    'integrator/PathIntegratorUtil.cc': [(HELPER_OLD, HELPER_NEW, 1), (PRESENCE_OLD, PRESENCE_NEW, 1)],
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
            raise RuntimeError('Thin glass shadows anchor missing or ambiguous in %s: %r' % (name, old[:80]))
        text = text.replace(o, n)
    return text


def main():
    for name, edits in EDITS.items():
        source = PBR / name
        text = source.read_bytes().decode('utf-8')
        patched = patch_text(name, text, edits)
        if patched != text:
            source.write_bytes(patched.encode('utf-8'))
            print('patched', name)
        else:
            print('already in', name)


if __name__ == '__main__':
    main()
