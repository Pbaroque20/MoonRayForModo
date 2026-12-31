# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Reduce translated materials to the MoonLightIPR uber-shader and its layer stacks.

A material becomes starting values for each channel plus an ordered list of layers, each a
constant, an image, a gradient or a pattern blended over the rows below it, as graph.py builds
for MoonRay. What has no counterpart is collected by name so the caller can report it.
"""
from .cache_folder import root as cache_root
import hashlib
import math
import os
import re
import struct
import subprocess
import tempfile
import uuid
from pathlib import Path
from .procedurals import VARIATION_PARTICLE_MAP

# Channel, flag and wrap numbers; keep in step with moonlightipr/src/device/shared.h.
CHANNELS = {'diffCol': 0, 'diffAmt': 1, 'rough': 2, 'metallic': 3, 'lumiCol': 4, 'lumiAmt': 5, 'normal': 6,
            'tranAmt': 7, 'tranCol': 8, 'tranRough': 9, 'coatAmt': 10, 'coatRough': 11, 'dissolve': 12, 'bump': 13,
            'groupMask': 14, 'aniso': 15, 'subsAmt': 16, 'subsCol': 17,
            'driverA': 18, 'driverB': 19, 'driverC': 20, 'driverD': 21,
            # Not an effect of Modo's: each material row's specular amount, as a share of the most any row of its
            # stack has, which sets the lobe (MoonRay's specular weight, as moonshine gives it).
            '_specShare': 22,
            # The displacement pass's channels (displacement_tree): the first is also where Shader Tree displacement
            # layers put their height.
            'displace': 23, '_disp0': 23, '_disp1': 24, '_disp2': 25, '_disp3': 26,
            # Shader Tree stencil layers: the surface is taken away where they are white, over any dissolve.
            'stencil': 27,
            # A map wired to DwaBase's diffuse transmission colour: the diffuse light passed through to the far side.
            '_backCol': 28,
            # A displaced surface's slope along texture u and v (an Ocean node's tile, displacement_tree): the shading
            # normal takes the waves finer than the mesh's vertices are apart.
            '_slope': 29,
            # The clear coat's own normal map (MoonRay's independent_clearcoat_normal; graph_layers' coat rows).
            'normalCoat': 30}
# Channels a material row does not set: the maps, the mask, and values only gradients read.
UNSET_BY_ROWS = ('normal', 'normalCoat', 'bump', 'groupMask', 'driverA', 'driverB', 'driverC', 'driverD', 'displace', '_disp0', '_disp1', '_disp2', '_disp3',
                 'stencil', '_backCol', '_slope')
# Channels whose constant rows can be worked out here instead of on the GPU, with the range the
# material record keeps a single number in (None for colours, which it keeps whole).
FOLDED = {'diffCol': None, 'diffAmt': (-math.inf, math.inf), 'rough': (0, 1), 'metallic': (0, 1), 'lumiCol': None,
          'lumiAmt': (-math.inf, math.inf), 'tranAmt': (0, 1), 'tranCol': None, 'tranRough': (0, 1), 'coatAmt': (0, 1),
          'coatRough': (0, 1), 'dissolve': (0, 1), 'aniso': (-1, 1), 'subsAmt': (0, 1), 'subsCol': None}
LAYER_GROUP_BEGIN, LAYER_GROUP_END, LAYER_MASK_BASE, MASK_REGISTERS, GROUP_DEPTH = 32, 33, 40, 4, 4
# No relief: what a bump and a normal map say of a surface that leans nowhere.
FLAT = (('bump', [0.0, 0.0, 0.0]), ('normal', [0.5, 0.5, 1.0]))


def plain_groups(layers):
    """The groups of a material's rows, by their ids, that hand on what they hold as it is: laid on normally and whole, neither inverted nor
    masked. To the graphics card they are no groups. Opened there, everything in them was worked out at every hit, constants and all: a car
    whose materials sit in Shader Tree groups had 19 to 22 rows for each, one to three of them pictures, and a constant dissolve of nothing
    among them made every one a material that rays have to ask whether it is there."""
    from . import textures
    masked, found = set(), {}
    for layer in layers:
        effect, groups = textures.EFFECT_ALIASES.get(layer.get('effect'), layer.get('effect')), layer.get('groups') or []
        if effect == 'layerMask':
            masked.add(layer.get('mask_target', ''))
        elif effect == 'groupMask' and groups:
            masked.add(groups[-1].get('id'))
        for group in groups:
            whole = group.get('blend', 'normal') == 'normal' and float(group.get('opacity', 1)) >= 1 and not group.get('invert')
            found[group.get('id')] = found.get(group.get('id'), True) and whole
    return {identity for identity, whole in found.items() if whole and identity and identity not in masked}


LAYER_MASKED, LAYER_MASK_SHIFT = 1 << 11, 12
MATERIAL_THIN, MATERIAL_COAT_DIMS, MATERIAL_BECKMANN, MATERIAL_CONDUCTOR, MATERIAL_HAIR, MATERIAL_VOLUME = 1, 2, 16, 32, 64, 128
# A fog's switch (form 'j'): rain's drops follow its record (Rainbows in rain).
FOG_RAIN = 4
# Its bows (the Rain Volume's Rainbow Bands): the higher (secondary) taken out, or the lower (primary).
FOG_RAIN_LOWER_ONLY, FOG_RAIN_HIGHER_ONLY = 8, 16
MATERIAL_NO_CAUSTICS = 1024
MATERIAL_RANDOM_WALK = 2048
# MoonRay's toon material: its diffuse light banded by a ramp, its highlight by another.
MATERIAL_TOON_DIFFUSE, MATERIAL_TOON_SPECULAR = 4096, 8192
# What MoonRay renders through DwaBaseMaterial (or another Dwa material): the materials its Roughness Clamp roughens.
MATERIAL_ROUGHNESS_CLAMPED = 16384
# MoonRay's iridescence: the material's record is followed by its colour table (iridescence.py).
MATERIAL_IRIDESCENT = 1 << 16
# DwaBaseMaterial's clearcoat_bending off: what is under the coat is seen straight through it, not bent (MoonRay bends it
# unless told not to).
MATERIAL_COAT_STRAIGHT = 1 << 17
# The kit's shadow catcher (backplate.py, MoonRay's tools/port_shadow_catcher.py): the material's record is followed by its
# strength (form 'Z'); a matte shows no colour, its shadows in the alpha.
MATERIAL_SHADOW_CATCHER, MATERIAL_CATCHER_MATTE = 1 << 18, 1 << 19
# MoonRay's glitter (DwaBaseMaterial's metallic flakes, glitter_surface): the material's record is followed by its
# numbers (form 'c'). The session's kernels for it are iridescence's (FEATURE_IRIDESCENCE, "special paint lobes").
MATERIAL_GLITTER = 1 << 20
# MoonRay's DwaTwoSidedMaterial (moonlightipr_layered.two_sided): the back of a face takes another of the scene's
# materials, whose index follows the record (form 'h').
MATERIAL_TWO_SIDED = 1 << 21
# A metal's edge colour (MoonRay's metallic_edge_color, the edge of its Gulbrandsen conductor Fresnel; the GPU ranks,
# 2026-12-07): its three numbers follow the record. Without it a metal's edge is white, MoonRay's default.
MATERIAL_EDGE_COLOR = 1 << 22
# Its normal channel a direction in render space, as MoonRay's RgbToNormalMap fed a colour takes it (form 'i').
MATERIAL_WORLD_NORMAL = 1 << 23
# The clear coat reflects about its own normal map (the normalCoat channel), not a share of the surface's (form 'i').
MATERIAL_COAT_NORMAL = 1 << 24
# Overlapping dielectrics (dielectrics.py, form 'k'): the material's priority, a whole number, follows the record.
MATERIAL_PRIORITY = 1 << 25
# Modo's Double Sided off (rdla.double_sided; tools/port_sidedness.py): the camera does not see a face's back. Nothing follows
# the record.
MATERIAL_SINGLE_SIDED = 1 << 26
# On faces left out of the render (face_tags.HIDDEN; moonlightipr_scene.absent): every ray passes them by.
MATERIAL_ABSENT = 1 << 27
TOON_STEPS = 256


def toon_ramp(positions, values, blends, x):
    """A ramp at x as MoonRay's RampControl reads it: the stop to the left says how it blends to the next. Cubic
    blends are read as straight ones."""
    order = sorted(range(len(positions)), key=lambda i: positions[i])
    if not order:
        return 0.0
    if x < positions[order[0]]:
        return values[order[0]]
    left = order[0]
    right = None
    for index in order:
        if positions[index] <= x:
            left = index
        else:
            right = index
            break
    if right is None or positions[right] - positions[left] < 1e-6:
        return values[left]
    t = (x - positions[left]) / (positions[right] - positions[left])
    how = int(blends[left]) if left < len(blends) else 0
    weight = 0.0 if how == 0 else t * t if how == 2 else 1.0 - (1.0 - t) ** 2 if how == 3 else math.sin(t * math.pi / 2) if how == 4 else t
    a, b = values[left], values[right]
    if isinstance(a, (list, tuple)):
        return [u + weight * (v - u) for u, v in zip(a, b)]
    return a + weight * (b - a)


def toon_surface(get, note):
    """What MoonLightIPR draws of a DwaToonMaterial's toon look: each ramp as TOON_STEPS values from 0 to 1, and the
    numbers that go with them. None where neither the diffuse nor the highlight is toon."""
    diffuse = int(get('diffuse_model', 0)) == 1 and bool(get('show_diffuse', True))
    specular = int(get('specular_model', 1)) == 2 and bool(get('show_specular', True))
    if not diffuse and not specular:
        return None
    def centres(positions, values, blends, scale):
        return [toon_ramp(positions, values, blends, (i + .5) / TOON_STEPS) for i in range(TOON_STEPS)]
    positions, colours, blends = [float(v) for v in get('positions', [0, 1])], [[float(c) for c in v] for v in get('colors', [[0, 0, 0], [1, 1, 1]])], list(get('interpolations', []))
    count = min(len(positions), len(colours))
    # Each of a ramp's first ten points has its own offset to its place and multiplier to its colour (DwaBase.cc).
    for i in range(min(count, 10)):
        positions[i] += float(get('ramp_position_offset%d' % i, 0.0))
        colours[i] = [c * float(m) for c, m in zip(colours[i], get('ramp_color_multiplier%d' % i, [1, 1, 1]))]
    lit = centres(positions[:count], colours[:count], blends, 1.0)
    # Past its end (only an input scale under 1 reaches there) a ramp is its last point's value, as MoonRay's RampControl
    # has it; at its very end it is still the last stretch's.
    lit_beyond = [float(c) for c in (colours[max(range(count), key=lambda i: positions[i])] if count else [0.0, 0.0, 0.0])]
    shine, shine_scale, level, how, beyond = toon_highlight(get, 'toon_specular_')
    if any(int(v) in (5, 6) for v in list(blends) + list(how)):
        note('cubic blends in a toon ramp, read as straight ones')
    if get('toon_specular_enable_indirect_reflections', False) and specular:
        note('a toon highlight\'s indirect reflections')
    if specular and (float(get('toon_specular_stretch_u', 0.0)) or float(get('toon_specular_stretch_v', 0.0))):
        note('a stretched toon highlight')
    if diffuse and get('extend_ramp', False):
        note('a toon ramp extended into the unlit side')
    return {'diffuse': diffuse, 'specular': specular, 'lit': lit, 'shine': shine,
            'numbers': [max(1e-4, float(get('ramp_input_scale', 1.0))), shine_scale, float(get('toon_specular_intensity', 1.0)),
                        min(1.0, max(0.0, float(get('toon_specular_fresnel_blend', 1.0))))] + [float(v) for v in get('toon_specular_tint', [1, 1, 1])] + [level],
            'kind': [0.0, 0.0, 0.0, 0.0, beyond], 'lit_beyond': lit_beyond, 'more': []}


def toon_highlight(get, prefix):
    """A toon highlight's ramp, as TOON_STEPS values from 0 to 1, with its input scale, MoonRay's normalization of it and
    its blends: DwaToonMaterial's (toon_specular_...) or one of HairToonMaterial's three (specular_1_... and on).
    Each of its first ten points has its own offset to its place and multiplier to its value (DwaBase.cc)."""
    places, values, how = [float(v) for v in get(prefix + 'positions', [0, 1])], [float(v) for v in get(prefix + 'values', [1, 0])], list(get(prefix + 'interpolations', []))
    count = min(len(places), len(values))
    for i in range(min(count, 10)):
        places[i] += float(get('%soffset%d' % (prefix, i), 0.0))
        values[i] *= float(get('%smult%d' % (prefix, i), 1.0))
    shine = [toon_ramp(places[:count], values[:count], how, (i + .5) / TOON_STEPS) for i in range(TOON_STEPS)]
    # Past its end, the last point's value (see toon_surface).
    beyond = float(values[max(range(count), key=lambda i: places[i])]) if count else 0.0
    scale = max(1e-4, float(get(prefix + 'ramp_input_scale', 1.0)))
    # MoonRay's own normalization of the highlight (BsdfToon.cc): the ramp over 64 rings of the hemisphere.
    area = average = 0.0
    for i in range(64):
        ramp = toon_ramp(places[:count], values[:count], how, ((i + .5) / 64.0) / scale)
        average += ramp
        area += 2 * math.pi * (math.cos(i / 64.0 * math.pi / 2) - math.cos((i + 1) / 64.0 * math.pi / 2)) * ramp
    return shine, scale, (2 * math.pi / area) * (average / 64.0) if area > 1e-9 else 0.0, how, beyond


def hair_toon(get, note):
    """HairToonMaterial's highlights, as MoonLightIPR draws them over its hair colour: up to three, each a surface's toon
    highlight (Toon_Surface) or one read off the fibre's first reflection (Toon_Hair), with glass's Fresnel as MoonRay
    gives them. None where none is shown."""
    shown = []
    for n in (1, 2, 3):
        prefix = 'specular_%d_' % n
        if not get(prefix + 'show', n == 1) or float(get(prefix + 'intensity', 1.0)) == 0.0:
            continue
        shine, scale, level, how, beyond = toon_highlight(get, prefix)
        hair = int(get(prefix + 'model', 2)) == 3
        if any(int(v) in (5, 6) for v in how):
            note('cubic blends in a toon ramp, read as straight ones')
        if get(prefix + 'enable_indirect_reflections', False):
            note("a toon highlight's indirect reflections")
        if not hair and (float(get(prefix + 'stretch_u', 0.0)) or float(get(prefix + 'stretch_v', 0.0))):
            note('a stretched toon highlight')
        shown.append({'shine': shine,
                      'numbers': [1.0, scale, float(get(prefix + 'intensity', 1.0)), min(1.0, max(0.0, float(get(prefix + 'fresnel_blend', 1.0))))]
                                 + [min(1.0, max(0.0, float(v))) for v in get(prefix + 'tint', [1, 1, 1])] + [level],
                      # What it dims the layers under it with: its own roughness for one off the fibre, otherwise that of
                      # its indirect reflections (DwaBaseLayerable.h).
                      'kind': [1.0 if hair else 0.0, float(get(prefix + 'roughness', .9)), 1.0,
                               float(get(prefix + ('roughness' if hair else 'indirect_reflections_roughness'), .9 if hair else .5)), beyond]})
    if not shown:
        return None
    first = shown[0]
    return {'diffuse': False, 'specular': True, 'lit': [[0.0, 0.0, 0.0]] * TOON_STEPS, 'shine': first['shine'], 'numbers': first['numbers'],
            'kind': first['kind'], 'lit_beyond': [0.0, 0.0, 0.0], 'more': shown[1:]}
LAYER_INVERT, LAYER_FLIP_RED, LAYER_FLIP_GREEN, LAYER_FLIP_BLUE = 2, 4, 8, 16
LAYER_ALPHA_MASK, LAYER_ALPHA_ONLY, LAYER_COVERAGE_U, LAYER_COVERAGE_V, LAYER_PICK_SHIFT = 32, 64, 128, 256, 9
LAYER_RAMP, LAYER_CHECKER, LAYER_NOISE, LAYER_UDIM = 1 << 16, 1 << 17, 1 << 18, 1 << 19
LAYER_PROCEDURAL = 1 << 21     # Modo's pattern through the object (modo_patterns.h, procedurals.solid)
LAYER_WIREFRAME = 1 << 22      # Modo's Wireframe: the first colour along the polygons' edges
LAYER_ROTATED = 1 << 24        # an image whose coordinates are turned before scaling: settings[0:2] the cosine and sine
LAYER_TRIPLANAR = 1 << 25      # an image laid on by Modo's Triplanar at each point: rows the locator's, settings[3] its
                               # Blending Hardness, settings[4:10] the layer's UV transform (kernel.cu, shared.h)
LAYER_SOLID = 1 << 23          # an image read where the point is in the object's own space, through its rows (a bake of
                               # a map laid out in object space over the box its meshes fill: graph_bake.solid)
RAMP_CURVATURE = 255           # a gradient row's slot when the surface's curvature looks it up (Modo's Curvature)
RAMP_SAMPLE = 254              # and when one of Modo's Sample or Surface Parameters does, worked out at the hit
# Modo's Sample and Surface Parameters as the kernel numbers them (shared.h SAMPLE_*), the object-space distances as the
# world's.
SAMPLE_KINDS = {'incidenceAngle': 0, 'incidenceNobump': 0, 'locatorIncAngle': 1, 'slope': 2, 'slopeUndisplaced': 2,
                'cameraDistance': 3, 'screenX': 4, 'screenY': 5, 'screenR': 6, 'distance': 7, 'objDistance': 7,
                'distanceX': 8, 'objDistanceX': 8, 'distanceY': 9, 'objDistanceY': 9, 'distanceZ': 10, 'objDistanceZ': 10,
                'backFacing': 11, 'textureLocal': 12}
# The hit instance's own number (Variation by Particle): see moonlightipr_scene.INSTANCE.
SAMPLE_INSTANCE_VALUE = 13
IDENTITY_ROWS = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
BLEND_REORIENTED_NORMAL = 15
WRAP = {'repeat': 0, 'edge': 1, 'mirror': 2, 'reset': 3}
TEXTURE_FLOAT, TEXTURE_SRGB, TEXTURE_WRAP_U_SHIFT, TEXTURE_WRAP_V_SHIFT = 1, 2, 2, 4
# The scene's coordinate sets layers may read (coordinates.key: each UV map with its own repeat, offset or turn, and each
# projection), as moonlightipr/src/device/shared.h has them: 64 (form 'b'). At 8, the Cobra's tyre sidewalls were left
# out until its chassis, and the coordinate sets its materials took, was hidden; then 32 (form 'a').
UV_SLOTS = 64
# What the notices say of image layers past them: each image's own UV map, repeat, offset, turn or projection is one set.
SLOTS_NOTE = ('image layers past its %d texture coordinate sets (each UV map, repeat, offset, turn or projection is one; '
              'MoonRay renders them)' % UV_SLOTS)
# The largest side of an image MoonLightIPR's realtime is given (larger ones are fitted within it as they are converted):
# 1024, perceptually enough at realtime's sizes, with far less for the card to hold and read (it was 4096, then 1280).
# A Render, and Render Animation, are given each image at its full size (Compiler's side 0, the scene's _full_textures):
# where those do not all fit on the card the session keeps the largest in the computer's memory (out of core). The
# environment's image is sized on its own (moonlightipr_scene).
MAX_TEXTURE_SIDE = 1024


def fitted(width, height, side=MAX_TEXTURE_SIDE):
    """An image's size made no larger than side on either axis, its shape kept."""
    scale = side / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


RAMP_STEPS = 257
# Float images: kept as floats, negative values and all (an Ocean node's tile, PFM, holds heights below 0).
HDR_SUFFIXES = ('.exr', '.hdr', '.tx', '.pfm')
# What an image with an alpha is read for (Compiler.texture): FILLED or PLAIN, as in textures.py, or ALONE, its alpha itself, as greys, which
# a float image comes without (three floats a pixel).
FILLED, PLAIN, ALONE = 'filled', 'plain', 'alone'


def least(picture, byte):
    """The least of one of the four bytes a pixel has (blue, green, red, alpha) in a Targa of the packer's."""
    data = picture.read_bytes()
    start, count = 18 + data[0], int.from_bytes(data[12:14], 'little') * int.from_bytes(data[14:16], 'little')
    return min(data[start + byte:start + 4 * count:4], default=0)
SPACE_ALIASES = {'(default)': '', '(none)': 'raw', 'Linear': 'linear', 'lin_rec709': 'linear', 'srgb_texture': 'sRGB'}


def triple(value):
    values = [float(v) for v in (value if isinstance(value, (list, tuple)) else [value] * 3)]
    if len(values) != 3 or not all(math.isfinite(v) for v in values):
        raise ValueError('Material contains an invalid value')
    return values


def cache_folder():
    return cache_root() / 'MoonLightIPR'


def color_space(source, authored, srgb):
    """The space an image is read in, as textures.prepare decides it: (name, OCIO config or None)."""
    from . import textures
    policy = textures._policy.get()
    space = textures.color_rule(source) or authored or ''
    space = SPACE_ALIASES.get(space, space)
    if not space:
        space = 'sRGB' if srgb else 'raw'
    if space in ('sRGB', 'linear', 'raw'):
        return space, None
    config = policy.get('config', '')
    if not config or not Path(config).is_file():
        raise ValueError('an input OCIO config is required for color space ' + space)
    return space, (str(Path(config).resolve()), Path(config).stat().st_mtime_ns, policy.get('linear_space', 'Linear Rec.709 (sRGB)'))


