# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Thin glass shadows, second form: the values as the material renders them, and a layered material's sides.

The first form (tools/port_thin_glass_shadows.py) read thin_geometry, transmission, its colour and metallic as set on
the material a shadow ray meets. That left every material from Modo's Shader Tree casting a solid shadow: the kit writes
them as a DwaLayerMaterial (its subsurface mix) over two DwaBaseMaterials, and the layer has no thin_geometry; and their
metallic and transmission are bound to maps whose own value is the map's multiplier, 1 (a metallic of 1: no light
through). The soak tests found it (source_overrides, 2026-11-30: a thin glass pane's shadow as dark on as off).

Now each value is evaluated as the material renders it at the hit (shading::evalFloat / evalColor: a bound attribute is
its map sampled times its own value), and a material with material_A and material_B (DwaLayerMaterial) is as see-through
as its two sides mixed by its mask, as XPU2's dwaTreePresence mixes a layer (lerp(A, B, mask)). Run after
tools/port_thin_glass_shadows.py; it upgrades what that one wrote, and leaves a tree already upgraded as it is."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBR = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr'

HELPER_V1 = '''// Modo: how much of a shadow a material with Thin Geometry casts: 1 - transmission x the luminance of its transmission
// colour x (1 - metallic); 1 for any other (tools/port_thin_glass_shadows.py). Each material class's attributes are
// looked up once a thread; their values are read at each hit, so that a change to the material is seen.
static float
modoThinGlassOpacity(const scene_rdl2::rdl2::Material *material)
{'''

HELPER_V2 = '''// Modo: how much of a shadow a material with Thin Geometry casts: 1 - transmission x the luminance of its transmission
// colour x (1 - metallic), each as the material renders it at the hit (a bound value is its map sampled times its
// own); a layered material (material_A, material_B: DwaLayerMaterial) as its sides mixed by its mask; 1 for any other
// (tools/port_thin_glass_shadows.py, tools/port_thin_glass_shadows_v2.py). Each material class's attributes are looked
// up once a thread.
static float
modoThinGlassOpacity(const scene_rdl2::rdl2::Material *material, shading::TLState *tls, const shading::State &state,
                     int depth)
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
        bool layer = false;
        r::AttributeKey<r::SceneObject *> sideA;
        r::AttributeKey<r::SceneObject *> sideB;
        r::AttributeKey<r::Float> mask;
        bool hasMask = false;
    };
    thread_local Keys held[8];
    thread_local int next = 0;
    if (!material || depth > 4) {
        return 1.0f;
    }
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
        } else {
            try {
                const r::Attribute *a = sceneClass->getAttribute("material_A");
                const r::Attribute *b = sceneClass->getAttribute("material_B");
                if (a->getType() == r::TYPE_SCENE_OBJECT && b->getType() == r::TYPE_SCENE_OBJECT) {
                    keys->sideA = r::AttributeKey<r::SceneObject *>(*a);
                    keys->sideB = r::AttributeKey<r::SceneObject *>(*b);
                    keys->layer = true;
                }
            } catch (...) {}
            if (keys->layer) {
                try {
                    const r::Attribute *mask = sceneClass->getAttribute("mask");
                    if (mask->getType() == r::TYPE_FLOAT) {
                        keys->mask = r::AttributeKey<r::Float>(*mask);
                        keys->hasMask = true;
                    }
                } catch (...) {}
            }
        }
    }
    if (keys->layer) {
        // Copied out before the sides are looked at: their own lookups may reuse this thread's slot.
        const r::SceneObject *a = material->get(keys->sideA);
        const r::SceneObject *b = material->get(keys->sideB);
        const float t = keys->hasMask ? scene_rdl2::math::clamp(shading::evalFloat(material, keys->mask, tls, state), 0.0f, 1.0f)
                                      : 1.0f;
        const float opacityA = (a && a->isA<r::Material>()) ? modoThinGlassOpacity(a->asA<r::Material>(), tls, state, depth + 1) : 1.0f;
        const float opacityB = (b && b->isA<r::Material>()) ? modoThinGlassOpacity(b->asA<r::Material>(), tls, state, depth + 1) : 1.0f;
        return opacityA + (opacityB - opacityA) * t;
    }
    if (!keys->valid || !material->get(keys->thin)) {
        return 1.0f;
    }
    const bool hasColour = keys->hasColour, hasMetallic = keys->hasMetallic;
    const r::AttributeKey<r::Float> transmissionKey = keys->transmission, metallicKey = keys->metallic;
    const r::AttributeKey<r::Rgb> colourKey = keys->colour;
    float through = scene_rdl2::math::clamp(shading::evalFloat(material, transmissionKey, tls, state), 0.0f, 1.0f);
    if (hasColour) {
        const scene_rdl2::math::Color colour = shading::evalColor(material, colourKey, tls, state);
        through *= scene_rdl2::math::clamp(0.2126f * colour.r + 0.7152f * colour.g + 0.0722f * colour.b, 0.0f, 1.0f);
    }
    if (hasMetallic) {
        through *= 1.0f - scene_rdl2::math::clamp(shading::evalFloat(material, metallicKey, tls, state), 0.0f, 1.0f);
    }
    return 1.0f - through;
}

static float
modoThinGlassOpacityV1Unused(const scene_rdl2::rdl2::Material *material)
{'''

CALL_V1 = '''                presence *= modoThinGlassOpacity(material);'''
CALL_V2 = '''                presence *= modoThinGlassOpacity(material, shadingTls, shading::State(&isect), 0);'''

INCLUDE_OLD = '''#include <moonray/rendering/shading/EvalShader.h>
'''
INCLUDE_NEW = '''#include <moonray/rendering/shading/EvalShader.h>
#include <moonray/rendering/shading/EvalAttribute.h>
'''

EDITS = {
    'integrator/PathIntegratorUtil.cc': [(INCLUDE_OLD, INCLUDE_NEW), (HELPER_V1, HELPER_V2), (CALL_V1, CALL_V2)],
}


def endings(text, *parts):
    crlf = '\r\n' in text
    return [p.replace('\n', '\r\n') if crlf else p for p in parts]


def main():
    for name, edits in EDITS.items():
        source = PBR / name
        text = source.read_bytes().decode('utf-8')
        changed = text
        for old, new in edits:
            o, n = endings(changed, old, new)
            if n in changed:
                continue
            if changed.count(o) != 1:
                raise RuntimeError('Thin glass shadows v2: anchor missing or ambiguous in %s: %r' % (name, old[:80]))
            changed = changed.replace(o, n)
        if changed != text:
            source.write_bytes(changed.encode('utf-8'))
            print('patched', name)
        else:
            print('already in', name)


if __name__ == '__main__':
    main()