def glitter_surface(get, note, toon_highlight=False):
    """A Dwa material's glitter (show_glitter, MoonRay's metallic flakes) as MoonLightIPR draws it, or None where it has
    none: MoonRay's own attributes, read with its defaults. The flakes' colours are given to MoonRay in the working space
    (shader_library.emit), as here; the GPU takes them as they are. What MoonLightIPR does not draw of it is noted."""
    if not get('show_glitter', False):
        return None
    def number(key, default):
        try:
            found = float(get(key, default))
        except (TypeError, ValueError):
            note('glitter values a map makes, at their defaults')
            return default
        return found if math.isfinite(found) else default
    mask = min(1.0, max(0.0, number('glitter', 1.0)))
    if mask <= 0.0:
        return None
    if toon_highlight:
        note('glitter on a toon highlight')
        return None
    if get('glitter_texture_A', '') or get('glitter_texture_B', ''):
        note('glitter flake textures, drawn as flat flakes')
    if int(number('glitter_debug_mode', 0)):
        note("glitter's debug modes")
    space = int(number('glitter_space', 5))
    if space not in (4, 5):
        note('glitter in a space other than object or reference, drawn in reference space')
        space = 5
    from .working_space import color as working_color
    def colour(key):
        value = get(key, [1.0, 1.0, 1.0])
        try:
            values = [float(v) for v in value][:3]
        except (TypeError, ValueError):
            note('glitter colours a map makes, at their defaults')
            values = [1.0, 1.0, 1.0]
        return [min(1.0, max(0.0, float(c))) if math.isfinite(c) else 1.0 for c in working_color(values)]
    return {'mask': mask, 'space': space, 'seed': int(number('glitter_seed', 0)),
            'compensate': bool(get('glitter_compensate_reference_space_deformation', True)),
            'approximate': bool(get('glitter_approximate_for_secondary_rays', True)),
            'additive': int(number('glitter_layering_mode', 0)) == 1,
            'randomness': number('glitter_randomness', 0.5), 'density': number('glitter_density', 1.0),
            'jitter': number('glitter_jitter', 1.0), 'lod_quality': number('glitter_LOD_quality', 0.5),
            'styles': [[number('glitter_style_%s_frequency' % style, 1.0 if style == 'A' else 0.0), number('glitter_size_' + style, 1.0),
                        number('glitter_roughness_' + style, 0.14), colour('glitter_color_' + style)] for style in 'AB'],
            'variation': [number('glitter_color_%s_variation' % kind, 0.0) for kind in ('hue', 'saturation', 'value')]}


# A displacement as the session works it out at each vertex (displaced meshes): a little program of these, each
# (code, a, b, c), run on a stack of vectors. A leaf reads one of the DISPLACEMENT_SLOTS channels the GPU fills.
DISPLACEMENT_SLOTS = 4
OP_NORMAL = 0       # push (the slot's mean - a, the zero value) * b, the height multiplier, along the normal; c the slot
OP_VECTOR = 1       # push the slot's vector * a, the factor; c the slot, + 256 for object space, + 512 for TBN tangents
OP_COMBINE = 2      # pop two, scale them by a and b, push their sum (c 0), the longer (1) or the shorter (2)
OP_NOTHING = 3      # push no displacement


def _number(values, key, default):
    try:
        found = float(str(values.get(key, default)).rstrip('f'))
    except (TypeError, ValueError):
        return default
    return found if math.isfinite(found) else default


def _vector(value):
    """A Vec3 parameter, as a list or as MoonRay writes one ('Vec3f(0.0f, 1.0f, 0.0f)')."""
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return [float(v) for v in value]
    text = str(value or '')
    text = text[text.index('(') + 1:] if '(' in text else text     # what is inside Vec3f(...), not the 3 of its name
    found = re.findall(r'[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?', text)
    return [float(v) for v in found[:3]] if len(found) >= 3 else [0.0, 0.0, 0.0]


def displacement_tree(material, note, runtime=None, with_layers=True):
    """A node graph's displacement, as rdla gives it to MoonRay ahead of any Shader Tree displacement, made a program
    for the session (OP_*): Normal and Vector displacement nodes are its leaves, each filling one channel of the
    GPU's displacement pass with what is wired to its height or vector (with_layers) over its own value; Combine and
    Switch displacement nodes join them. Returns (leaves, program), each leaf (slot, its own value, its layers), or
    None where no graph displaces the material."""
    from . import nodes
    for row in reversed(material.get('material_stack') or [material]):
        held = row.get('node_graph') or {}
        if not held.get('displacement'):
            continue
        try:
            graph = nodes.expand_ocean(nodes.effective(held))  # Ocean nodes as the engines take them
        except (ValueError, KeyError, TypeError):
            return None
        leaves, program = [], []

        def scaled(identity, key, slot):
            """A map wired to a displacement node's number input (a height multiplier, a Combine scale), as one layer
            multiplying the leaf's slot: MoonRay multiplies the input's value by the map."""
            if not with_layers:
                return []
            found = graph_layers(row, note, runtime, displacement=identity, wanted=key, as_effect='_disp%d' % slot)
            if len(found) != 1:
                if found:
                    note('a %s made of several maps, at its own value' % key.replace('_', ' '))
                return []
            return [dict(found[0], blend='multiply', opacity=1.0)]

        def visit(identity, depth):
            node = graph['nodes'].get(identity) if identity else None
            if node is None or depth > 32:
                program.append((OP_NOTHING, 0.0, 0.0, 0))
                return
            kind, values, inputs = node.get('type'), node.get('parameters') or {}, node.get('inputs') or {}
            if kind == 'SwitchDisplacement':
                # MoonRay's choice, cycled through its 64 inputs (MAX_DISP); one a map makes is taken at its own value.
                if 'choice' in inputs:
                    note('a displacement switch whose choice a map makes, at its own value')
                choice = int(_number(values, 'choice', 0)) % 64
                visit(inputs.get('displacement%d' % choice), depth + 1)
                return
            if kind == 'CombineDisplacement':
                # A map on a scale multiplies it (MoonRay's evalFloat: the value times the map), laid on every leaf
                # beneath that input as a multiply layer. They were taken at their own values (the wiring audit, 2026-12-07).
                for side in ('1', '2'):
                    first = len(leaves)
                    visit(inputs.get('input_' + side), depth + 1)
                    if 'scale_' + side in inputs:
                        for slot, _, held in leaves[first:]:
                            held += scaled(identity, 'scale_' + side, slot)
                program.append((OP_COMBINE, _number(values, 'scale_1', 1.0), _number(values, 'scale_2', 1.0),
                                max(0, min(2, int(_number(values, 'operation', 0))))))
                return
            if kind not in ('NormalDisplacement', 'VectorDisplacement'):
                note('a %s displacement node' % kind)
                program.append((OP_NOTHING, 0.0, 0.0, 0))
                return
            if len(leaves) >= DISPLACEMENT_SLOTS:
                note('more than %d displacement nodes in one graph' % DISPLACEMENT_SLOTS)
                program.append((OP_NOTHING, 0.0, 0.0, 0))
                return
            slot = len(leaves)
            wanted = 'height' if kind == 'NormalDisplacement' else 'vector'
            wired = wanted in inputs
            if kind == 'NormalDisplacement':
                own = [0.0 if wired else _number(values, 'height', 1.0)] * 3
                program.append((OP_NORMAL, _number(values, 'zero_value', 0.0), _number(values, 'height_multiplier', 1.0), slot))
            else:
                own = [0.0] * 3 if wired else _vector(values.get('vector'))
                space = 256 if int(_number(values, 'source_space', 0)) == 1 else 0
                style = 512 if int(_number(values, 'tangent_space_style', 0)) == 1 else 0
                program.append((OP_VECTOR, _number(values, 'factor', 1.0), 0.0, slot | space | style))
            layers = graph_layers(row, note, runtime, displacement=identity, wanted=wanted, as_effect='_disp%d' % slot) \
                if wired and with_layers else []
            if kind == 'NormalDisplacement' and 'height_multiplier' in inputs:
                # A map on the height multiplier multiplies the height by it, as MoonRay's evalFloat does.
                layers += scaled(identity, 'height_multiplier', slot)
            # An Ocean node's tiles (nodes.expand_ocean): the one, or its cascades joined by adds, each with its slope.
            sloped = []

            def gather(key, depth=0):
                held = graph['nodes'].get(key) or {}
                if held.get('_slope'):
                    sloped.append(held)
                elif held.get('type') == 'add' and depth < 8:
                    for source_key in (held.get('inputs') or {}).values():
                        gather(source_key, depth + 1)
            gather(inputs.get(wanted))
            if layers and sloped and kind == 'VectorDisplacement':
                # Their slopes too, by the displacement's factor, added (each by its own repeats: the kernel's
                # CHANNEL_SLOPE), for the shading's waves finer than the mesh's vertices are apart.
                factor = _number(values, 'factor', 1.0)
                for index, source in enumerate(sloped):
                    layers.append({'kind': 'imageMap', 'path': source['_slope'], 'srgb': False, 'tile_u': 'repeat', 'tile_v': 'repeat',
                                   'scale': (source.get('parameters') or {}).get('scale', [1, 1]), 'effect': '_slope',
                                   **({'rotation': float((source.get('parameters') or {})['rotation_angle'])}
                                      if (source.get('parameters') or {}).get('rotation_angle') else {}),
                                   'blend': 'normal' if index == 0 else 'add',
                                   'opacity': 1.0, 'identity': '%s:slope%s' % (identity, '' if index == 0 else index),
                                   **({} if factor == 1.0 else {'corrections': {'contrast': 1.0, 'brightness': factor, 'gamma': 1}})})
            leaves.append((slot, own, layers))

        visit(graph.get('displacement'), 0)
        return leaves, program
    return None


def displacement(material):
    """How a material displaces, as a program for the session (displacement_tree): its node graph's, else its Shader
    Tree displacement layers' height along the normal by its Displacement Distance; None where nothing displaces it."""
    from . import textures
    found = displacement_tree(material, lambda what: None, with_layers=False)
    if found is not None:
        return found[1] if any(op[0] in (OP_NORMAL, OP_VECTOR) for op in found[1]) else None
    from .material_groups import merged, supported
    stack = material.get('material_stack')
    # As Compiler.material reads it: a stack of native rows (a MoonShine material, DwaSkinMaterial and the rest) by its
    # top row, whose Shader Tree layers are its own. Read off the stack's outer dictionary, which holds no layers, its
    # displacement layers were never seen: MoonRay displaced a skin, MoonLightIPR left it smooth.
    source = merged(stack) if stack and supported(stack) else (stack[-1] if stack else material)
    layers = source.get('layers')
    effects = {textures.EFFECT_ALIASES.get(layer['effect'], layer['effect']) for layer in layers} if layers is not None else \
        {textures.EFFECT_ALIASES.get(key, key) for key in source.get('textures', {})}
    if 'displace' not in effects:
        return None
    distance = float(source.get('displacement_distance', .02))
    return [(OP_NORMAL, 0.0, distance, 0)] if distance and math.isfinite(distance) else None


def usd_specular_workflow(specular_colour):
    """A UsdPreviewSurface's specular workflow as DwaBaseMaterial's (metallic, metallic colour or None, IOR, specular shown).

    MoonRay, with the MoonRay Source Override "USD specular workflow" (native.usd_specular), reflects the specular colour
    by Schlick's Fresnel over the diffuse, which shows what the reflection leaves; off, as MoonRay's source, there is no
    highlight at all. Said as DwaBase says it: a reflectance at or under a dielectric's 4% is a dielectric of that
    reflectance (its IOR); above it, a metal of the share that brings the reflectance at normal incidence to the colour,
    over the 4% dielectric. A white specular colour is all metal, white, with no diffuse, as MoonRay's is."""
    from . import native
    if not native.usd_specular():
        return 0.0, None, 1.5, False
    s = [min(1.0, max(0.0, float(c))) for c in list(specular_colour)[:3]]
    # The metal's share from the strongest channel, so that no channel of its colour need be over one.
    strongest, dielectric = max(s), 0.04
    if strongest <= dielectric:
        root = math.sqrt(sum(s) / 3.0)
        return 0.0, None, (1.0 + root) / max(1e-6, 1.0 - root), strongest > 0.0
    metal = (strongest - dielectric) / (1.0 - dielectric)
    colour = [min(1.0, max(0.0, (c - (1.0 - metal) * dielectric) / metal)) for c in s]
    return metal, colour, 1.5, True


def native_surface(shader, parameters, note):
    """A native MoonRay material as the values the uber-shader starts from, or None for a shader
    it has no reading of.

    The Dwa surface shaders share one set of attribute names; each is read with MoonRay's own
    default where the user has not set it. note(what) records a lobe that is left out.
    """
    from . import native, node_defaults, shader_library
    if shader in ('HairMaterial_v3', 'HairDiffuseMaterial', 'HairToonMaterial'):
        return hair_surface(shader, parameters, note)
    if shader == 'UsdPreviewSurface':
        # USD's preview material as the DwaBaseMaterial settings that say the same (its diffuse colour the albedo, its
        # emissive colour the emission, its opacity the presence; a specular workflow by usd_specular_workflow).
        usd = node_defaults.started(shader, parameters)
        attributes = shader_library.catalog()[shader]['attributes']

        def held(key, missing):
            if key in usd:
                return usd[key]
            try:
                return node_defaults.value(attributes[key]) if key in attributes else missing
            except ValueError:
                return missing
        settings = {'metallic': float(held('metallic', 0.0)), 'refractive_index': float(held('ior', 1.5))}
        if int(held('useSpecularWorkflow', 0)):
            metal, metal_colour, ior, shown = usd_specular_workflow(held('specularColor', [0.0, 0.0, 0.0]))
            settings = {'metallic': metal, 'refractive_index': ior, 'show_specular': shown}
            if metal_colour is not None:
                settings['metallic_color'] = metal_colour
        emission = held('emissiveColor', [0.0, 0.0, 0.0])
        coat = float(held('clearcoat', 0.0))
        return native_surface('DwaBaseMaterial', dict(settings, **{
            'albedo': held('diffuseColor', [0.18, 0.18, 0.18]), 'roughness': float(held('roughness', 0.5)),
            'presence': float(held('opacity', 1.0)), 'emission': emission, 'show_emission': any(float(c) > 0 for c in emission),
            'clearcoat': coat, 'clearcoat_roughness': float(held('clearcoatRoughness', 0.01)), 'show_clearcoat': coat > 0}), note)
    if shader not in ('DwaBaseMaterial', 'DwaMetalMaterial', 'DwaSolidDielectricMaterial', 'DwaRefractiveMaterial', 'DwaEmissiveMaterial', 'DwaSkinMaterial',
                      'DwaToonMaterial', 'DwaVelvetMaterial_v2', 'DwaFabricMaterial'):
        return None
    if shader == 'DwaFabricMaterial' and any(k.startswith(('warp_', 'weft_')) for k in parameters):
        # Its woven sheen (the warp and weft threads' own colours and roughness) is not drawn: its albedo, fuzz,
        # glitter and the rest, which it shares with DwaBaseMaterial, are.
        note("a Fabric material's warp and weft threads")
    attributes = shader_library.catalog()[shader]['attributes']
    parameters = node_defaults.started(shader, parameters)
    def get(key, missing):
        if key in parameters:
            return parameters[key]
        if key in attributes:
            try:
                return node_defaults.value(attributes[key])
            except ValueError:
                pass
        return missing
    black, white = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
    if shader == 'DwaEmissiveMaterial':
        emission = get('emission', white) if get('show_emission', True) else black
        return {'shader': 'DwaBaseMaterial', 'standard_material': False, 'color': black, 'raw_color': black, 'diffuse_amount': 1.0,
                'roughness': 1.0, 'metallic': 0.0, 'specular_amount': 0.0, 'emission': emission, 'raw_emission': emission,
                'emission_amount': 1.0, 'presence': float(get('presence', 1.0)), 'ior': 1.5}
    metal = shader == 'DwaMetalMaterial'
    glass = shader == 'DwaRefractiveMaterial'
    # Velvet is fuzz over a diffuse surface: it has no highlight, metal, glass or coat of its own.
    velvet = shader == 'DwaVelvetMaterial_v2'
    # MoonRay's fuzz, where the material has it switched on (velvet's is, DwaBaseMaterial's is not unless asked): how
    # much, its colour, and its roughness (velvet's fuzz_coverage), which MoonRay raises by 0.05 for the lobe.
    coverage = float(get('fuzz_coverage', get('fuzz_roughness', 0.25)))
    fuzz = min(1.0, max(0.0, float(get('fuzz', 1.0)))) if get('show_fuzz', False) and coverage > 0 else 0.0
    metallic = 1.0 if metal else 0.0 if glass or velvet or shader == 'DwaSolidDielectricMaterial' else min(1.0, max(0.0, float(get('metallic', 0.0))))
    albedo = get('albedo', white) if get('show_diffuse', True) and not glass else black
    # The uber-shader has one colour for the diffuse lobe and the metal's reflection.
    color = [a + (m - a) * metallic for a, m in zip(albedo, get('metallic_color', white))]
    edge = [min(1.0, max(0.0, float(v))) for v in get('metallic_edge_color', white)][:3] if metallic > 0 else list(white)
    roughness = float(get('roughness', .5))
    transmission = (1.0 if glass else float(get('transmission', 0.0))) if get('show_transmission', True) and shader in (
        'DwaBaseMaterial', 'DwaRefractiveMaterial') else 0.0
    if velvet:
        transmission = 0.0
    ior = float(get('refractive_index', 1.5))
    emission = get('emission', white) if get('show_emission', False) else black
    radius = float(get('scattering_radius', 0.0))
    coat, coat_roughness = (float(get('clearcoat', 1.0)) if get('show_clearcoat', False) else 0.0), float(get('clearcoat_roughness', .1))
    if shader == 'DwaSkinMaterial':
        # Skin's moisture is a clear layer over it, which is what the coat is.
        coat = float(get('moisture_mask', 1.0)) if get('show_moisture', False) else 0.0
        coat_roughness = float(get('moisture_roughness', .25))
    toon = toon_surface(get, note) if shader == 'DwaToonMaterial' else None
    # MoonRay's iridescence: the specular reflection, or the clear coat's (or skin's moisture's), tinted by angle.
    # A toon highlight is not a lobe MoonRay tints.
    from . import iridescence
    has_specular = bool(get('show_specular', True)) and not velvet and float(get('specular', 1.0)) > 0
    if has_specular and toon and toon['specular'] and float(get('iridescence', 0.0)) > 0 and int(get('iridescence_apply_to', 0)) == 0:
        note('iridescence on a toon highlight')
        has_specular = False
    shimmer = iridescence.surface(get, note, has_specular, coat > 0)
    # MoonRay's glitter, its metallic flakes, under the coat and over the rest.
    flakes = glitter_surface(get, note, bool(toon and toon['specular']))
    # Diffuse light that passes through to the far side, and what MoonRay then takes from the lit side: the same of
    # each colour, or as much of every colour as of the strongest.
    passed = [min(1.0, max(0.0, float(v))) * min(1.0, max(0.0, float(get('diffuse_transmission', 1.0)))) for v in get('diffuse_transmission_color', black)]
    kept = [1.0 - v for v in passed] if int(get('diffuse_transmission_blending_behavior', 1)) == 0 else [1.0 - max(passed)] * 3
    return {
        '_toon': toon, '_iridescence': shimmer, '_glitter': flakes,
        '_back': passed, '_front_keep': kept, '_metallic_edge': edge,
        'shader': 'DwaBaseMaterial', 'standard_material': False, 'color': color, 'raw_color': color, 'diffuse_amount': 1.0,
        'roughness': roughness, 'metallic': metallic, 'ior': ior,
        'specular_amount': float(get('specular', 1.0)) if get('show_specular', True) and not velvet else 0.0,
        '_specular_weight': min(1.0, max(0.0, float(get('specular', 1.0)))) if get('show_specular', True) and not velvet else 0.0,
        'fuzz': fuzz, 'fuzz_color': get('fuzz_albedo', white), 'fuzz_roughness': min(1.0, max(0.0, 0.05 + coverage)),
        'fuzz_absorbs': bool(get('use_absorbing_fuzz_fibers', False)),
        'transmission': transmission, 'transmission_color': get('transmission_color', white),
        # Under a mirror smooth surface MoonRay keeps the transmission's own roughness only with the MoonRay Source Override
        # "Rough glass under a smooth surface" (native.transmission_roughness); off, the glass is mirror sharp too.
        'refraction_roughness': (float(get('independent_transmission_roughness', .5))
                                 if get('use_independent_transmission_roughness', False) and (roughness > 0 or native.transmission_roughness())
                                 else roughness),
        'transmission_ior': float(get('independent_transmission_refractive_index', 1.5)) if get('use_independent_transmission_refractive_index', False) else ior,
        'clearcoat': coat, 'clearcoat_roughness': coat_roughness, '_coat_straight': not get('clearcoat_bending', True),
        'emission': emission, 'raw_emission': emission, 'emission_amount': 1.0, 'presence': float(get('presence', 1.0)),
        'anisotropy': float(get('anisotropy', 0.0)), 'thin_geometry': bool(get('thin_geometry', False)),
        'subsurface_amount': 1.0 if radius > 0 else 0.0, 'subsurface_distance': radius, 'subsurface_model': int(get('bssrdf', 0)), 'subsurface_color': get('scattering_color', white),
        'diffuse_roughness': float(get('diffuse_roughness', 0.0)),
        'dispersion_abbe': float(get('dispersion_abbe_number', 34.0)) if get('use_dispersion', False) else 0.0,
        # 0 is Beckmann, 1 GGX; only DwaBaseMaterial offers the choice.
        '_beckmann': get('specular_model', 1) == 0}


def hair_surface(shader, parameters, note):
    """MoonRay's hair materials as what MoonLightIPR draws on curves: HairMaterial_v3 as a fibre with its four
    lobes, each with MoonRay's own rule for its roughness; HairDiffuseMaterial as its colour, lit as a matte strand.
    On a mesh either is its colour alone."""
    from . import node_defaults, shader_library
    attributes = shader_library.catalog()[shader]['attributes']
    def get(key, missing):
        if key in parameters:
            return parameters[key]
        try:
            return node_defaults.value(attributes[key]) if key in attributes else missing
        except ValueError:
            return missing
    black, white = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
    colour = get('hair_color', white)
    emission = get('emission', white) if get('show_emission', False) else black
    surface = {'shader': 'DwaBaseMaterial', 'standard_material': False, 'color': colour, 'raw_color': colour, 'diffuse_amount': 1.0,
               'roughness': 1.0, 'metallic': 0.0, 'specular_amount': 0.0, '_specular_weight': 0.0, 'emission': emission, 'raw_emission': emission,
               'emission_amount': 1.0, 'presence': float(get('presence', 1.0)), 'ior': float(get('refractive_index', 1.45))}
    if shader in ('HairDiffuseMaterial', 'HairToonMaterial'):
        if get('use_independent_front_and_back_hair_color', False):
            note('separate front and back hair colours')
    if shader == 'HairToonMaterial':
        # The hair colour lit as a strand, as HairDiffuseMaterial is, under up to three toon highlights.
        amount = min(1.0, max(0.0, float(get('hair_diffuse', 1.0)))) if get('show_hair_diffuse', True) else 0.0
        surface['color'] = surface['raw_color'] = [float(c) * amount for c in colour]
        if float(get('scattering_radius', 0.0)) > 0 and float(get('subsurface_blend', 1.0)) > 0:
            note('subsurface scattering on hair')
        surface['_toon'] = hair_toon(get, note)
        return surface
    if shader == 'HairDiffuseMaterial':
        return surface
    rough = float(get('primary_specular_roughness', .5))
    # MoonRay: light passing through is half as rough as the reflection, the reflection from inside twice as rough and
    # what comes after four times, unless a lobe is given a roughness of its own.
    through = float(get('independent_transmission_roughness', .1)) if get('use_independent_transmission_roughness', False) else .5 * rough
    inside = float(get('independent_secondary_specular_roughness', .4)) if get('use_independent_secondary_specular_roughness', False) else 2 * rough
    shown = ((1 if get('show_primary_specular', True) else 0) | (2 if get('show_transmission', True) else 0)
             | (4 if get('show_secondary_specular', True) else 0) | (8 if get('show_multiple_scattering', True) else 0))
    if get('show_hair_glint', False) and get('show_secondary_specular', True):
        shown |= 16
    kind = int(get('fresnel_type', 1))
    surface['_hair'] = {'roughness': [rough, through, inside, 4 * rough],
                        'offset': [float(get('primary_specular_offset', -3.0)), float(get('transmission_offset', -1.5)),
                                   float(get('secondary_specular_offset', -4.5)), 0.0],
                        'tint': list(get('primary_specular_tint', white)) + list(get('transmission_tint', white)) + list(get('secondary_specular_tint', white)),
                        'azimuthal': float(get('transmission_azimuthal_roughness', 1.0)),
                        'saturation': float(get('direct_transmission_saturation', 1.0)), 'lobes': shown, 'fresnel': kind if kind in (0, 1, 2) else 1,
                        'glint': [float(get('glint_roughness', .5)), float(get('glint_eccentricity', .85)), float(get('glint_saturation', .5)),
                                  float(get('glint_min_twists', 1.5)), float(get('glint_max_twists', 2.5))],
                        'cuticle': float(get('cuticle_layer_thickness', .1))}
    return surface


# The inputs of a native material that an image can be wired to in the graph editor, and the
# channel each one is. An input with a switch only counts while its lobe is switched on.
GRAPH_INPUTS = {'albedo': 'diffCol', 'hair_color': 'diffCol', 'roughness': 'rough', 'metallic': 'metallic', 'emission': 'lumiCol',
                'transmission': 'tranAmt', 'transmission_color': 'tranCol', 'clearcoat': 'coatAmt',
                'clearcoat_roughness': 'coatRough', 'anisotropy': 'aniso', 'scattering_color': 'subsCol',
                'input_normal': 'normal', 'presence': 'dissolve',
                # Its amount is the map's brightness (wired_layers), as MoonRay multiplies the two.
                'diffuse_transmission_color': '_backCol',
                # A map on its amount multiplies it (MoonRay's evalFloat: the amount times the map), laid on after the
                # colour's layers (graph_layers' amounts). Left out up to the wiring audit, 2026-12-07.
                'diffuse_transmission': '_backCol',
                # Rough glass's own roughness, and USD Preview Surface's names for the same channels.
                'independent_transmission_roughness': 'tranRough',
                'diffuseColor': 'diffCol', 'emissiveColor': 'lumiCol', 'opacity': 'dissolve', 'clearcoatRoughness': 'coatRough',
                # USD Preview Surface's normal: a tangent-space direction, its image decoded by its UsdUVTexture's scale 2
                # and bias -1 (graph_image, decoded). MoonRay reads no occlusion or displacement of it.
                'normal': 'normal',
                # DwaBase's clear coat's own normal, read as the surface's normal is and laid on the coat's channel
                # (graph_layers' coat rows), its Use Independent Clearcoat Normal on.
                'independent_clearcoat_normal': 'normal'}
GRAPH_SWITCHES = {'independent_clearcoat_normal': 'use_independent_clearcoat_normal', 'emission': 'show_emission', 'clearcoat': 'show_clearcoat', 'clearcoat_roughness': 'show_clearcoat',
                  'independent_transmission_roughness': 'use_independent_transmission_roughness'}
GRAPH_WRAP = {'periodic': 'repeat', 'repeat': 'repeat', 'clamp': 'edge', 'mirror': 'mirror', 'black': 'reset'}


# UsdUVTexture's wrap modes (black, clamp, repeat, mirror, useMetadata) as a layer's.
USD_WRAP = {0: 'reset', 1: 'edge', 2: 'repeat', 3: 'mirror', 4: 'repeat'}


def usd_texture(node, graph, decoded=False):
    """A UsdUVTexture read by the surface's own UVs (its st from a primvar reader of st or uv) as an image layer: as it
    is (scale 1, bias 0), or, decoded, a normal map's image (scale 2, bias -1, the tangent-space direction MoonRay's
    UsdPreviewSurface takes). A word for why not otherwise: it is then baked, as before. Up to the wiring audit
    (2026-12-07) every UsdUVTexture was baked, at 512 pixels, and a normal wired to USD Preview Surface was left out."""
    values = node.get('parameters') or {}
    path = str(values.get('file', '') or '').strip('"')
    if not path:
        return 'a USD texture with no file chosen'
    st = ((graph or {}).get('nodes') or {}).get((node.get('inputs') or {}).get('st'))
    if not st or st.get('type') != 'UsdPrimvarReader_float2' or str((st.get('parameters') or {}).get('varname', '')).strip('"') not in ('st', 'uv'):
        return 'a USD texture whose st is worked out by nodes'
    if int(_number(values, 'output_mode', 0)) != 0:
        return 'a USD texture read one channel at a time'

    def triple(key, default):
        held = values.get(key, default)
        return [float(v) for v in held[:3]] if isinstance(held, (list, tuple)) and len(held) >= 3 else _vector(held) if held else default
    scale, bias = triple('scale', [1.0] * 3), triple('bias', [0.0] * 3)
    want = ([2.0] * 3, [-1.0] * 3) if decoded else ([1.0] * 3, [0.0] * 3)
    if any(abs(a - b) > 1e-6 for a, b in zip(scale + bias, want[0] + want[1])):
        return 'a USD texture scaled or biased'
    layer = {'kind': 'imageMap', 'path': path, 'tile_u': USD_WRAP.get(int(_number(values, 'wrapS', 4)), 'repeat'),
             'tile_v': USD_WRAP.get(int(_number(values, 'wrapT', 4)), 'repeat')}
    space = int(_number(values, 'sourceColorSpace', 3))
    if decoded or space == 0:
        layer.update(srgb=False, color_space='linear')
    elif space == 1:
        layer['srgb'] = True
    return layer


def _missing_picture(layer):
    """Whether a layer is a graph image node's picture that is not on this machine."""
    if layer.get('kind', 'imageMap') != 'imageMap' or layer.get('node_default') is None:
        return False
    from .textures import missing
    return missing(layer['path'])


def graph_image(node, graph=None, decoded=False):
    """An image node of a material graph as a texture layer, or a word for why it cannot be one. decoded: it feeds a
    normal as a direction (a USD Preview Surface's), so a UsdUVTexture must decode its image (usd_texture)."""
    from . import nodes
    values = node.get('parameters', {})
    if node.get('type') == 'UsdUVTexture':
        return usd_texture(node, graph, decoded)
    if node['type'] == 'image' and values.get('sequence'):
        # An image sequence: the frame's file (a scene read for a render has named it already).
        from .shader_tree_clips import framed_parameters
        values = framed_parameters(values)
    if node['type'] == 'image':
        if not values.get('file'):
            return 'an image node with no file chosen'
        layer = {'kind': 'imageMap', 'path': values['file'], 'srgb': values.get('srgb', True), 'color_space': values.get('color_space', ''),
                 'tile_u': GRAPH_WRAP.get(values.get('uaddressmode', 'periodic'), 'repeat'),
                 'tile_v': GRAPH_WRAP.get(values.get('vaddressmode', 'periodic'), 'repeat')}
        if values.get('invert'):
            layer['invert'] = True
        channel = int(values.get('channel', 0) or 0)
        if 1 <= channel <= 4:
            layer['image_channel'] = ('red', 'green', 'blue', 'only')[channel - 1]
        layer['alpha_covers'] = graph is not None and str(node['parameters']['file']) in nodes.covers(graph)
        # What the node gives where its picture is not on this machine (the pack, _missing_picture).
        fallback = values.get('default', [0.0, 0.0, 0.0])
        fallback = [float(v) for v in fallback] if isinstance(fallback, (list, tuple)) else [float(fallback)]
        layer['node_default'] = (fallback * 3)[:3]
        if 'texcoord' not in node.get('inputs', {}):
            # Its UV map and scale are baked onto the meshes under this name.
            layer['coordinate_key'] = nodes.image_descriptor(node)['coordinate_key']
        elif graph is not None and graph['nodes'].get(node['inputs']['texcoord'], {}).get('type') == 'modo_projection':
            # A Modo Projection: its coordinates are on the meshes as a Shader Tree layer's (nodes.projection_descriptor).
            layer['coordinate_key'] = nodes.projection_descriptor(graph['nodes'][node['inputs']['texcoord']])['coordinate_key']
        elif graph is not None and graph['nodes'].get(node['inputs']['texcoord'], {}).get('type') in nodes.PROJECT_KINDS:
            # MoonRay's planar, cylindrical or spherical projection: on the meshes as the kit's projection about its
            # projector (nodes.project_descriptor); one placed by a projector item is not followed.
            found = projected(graph['nodes'][node['inputs']['texcoord']], layer)
            if found:
                return found
        else:
            # UVs that other nodes move, turn or scale are on the meshes too; anything else they do is not followed.
            placed = nodes.wired_descriptor(graph, node) if graph is not None else None
            if placed is None:
                return 'an image whose texture coordinates are worked out by nodes'
            layer['coordinate_key'] = placed['coordinate_key']
        return layer
    if node['type'] == 'ImageMap':
        if not values.get('texture'):
            return 'an ImageMap with no texture chosen'
        wrap = 'repeat' if values.get('wrap_around', True) else 'edge'
        layer = {'kind': 'imageMap', 'path': values['texture'], 'tile_u': wrap, 'tile_v': wrap, 'scale': values.get('scale', [1, 1])}
        # Turned about 0 before it is scaled, as MoonRay's ImageMap turns its coordinates (LAYER_ROTATED).
        angle = _number(values, 'rotation_angle', 0.0)
        if angle:
            centre = values.get('rotation_center') or [0, 0]
            if any(abs(float(c)) > 1e-9 for c in centre):
                return 'an ImageMap turned about another centre than 0'
            layer['rotation'] = angle
        # 0 reads the file as it is, 1 as sRGB; 2 lets the kind of file decide.
        if values.get('gamma', 2) in (0, 1):
            layer['srgb'] = bool(values.get('gamma'))
        if int(_number(values, 'texture_coordinates', 0)) == 2:
            # Its coordinates from what is wired to input_texture_coordinates: a projection node's, as the kit's
            # projection; anything else is not followed (it was read by the surface's UVs).
            source = (graph or {}).get('nodes', {}).get((node.get('inputs') or {}).get('input_texture_coordinates'))
            if source is None or source.get('type') not in nodes.PROJECT_KINDS:
                return 'an ImageMap whose texture coordinates are worked out by nodes'
            found = projected(source, layer)
            if found:
                return found
        return layer
    return '%s nodes' % node['type']


def projected(source, layer):
    """Lay layer on by a MoonRay projection node's coordinates (nodes.project_descriptor), black outside the projection
    where the node says so; a word for why it cannot be, else None."""
    from . import nodes
    placed = nodes.project_descriptor(source)
    if placed is None:
        return 'a %s projection placed by a projector item' % nodes.PROJECT_KINDS[source['type']]
    layer['coordinate_key'] = placed['coordinate_key']
    # black_outside_projection (the planar's off, the cylinder's on by default): MoonRay's sentinel coordinates leave
    # the image black there. Only the cylinder's height can fall outside it; its turn is whole.
    values = source.get('parameters') or {}
    kind = source['type']
    if kind != 'ProjectSphericalMap' and values.get('black_outside_projection', kind == 'ProjectCylindricalMap') not in (False, 'false', 0):
        layer['tile_v'] = 'reset'
        if kind == 'ProjectPlanarMap':
            layer['tile_u'] = 'reset'
    return None


# UsdPrimvarReader varnames MoonRay reads from the surface itself, not a map of the mesh's.
PRIMVAR_SPECIAL = ('P', 'N', 'Ng', 'dpds', 'dpdt', 'dnds', 'dndt', 'surface_P', 'surface_N', 'velocity', 'st', 'uv')
PRIMVAR_SINGLE = ('UsdPrimvarReader_float', 'UsdPrimvarReader_int')
PRIMVAR_TRIPLE = ('UsdPrimvarReader_float3', 'UsdPrimvarReader_normal', 'UsdPrimvarReader_point', 'UsdPrimvarReader_vector')


def attribute_layer(node):
    """A UsdPrimvarReader or an AttributeMap reading a primitive attribute, as the mesh's vertex map of that name, the
    way a Modo Weight Map Texture (one number) or an RGB Vertex Map (three, colour_map_rows) is drawn; None for anything
    else. AttributeMap's Color multiplies it. Each was left out up to the wiring audit, 2026-12-07; a value past 0 to 1
    is held at its end here."""
    kind, values = node.get('type', ''), node.get('parameters') or {}
    tint = [1.0, 1.0, 1.0]
    if kind == 'CurvatureMap':
        # Worked out at each vertex of the mesh (curvature), drawn as a vertex map of its own.
        from . import curvature
        held = curvature.name(values)
        if curvature.parse(held)[3] == 3:
            return {'kind': 'gradient', 'gradient': {'input': '@vmapcolor', 'vmap': held, 'label': 'Curvature'}}
        return {'kind': 'gradient', 'gradient': {'input': '@vmap', 'vmap': held, 'label': 'Curvature', 'positions': [0.0, 1.0],
                                                 'colors': [[0.0] * 3, [1.0] * 3]}}
    if kind in PRIMVAR_SINGLE + PRIMVAR_TRIPLE:
        name, single = str(values.get('varname', '') or ''), kind in PRIMVAR_SINGLE
    elif kind == 'AttributeMap' and int(_number(values, 'map_type', 0)) == 0:
        name = str(values.get('primitive_attribute_name', 'Cd') or '')
        held = int(_number(values, 'primitive_attribute_type', 3))
        if held not in (0, 2, 3, 4):
            return None
        single = held in (0, 4)
        colour = values.get('color', [1.0, 1.0, 1.0])
        tint = _vector(colour) if not isinstance(colour, (list, tuple)) else [float(v) for v in colour[:3]]
    else:
        return None
    name = name.strip('"')
    if not name or name in PRIMVAR_SPECIAL:
        return None
    if single:
        return {'kind': 'gradient', 'gradient': {'input': '@vmap', 'vmap': name, 'label': name, 'positions': [0.0, 1.0],
                                                 'colors': [[0.0] * 3, tint]}}
    return {'kind': 'gradient', 'gradient': {'input': '@vmapcolor', 'vmap': name, 'label': name, 'tint': tint}}


def solid_layer(node):
    """A Modo Procedural node's pattern through the object as the Shader Tree layer it was (its solid_map), with whether
    it gives the pattern's alpha; None for a gradient or anything else."""
    from . import nodes, procedurals
    if node.get('type') != 'modo_procedural' or (node.get('parameters') or {}).get('gradient'):
        return None
    values = dict((key, spec[1]) for key, spec in nodes.MAPS['modo_procedural'].items())
    values.update(node.get('parameters') or {})
    rows = [float(v) for v in values['rows']]
    names = {number: name for name, number in procedurals.PATTERNS.items()}
    solid = {'pattern': int(values['pattern']), 'type': int(values['type']), 'settings': [float(v) for v in values['settings']],
             'color1': [float(v) for v in values['color1']], 'color2': [float(v) for v in values['color2']],
             'alpha1': float(values['alpha1']), 'alpha2': float(values['alpha2']), 'rows': [rows[i:i + 4] for i in range(0, len(rows), 4)]}
    if values.get('process'):
        solid['process'] = True
    alpha = int(values.get('output', 0)) == 1
    if alpha:
        solid.update(color1=[solid['alpha1']] * 3, color2=[solid['alpha2']] * 3, alpha1=1.0, alpha2=1.0)
    return {'kind': names.get(solid['pattern'], 'noise'), 'solid_map': solid, 'procedural': None}, alpha


def graph_expression(graph, identity, effect):
    """What simple arithmetic between images comes to as a stack of texture layers, or None if it is more than that.

    Material libraries build a value from a few images: one blended into another through a third, an image
    brought into a range, images added or taken away. Each of those is something a layer does (a blend
    mode, a mask, a gain and offset), so the nodes can be shown as they are, at the images' own sharpness,
    where baking them to one picture would lose detail finer than the picture. The limits put on a value part
    way through are not kept: only where the value is used.
    """
    from . import nodes
    from . import shader_tree_masks as masks
    members = graph['nodes']
    counter = [0]
    # Rows a Gradient on a Driver node needs before it: the driver's chain (shader_tree_masks.ipr_gradient), once each.
    prelude, preluded = [], set()

    def fresh():
        counter[0] += 1
        return '%s:%d' % (identity, counter[0])

    def number(key):
        """A node that is one number, whatever it is built from; None otherwise."""
        try:
            first = nodes.worked_out(graph, key, (0.0, 0.0), set())
            second = nodes.worked_out(graph, key, (.37, .81), set())
        except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, OverflowError):
            return None
        return first if first == second else None

    def source_of(node, key, default):
        wired = node.get('inputs', {}).get(key)
        if wired is not None:
            return wired, None
        value = node.get('parameters', {}).get(key, default)
        return None, ([float(value)] * 3 if isinstance(value, (int, float)) else [float(v) for v in value])

    def constant(node, key, default):
        wired, value = source_of(node, key, default)
        return number(wired) if wired is not None else value

    def leaf(key):
        """One image, perhaps one channel of it, scaled and shifted: (layer, gain, offset), or a constant: (None, value)."""
        node = members.get(key)
        if node is None:
            return None
        fixed = number(key)
        if fixed is not None:
            return (None, fixed)
        kind = node['type']
        if kind in ('image', 'ImageMap'):
            layer = graph_image(node, graph)
            return None if isinstance(layer, str) else (layer, 1.0, 0.0)
        if kind == 'modo_procedural':
            # A gradient on a Vertex Map or a Driver node: the driver's rows first (shader_tree_masks).
            held = masks.ipr_gradient(graph, node, graph_expression)
            if held is not None:
                for row in held[0]:
                    if row.get('identity') not in preluded:
                        preluded.add(row.get('identity'))
                        prelude.append(row)
                return (held[1], 1.0, 0.0)
            # A Shader Tree gradient moved into the graph (shader_tree_processing): the layer it was.
            from .shader_tree_processing import layer_of
            found = layer_of(node)
            if found is None:
                found = solid_layer(node)
            return None if found is None else (found[0], 1.0, 0.0)
        if kind in ('clamp', 'convert') and 'in' in node.get('inputs', {}):
            return leaf(node['inputs']['in'])
        if kind == 'swizzle' and 'in' in node.get('inputs', {}):
            inner = leaf(node['inputs']['in'])
            channels = str(node.get('parameters', {}).get('channels', 'rgb'))
            if inner is None or inner[0] is None or len(channels) != 1 or channels not in 'rgbxyz':
                return None
            if inner[0].get('image_channel'):
                return inner  # one channel of its image already: all three are alike
            return (dict(inner[0], image_channel=('red', 'green', 'blue')['rgbxyz'.index(channels) % 3]), inner[1], inner[2])
        if kind in ('multiply', 'add', 'subtract'):
            for varying, steady, flipped in (('in1', 'in2', False), ('in2', 'in1', True)):
                if varying not in node.get('inputs', {}):
                    continue
                amount = constant(node, steady, MATH_NEUTRAL[kind])
                inner = leaf(node['inputs'][varying])
                if amount is None or inner is None or inner[0] is None or len(set(amount)) != 1:
                    continue
                layer, gain, offset = inner
                if kind == 'multiply':
                    return (layer, gain * amount[0], offset * amount[0])
                if kind == 'add':
                    return (layer, gain, offset + amount[0])
                return (layer, -gain, amount[0] - offset) if flipped else (layer, gain, offset - amount[0])
            return None
        if kind in ('lerp', 'mix') and 'mix' in node.get('inputs', {}):
            # Between two numbers by an image: the image brought into their range (the graph's Mix as Lerp).
            low, high = constant(node, 'bg', 0.0), constant(node, 'fg', 1.0)
            inner = leaf(node['inputs']['mix'])
            if low is None or high is None or inner is None or inner[0] is None or len(set(low)) != 1 or len(set(high)) != 1:
                return None
            layer, gain, offset = inner
            return (layer, gain * (high[0] - low[0]), low[0] + offset * (high[0] - low[0]))
        if kind in masks.NODES:
            # A Vertex Map, a Modo Mask, a Falloff or a Driver as one row (shader_tree_masks).
            return masks.ipr_leaf(graph, node, leaf)
        held = masks.ipr_gradient(graph, node, graph_expression)
        if held is not None:
            for row in held[0]:
                if row.get('identity') not in preluded:
                    preluded.add(row.get('identity'))
                    prelude.append(row)
            return (held[1], 1.0, 0.0)
        return None

    def placed(found, blend='normal', opacity=1.0, as_effect=None):
        """A leaf as a layer dictionary."""
        if found[0] is None:
            layer = {'kind': 'constant', 'value': list(found[1])}
        else:
            layer, gain, offset = found
            layer = dict(layer)
            if (gain, offset) != (1.0, 0.0) and layer.get('kind') == 'gradient':
                # A gradient's own colours scaled and shifted.
                layer['gradient'] = dict(layer['gradient'], colors=[[c * gain + offset for c in colour] for colour in layer['gradient']['colors']])
            elif (gain, offset) != (1.0, 0.0):
                # The layer's contrast and brightness are a gain and an offset in other words.
                brightness = gain + 2 * offset
                if abs(brightness) < 1e-9:
                    return None
                layer['corrections'] = {'contrast': gain / brightness, 'brightness': brightness, 'gamma': 1}
        layer.update(effect=as_effect or effect, blend=blend, opacity=opacity, identity=fresh())
        return layer

    def terms(key, depth=0):
        """The parts of a sum, through any limits put on it part way."""
        node = members.get(key)
        if node is not None and depth < 50 and leaf(key) is None:
            if node['type'] == 'clamp' and 'in' in node.get('inputs', {}):
                return terms(node['inputs']['in'], depth + 1)
            if node['type'] == 'add' and {'in1', 'in2'} <= set(node.get('inputs', {})):
                return terms(node['inputs']['in1'], depth + 1) + terms(node['inputs']['in2'], depth + 1)
        return [key]

    def chain(key, depth=0):
        if depth > 50:
            return None
        found = leaf(key)
        if found is not None:
            layer = placed(found)
            return None if layer is None else [layer]
        node = members.get(key)
        if node is None:
            return None
        kind, inputs = node['type'], node.get('inputs', {})
        if kind in ('clamp', 'convert') and 'in' in inputs:
            return chain(inputs['in'], depth + 1)
        if kind == 'modo_driver' and 'value' in inputs:
            return chain(inputs['value'], depth + 1)
        rows = masks.ipr_rows(node)
        if rows:
            # An RGB vertex map: each of its channels a row, added.
            rows = [placed((row, 1.0, 0.0), blend) for row, blend in rows]
            return None if any(row is None for row in rows) else rows
        if kind == 'modo_texture':
            # A Modo Texture: the Shader Tree layer it is, over the layers beneath it (its Background), its Mask a
            # Layer Mask on it: as the Shader Tree's stack, which the compiler draws.
            from .modo_texture import as_layer
            layer = as_layer(node)
            if layer is None:
                return None
            below = chain(inputs['bg'], depth + 1) if 'bg' in inputs else [placed((None, constant(node, 'bg', 0.0) or [0.0] * 3))]
            if below is None or None in below:
                return None
            top = dict(layer, identity=fresh())
            if top.get('effect') not in ('normal', 'normalCoat', 'bump', 'coatBump', 'layerMask', 'groupMask'):
                top['effect'] = effect
            rows = below + [top]
            wired = inputs.get('mask')
            if wired is not None:
                held = members.get(wired) or {}
                fixed = number(wired)
                if fixed is not None:
                    top['opacity'] = float(top.get('opacity', 1)) * min(1.0, max(0.0, fixed[0]))
                elif held.get('type') == 'modo_texture' and as_layer(held) is not None and 'bg' not in (held.get('inputs') or {}):
                    cover = dict(as_layer(held), effect='layerMask', mask_target=top['identity'], identity=fresh())
                    rows = below + [cover, top]
                else:
                    return None
            return rows
        if kind == 'modo_blend':
            # A Modo Blend: the layer over what is beneath it by its blend mode, at its opacity, its mask a Layer Mask.
            from .layers import BLENDS
            mode = nodes.MODO_BLENDS[int(node.get('parameters', {}).get('blend', 0))].lower().replace(' ', '')
            share = constant(node, 'opacity', 1.0)
            over = leaf(inputs['fg']) if 'fg' in inputs else (None, constant(node, 'fg', 1.0) or [1.0, 1.0, 1.0])
            below = chain(inputs['bg'], depth + 1) if 'bg' in inputs else [placed((None, constant(node, 'bg', 0.0) or [0.0] * 3))]
            if mode not in BLENDS or share is None or len(set(share)) != 1 or over is None or below is None or None in below:
                return None
            top = placed(over, mode, min(1.0, max(0.0, share[0])))
            if top is None:
                return None
            wired = inputs.get('mask')
            if wired is not None and 'fg' in inputs:
                # A gradient laid on by its own alpha (shader_tree_processing): the one layer with its alpha, as it was.
                from .shader_tree_processing import alpha_of_node, layer_of
                if alpha_of_node(graph, inputs['fg'], wired):
                    whole = layer_of(members[inputs['fg']], with_alpha=True)
                    if whole is not None:
                        top = placed((whole[0], 1.0, 0.0), mode, min(1.0, max(0.0, share[0])))
                        return None if top is None else below + [top]
            if wired is None or number(wired) is not None:
                amount = number(wired)[0] if wired is not None else float(node.get('parameters', {}).get('mask', 1.0))
                top['opacity'] = top['opacity'] * min(1.0, max(0.0, amount))
                return below + [top]
            mask = leaf(wired)
            cover = placed(mask, as_effect='layerMask') if mask is not None and mask[0] is not None else None
            if cover is None:
                return None
            cover['mask_target'] = top['identity']
            return below + [cover, top]
        if kind in ('add', 'subtract', 'multiply') and {'in1', 'in2'} <= set(inputs):
            orders = [('in1', 'in2')] + ([('in2', 'in1')] if kind != 'subtract' else [])
            for under, over in orders:
                parts = terms(inputs[over]) if kind != 'multiply' else [inputs[over]]
                leaves = [leaf(part) for part in parts]
                if any(found is None for found in leaves):
                    continue
                below = chain(inputs[under], depth + 1)
                above = [placed(found, kind) for found in leaves]
                if below is None or any(layer is None for layer in above):
                    continue
                return below + above
            return None
        if kind in ('lerp', 'mix') and ('fg' in inputs or 'mix' in inputs):
            # The graph's Mix as Lerp; a foreground that is a colour of its own, a constant row over what is below.
            over = leaf(inputs['fg']) if 'fg' in inputs else (None, constant(node, 'fg', 1.0) or [1.0, 1.0, 1.0])
            if over is None:
                return None
            wired, amount = source_of(node, 'mix', .5)
            below = chain(inputs['bg'], depth + 1) if 'bg' in inputs else [placed((None, constant(node, 'bg', 0.0) or [0.0] * 3))]
            if below is None:
                return None
            if wired is None or number(wired) is not None:
                share = amount if wired is None else number(wired)
                top = placed(over, opacity=min(1.0, max(0.0, share[0])))
                return None if top is None else below + [top]
            # A moved gradient laid by its own alpha (and opacity): the layer with its alpha, as it was.
            from .shader_tree_processing import alpha_of_node
            alone, share = wired, [1.0]
            if members.get(wired, {}).get('type') == 'multiply':
                for first, second in (('in1', 'in2'), ('in2', 'in1')):
                    if first in members[wired].get('inputs', {}) and constant(members[wired], second, 1.0) is not None:
                        alone, share = members[wired]['inputs'][first], constant(members[wired], second, 1.0)
                        break
            if 'fg' in inputs and len(set(share)) == 1 and alpha_of_node(graph, inputs['fg'], alone):
                from .shader_tree_processing import layer_of
                top = placed((layer_of(members[inputs['fg']], with_alpha=True)[0], 1.0, 0.0), opacity=min(1.0, max(0.0, share[0])))
                return None if top is None else below + [top]
            mask = leaf(wired)
            top = placed(over)
            if mask is None or mask[0] is None or top is None:
                return None
            cover = placed(mask, as_effect='layerMask')
            if cover is None:
                return None
            # A mask comes before the layer it covers, and names it.
            cover['mask_target'] = top['identity']
            return below + [cover, top]
        return None

    found = chain(identity)
    return prelude + found if found and prelude else found


# What leaves a value alone, for the arithmetic nodes: the other input of an add is 0, of a multiply 1.
MATH_NEUTRAL = {'multiply': 1.0, 'add': 0.0, 'subtract': 0.0}


_AVERAGES = {}


def image_average(path, linearize=False, runtime=None):
    """An image's average colour [r, g, b] (oiiotool --printstats), linear where linearize (an sRGB image's own
    numbers); None where it cannot be read. Kept by the file's size and time."""
    import subprocess
    from pathlib import Path
    from . import native
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    key = (str(path), stat.st_size, stat.st_mtime_ns, linearize)
    if key in _AVERAGES:
        return _AVERAGES[key]
    found = None
    try:
        tool = native.tool('oiiotool.exe', runtime)
        made = subprocess.run([str(tool), str(path), '--printstats'], env=native.environment(tool.parent), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for line in made.stdout.splitlines():
            if 'Avg:' in line:
                # "Stats Avg: 0.4996 0.4996 0.4996 0.999 ... (float)": the numbers, the first three its colour. An
                # integer image gives its own steps, "130.35 120.27 129.65 (of 255)": made 0 to 1 by that range (an
                # 8-bit image averaged 130 before).
                values, text = [], line.split('Avg:', 1)[1]
                scale = 1.0
                if '(of ' in text:
                    text, _, rest = text.partition('(of ')
                    try:
                        scale = 1.0 / float(rest.split(')')[0])
                    except ValueError:
                        scale = 1.0
                for word in text.split():
                    try:
                        values.append(float(word) * scale)
                    except ValueError:
                        pass
                found = (values + values[-1:] * 3)[:3]
                break
    except (OSError, ValueError, subprocess.SubprocessError):
        found = None
    if found is not None and linearize:
        found = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in found]
    _AVERAGES[key] = found
    return found


def ramp_at(parameters, x):
    """A RampMap's value at x (its positions and colours, every key linear, as the Shader Tree's curves are written):
    [r, g, b], or None for a ramp that is not piecewise linear."""
    positions, colours = list(parameters.get('positions') or []), list(parameters.get('colors') or [])
    if not positions or len(positions) != len(colours) or any(int(k) != 1 for k in parameters.get('interpolations') or [1]):
        return None
    pairs = sorted(zip((float(p) for p in positions), (triple(c) for c in colours)), key=lambda pair: pair[0])
    if x <= pairs[0][0]:
        return list(pairs[0][1])
    for (a, ca), (b, cb) in zip(pairs, pairs[1:]):
        if x <= b:
            t = (x - a) / (b - a) if b > a else 1.0
            return [u + (v - u) * t for u, v in zip(ca, cb)]
    return list(pairs[-1][1])


def expression_average(graph, identity, runtime=None, depth=0):
    """The average of a small expression the baker refuses: the Shader Tree's curves after a converted material's layers
    (an input-driven RampMap over an image layer) and a Modo Blend of them (its strength curve dividing its specular,
    shader_tree_transfer). [r, g, b] or None. The ramp is read at its input's average, as the input varies little."""
    from . import nodes, modo_texture
    node = graph['nodes'].get(identity)
    if node is None or depth > 8:
        return None
    kind, values, inputs = node.get('type'), node.get('parameters') or {}, node.get('inputs') or {}

    def operand(key, default):
        if key in inputs:
            return expression_average(graph, inputs[key], runtime, depth + 1)
        value = values.get(key, default)
        return triple(value) if isinstance(value, (list, tuple)) else [float(value)] * 3

    if kind in ('image', modo_texture.KIND) and values.get('file') and not inputs:
        raw = kind == modo_texture.KIND and values.get('color_space') == 'raw'
        if kind == modo_texture.KIND and any(abs(float(values.get(k, d)) - d) > 1e-6 for k, d in
                                             (('brightness', 1.0), ('contrast', 1.0), ('opacity', 1.0), ('gamma', 1.0))):
            return None
        average = image_average(values['file'], linearize=not raw and bool(values.get('srgb', True)), runtime=runtime)
        return list(average) if average is not None else None
    if kind == 'RampMap' and int(values.get('ramp_type', 0)) == 8 and 'input' in inputs:
        x = expression_average(graph, inputs['input'], runtime, depth + 1)
        return ramp_at(values, sum(x) / 3.0) if x is not None else None
    if kind == 'modo_blend' and 'mask' in inputs and nodes.MODO_BLENDS[int(values.get('blend', 0))] == 'Normal':
        # A masked Shader Tree group's value over one the same (shader_tree_transfer writes one for every effect of the
        # group): the same wherever the mask is.
        bg, fg = operand('bg', [0.0] * 3), operand('fg', [1.0] * 3)
        if bg is not None and fg is not None and all(abs(a - b) <= 1e-6 for a, b in zip(bg, fg)):
            return bg
        return None
    if kind == 'modo_blend' and 'mask' not in inputs:
        mode = nodes.MODO_BLENDS[int(values.get('blend', 0))]
        bg, fg = operand('bg', [0.0] * 3), operand('fg', [1.0] * 3)
        share = operand('opacity', 1.0)
        if bg is None or fg is None or share is None:
            return None
        mixed = {'Normal': lambda a, b: b, 'Multiply': lambda a, b: a * b, 'Add': lambda a, b: a + b,
                 'Subtract': lambda a, b: a - b, 'Divide': lambda a, b: a / max(1e-6, b)}.get(mode)
        if mixed is None:
            return None
        return [a + (mixed(a, b) - a) * s for a, b, s in zip(bg, fg, share)]
    return None


def transferred_curves(source, maps=None):
    """A converted Shader Tree material's highlight curves (shader_tree_transfer): its graph's roughness an input-driven
    RampMap that is the material's shading model's roughness curve (shading_models.MEASURED), and its specular, where
    wired, a Modo Blend dividing the amount by a strength RampMap of the same input. The specular amount (the blend's
    beneath, or the material's own where it is not wired), or None for any other graph.
    An amount that is itself wired (a material in a masked Shader Tree group: the group's amount where its mask is, the
    material's elsewhere) is given, when maps is a list, as (its node, the curve's start) appended to maps, the amount
    returned then 1.0: the Compiler lays it on as each point's share of the lobe."""
    from . import nodes
    from .shading_models import MEASURED
    model = source.get('shading_model')
    if model not in MEASURED or source.get('raw_roughness') is None:
        return None
    try:
        graph = nodes.effective(source['node_graph'])
        root = graph['nodes'][graph['root']]
    except (KeyError, TypeError, ValueError):
        return None
    inputs = root.get('inputs') or {}
    ramp = graph['nodes'].get(inputs.get('roughness'))
    if not ramp or ramp.get('type') != 'RampMap' or int((ramp.get('parameters') or {}).get('ramp_type', 0)) != 8:
        return None
    for at, to, _ in MEASURED[model]:
        found = ramp_at(ramp.get('parameters') or {}, at)
        if found is None or abs(found[0] - to) > 1e-3:
            return None
    wired = inputs.get('specular')
    if wired is None:
        return float((root.get('parameters') or {}).get('specular', 1.0))
    blend = graph['nodes'].get(wired) or {}
    values, through = blend.get('parameters') or {}, blend.get('inputs') or {}
    strength = graph['nodes'].get(through.get('fg')) or {}
    if (blend.get('type') != 'modo_blend' or nodes.MODO_BLENDS[int(values.get('blend', 0))] != 'Divide'
            or ('bg' in through and maps is None) or 'mask' in through or strength.get('type') != 'RampMap'
            or (strength.get('inputs') or {}).get('input') != (ramp.get('inputs') or {}).get('input')):
        return None
    # The GPU's strength is 1 where the curve starts; the graph's divides by the curve's own start (0.99).
    start = ramp_at(strength.get('parameters') or {}, 0.0)
    if start is None or not start[0] > 0:
        return None
    if 'bg' in through:
        maps.append((through['bg'], start[0]))
        return 1.0
    return sum(triple(values.get('bg', [0.0, 0.0, 0.0]))) / 3.0 / start[0]


def specular_map_layers(source, identity, note, runtime=None):
    """The layers of a converted material's wired specular amount (transferred_curves' maps): what is wired there,
    baked as graph_layers bakes an input, as Specular Amount layers."""
    graph = source.get('node_graph') or {}
    root = (graph.get('nodes') or {}).get(graph.get('root')) or {}
    probe = dict(graph, nodes=dict(graph.get('nodes') or {}, _specular_amount={'type': root.get('type', 'DwaBaseMaterial'), 'parameters': {},
                                                                               'inputs': {'albedo': identity}}),
                 root='_specular_amount')
    return [dict(layer, effect='specAmt') for layer in graph_layers(dict(source, node_graph=probe), note, runtime)]


def graph_averages(source, note, runtime=None, skip=()):
    """The material's inputs wired in its graph that MoonLightIPR has no per-pixel channel for (a glitter's density, a
    fuzz's roughness, a toon's ramp...): each the average of what is wired to it, an image as it is or any other node
    baked as MoonRay draws it (graph_bake), as the value the material is read with. {input: value}; each named in the
    notices as shown at its average."""
    from . import nodes, graph_bake
    try:
        graph = nodes.expand_ocean(nodes.effective(source['node_graph']))
        root = graph['nodes'][graph['root']]
        spec = nodes.specs(root['type'])
    except (ValueError, KeyError, TypeError):
        return {}
    found = {}
    for key, identity in (root.get('inputs') or {}).items():
        attribute = spec.get(key) or {}
        kind = attribute.get('type')
        # The normal dial is drawn with the normal map's layers, a map wired to it as their mask (normal_dial).
        if key in GRAPH_INPUTS or key in skip or key in ('metallic_color', 'input_normal_dial') or kind not in ('Float', 'Rgb', 'Vec3f', 'Int'):
            continue
        node = graph['nodes'].get(identity)
        if node is None:
            continue
        average = None
        if node.get('type') == 'image' and (node.get('parameters') or {}).get('file'):
            values = node.get('parameters') or {}
            average = image_average(values['file'], linearize=bool(values.get('srgb', True)) and kind == 'Rgb', runtime=runtime)
        elif node.get('type') in ('RampMap', 'modo_blend') and expression_average(graph, identity, runtime) is not None:
            # A converted material's curves, which the baker refuses (input-driven ramps): worked out here. Its
            # specular came out 1 where the Shader Tree's form had 0.8 over the strength curve (materials soak).
            average = expression_average(graph, identity, runtime)
        elif runtime and graph_bake.reason(graph, identity) is None:
            try:
                average = image_average(graph_bake.bake(graph, identity, runtime, graph_bake.single_image(graph, identity)), runtime=runtime)
            except Exception:  # noqa: BLE001 - a bake that fails leaves the input at its own value
                average = None
        if average is None:
            continue
        found[key] = list(average) if kind in ('Rgb', 'Vec3f') else (sum(average) / 3.0 if kind == 'Float' else int(round(sum(average) / 3.0)))
        note('a map wired to %s, shown at its average' % key.replace('_', ' '))
    return found


def graph_layers(source, note, runtime=None, displacement=None, wanted='height', as_effect='displace'):
    """What is wired into a native material's graph, as texture layers over its own values: an
    image node as it is, and any other node that depends on the UVs alone as MoonRay bakes it.
    displacement, a displacement node's identity, reads that node instead: what is wired to its wanted input, as
    layers of as_effect (displacement_tree)."""
    from . import nodes
    try:
        graph = nodes.expand_ocean(nodes.effective(source['node_graph']))
        root = graph['nodes'][displacement if displacement else graph['root']]
    except (ValueError, KeyError, TypeError):
        return []
    switches = source.get('native_parameters') or {}
    layers = []
    # A metal colour's layers, with how much the surface is metal: laid on after the rest (metallic_tint).
    tints = []
    # Where the layers of the material's normal input begin and end in layers, for its normal dial (normal_dial, after).
    normal_span = [None, None]
    # A diffuse transmission amount's map, multiplying the back colour: laid on after the colour's own layers.
    amounts = []
    # The clear coat's own normal map, read as the surface's normal is, then laid on the coat's channel (after).
    coat_rows = []
    for key, identity in root.get('inputs', {}).items():
        if key == 'independent_clearcoat_normal' and identity == (root.get('inputs') or {}).get('input_normal'):
            continue    # the surface's own map: the coat takes it by its dial (graph_coat_bump)
        if normal_span[0] is not None and normal_span[1] is None:
            normal_span[1] = len(layers)
        if key == 'input_normal':
            normal_span[0] = len(layers)
        node = graph['nodes'].get(identity)
        # A Switch Normal Map: the input it chooses, as MoonRay takes it. One whose choice a map makes is baked whole, as
        # MoonRay draws it (graph_bake.bake_normal, below); it was taken at its own value up to the wiring audit, 2026-12-07.
        hops = 0
        while node is not None and node.get('type') == 'SwitchNormalMap' and hops < 16:
            if 'choice' in (node.get('inputs') or {}):
                break
            choice = max(0, int(float((node.get('parameters') or {}).get('choice', 0)))) % 64
            identity = (node.get('inputs') or {}).get('input%d' % choice)
            node = graph['nodes'].get(identity) if identity else None
            hops += 1
        if node is None:
            continue
        if node.get('type') == 'RampMap' and int((node.get('parameters') or {}).get('ramp_type', 0)) == 8 and 'input' in node.get('inputs', {}) \
                and key in ('roughness', 'independent_transmission_roughness', 'anisotropy'):
            # A Modo material's curve after its layers (shader_tree_transfer copies the kit's): its layers, drawn
            # with the roughness as it comes, which the curve moves little.
            identity = node['inputs']['input']
            node = graph['nodes'].get(identity)
            if node is None:
                continue
        if displacement and key != wanted:
            continue
        effect = as_effect if displacement else GRAPH_INPUTS.get(key)
        metal = None
        if effect is None:
            from . import graph_bake
            # A metal is tinted by its base colour here; a metal colour that is the base colour, or what it is
            # made from, is therefore already shown.
            shared = key == 'metallic_color' and 'albedo' in root.get('inputs', {}) and identity in graph_bake.feeding(graph, root['inputs']['albedo'])
            if shared:
                continue
            if key == 'metallic_color':
                # A map on the metal's colour: laid on the one colour over the albedo, as much as the surface is metal
                # (metallic_tint). It was left out, and a metal showed its plain colour over the texture.
                metal = metallic_weight(root, switches)
                if metal[0] is not None and metal[0] <= 0:
                    continue        # no metal: its colour shows nowhere, in MoonRay too
                effect = 'diffCol'
            else:
                # A number or colour input with no channel here is shown at its average (graph_averages), which says so.
                if (nodes.specs(root['type']).get(key) or {}).get('type') not in ('Float', 'Rgb', 'Vec3f', 'Int'):
                    note('a map wired to %s' % key.replace('_', ' '))
                continue
        if key in GRAPH_SWITCHES and root.get('type') != 'UsdPreviewSurface' and not switches.get(GRAPH_SWITCHES[key], False):
            continue
        # The layers of this input go here; a metal colour's are laid on after the rest (metallic_tint).
        out = layers
        if metal is not None:
            out = []
            tints.append((out, metal))
        if key == 'diffuse_transmission':
            out = amounts
        if key == 'independent_clearcoat_normal':
            out = coat_rows
            if node.get('type') == 'bump':
                note("a Bump node wired to the clear coat's own normal")
                continue
        amplitude = None
        if effect == 'normal' and node['type'] == 'bump' and 'normal' in node.get('inputs', {}):
            # A normal map beneath the bump (Modo Texture Normal layers, shader_tree_transfer): its layers too.
            beneath = graph_expression(graph, node['inputs']['normal'], 'normal')
            if beneath:
                layers += beneath
            else:
                note('a normal map beneath a Bump node that is not Shader Tree layers')
            if 'height' not in node.get('inputs', {}):
                continue
        if effect == 'normal' and node['type'] == 'bump':
            # A bump node: its height is a Shader Tree Bump layer, at the node's amplitude (the material's
            # bump_strength, which Compiler takes from the layer). Flat with its MoonRay Source Override off.
            from .native import bump_node
            if not bump_node():
                continue
            amplitude = float((node.get('parameters') or {}).get('amplitude', .005))
            identity = node.get('inputs', {}).get('height')
            node = graph['nodes'].get(identity)
            effect = 'bump'
            if node is None or not math.isfinite(amplitude):
                continue
        normal_source = None
        if effect == 'normal' and node['type'] == 'normalmap':
            # The normal map node stands between the material and its image.
            normal_source = node.get('inputs', {}).get('in')
            node = graph['nodes'].get(normal_source)
            if node is None:
                continue
        if node.get('type') == 'WireframeMap':
            # MoonRay's Wireframe map as the kit's Wireframe layer: its line colour along the polygons' edges, its fill
            # between. A width in pixels (raster, MoonRay's default) is drawn at half a centimetre a pixel.
            values = node.get('parameters') or {}
            width = float(values.get('line_width', 1.0))
            if values.get('raster', True):
                note("a Wireframe map's line width in pixels, drawn at a fixed width")
                width *= 0.005
            layer = {'kind': 'wireframe', 'wireframe': {'color1': list(values.get('line_color', [0.0, 0.0, 0.0])),
                                                        'color2': list(values.get('fill_color', [1.0, 1.0, 1.0])),
                                                        'alpha1': 1.0, 'alpha2': 1.0, 'width': 0.75 * max(0.0, width), 'soft': 0.0}}
        else:
            layer = attribute_layer(node) or graph_image(node, graph, decoded=key == 'normal' and root.get('type') == 'UsdPreviewSurface')
        if isinstance(layer, str):
            # Arithmetic between images is shown as layers, at the images' own sharpness.
            stack = graph_expression(graph, identity if effect != 'normal' else root.get('inputs', {}).get(key) and next(
                (k for k, v in graph['nodes'].items() if v is node), identity), effect)
            if stack and key == 'diffuse_transmission':
                # Layers of arithmetic would set the colour, not multiply it: baked to one picture instead (below).
                stack = None
            if stack:
                if effect == 'dissolve':
                    # Presence shown as Dissolve, one less it: the top row's own Invert turned over, not replaced.
                    stack[-1]['invert'] = not stack[-1].get('invert')
                if amplitude is not None:
                    for held in stack:
                        held['bump_amplitude'] = amplitude
                out += stack
                continue
            # Not an image: have MoonRay make one of it.
            from . import graph_bake
            fed = (node.get('inputs') or {}).get('input') if node.get('type') == 'RgbToNormalMap' else None
            if effect == 'normal' and node.get('type') == 'RgbToNormalMap' and (graph['nodes'].get(fed) or {}).get('type') != 'TransformNormalMap':
                # MoonRay's RgbToNormalMap fed a colour: the colour as it is, a direction in render space, which MoonRay
                # normalizes into the shading normal. Drawn as the material's normal channel holding that direction
                # (world_normal: MATERIAL_WORLD_NORMAL, scene form 'i'); before it, left out (GPU rank 5, 2026-12-07).
                if fed is None:
                    colour = (node.get('parameters') or {}).get('input', [1.0, 1.0, 1.0])
                    colour = _vector(colour) if not isinstance(colour, (list, tuple)) else [float(v) for v in colour[:3]]
                    out.append({'kind': 'constant', 'value': colour, 'effect': effect, 'blend': 'normal', 'opacity': 1.0,
                                'identity': identity, 'world_normal': True})
                    continue
                picture = graph_image(graph['nodes'][fed], graph) if fed in graph['nodes'] else 'nothing'
                if isinstance(picture, str):
                    note('%s fed to an RgbToNormalMap' % picture)
                    continue
                out.append(dict(picture, srgb=False, color_space='linear', effect=effect, blend='normal', opacity=1.0, identity=identity,
                                world_normal=True))
                continue
            if effect == 'normal' and normal_source is None and node.get('type') != 'normalmap' and nodes.category(node.get('type', '')) == 'normal':
                # One of MoonRay's normal map nodes (RgbToNormalMap through TransformNormalMap, CombineNormalMap,
                # ImageNormalMap, RandomNormalMap): baked by MoonRay as the tangent-space normal map image it comes to
                # (graph_bake.bake_normal), and read as one. They were left out, said (the user, 2026-12-07).
                plain = plain_image_normal(node)
                if plain is not None:
                    # An ImageNormalMap read as it is (0 to 1, by the surface's UVs, not moved): its image itself, at
                    # its own size (realtime fits it as any texture; a Render takes it whole), not a bake of it.
                    if not Path(plain['path']).is_file():
                        note('the normal map image %s is not found' % plain['path'])
                        continue
                    out.append(dict(plain, effect=effect, blend='normal', opacity=1.0, identity=identity))
                    continue
                why = graph_bake.normal_reason(graph, identity)
                if why is None and not runtime:
                    why = '%s nodes' % node['type']
                if why is not None:
                    note('%s wired to %s' % (why, key.replace('_', ' ')))
                    continue
                try:
                    baked = graph_bake.bake_normal(graph, identity, runtime)
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                    note('a normal map that could not be baked (%s)' % exc)
                    continue
                layer = {'kind': 'imageMap', 'path': str(baked), 'srgb': False, 'color_space': 'linear', 'tile_u': 'repeat',
                         'tile_v': 'repeat', 'effect': effect, 'blend': 'normal', 'opacity': 1.0, 'identity': identity}
                out.append(layer)
                continue
            target = graph['nodes'].get(identity) if effect != 'normal' else node
            if effect == 'normal' and normal_source and graph_bake.reason(graph, normal_source) is None:
                # What a Normal Map node reads, not an image (a checker, a ramp): baked, as MoonRay draws it, and read as
                # the normal map's image.
                identity, why = normal_source, None
            else:
                why = 'a normal map that is not an image' if effect == 'normal' else graph_bake.reason(graph, identity)
            if why is None and not runtime:
                why = '%s nodes' % target['type']
            if why is not None:
                note('%s wired to %s' % (why, key.replace('_', ' ')))
                continue
            tile = graph_bake.single_image(graph, identity)
            # A map laid out in the object's space (a noise, mostly): baked over the box the material's meshes fill
            # (moonlightipr_scene.solid_regions), and read by where each point is in its object.
            region = source.get('_object_region') if graph_bake.solid(graph, identity) else None
            try:
                # Of a UDIM set: each tile baked over its own UVs and laid on as a set (graph_bake.bake_udim).
                if tile is not None and region is None and graph_bake.udim_tiles(graph, tile):
                    baked = graph_bake.bake_udim(graph, identity, runtime, tile)
                else:
                    baked = graph_bake.bake(graph, identity, runtime, tile, region=region)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                note('a node wired to %s that could not be baked (%s)' % (key.replace('_', ' '), exc))
                continue
            # The bake is linear and covers one unit of UV, repeating beyond it.
            layer = {'kind': 'imageMap', 'path': str(baked), 'srgb': False, 'color_space': 'linear', 'tile_u': 'repeat', 'tile_v': 'repeat'}
            if tile is not None:
                # One repeat of a colour-corrected image, laid on as the image is: its UV map, its repeats and its
                # edges, and as sharp as it (it was baked at 512 pixels over the whole of the UVs).
                image = graph_image(graph['nodes'][tile], graph)
                if not isinstance(image, str):
                    layer.update(coordinate_key=image.get('coordinate_key'), tile_u=image['tile_u'], tile_v=image['tile_v'])
            spatial = graph_bake.plan(graph, identity)[1]
            if spatial is not None:
                # Laid out in space: the plugin has projected that space onto the meshes under this name.
                placed = graph['nodes'][spatial]
                layer['coordinate_key'] = nodes.space_descriptor(placed)['coordinate_key']
                held = placed['type'] == 'GradientMap' or int(placed.get('parameters', {}).get('wrap_type', 0)) == 1
                layer['tile_u'] = layer['tile_v'] = 'edge' if held else 'repeat'
            if region is not None:
                layer.update(object_projection=graph_bake.solid_frame(region)[3], tile_u='edge', tile_v='edge')
        layer.update(effect=effect, blend='multiply' if key == 'diffuse_transmission' else 'normal', opacity=1.0, identity=identity)
        if effect == '_backCol' and key != 'diffuse_transmission':
            # The diffuse transmission amount times the colour, as MoonRay takes them (the material's own back).
            amount = (root.get('parameters') or {}).get('diffuse_transmission', switches.get('diffuse_transmission', 1.0))
            try:
                amount = min(1.0, max(0.0, float(amount)))
            except (TypeError, ValueError):
                amount = 1.0
            layer['corrections'] = dict(layer.get('corrections') or {}, brightness=float((layer.get('corrections') or {}).get('brightness', 1.0)) * amount)
        if effect == 'dissolve':
            # Presence shown as Dissolve, one less it: the image node's own Invert (graph_image) turned over, not
            # replaced. Set outright, an image node on presence with Invert on looked the same in MoonLightIPR as with
            # it off: pressing Invert sent the scene again and the picture stayed as it was, where MoonRay and XPU2
            # (nodes.py: one less the image, then the presence) turned it over (the user, 2026-12-21, a library scene's
            # thermometer icon: its albedo and its presence from one picture, "it's when i apply the invert option
            # where moonlight has trouble updating").
            layer['invert'] = not layer.get('invert')
        if amplitude is not None:
            layer['bump_amplitude'] = amplitude
        out.append(layer)
    if normal_span[0] is not None:
        start, end = normal_span[0], normal_span[1] if normal_span[1] is not None else len(layers)
        layers[start:end] = normal_dial(graph, root, switches, layers[start:end], runtime, note)
    for out, metal in tints:
        layers += metallic_tint(graph, root, switches, out, metal, note)
    if coat_rows:
        # The clear coat's own normal (GPU, 2026-12-07; before, the coat was drawn smooth): on its channel, as far as its
        # Clearcoat Normal Dial says, a number or a map (normal_dial, as the surface's own normal dial).
        coat = []
        for row in coat_rows:
            if row.get('world_normal'):
                note("an RgbToNormalMap fed a colour wired to the clear coat's own normal")
                continue
            coat.append(dict(row, effect='normalCoat'))
        layers += normal_dial(graph, root, switches, coat, runtime, note, key='clearcoat_normal_dial', effects=('normalCoat',))
    return layers + amounts


# MoonRay's luminance (shading's computeLuminance), which its saturation keeps.
LUMINANCE = (0.212671, 0.715160, 0.072169)


def picture_ops(corrections):
    """oiiotool steps that apply MoonRay's colour correction of a light's picture (pbr ImageColorCorrect: saturation,
    Nuke's contrast about 18%, gamma, gain and offset, temperature as TMI, then nothing below 0), from {gamma, contrast,
    saturation, gain, offset, temperature}; [] where every one is at its default. A value below 0 before a power is taken
    as 0 there (MoonRay scales it linearly instead), which the clamp at the end mostly hides."""
    def triple(key, default):
        value = (corrections or {}).get(key, default)
        try:
            value = [float(v) for v in value][:3] if isinstance(value, (list, tuple)) else [float(value)] * 3
        except (TypeError, ValueError):
            return list(default)
        return value if len(value) == 3 and all(math.isfinite(v) for v in value) else list(default)
    ones, zeros = [1.0, 1.0, 1.0], [0.0, 0.0, 0.0]
    gamma, contrast, saturation = triple('gamma', ones), triple('contrast', ones), triple('saturation', ones)
    gain, offset, temperature = triple('gain', ones), triple('offset', zeros), triple('temperature', zeros)
    text = lambda values: ','.join('%.9g' % v for v in values)
    ops = []
    if saturation != ones:
        # out_c = y + (in_c - y) * s_c, y the luminance: one colour matrix (rows by output channel, as --ccmatrix takes
        # them transposed: column-major).
        rows = [[(1.0 - s) * w + (s if i == j else 0.0) for j, w in enumerate(LUMINANCE)] for i, s in enumerate(saturation)]
        ops += ['--ccmatrix', text([rows[j][i] for i in range(3) for j in range(3)])]
    if contrast != ones:
        # Nuke's contrast about 18%: (x / 0.18)^c * 0.18 = x^c * 0.18^(1 - c).
        ops += ['--clamp:min=0', '--powc', text(contrast), '--mulc', text([0.18 ** (1.0 - c) for c in contrast])]
    if gamma != ones:
        ops += ['--clamp:min=0', '--powc', text([1.0 / max(1e-6, g) for g in gamma])]
    if gain != ones or offset != zeros:
        ops += ['--mulc', text(gain), '--addc', text(offset)]
    if temperature != zeros:
        t, m, i = temperature
        scale = 2.0 ** i
        red = (6.0 * scale + 2.0 * m - 3.0 * t) / 6.0
        green = (3.0 * scale - 2.0 * m) / 3.0
        ops += ['--mulc', text([red, green, red + t])]
    if ops:
        ops += ['--clamp:min=0']
    return ops


def plain_image_normal(node):
    """An ImageNormalMap as a normal map image layer, where it is used as one is (its normals 0 to 1, read by the
    surface's UVs, not offset, scaled or turned), else None (graph_bake.bake_normal draws it then)."""
    if node.get('type') != 'ImageNormalMap' or (node.get('inputs') or {}):
        return None
    values = node.get('parameters') or {}
    path = values.get('tangent_space_normal_texture') or ''

    def pair(key, default):
        try:
            return [float(v) for v in values.get(key, default)][:2]
        except (TypeError, ValueError):
            return None
    if (not path or int(values.get('normal_encoding', 0) or 0) != 0 or int(values.get('texture_coordinates', 0) or 0) != 0
            or pair('offset', (0.0, 0.0)) != [0.0, 0.0] or pair('scale', (1.0, 1.0)) != [1.0, 1.0]
            or abs(float(values.get('rotation_angle', 0.0) or 0.0)) > 1e-9):
        return None
    wrap = 'repeat' if values.get('wrap_around', True) not in (False, 'false', 0) else 'edge'
    return {'kind': 'imageMap', 'path': str(path), 'srgb': False, 'color_space': 'linear', 'tile_u': wrap, 'tile_v': wrap}


def graph_coat_bump(source, note=None):
    """How much of the bump and normal maps' tilt the clear coat takes (0 a smooth coat, 1 all of it). A Modo material's
    Clearcoat Bump Strength (1 by default, as in Modo). A MoonShine material as MoonRay draws it (DwaBase's
    resolveOuterSpecularParams): the coat reflects about the surface's own normal, not its normal map, unless Use
    Independent Clearcoat Normal gives it one; MoonLightIPR has no normal of the coat's own, so that one is drawn where it
    is the material's own normal map (at the clearcoat normal dial), else the coat is smooth, with a notice. Up to
    2026-12-07 a MoonShine material's coat took the whole of its normal map (the user: "adding a normal map in MoonLight
    it's also affecting the clear coat")."""
    graph = source.get('node_graph')
    if not isinstance(graph, dict) or not graph.get('nodes'):
        return min(1.0, max(0.0, float(source.get('clearcoat_bump', 1.0))))
    from . import nodes
    try:
        graph = nodes.effective(graph)
        root = graph['nodes'][graph['root']]
    except (KeyError, TypeError, ValueError):
        return 0.0
    values, inputs = root.get('parameters') or {}, root.get('inputs') or {}
    independent = values.get('use_independent_clearcoat_normal', False)
    if isinstance(independent, str):
        independent = independent.strip().lower() in ('1', 'true')
    if not independent:
        return 0.0
    own = inputs.get('independent_clearcoat_normal')
    if own is None:
        return 0.0
    if own == inputs.get('input_normal'):
        try:
            return min(1.0, max(0.0, float(values.get('clearcoat_normal_dial', 1.0))))
        except (TypeError, ValueError):
            return 1.0
    # A normal map of its own: drawn on the coat's own channel (graph_layers' coat rows), not by a share of the surface's.
    return 0.0


def normal_dial(graph, root, switches, made, runtime, note, key='input_normal_dial', effects=('normal', 'bump')):
    """The layers of a material's normal input (made: an image's, arithmetic between images', a bump's and the Modo
    Texture normal map beneath it) under the material's normal dial: how far the mapped normal bends the surface, 0 none,
    1 all of it, as MoonRay blends the shading normal towards the map's by it. A number scales each normal and bump
    layer's opacity; a map wired to it (an image, or a map baked to one, as other maps are) masks each of them, a
    layerMask over it as a metal colour's is (metallic_tint). Up to 2026-12-07 a dial was followed only on an image's
    single layer and only as a number: the graph editor marked it not drawn by MoonLightIPR (the wiring audit wires a
    checker to it). key and effects: another dial and the layers it governs (the clear coat's Clearcoat Normal Dial over
    its own normal map's normalCoat layers)."""
    targets = [layer for layer in made if layer.get('effect') in effects]
    if not targets:
        return made
    words = key.replace('_', ' ').replace('input ', '')
    wired = (root.get('inputs') or {}).get(key)
    if wired is None:
        dial = (root.get('parameters') or {}).get(key, switches.get(key, 1.0))
        try:
            dial = min(1.0, max(0.0, float(dial)))
        except (TypeError, ValueError):
            return made
        for layer in targets:
            layer['opacity'] = float(layer.get('opacity', 1.0)) * dial
        return made
    node = graph['nodes'].get(wired)
    mask = graph_image(node, graph) if node is not None else 'nothing'
    if isinstance(mask, str):
        from . import graph_bake
        why = graph_bake.reason(graph, wired) if node is not None else 'nothing'
        if why is None and not runtime:
            why = '%s nodes' % node['type']
        if why is None and (graph_bake.solid(graph, wired) or graph_bake.plan(graph, wired)[1] is not None):
            why = 'a map laid out in space'
        if why is not None:
            note('%s wired to the %s, drawn at full strength' % (why, words))
            return made
        try:
            baked = graph_bake.bake(graph, wired, runtime, graph_bake.single_image(graph, wired))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            note('a map wired to the %s that could not be baked (%s), drawn at full strength' % (words, exc))
            return made
        mask = {'kind': 'imageMap', 'path': str(baked), 'srgb': False, 'color_space': 'linear', 'tile_u': 'repeat', 'tile_v': 'repeat'}
    result = []
    for index, layer in enumerate(made):
        if layer in targets:
            identity = layer.get('identity') or 'normal:%d' % index
            layer['identity'] = identity
            result.append(dict(mask, effect='layerMask', blend='normal', opacity=1.0, identity='%s:%s' % (identity, key),
                               mask_target=identity))
        result.append(layer)
    return result


# The Dwa materials with no metal of their own, whose metal colour shows nowhere.
NOT_METAL = ('DwaSolidDielectricMaterial', 'DwaRefractiveMaterial', 'DwaVelvetMaterial_v2', 'DwaEmissiveMaterial')


def _surface_value(root, switches, key, missing):
    """A material's own value for one of its attributes, as native_surface reads it: the one set, else MoonRay's
    default."""
    from . import node_defaults, shader_library
    parameters = node_defaults.started(root['type'], switches)
    if key in parameters:
        return parameters[key]
    try:
        return node_defaults.value(shader_library.catalog()[root['type']]['attributes'][key])
    except (KeyError, ValueError):
        return missing


def metallic_weight(root, switches):
    """How much a material is metal: (its metallic, None), or (None, the node wired to its metallic)."""
    kind = root['type']
    if kind == 'DwaMetalMaterial':
        return 1.0, None
    if kind in NOT_METAL:
        return 0.0, None
    wired = root.get('inputs', {}).get('metallic')
    if wired is not None:
        return None, wired
    return min(1.0, max(0.0, float(_surface_value(root, switches, 'metallic', 0.0)))), None


def metallic_tint(graph, root, switches, made, metal, note):
    """The layers of a map on a material's metallic colour, laid on its one colour (the uber-shader's, for the diffuse
    lobe and the metal's reflection) as the constant case is (native_surface): albedo + (metallic colour - albedo) *
    metallic. Over the albedo (its map, else its value: the material's colour starts from the lerp of the constants),
    at the metallic as opacity, or masked by the metallic's image where one is wired."""
    weight, wired = metal
    if not made:
        return []
    rows = []
    whole = weight is not None and weight >= 1.0
    if not whole and 'albedo' not in root.get('inputs', {}):
        # The colour beneath is the albedo alone, not the constants' lerp, which has the metal colour in it already.
        white, black = [1.0, 1.0, 1.0], [0.0, 0.0, 0.0]
        albedo = _surface_value(root, switches, 'albedo', white) if _surface_value(root, switches, 'show_diffuse', True) else black
        rows.append({'kind': 'constant', 'value': [float(v) for v in albedo], 'effect': 'diffCol', 'blend': 'normal', 'opacity': 1.0,
                     'identity': 'metallic_color:albedo'})
    if whole:
        return rows + made
    if len(made) > 1:
        note('a metallic color made of several maps, on a surface not wholly metal')
        return []
    layer = dict(made[0], identity=str(made[0].get('identity')) + ':metallic_color')
    if wired is None:
        layer['opacity'] = float(layer.get('opacity', 1.0)) * weight
        return rows + [layer]
    node = graph['nodes'].get(wired)
    mask = graph_image(node, graph) if node is not None else 'nothing'
    if isinstance(mask, str):
        note('a metallic color map under a metallic map that is not an image')
        return []
    mask = dict(mask, effect='layerMask', blend='normal', opacity=1.0, identity=str(wired) + ':metallic_mask', mask_target=layer['identity'])
    return rows + [mask, layer]


def colour_map_rows(layers):
    """A Vertex Map Texture with Color on (gradient input '@vmapcolor') as three rows, one a colour channel read as a
    weight (moonlightipr_scene.with_weights reads name@rgb0..2 from the RGB map), added, as an RGB Vertex Map node is
    (shader_tree_masks.ipr_rows); the rest as they are."""
    from .shader_tree_masks import RGB_SUFFIX
    out = []
    for layer in layers:
        data = layer.get('gradient') if layer.get('kind') == 'gradient' else None
        if not isinstance(data, dict) or data.get('input') != '@vmapcolor':
            out.append(layer)
            continue
        tint = data.get('tint') or [1.0, 1.0, 1.0]
        for index in range(3):
            top = [0.0, 0.0, 0.0]
            top[index] = float(tint[index])
            row = dict(layer, gradient={'input': '@vmap', 'vmap': data.get('vmap', '') + RGB_SUFFIX + str(index),
                                        'label': data.get('label', ''), 'positions': [0.0, 1.0], 'colors': [[0.0] * 3, top]})
            if index:
                row['blend'] = 'add'
            out.append(row)
    return out

class Compiler:
    """Collects the materials of one scene; textures and coordinate slots are shared between them."""

    def __init__(self, runtime=None, side=MAX_TEXTURE_SIDE, sides=None):
        self.runtime = runtime
        # The largest side an image is given at; 0 for each at its full size (a Render's).
        self.side = side
        # Each image's own, where the Texture Manager sets one (moonlightipr_textures.chooser: a path -> its side).
        self.sides = sides
        if side:
            # Which texture each of the session's demand slots is (On demand), for this scene.
            from .moonlightipr_textures import slots_reset
            slots_reset()
        self.textures = {}      # record -> index, in first-use order
        self.slots = {}         # coordinate key -> scene-wide slot
        self.grids = {}         # a fog's grid of densities, as its record -> its index
        self.layers = []
        self.tiles = []         # runs of a count and that many texture indices, one per UDIM tile
        self.tile_runs = {}     # what a run was made from -> where it starts
        self.missing = {}       # what was left out -> the materials it was left out of

    def note(self, what, name):
        self.missing.setdefault(what, [])
        if name not in self.missing[what]:
            self.missing[what].append(name)

    def warnings(self):
        return ['MoonLightIPR leaves out %s (%s).' % (what, ', '.join(names[:6]) + (' ...' if len(names) > 6 else ''))
                for what, names in sorted(self.missing.items())]

    def slot(self, key):
        if key not in self.slots:
            if len(self.slots) >= UV_SLOTS:
                return None
            self.slots[key] = len(self.slots)
        return self.slots[key]

    def grid(self, target):
        """A grid of densities the session is to load; return its index."""
        path = str(target).encode('utf-8')
        record = hashlib.blake2b(b'grid' + path, digest_size=8).digest() + struct.pack('<I', len(path)) + path
        return self.grids.setdefault(record, len(self.grids))

    def record(self, target, flags):
        from .textures import register
        path = register(target).encode('utf-8')     # (known to who collects a scene's files: the packer, read_ahead)
        record = hashlib.blake2b(path + struct.pack('<I', flags), digest_size=8).digest() + struct.pack('<2I', flags, len(path)) + path
        index = self.textures.setdefault(record, len(self.textures))
        if self.side:
            from .moonlightipr_textures import note_slot
            note_slot(None, count=len(self.textures))
        return index

    def alpha_beside(self, path):
        """Whether an image has an alpha that has to come beside it (ALONE): a float image's."""
        from . import textures
        from .environment_layers import has_alpha
        first = next(iter(textures.source_tiles(path).values()), None)
        return first is not None and first.suffix.lower() in HDR_SUFFIXES and has_alpha(first)

    def texture(self, layer, source=None, wrap=None, alpha=''):
        """Convert an image once to a file the session reads directly; return its index. alpha: FILLED, PLAIN or ALONE; ''
        for a caller that reads its colours alone, whatever its alpha."""
        source = Path(source or layer['path'])
        stat = source.stat()
        # Colour corrections made as it is converted (picture_ops: a light's picture as MoonRay corrects it), kept in
        # floats so that a gain over 1 is not cut off.
        ops = list(layer.get('picture_ops') or [])
        hdr = (source.suffix.lower() in HDR_SUFFIXES or bool(ops)) and alpha != ALONE
        # A normal or bump map takes the Texture Manager's default for those (moonlightipr_textures.RELIEF_EFFECTS).
        from .moonlightipr_textures import RELIEF_EFFECTS
        relief = layer.get('effect') in RELIEF_EFFECTS
        side = self.side_for(source, relief)
        space, ocio = color_space(source, layer.get('color_space', ''), layer.get('srgb')) if alpha != ALONE else ('raw', None)
        if alpha != ALONE:
            from .textures import has_alpha
            alpha = alpha if alpha and not hdr and not ocio and has_alpha(source) else ''
        # A Render's full-size images are named anew ('full-rows'): those made before pfm_files had their bands out of
        # order wherever they were larger than one block of oiiotool's rows. Realtime's, made smaller, were right.
        resolved = str(source.resolve())
        def named(alpha='', at=side):
            held = (resolved, stat.st_size, stat.st_mtime_ns, at or 'full-rows', 'moonlightipr-v4', ocio and (space, ocio))
            digest = hashlib.sha256(repr(held + ((tuple(ops),) if ops else ()) + ((alpha,) if alpha else ())).encode()).hexdigest()
            return cache_folder() / (digest + ('.pfm' if hdr else '.tga'))
        target = named(alpha)
        # An OCIO conversion leaves ordinary images sRGB encoded, so eight bits hold them well.
        decoded = bool((space == 'sRGB' or ocio) and not hdr)
        if not ocio and not ops and self.plain_pfm(source, side):
            # Already what the session reads (an Ocean tile, a new one each frame): no conversion, which ran oiiotool
            # twice for each image of each frame of a playblast.
            target = source
        elif not self.there(target):
            from . import conversions
            made, wanted = target, side
            make = ((lambda: self.convert_space(source, made, hdr, space, ocio, wanted)) if ocio
                    else (lambda: self.convert_clear(source, named(), made, wanted, alpha)) if alpha
                    else (lambda: self.convert(source, made, hdr, side=wanted, ops=ops)))
            smaller, at = self.smaller(lambda at: named(alpha, at), side)
            # (Decoded from sRGB and as it is, where the picture is a colour here and a height there: the card needs it made ready in both ways.)
            if smaller is not None and conversions.BESIDE.take((str(target), decoded), lambda: (self.once(made, make), self.ready_for_the_card(made, decoded))):
                # The preview goes on with the version there is; once the finer one is made the scene is packed again (moonlightipr_session._finer).
                target, side = smaller, at
            elif not target.is_file() or not target.stat().st_size:
                # Alongside the scene's other textures, while the scene is packed (moonlightipr_scene.pack).
                conversions.run(str(target), make)
        if self.side:
            from .moonlightipr_textures import note_used
            note_used(source, side, relief)
        tile_u = layer.get('tile_u', 'repeat' if layer.get('repeat', True) else 'edge')
        tile_v = layer.get('tile_v', tile_u)
        if wrap:
            tile_u = tile_v = wrap
        if tile_u not in WRAP or tile_v not in WRAP:
            raise ValueError('Unsupported texture repeat mode')
        index = self.record(target, (TEXTURE_FLOAT if hdr else 0) | (TEXTURE_SRGB if decoded else 0)
                            | WRAP[tile_u] << TEXTURE_WRAP_U_SHIFT | WRAP[tile_v] << TEXTURE_WRAP_V_SHIFT)
        if self.side:
            from .moonlightipr_textures import note_slot
            note_slot(index, source)
        return index

    def there(self, target):
        """Whether an image is made, and not still being made ready beside the preview (conversions.BESIDE)."""
        from .conversions import BESIDE
        return target.is_file() and bool(target.stat().st_size) and not (self.side and BESIDE.doing(str(target)))

    @staticmethod
    def once(target, make):
        """An image made for whichever asks for it first, its other use waiting."""
        from .conversions import BESIDE
        with BESIDE.alone(str(target)):
            if not target.is_file() or not target.stat().st_size:
                make()

    def smaller(self, named, side):
        """(the largest version made already of an image that is wanted at this side, its side), smaller ones no smaller than realtime gives an
        image anyway; (None, None) where there is none, and in a Render. named: a side -> its file."""
        for at in sorted((self.side << step for step in range(5)), reverse=True) if self.side else ():
            if side and at >= side:
                continue
            found = named(at)
            if found.is_file() and found.stat().st_size:
                return found, at
        return None, None

    def ready_for_the_card(self, target, srgb):
        """An image that is made, compressed for the card as well, by MoonLightIPR's own program in a process of its own; left to the preview
        where that program cannot."""
        try:
            from .moonlightipr_session import prepare_image
            prepare_image(self.runtime, target, srgb)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    def side_for(self, source, relief=False):
        """The longer side this image is given at (0: its full size): the Texture Manager's choice for it (by its
        section's default where it has none of its own: relief, a normal or bump map), else self.side."""
        if self.sides is not None and self.side:
            try:
                try:
                    return int(self.sides(source, relief))
                except TypeError:  # a chooser of the path alone
                    return int(self.sides(source))
            except Exception:
                return self.side
        return self.side

    def plain_pfm(self, source, side=None):
        """Whether an image is a colour PFM the session reads as it is: three channels of floats, its sides within the
        size limit."""
        if source.suffix.lower() != '.pfm':
            return False
        try:
            with open(source, 'rb') as held:
                head = held.read(64).split(b'\n')
            width, height = (int(v) for v in head[1].split())
        except (OSError, ValueError, IndexError):
            return False
        side = self.side if side is None else side
        return head[0].strip() == b'PF' and 0 < width and 0 < height and (not side or max(width, height) <= side)

    def run(self, args, name):
        from . import native
        tool = native.tool('oiiotool.exe', self.runtime)
        runtime = tool.parent
        from .conversions import priority
        result = subprocess.run([str(tool)] + args, env=native.environment(runtime), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) | priority())
        if result.returncode:
            # An oiiotool Windows could not start prints nothing: which DLL it lacked, in its place (dll_check).
            from .dll_check import explain
            why = explain(result.returncode, tool, native.environment(runtime).get('PATH'))
            raise ValueError('Texture conversion failed for %s: %s' % (name, why or result.stdout[-600:]))
        return result.stdout

    def convert_clear(self, source, usual, target, side, alpha):
        """Write source as its alpha asks (FILLED, PLAIN, ALONE), where some of it is clear. usual: the picture as it is made for
        any other, taken where nothing is, as in most images, with what the session keeps beside it (its .mlt): one made by 0.6.5.2
        or before is not made again."""
        from .textures import _same
        if alpha == ALONE:
            self.convert(source, target, False, side=side, alpha=alpha)
            if least(target, 0) == 255:
                staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + '.tga')
                staged.write_bytes(struct.pack('<3B9x2H2B', 0, 0, 2, 4, 4, 32, 0x28) + b'\xff' * 64)
                staged.replace(target)
            return
        if not usual.is_file() or not usual.stat().st_size:
            self.convert(source, usual, False, side=side)
        if least(usual, 3) < 255:
            self.convert(source, target, False, side=side, alpha=alpha)
            return
        for end in ('.2.mlt', '.mlt', ''):
            held = usual.with_name(usual.name + end)
            if held.is_file():
                _same(held, target.with_name(target.name + end))

    def convert(self, source, target, hdr, resample=None, encode=False, side=None, ops=(), alpha=''):
        """Write source as a Targa, or a PFM when hdr; resample replaces the default size limit.

        encode stores linear pixels sRGB encoded. ops: oiiotool steps on its colours first (picture_ops). alpha: as texture has it.
        """
        found = re.search(r'(\d+)\s*x\s*(\d+),\s*(\d+)\s+channel', self.run(['--info', str(source)], source.name))
        if not found:
            raise ValueError('Cannot read texture ' + source.name)
        width, height, channels = (int(v) for v in found.groups())
        # Grey and grey-alpha images spread to RGB; a missing alpha is opaque.
        order = {1: '0,0,0,=1.0', 2: '0,0,0,1', 3: '0,1,2,=1.0'}.get(channels, '0,1,2,3')
        if alpha == ALONE:
            order = ','.join([order.rsplit(',', 1)[1]] * 3 + ['=1.0'])
        args = (['--no-autopremult'] if alpha == PLAIN else []) + [str(source), '--ch', order.rsplit(',', 1)[0] if hdr else order]
        if not hdr and channels in (2, 4) and alpha != ALONE:
            # The session blends with alpha itself, so colours must not arrive already multiplied by it.
            args += ([] if alpha else ['--unpremult']) + ['--attrib', 'oiio:UnassociatedAlpha', '1']
        if ops:
            args += list(ops)
        if encode:
            args += ['--colorconvert', 'linear', 'sRGB']
        if resample is not None:
            args += list(resample)
        elif (self.side if side is None else side) and max(width, height) > (self.side if side is None else side):
            # Its own shape, its longer side at the limit: --fit pads to the square, and Dose's 2103x1673 label filled
            # only the middle of its UVs, the can dark above and below it.
            args += ['--resize', '%dx%d' % fitted(width, height, self.side if side is None else side)]
            if hdr:
                # An HDR image's very bright spots ring below zero as it is shrunk (an 8K HDRI's sun left -889 about it):
                # no light, nor colour, is below none (environment_layers.CLAMPED).
                args += ['--clamp:min=0']
        if alpha == FILLED:
            from .textures import FILL
            args += ['--unpremult'] + list(FILL) + ['--attrib', 'oiio:UnassociatedAlpha', '1']
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + target.suffix)
        try:
            if hdr:
                # Through an uncompressed float TIFF (pfm_files): oiiotool's own PFM writer put the bands of any picture
                # larger than one block of rows out of order (a Render's 8K environment, its full-size float textures).
                from .pfm_files import through_tiff
                through_tiff(lambda tiff: self.run(args + ['-d', 'float', '--compression', 'none', '-o', str(tiff)], source.name), staged)
            else:
                self.run(args + ['-d', 'uint8', '--compression', 'none', '-o', str(staged)], source.name)
            staged.replace(target)
        finally:
            if staged.exists():
                staged.unlink()

    def convert_space(self, source, target, hdr, space, ocio, side=None):
        """Take an image from an OCIO colour space to linear first, as the plugin's maketx step does."""
        config, _, linear = ocio
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + '.exr')
        try:
            self.run(['--colorconfig', config, str(source), '--colorconvert', space, linear, '-d', 'float', '-o', str(staged)], source.name)
            self.convert(staged, target, hdr, encode=not hdr, side=side)
        finally:
            if staged.exists():
                staged.unlink()

    def ramp(self, data, exact=False):
        """Write a gradient as a small float image the session reads as is; return its index.

        exact keeps every point given, for ramps that do not go through MoonRay's RampMap.
        """
        from .gradients import reduced, sample
        # MoonRay's RampMap holds 10 points (gradients.reduced), so that is the gradient the final render shows.
        data = data if exact else reduced(data)
        steps = [i / (RAMP_STEPS - 1) for i in range(RAMP_STEPS)]
        colors = data['colors'] if list(data['positions']) == steps else [sample(data, x) for x in steps]
        alpha = data.get('alpha')
        if alpha is not None and (len(alpha) != RAMP_STEPS or colors is not data['colors']):
            alpha = [sample(dict(data, colors=[[a] * 3 for a in alpha]), x)[0] for x in steps]
        pixels = struct.pack('<%df' % (RAMP_STEPS * 4), *(v for i, color in enumerate(colors)
                                                         for v in triple(color) + [1.0 if alpha is None else float(alpha[i])]))
        target = cache_folder() / (hashlib.sha256(pixels).hexdigest() + '.mlf')
        if not target.is_file() or target.stat().st_size != len(pixels) + 12:
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + target.suffix)
            try:
                staged.write_bytes(b'MLF1' + struct.pack('<2I', RAMP_STEPS, 1) + pixels)
                staged.replace(target)
            finally:
                if staged.exists():
                    staged.unlink()
        return self.record(target, TEXTURE_FLOAT | WRAP['edge'] << TEXTURE_WRAP_U_SHIFT | WRAP['edge'] << TEXTURE_WRAP_V_SHIFT)

    def udim(self, layer, alpha=''):
        """One texture per tile; return where the run starts in the tile list. alpha: as texture has it."""
        from . import textures
        tiles = textures.source_tiles(layer['path'])
        if not tiles:
            raise ValueError('no UDIM tiles found for ' + Path(layer['path']).name)
        # Tile 1001 is the unit square at the origin; each tile is looked up within itself.
        indices = {number - 1001: self.texture(layer, path, wrap='edge', alpha=alpha) for number, path in tiles.items() if number >= 1001}
        key = tuple(sorted(indices.items()))
        if key not in self.tile_runs:
            self.tile_runs[key] = len(self.tiles)
            count = max(indices) + 1
            self.tiles += [count] + [indices.get(i, -1) for i in range(count)]
        if self.side:
            from .moonlightipr_textures import note_slot
            note_slot(None, path=layer['path'], run=self.tile_runs[key])
        return self.tile_runs[key]

    def layer(self, channel, blend=0, flags=0, texture=-1, slot=0, value=(0, 0, 0), opacity=1.0, gain=1.0, offset=0.0,
              scale=(1, 1), gamma=1.0, bias=.5, gain_curve=.5, color2=(1, 1, 1), alpha1=1.0, alpha2=1.0,
              octaves=4, lacunarity=2.0, persistence=.5, pattern=0, settings=(0,) * 22 + (.5, .5), rows=IDENTITY_ROWS):
        opacity = float(opacity)
        if not math.isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError('Layer opacity must be between zero and one')
        numbers = triple(value) + [opacity, gain, offset, float(scale[0]), float(scale[1]), gamma, bias, gain_curve] + triple(color2) + [
            alpha1, alpha2, octaves, lacunarity, persistence]
        shape = [float(v) for v in settings] + [float(v) for row in rows for v in row]
        if len(shape) != 36 or not all(math.isfinite(float(v)) for v in numbers + shape):
            raise ValueError('Layer contains a non-finite number')
        self.layers.append(struct.pack('<3Ii1I19fI36f', channel, blend, flags, texture, slot, *numbers, int(pattern), *shape))

    def material(self, material, name):
        """Append the material's layers; return its packed record."""
        from . import absorption, graph, textures
        from .layers import BLENDS
        from .material_groups import merged, supported
        from .material_settings import values as shader_controls
        absent = material.get('_absent')
        if absent and displacement(material) is None:
            # Nothing of it is ever seen: no image is read for it. (A program that does not know the mark lets the camera by.)
            material = {'presence': 0.0}
        stack = material.get('material_stack')
        # The most a stack of standard rows reflects straight on, which sets its lobe; each row's own amount is then
        # its share of that (the _specShare channel), as MoonRay weighs them.
        from .moonshine import specular_ceiling
        ceiling = specular_ceiling(material) if stack and supported(stack) and stack[-1].get('standard_material') else 0.0
        # Rows that all reflect alike need no share of their own.
        shares = bool(ceiling) and any(abs(max(0.0, min(.99, max(m.get('specular', [.04])))) - ceiling) > 1e-6 for m in stack)
        if stack and supported(stack):
            source = merged(stack)
        else:
            # A native shader or node graph has no channel stack to translate.
            source = stack[-1] if stack else material
        native, surface = source.get('native_shader'), None
        if native:
            # A native MoonRay material: its own attributes say what it looks like, not the Modo
            # material it rides on.
            from . import moonlightipr_layered
            rows = None
            if native in moonlightipr_layered.COMBINING and source.get('node_graph'):
                # A Layer or Mix material whose mask a map makes: its materials as rows blended at each point
                # (moonlightipr_layered.masked_rows), over the one surface below for what has no channel here.
                from . import native as _native
                rows = moonlightipr_layered.masked_rows(source, lambda what: self.note(what, name), native_surface,
                                                        self.runtime or _native.default_runtime())
                # DwaLayer, DwaMix and DwaSwitch as MoonRay makes them: their materials blended setting by setting;
                # the graph read on from the material that weighs most (its textures).
                quiet = (lambda what: None if what in moonlightipr_layered.MASK_NOTES else self.note(what, name)) if rows is not None else \
                    (lambda what: self.note(what, name))
                surface, source = moonlightipr_layered.surface(source, quiet, native_surface)
                native = source.get('native_shader')
            else:
                parameters = dict(source.get('native_parameters') or {})
                if source.get('node_graph'):
                    # Inputs with no per-pixel channel here: at the average of what is wired to them.
                    from . import native as _native
                    parameters.update(graph_averages(source, lambda what: self.note(what, name), self.runtime or _native.default_runtime()))
                surface = native_surface(native, parameters, lambda what: self.note(what, name))
            wired = []
            if surface is None:
                self.note('%s, shown with the values of the Modo material' % native, name)
            else:
                if rows is not None:
                    wired = rows
                elif source.get('node_graph'):
                    from . import native
                    wired = graph_layers(source, lambda what: self.note(what, name), self.runtime or native.default_runtime())
                    if source.get('_gain_maps'):
                        # A Color Correct material's gain map over it (moonlightipr_layered.gain_maps).
                        from .moonlightipr_layered import gain_maps
                        wired = list(wired) + gain_maps(source, lambda what: self.note(what, name), self.runtime or native.default_runtime())
                source = dict(source, **surface)
                # A Bump node's amplitude is the material's Bump Amplitude, as the Shader Tree's.
                amplitudes = [layer['bump_amplitude'] for layer in wired if 'bump_amplitude' in layer]
                if amplitudes:
                    source['bump_strength'] = amplitudes[0]
                # The Modo material it rides on says nothing of its highlight: Modo's roughness (the Material Ref tab's,
                # which graph.defaults_for took over the material's own), its shading model's roughness curve and its
                # specular strength are left out (a dw Metal or Base material's roughness did nothing in the preview).
                amounts = []
                kept = transferred_curves(source, amounts)
                if amounts:
                    # Its specular amount varies (a masked Shader Tree group's over the material's own): the lobe whole,
                    # each point's amount its share of it, as the Shader Tree's form gives a Specular Amount layer. It
                    # was left out, and a can whose amount was 0.67 and 0.04 under its label rendered as a mirror.
                    from . import native as _native
                    held, start = amounts[0]
                    spread = specular_map_layers(source, held, lambda what: self.note(what, name), self.runtime or _native.default_runtime())
                    if spread:
                        wired = list(wired) + spread
                        ceiling, shares = start, True
                    else:
                        kept = None
                for key in ('raw_roughness', 'shading_model'):
                    if kept is None:
                        source.pop(key, None)
                source['_specular_strength'] = 1.0
                if kept is not None:
                    # A converted Shader Tree material (shader_tree_transfer): its graph is the model's roughness curve
                    # and strength over its layers, which the GPU works out at each hit as for the Shader Tree's form;
                    # its specular the amount beneath the strength. The converted roughness map was 1.26x MoonRay.
                    source['_specular_weight'] = kept
        defaults = graph.defaults_for(source)
        layers = source.get('layers')
        if layers is None:
            layers = [dict(value, effect=key, kind=value.get('kind', 'imageMap')) for key, value in source.get('textures', {}).items()]
        if native and surface is not None and wired:
            # Images wired in the graph go over the material's own values, as Shader Tree layers do.
            layers = list(layers) + wired
        if native and surface is None:
            layers = []
        elif source.get('node_graph') and not native:
            self.note('node graphs, shown with their base values', name)
            layers = []
        # A node graph's displacement, which the displacement pass reads: what is wired to its leaves here, their own
        # values in rows put first (below).
        from . import native as runtimes
        drawn = displacement_tree(material, lambda what: self.note(what, name), self.runtime or runtimes.default_runtime())
        if drawn is not None:
            layers = list(layers) + [layer for _, _, wired in drawn[0] for layer in wired]
        if source.get('diffuse_roughness', 0):
            self.note('diffuse roughness', name)
        if source.get('opacity', 1) < 1:
            self.note('opacity', name)
        effects = {textures.EFFECT_ALIASES.get(layer['effect'], layer['effect']) for layer in layers}
        if 'specAmt' in effects and stack and supported(stack) and stack[-1].get('standard_material'):
            # A Specular Amount layer sets the amount where it is: the lobe is the most any amount can be, and each
            # row's amount and each layer's value a share of it (the _specShare channel), as MoonRay takes the layer.
            ceiling, shares = .99, True
        # Each row's glow whole, as MoonRay's material has it (graph.glow_whole), where no layer sets the luminous
        # colour or amount on its own.
        whole_glow = graph.glows_whole(layers)
        if whole_glow:
            graph.glow_whole(defaults)

        start = len(self.layers)
        # A displaced material's height starts from its Displacement Value, as Modo's does, under its displacement layers;
        # a node graph's, from its displacement node's height where nothing is wired to it.
        if drawn is not None:
            for slot, own, _ in drawn[0]:
                if any(own):
                    self.layer(CHANNELS['_disp%d' % slot], value=own)
        elif 'displace' in effects and float(source.get('displacement_value', 0)):
            self.layer(CHANNELS['displace'], value=[float(source.get('displacement_value', 0))] * 3)
        # A constant row blended over a constant is still a constant. Until a channel gets a row
        # that varies across the surface, its rows are folded into the value it starts from, which
        # leaves most materials with no layers for the GPU to run at each hit. A gradient may read
        # another channel as it stands part way up the stack: that one keeps its rows.
        folded = {effect: triple(defaults[effect]) for effect in FOLDED}
        foldable = set(FOLDED) - {layer['gradient'].get('input') for layer in layers if layer.get('kind') == 'gradient' and layer.get('gradient')
                                  and layer['gradient'].get('input') != textures.EFFECT_ALIASES.get(layer.get('effect'), layer.get('effect'))}

        def put(effect, channel, blend_name, mode, flags=0, value=(0, 0, 0), opacity=1.0, constant=False):
            """Blend a constant row here if its channel is still constant; otherwise leave it to the GPU."""
            from .environment_layers import blend as blended
            if constant and effect in foldable and not path and not flags & LAYER_MASKED and blend_name in BLENDS:
                over = [1 - v for v in triple(value)] if flags & LAYER_INVERT else triple(value)
                result = blended(folded[effect], over, blend_name, float(opacity))
                limits = FOLDED[effect]
                if all(math.isfinite(v) for v in result) and (limits is None or (
                        max(result) - min(result) <= 1e-7 and limits[0] <= result[0] <= limits[1])):
                    folded[effect] = result
                    return
            foldable.discard(effect)
            self.layer(channel, mode, flags, value=value, opacity=opacity)

        path = []           # the groups the current row sits in, outermost first
        pending = {}        # target identity -> mask register, written by a mask row before its target
        bumped = False
        shaped = set()      # 'bump', 'normal' and 'displace', once a row below has set them

        def masked(identity):
            """Flags for a row or group whose mask was written earlier; the register is then free."""
            register = pending.pop(identity, None)
            return 0 if register is None else LAYER_MASKED | register << LAYER_MASK_SHIFT

        def covered(picture, flags, slot, extra):
            """The flags of an image's row whose alpha comes as a picture of its own (ALONE): masked by it, read into a register just
            before as the image itself is read; and by the row's own mask, where it has one."""
            place = flags & (LAYER_UDIM | LAYER_ROTATED | LAYER_TRIPLANAR | LAYER_SOLID)
            if flags & LAYER_MASKED:
                # A register starts open at every row: one less what both let through, then one less that.
                register = flags >> LAYER_MASK_SHIFT & MASK_REGISTERS - 1
                own = LAYER_MASKED | register << LAYER_MASK_SHIFT
                self.layer(LAYER_MASK_BASE + register, 0, place | own | LAYER_INVERT, picture, slot, **extra)
                self.layer(LAYER_MASK_BASE + register, 0, own)
                return flags
            free = [r for r in range(MASK_REGISTERS) if r not in pending.values()]
            if not free:
                self.note('more than %d layer masks waiting at once' % MASK_REGISTERS, name)
                return flags
            self.layer(LAYER_MASK_BASE + free[0], 0, place, picture, slot, **extra)
            return flags | LAYER_MASKED | free[0] << LAYER_MASK_SHIFT

        def enter(groups):
            """Close and open groups until the current path is the row's, as compositing.Groups does."""
            common = 0
            while common < min(len(groups), len(path)) and groups[common] == path[common]:
                common += 1
            while len(path) > common:
                group = path.pop()
                if len(path) < GROUP_DEPTH:
                    self.layer(LAYER_GROUP_END, BLENDS.get(group.get('blend', 'normal'), 0),
                               (LAYER_INVERT if group.get('invert') else 0) | masked(group.get('id')), opacity=group.get('opacity', 1))
            for group in groups[common:]:
                if group.get('id') in clearing and group.get('blend', 'normal') != 'normal' and group.get('id') not in pending:
                    # A row in it takes the relief under it away (below): before the group opens, as at its end every channel
                    # set in it is laid on by its Blend Mode, and two normals multiplied are none.
                    for effect_name, flat in FLAT:
                        if effect_name in shaped:
                            put(effect_name, CHANNELS[effect_name], 'normal', 0, 0, flat, 1, constant=True)
                            shaped.discard(effect_name)
                if len(path) < GROUP_DEPTH:
                    self.layer(LAYER_GROUP_BEGIN)
                else:
                    self.note('groups nested more than %d deep' % GROUP_DEPTH, name)
                path.append(group)

        layers = colour_map_rows(layers)
        through = plain_groups(layers)
        clearing = {group.get('id') for layer in layers if layer.get('kind') == 'materialBase' and graph.covers_whole(layer) for group in layer.get('groups') or []}
        for layer in layers:
            layer = dict(layer)
            effect = textures.EFFECT_ALIASES.get(layer['effect'], layer['effect'])
            solid = layer.get('solid_map')
            if layer.get('procedural') and not solid:
                # The plugin bakes these patterns to an image for MoonRay too.
                try:
                    from .procedurals import bake
                    baked = bake(layer['procedural'])
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    self.note('a procedural layer that could not be baked (%s)' % exc, name)
                    continue
                layer.update(kind='imageMap', path=str(baked[0]), image_channel='ignore', srgb=False, color_space='raw', bias=.5, gain=.5)
                layer.pop('procedural')
                self.note('the alpha of procedural layers', name)
            kind = layer.get('kind', 'imageMap')
            if _missing_picture(layer):
                # A graph image node's picture not on this machine: the node's Default, as MoonRay and XPU2 show it
                # (nodes.py: the node's own default value; MaterialX's image node gives its default where its file
                # cannot be read). The tyre's brake disc, 2026-12-18: black in MoonRay and XPU2, and the metal's own
                # white here, where the picture was left out.
                self.note("a texture not on this machine (%s): its image node's Default instead" % layer['path'], name)
                layer.update(kind='constant', value=list(layer['node_default']))
                layer.pop('invert', None)
                kind = 'constant'
            enter([group for group in layer.get('groups') or [] if group.get('id') not in through])
            blend = layer.get('blend', 'normal')
            if kind == 'materialBase':
                # A material row sets every channel at once, blended over the rows below it.
                base = graph.defaults_for(layer['material'])
                if whole_glow:
                    graph.glow_whole(base)
                mask = masked(layer.get('identity'))
                for effect_name, channel in CHANNELS.items():
                    if effect_name in UNSET_BY_ROWS:
                        continue
                    if effect_name == '_specShare':
                        if not shares:
                            continue
                        mine = max(0.0, min(.99, max(layer['material'].get('specular', [.04]))))
                        put(effect_name, channel, blend, BLENDS.get(blend, 0), mask, [min(1.0, mine / ceiling)] * 3, layer.get('opacity', 1), constant=True)
                        continue
                    value = triple(base[effect_name])
                    if layer.get('invert') and effect_name in textures.COLOR_EFFECTS:
                        value = [1 - v for v in value]
                    put(effect_name, channel, blend, BLENDS.get(blend, 0), mask, value, layer.get('opacity', 1), constant=True)
                # Nor does it leave the bumps and normal maps of the rows below it, as Modo renders it (MoonRay's graph
                # too, graph.bindings): where a row below set them, they go back to flat, where it covers in full (a row
                # that does not leaves them whole), whatever its Blend Mode. A material in a group over others showed the
                # bumps of those under it (a report).
                for effect_name, flat in FLAT:
                    if effect_name in shaped and graph.covers_whole(layer):
                        put(effect_name, CHANNELS[effect_name], 'normal', 0, mask, flat, 1, constant=True)
                if 'displace' in shaped:
                    # A displacement goes by the row's opacity.
                    put('displace', CHANNELS['displace'], 'normal', 0, mask, [0.0] * 3, layer.get('opacity', 1), constant=True)
                continue
            if effect == 'layerMask':
                # Held in a register until the row or group it masks comes up.
                free = [r for r in range(MASK_REGISTERS) if r not in pending.values()]
                if not free:
                    self.note('more than %d layer masks waiting at once' % MASK_REGISTERS, name)
                    continue
                channel = LAYER_MASK_BASE + free[0]
                pending[layer.get('mask_target', '')] = free[0]
            elif effect == 'specAmt' and shares:
                channel = CHANNELS['_specShare']
            elif effect not in CHANNELS:
                self.note('%s layers' % textures.EFFECTS.get(effect, effect), name)
                continue
            else:
                channel = CHANNELS[effect]
            mode = BLENDS.get(blend, 0)
            if blend == 'normalblend':
                # Only normal maps are combined this way; elsewhere the plugin rejects it.
                mode = BLEND_REORIENTED_NORMAL if effect == 'normal' else 0
            flags, texture, slot, value = (LAYER_INVERT if layer.get('invert') else 0), -1, 0, (0, 0, 0)
            extra, covering = {}, None
            if effect != 'layerMask':
                flags |= masked(layer.get('identity'))

            def abandon():
                if effect == 'layerMask':
                    pending.pop(layer.get('mask_target', ''), None)

            if solid:
                # Worked out on the GPU through the object at each point, as MoonRay's ModoProceduralMap does.
                flags |= LAYER_PROCEDURAL
                value = solid['color1']
                extra = dict(color2=solid['color2'], alpha1=float(solid['alpha1']), alpha2=float(solid['alpha2']),
                             pattern=int(solid['pattern']) | (int(solid['type']) << 16),
                             settings=list(solid['settings']), rows=solid['rows'])
            elif kind == 'constant':
                value = layer['value']
            elif kind == 'gradient' and layer['gradient'].get('input') == '@curvature':
                # Modo's Curvature: looked up by how the surface bends over each triangle, settings[0] the scale.
                try:
                    texture = self.ramp(layer['gradient'])
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    self.note('a Curvature gradient that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                flags |= LAYER_RAMP
                slot = RAMP_CURVATURE
                extra = dict(settings=[float(layer['gradient'].get('scale', 1))] + [0.0] * 21 + [.5, .5])
            elif kind == 'gradient' and layer['gradient'].get('input') == '@sample':
                # One of Modo's Sample or Surface Parameters, worked out at the hit (kernel sampleKey): which, the
                # layer's locator, and the span the gradient was sampled over.
                data = layer['gradient']
                if data.get('sample') not in SAMPLE_KINDS:
                    self.note('gradients driven by %s' % data.get('sample'), name)
                    abandon()
                    continue
                try:
                    texture = self.ramp(data)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    self.note('a gradient that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                low, high = (float(v) for v in data.get('span', [0.0, 1.0]))
                flags |= LAYER_RAMP
                slot = RAMP_SAMPLE
                extra = dict(settings=[0.0, float(SAMPLE_KINDS[data['sample']])] + [float(v) for v in data.get('locator', [0, 0, 0])]
                             + [low, 1.0 / max(high - low, 1e-9)]
                             # Texture U or V in the texture locator's space: its axis (over its length squared), wrapped.
                             + [float(v) for v in data.get('axis_vector', [0, 0, 0])] + [1.0 if data.get('wrap') else 0.0]
                             + [0.0] * 11 + [.5, .5])
            elif kind == 'gradient' and layer['gradient'].get('input') == '@vmap' and layer['gradient'].get('vmap') == VARIATION_PARTICLE_MAP:
                # Modo's Variation Texture by Particle: each instance's own number (occlusion.particles), which the kernel
                # reads from the instance it hits (sampleKey).
                try:
                    texture = self.ramp(layer['gradient'])
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    self.note('a gradient that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                flags |= LAYER_RAMP
                slot = RAMP_SAMPLE
                extra = dict(settings=[0.0, float(SAMPLE_INSTANCE_VALUE), 0.0, 0.0, 0.0, 0.0, 1.0] + [0.0] * 15 + [.5, .5])
            elif kind == 'gradient' and layer['gradient'].get('input') == '@vmap':
                # Modo's Weight Map Texture: the weight comes as the first component of a set of coordinates of its own
                # (moonlightipr_scene.with_weights), and the row looks the gradient up by it.
                held = self.slot('@vmap:' + layer['gradient'].get('vmap', ''))
                if held is None:
                    self.note(SLOTS_NOTE, name)
                    abandon()
                    continue
                try:
                    texture = self.ramp(layer['gradient'])
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    self.note('a weight map layer that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                flags |= LAYER_RAMP
                slot = RAMP_CURVATURE
                extra = dict(settings=[0.0, 1.0, float(held)] + [0.0] * 19 + [.5, .5])
            elif kind == 'wireframe':
                wire = layer['wireframe']
                flags |= LAYER_WIREFRAME
                value = wire['color1']
                extra = dict(color2=wire['color2'], alpha1=float(wire['alpha1']), alpha2=float(wire['alpha2']),
                             settings=[float(wire['width']), float(wire['soft']), float(wire.get('bias', .5)),
                                       float(wire.get('gain', .5))] + [0.0] * 18 + [.5, .5])
            elif kind == 'gradient':
                data = layer['gradient']
                if data.get('input') not in CHANNELS:
                    self.note('gradients driven by %s' % (data.get('label') or textures.EFFECTS.get(data.get('input'), data.get('input'))), name)
                    abandon()
                    continue
                try:
                    texture = self.ramp(data)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    self.note('a gradient that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                flags |= LAYER_RAMP
                slot = CHANNELS[data['input']]
            elif kind in ('checker', 'noise'):
                slot = self.slot(layer.get('coordinate_key') or '')
                if slot is None:
                    self.note(SLOTS_NOTE, name)
                    abandon()
                    continue
                flags |= LAYER_CHECKER if kind == 'checker' else LAYER_NOISE
                value = layer['color1']
                extra = dict(color2=layer['color2'], alpha1=float(layer.get('alpha1', 1)), alpha2=float(layer.get('alpha2', 1)),
                             octaves=float(layer.get('octaves', 4)), lacunarity=float(layer.get('lacunarity', 2)),
                             persistence=float(layer.get('persistence', .5)),
                             scale=(1, 1) if layer.get('coordinate_key') else layer.get('scale', [1, 1]))
            elif kind == 'imageMap':
                tile_u = layer.get('tile_u', 'repeat' if layer.get('repeat', True) else 'edge')
                tile_v = layer.get('tile_v', tile_u)
                tiled = '<UDIM>' in layer['path']
                source_channel = layer.get('image_channel', 'use' if layer.get('use_alpha') else 'ignore')
                try:
                    if tiled and (tile_u, tile_v) != ('repeat', 'repeat'):
                        raise ValueError('UDIM tiles need Repeat on both axes')
                    read = self.udim if tiled else self.texture
                    beside = source_channel in ('use', 'only') and self.alpha_beside(layer['path'])
                    if source_channel == 'only' and beside:
                        texture, source_channel = read(layer, alpha=ALONE), 'ignore'
                    else:
                        texture = read(layer, alpha=FILLED if layer.get('alpha_covers', source_channel in ('use', 'only')) else PLAIN)
                        covering = read(layer, alpha=ALONE) if beside else None
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    self.note('a texture that could not be read (%s)' % exc, name)
                    abandon()
                    continue
                # Named coordinates are baked per mesh with their transform; otherwise the primary UVs.
                slot = self.slot(layer.get('coordinate_key') or '')
                if slot is None:
                    self.note(SLOTS_NOTE, name)
                    abandon()
                    continue
                if tiled:
                    flags |= LAYER_UDIM
                flags |= {'use': LAYER_ALPHA_MASK, 'only': LAYER_ALPHA_ONLY, 'red': 1 << LAYER_PICK_SHIFT,
                          'green': 2 << LAYER_PICK_SHIFT, 'blue': 3 << LAYER_PICK_SHIFT}.get(source_channel, 0)
                for key, flag in (('flip_red', LAYER_FLIP_RED), ('flip_green', LAYER_FLIP_GREEN), ('flip_blue', LAYER_FLIP_BLUE)):
                    if layer.get(key):
                        flags |= flag
                if tile_u == 'reset':
                    flags |= LAYER_COVERAGE_U
                if tile_v == 'reset':
                    flags |= LAYER_COVERAGE_V
                if not layer.get('coordinate_key') and effect not in ('normal', 'bump'):
                    extra = dict(scale=layer.get('scale', [1, 1]))
                    if layer.get('rotation'):
                        turn = math.radians(float(layer['rotation']))
                        flags |= LAYER_ROTATED
                        extra['settings'] = [math.cos(turn), math.sin(turn)] + [0.0] * 20 + [.5, .5]
                if layer.get('projection') == 'triplanar' and layer.get('locator_matrix') and effect not in ('normal', 'bump'):
                    # Modo's Triplanar, at each point (kernel LAYER_TRIPLANAR): the locator's rows, its Blending
                    # Hardness, and the layer's UV transform (coordinates.affine) the kernel lays each plane out by.
                    from .coordinates import affine, per_point
                    projected = per_point(dict(layer, triplanar_plane=2))
                    matrix, offset = affine(layer)
                    flags |= LAYER_TRIPLANAR
                    extra = dict(rows=[list(projected['row0']), list(projected['row1']), list(projected['row2'])],
                                 settings=[0.0, 0.0, 0.0, float(layer.get('triplanar_hardness', 0.0)),
                                           matrix[0], matrix[1], offset[0], matrix[2], matrix[3], offset[1]] + [0.0] * 12 + [.5, .5])
                if layer.get('object_projection'):
                    # Read by the point's place in the object, not by its UVs.
                    flags |= LAYER_SOLID
                    extra = dict(rows=[list(layer['object_projection'][0:4]), list(layer['object_projection'][4:8]),
                                       list(layer['object_projection'][8:12])])
            else:
                self.note('%s layers' % kind, name)
                abandon()
                continue
            corrections = layer.get('corrections') or {}
            contrast, brightness = float(corrections.get('contrast', 1)), float(corrections.get('brightness', 1))
            bumped = bumped or effect == 'bump'
            if effect in ('bump', 'normal', 'displace'):
                shaped.add(effect)
            # Low Value and High Value come after the rest: a gain and an offset over what contrast and brightness give.
            from .texture_controls import remap
            span, low = remap(corrections)
            plain = (contrast, brightness, corrections.get('gamma', 1), layer.get('bias', .5), layer.get('gain', .5), span, low) == (1, 1, 1, .5, .5, 1, 0)
            # A Specular Amount layer's value as its share of the lobe (above).
            share = 1.0 / ceiling if effect == 'specAmt' and channel == CHANNELS['_specShare'] else 1.0
            if kind == 'constant' and plain and effect != 'layerMask':
                put(effect, channel, blend, mode, flags, [v * share for v in triple(value)], layer.get('opacity', 1), constant=True)
                continue
            foldable.discard(effect)
            if covering is not None:
                flags = covered(covering, flags, slot, extra)
            self.layer(channel, mode, flags, texture, slot, value, layer.get('opacity', 1),
                       share * span * contrast * brightness, share * (low + span * .5 * (1 - contrast) * brightness), gamma=float(corrections.get('gamma', 1)),
                       bias=float(layer.get('bias', .5)), gain_curve=float(layer.get('gain', .5)), **extra)
        enter([])
        defaults = dict(defaults, **{effect: value if FOLDED[effect] is None else value[0] for effect, value in folded.items()})

        # What rdla.py renders through DwaBaseMaterial rather than UsdPreviewSurface.
        glass = source.get('transmission', 0) > 0 or source.get('presence', 1) < 1 or bool({'dissolve', 'stencil'} & effects) or any(
            e.startswith('tran') for e in effects)
        dwa = bool(stack) or glass or source.get('dispersion_abbe', 0) > 0 or source.get('shader') == 'DwaBaseMaterial' or bool(
            {'aniso', 'subsCol', 'subsAmt', 'normalCoat', 'coatBump', 'diffRough'} & effects) or source.get(
            'subsurface_amount', 0) > 0 or source.get('diffuse_roughness', 0) > 0
        ior, under, weight = float(source.get('ior', 1.5)), -1.0, float(source.get('_specular_weight', 1.0))
        if stack:
            # DwaBaseMaterial dims diffuse by its transmission roughness, which the plugin sets apart
            # from the surface roughness.
            from .moonshine import refraction_through
            under = refraction_through(source)
            # Stacks render through DwaBaseMaterial, where a standard material's specular amount is
            # its reflectance at normal incidence and no amount means no specular lobe.
            if source.get('standard_material') and not source.get('metallic', 0):
                # As rdla.py gives it to MoonRay: a reflectance whose rise toward the edge is Modo's, weighted back
                # down to the specular amount.
                from .moonshine import fresnel_match
                from .shading_models import principled_rise
                principled = any(m.get('principled') for m in stack)
                straight = (ceiling or max(0.0, min(.99, sum(source.get('specular', [.04] * 3)) / 3))) * (.08 if principled else 1.0)
                rise = max(principled_rise(m) for m in stack if m.get('principled')) if principled else max(0.0, min(1.0, max(m.get('specular_fresnel', 1.0) for m in stack)))
                lobe = fresnel_match(straight, rise) if straight > 0 else 0.0
                ior = (1 + math.sqrt(lobe)) / (1 - math.sqrt(lobe))
                weight = straight / lobe if lobe > 0 else 0.0
            if source.get('specular_amount', .04) <= 0:
                ior = 1.0
        # Modo's Blinn and Ashikhmin highlights reflect less than a lobe that keeps all the light.
        weight *= float(source.get('_specular_strength', 1.0))
        # A stack's coat is DwaBaseMaterial's outer specular, which shades what is beneath it: dims it by what it reflects
        # and bends the view and the light through it (MoonRay's ClearcoatAttenuator). A native MoonShine material's
        # coat is the same outer specular, and does the same: before 2026-12-07 it only reflected, and what was under
        # it kept all the light (a coated glass ball 35% brighter than MoonRay's, a coated red ball 7%).
        coated_native = str(native or '').startswith('Dwa') and float(source.get('clearcoat', 0) or 0) > 0
        flags = (MATERIAL_THIN if source.get('thin_geometry') else 0) | (MATERIAL_COAT_DIMS if stack or coated_native else 0)
        if (stack or coated_native) and source.get('_coat_straight'):
            flags |= MATERIAL_COAT_STRAIGHT
        # A metal rendered through DwaBaseMaterial reflects by its own curve, with a white edge.
        if dwa or str(native or '').startswith('Dwa'):
            flags |= MATERIAL_ROUGHNESS_CLAMPED
        if dwa:
            flags |= MATERIAL_CONDUCTOR
            # DwaBaseMaterial leaves its highlight, coat, metal and glass out of a path that has already left a diffuse
            # lobe, unless it is told to cast caustics. A plain material goes to MoonRay as UsdPreviewSurface, which
            # has no such rule.
            if not (source.get('native_parameters') or {}).get('casts_caustics'):
                flags |= MATERIAL_NO_CAUSTICS
        elif str(native or '').startswith('Dwa') and not (source.get('native_parameters') or {}).get('casts_caustics'):
            # MoonRay's other Dwa materials are DwaBaseMaterial underneath, and have the rule with it.
            flags |= MATERIAL_NO_CAUSTICS
        # The plugin selects DwaBaseMaterial's Beckmann lobe only where anisotropy stretches it. Everything else gets GGX.
        stretched = bool(dwa and (source.get('anisotropy', 0) or 'aniso' in effects or any(m.get('anisotropy', 0) for m in stack or [])))
        if stretched or source.get('anisotropy', 0) or source.get('_beckmann'):
            flags |= MATERIAL_BECKMANN
        # The roughness so far is Modo's own. For a model whose highlight is drawn at another roughness it is turned
        # into that one: here, where it is one value over the whole surface; by the GPU, at each hit, where a layer
        # varies it.
        from .shading_models import MEASURED, curve, translated
        model = source.get('shading_model')
        if source.get('raw_roughness') is not None and curve(model):
            if 'rough' in foldable:
                defaults = dict(defaults, rough=translated(model, min(1.0, max(0.0, float(defaults['rough']))))[0])
            else:
                flags |= (list(MEASURED).index(model) + 1) << 8
                # The GPU gives the highlight the strength that goes with the roughness at each hit: the one worked
                # out for the material's plain roughness is taken back out.
                plain = float(source.get('_specular_strength', 1.0))
                if plain > 0:
                    weight /= plain
        controls = shader_controls(source)
        # The lobe is stretched along a tangent measured from texture u of the primary coordinates,
        # which a mesh then has to carry.
        uneven = defaults['aniso'] or 'aniso' in effects or any(m.get('anisotropy', 0) for m in stack or [])
        tangent_slot = self.slot('') if stretched and uneven else None
        # Light scatters beneath the surface over the material's distance when any of it does.
        scattering = dwa and (defaults['subsAmt'] > 0 or 'subsAmt' in effects or bool(stack and supported(stack)))
        radius = max(0.0, float(source.get('subsurface_distance', 0))) if scattering else 0.0
        if radius > 0 and controls['subsurface_model'] == 2:
            # MoonRay's random walk, followed through the solid on the GPU as MoonRay follows it.
            flags |= MATERIAL_RANDOM_WALK
        elif radius > 0 and controls['subsurface_model'] != 0:
            self.note('the dipole subsurface model, shown as normalized diffusion', name)
        # A solid with an absorption distance takes its colour from the depth crossed.
        depth = 0.0
        if dwa and not source.get('thin_geometry'):
            try:
                medium = absorption.medium(material)
            except ValueError:
                medium = None
                self.note('absorption inside a material whose layers have different interiors', name)
            if medium is not None:
                inner = [m for m in medium['stack_medium'] if absorption.enabled(m)] if medium.get('stack_medium') else [medium]
                depth = float(inner[-1]['absorption_distance'])
        from .moonshine import passed_once, refraction_through
        values = (triple(defaults['diffCol']) + [min(1.0, max(0.0, float(defaults['metallic']))),
                  min(1.0, max(0.0, float(defaults['rough']))), max(1.0, ior)] + triple(defaults['lumiCol'])
                  + [float(defaults['diffAmt']), float(defaults['lumiAmt']), under, min(1.0, max(0.0, float(defaults['tranAmt'])))]
                  + triple(passed_once(source, defaults['tranCol']))
                  + [refraction_through(source, defaults['tranRough'])]
                  + [max(1.0, float(source.get('transmission_ior', source.get('ior', 1.5))))]
                  + [min(1.0, max(0.0, float(defaults[key]))) for key in ('coatAmt', 'coatRough', 'dissolve')]
                  + [float(source.get('bump_strength', .005)) if bumped else 0.0]
                  + [max(-1.0, min(1.0, float(defaults['aniso']))) if stretched else 0.0,
                     math.cos(controls['anisotropy_angle']), math.sin(controls['anisotropy_angle'])]
                  + [min(1.0, max(0.0, float(defaults['subsAmt']))) if radius > 0 else 0.0] + triple(defaults['subsCol'])
                  + [radius, depth, max(0.0, float(source.get('dispersion_abbe', 0))) if dwa else 0.0, min(1.0, max(0.0, weight))]
                  + triple(source.get('_back', [0.0, 0.0, 0.0])) + triple(source.get('_front_keep', [1.0, 1.0, 1.0]))
                  + [min(1.0, max(0.0, float(source.get('fuzz', 0.0))))] + triple(source.get('fuzz_color', [1.0, 1.0, 1.0]))
                  + [min(1.0, max(0.05, float(source.get('fuzz_roughness', 0.3)))), 1.0 if source.get('fuzz_absorbs') else 0.0]
                  # Clearcoat Bump Strength: how much of the bump and normal maps the coat takes (form 'M'); a MoonShine
                  # material's as MoonRay takes it (graph_coat_bump).
                  + [graph_coat_bump(source, lambda what: self.note(what, name))])
        if not all(math.isfinite(v) for v in values):
            raise ValueError('Material %s contains a non-finite number' % name)
        fog = material.get('_volume')
        toon = source.get('_toon') if not source.get('_hair') and not fog else None
        if toon:
            flags |= (MATERIAL_TOON_DIFFUSE if toon['diffuse'] else 0) | (MATERIAL_TOON_SPECULAR if toon['specular'] else 0)
        # MoonRay's iridescence (iridescence.surface): its record follows the others (form 'X').
        shimmer = source.get('_iridescence') if not source.get('_hair') and not fog else None
        if shimmer:
            flags |= MATERIAL_IRIDESCENT
        # The kit's shadow catcher (backplate.py): seen by the camera, its emission (the backplate photo) as much as it is
        # not shadowed; elsewhere its emission alone, unlit (form 'Z').
        catcher = material.get('shadow_catcher') if not source.get('_hair') and not fog else None
        if catcher:
            flags |= MATERIAL_SHADOW_CATCHER | (MATERIAL_CATCHER_MATTE if catcher.get('matte') else 0)
        # MoonRay's glitter (glitter_surface): its record follows the others (form 'c').
        flakes = source.get('_glitter') if not source.get('_hair') and not fog and not catcher else None
        if flakes:
            flags |= MATERIAL_GLITTER
        back = material.get('_back_index') if not source.get('_hair') and not fog else None
        if back is not None:
            flags |= MATERIAL_TWO_SIDED
        # Modo's Double Sided off: the camera does not see the faces' backs (not where a DwaTwoSidedMaterial gives the back
        # a material of its own, nor a fog's edge, nor hair).
        from .rdla import double_sided
        if getattr(self, 'sidedness', False) and back is None and not fog and not source.get('_hair') and not double_sided(material):
            flags |= MATERIAL_SINGLE_SIDED
        # A metal's edge colour, where it is not MoonRay's white (form 'i').
        edge = source.get('_metallic_edge') if (flags & MATERIAL_CONDUCTOR) and not source.get('_hair') and not fog else None
        if edge is not None and [round(float(v), 6) for v in edge] != [1.0, 1.0, 1.0]:
            flags |= MATERIAL_EDGE_COLOR
        else:
            edge = None
        # Its normal a direction in render space (an RgbToNormalMap fed a colour, graph_layers' world_normal; form 'i').
        if any(isinstance(layer, dict) and layer.get('world_normal') for layer in layers):
            flags |= MATERIAL_WORLD_NORMAL
        # Its clear coat's own normal map (form 'i').
        if any(isinstance(layer, dict) and layer.get('effect') == 'normalCoat' for layer in layers):
            flags |= MATERIAL_COAT_NORMAL
        # Overlapping dielectrics (dielectrics.py): its priority, while Render Settings has them on (moonlightipr_scene).
        priority = int(material.get('dielectric_priority') or 0) if not source.get('_hair') and not fog else 0
        if priority > 0:
            flags |= MATERIAL_PRIORITY
        if absent:
            flags |= MATERIAL_ABSENT
        record = struct.pack('<46f4I', *values, flags | (MATERIAL_HAIR if source.get('_hair') else 0) | (MATERIAL_VOLUME if fog else 0), start, len(self.layers) - start,
                             UV_SLOTS if tangent_slot is None else tangent_slot)
        if toon:
            # A toon material's two ramps, and the numbers that go with them.
            numbers = [float(c) for colour in toon['lit'] for c in colour] + [float(v) for v in toon['shine']] + [float(v) for v in toon['numbers']]
            # Then how many highlights follow (a hair toon has up to three), what the first is, and each one after it.
            more = toon.get('more', [])[:2]
            kinds = [float(v) for v in toon.get('lit_beyond', [0.0, 0.0, 0.0])] + [float(v) for v in toon.get('kind', [0.0, 0.0, 0.0, 0.0, 0.0])]
            later = [float(v) for entry in more for v in list(entry['shine']) + list(entry['numbers']) + list(entry['kind'])]
            if (len(numbers) != TOON_STEPS * 4 + 8 or len(kinds) != 8 or len(later) != len(more) * (TOON_STEPS + 13)
                    or not all(math.isfinite(v) for v in numbers + kinds + later)):
                raise ValueError('Material %s has a toon ramp that cannot be read' % name)
            record += struct.pack('<%df' % len(numbers), *numbers) + struct.pack('<I8f', len(more), *kinds) + struct.pack('<%df' % len(later), *later)
        fibre = source.get('_hair')
        if fibre:
            # A hair fibre's four lobes, for where the material is on curves.
            numbers = [float(v) for v in fibre['roughness'] + fibre['offset'] + fibre['tint'] + [fibre['azimuthal'], fibre['saturation']]]
            later = [float(v) for v in fibre['glint'] + [fibre['cuticle']]]
            numbers_checked = numbers + later
            if not all(math.isfinite(v) for v in numbers_checked):
                raise ValueError('Material %s contains a non-finite number' % name)
            record += struct.pack('<19f2I6f', *numbers, fibre['lobes'], fibre['fresnel'], *later)
        if fog:
            # An even fog in place of a surface: what it stops, what of that it scatters on, what it gives off, and which way.
            numbers = [float(v) for v in list(fog['extinction']) + list(fog['albedo']) + list(fog['emission']) + [fog['anisotropy']]]
            if not all(math.isfinite(v) for v in numbers):
                raise ValueError('Material %s contains a non-finite number' % name)
            # And, for a fog as thick as a grid says, the grid and the rows that take the scene into its unit cube.
            rows = [float(v) for v in fog.get('rows') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]]
            if len(rows) != 12 or not all(math.isfinite(v) for v in rows):
                raise ValueError('Material %s has an invalid volume transform' % name)
            # And the grid of the light it gives off, where it has one, with the rows into that grid's own cube.
            glow = [float(v) for v in fog.get('glow_rows') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]]
            if len(glow) != 12 or not all(math.isfinite(v) for v in glow):
                raise ValueError('Material %s has an invalid volume transform' % name)
            # And how it is lit (form 'd', moonlightipr_volumes.switches): without shadows, without the environment.
            # Rain on a grid too (form 'm'): an iridescent cloud is its VDB's density (moonlightipr_volumes.clouds).
            rain = fog.get('rain')
            record += struct.pack('<10fi12fi12fI', *numbers, self.grid(fog['grid']) if fog.get('grid') else -1, *rows,
                                  self.grid(fog['glow']) if fog.get('glow') and fog.get('grid') else -1, *glow,
                                  (int(fog.get('switches', 0)) & 3) | (FOG_RAIN if rain else 0)
                                  | ({1: FOG_RAIN_LOWER_ONLY, 2: FOG_RAIN_HIGHER_ONLY}.get(int(rain.get('bands', 0)), 0) if rain else 0))
            if rain:
                # Rain's drops (form 'j', Rainbows in rain): its rate, drop radius and spread, and the table they are
                # mixed from (rainbow/rainbow_phase.h, in MoonLightIPR's renderer).
                table = str(rain['table']).encode('utf-8')
                record += struct.pack('<3fI', float(rain['rate']), float(rain['radius']), float(rain['spread']), len(table)) + table
                # Its curtain (form 'l', rainbow/rain_overlay.h): 1 Infinite Depth, 2 Hide Drops (only where it is its own
                # curtain), its fade, world to its own frame, half sizes, and its sun's direction and irradiance.
                curtain = rain.get('curtain')
                flags = ((1 if rain.get('infinite') else 0) | (2 if rain.get('hide') else 0)) if curtain else 0
                curtain = curtain or {'curtain_to_local': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0], 'curtain_half': [1, 1, 1],
                                      'sun_direction': [0, 1, 0], 'sun_irradiance': [0, 0, 0]}
                numbers = [float(rain.get('feather') or 0.0)] + [float(v) for key in ('curtain_to_local', 'curtain_half', 'sun_direction', 'sun_irradiance')
                                                               for v in curtain[key]]
                if not all(math.isfinite(v) for v in numbers):
                    raise ValueError('Material %s has a rain curtain that cannot be read' % name)
                record += struct.pack('<I22f', flags, *numbers)
                # An iridescent cloud (form 'm', rainbow/cloud_depth.h): its edge droplets' radius (millimetres; 0: none),
                # its depth grid (-1: none) and the rows that take the scene into it, and how deep its core is.
                cloud = rain.get('cloud') or {}
                rows = [float(v) for v in cloud.get('rows') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]]
                numbers = [float(cloud.get('edge', 0.0))] + rows + [float(cloud.get('core_depth', 1.0))]
                if len(rows) != 12 or not all(math.isfinite(v) for v in numbers):
                    raise ValueError('Material %s has an iridescent cloud that cannot be read' % name)
                record += struct.pack('<fi12ff', numbers[0], self.grid(cloud['depth']) if cloud.get('depth') else -1, *rows, numbers[-1])
                # Oriented ice crystals (form 'n', dwIceCloud's Crystal Orientation): plates' and columns' shares, their
                # wobble in degrees, and their maps (rainbow/halo_maps.cpp); shares 0 and no file where there are none.
                halo = rain.get('halo') or {}
                numbers = [float(halo.get(key, default)) for key, default in (('plates', 0.0), ('columns', 0.0), ('wobble', 2.0))]
                if not all(math.isfinite(v) for v in numbers):
                    raise ValueError('Material %s has oriented ice crystals that cannot be read' % name)
                maps = str(halo.get('maps') or '').encode('utf-8')
                record += struct.pack('<3fI', *numbers, len(maps)) + maps
        if shimmer:
            # The lobe it tints (0 the specular, 1 the coat), its strength, exponent, thickness and its strength at 0 and
            # 90 degrees, then its colours from index 0 to 1.
            from .iridescence import IRIDESCENCE_STEPS
            numbers = [float(shimmer[key]) for key in ('strength', 'exponent', 'thickness', 'at0', 'at90')] + [float(v) for v in shimmer['table']]
            if len(shimmer['table']) != IRIDESCENCE_STEPS * 3 or not all(math.isfinite(v) for v in numbers):
                raise ValueError('Material %s has an iridescence that cannot be read' % name)
            record += struct.pack('<I%df' % len(numbers), int(shimmer['apply']), *numbers)
        if catcher:
            try:
                strength = min(max(float(catcher.get('strength', 1.0)), 0.0), 1.0)
            except (TypeError, ValueError):
                strength = 1.0
            record += struct.pack('<f', strength if math.isfinite(strength) else 1.0)
        if flakes:
            # Its seed, space and switches (1 compensate a reference space's stretch, 2 bounces see the average, 4 the
            # camera's flakes add to what is beneath), then its amount, randomness, density, jitter and level-of-detail
            # quality, styles A and B (frequency, size, roughness, colour) and the colour variation.
            numbers = [float(flakes[key]) for key in ('mask', 'randomness', 'density', 'jitter', 'lod_quality')]
            numbers += [float(v) for frequency, size, roughness, colour in flakes['styles'] for v in [frequency, size, roughness] + list(colour)]
            numbers += [float(v) for v in flakes['variation']]
            if len(numbers) != 20 or not all(math.isfinite(v) for v in numbers):
                raise ValueError('Material %s has a glitter that cannot be read' % name)
            switches = (1 if flakes['compensate'] else 0) | (2 if flakes['approximate'] else 0) | (4 if flakes['additive'] else 0)
            record += struct.pack('<iII20f', max(0, min(int(flakes['seed']), 2 ** 31 - 1)), int(flakes['space']), switches, *numbers)
        if back is not None:
            record += struct.pack('<I', int(back))
        if edge is not None:
            record += struct.pack('<3f', *[min(1.0, max(0.0, float(v))) for v in edge])
        if priority > 0:
            record += struct.pack('<I', min(priority, 1000))
        return record
