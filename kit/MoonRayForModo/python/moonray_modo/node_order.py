# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The order a node's inputs are listed in, on the node in MoonShine and in its properties (the user, 2026-12-30: "we also still have
nodes that have their main input somewhere in the middle instead of on top of the list"): what the node works on first, the rest
by name as before, and numbers as they count, input2 before input10."""
import re

# The six sides of a triplanar projection: the ones that are used by the others too where it has three, or one, come first.
SIDES = ('number_of_textures',) + tuple('%s_%s_texture' % (side, axis) for side in ('positive', 'negative') for axis in 'xyz')
# What a kind of node works on, where its names do not say so by themselves.
KINDS = {
    'AxisAngleMap': ('input_vector', 'rotation_axis', 'angle'),
    'BlendMap': ('color_A', 'color_B', 'blend_amount'),
    'DistortNormalMap': ('input_normals', 'input_U', 'input_V'),
    'FloatToRgbMap': ('R', 'G', 'B'),
    'HairMap': ('base_color', 'tip_color'),
    'ImageNormalMap': ('tangent_space_normal_texture',),
    'LODMap': ('near_value', 'far_value'),
    'NoiseMap_v2': ('color_A', 'color_B'),
    'OpMap': ('op1', 'op1_factor', 'op2', 'op2_factor', 'operation'),
    'ProjectTriplanarMap': SIDES,
    'ProjectTriplanarMap_v2': SIDES,
    'ProjectTriplanarNormalMap': SIDES,
    'ProjectTriplanarNormalMap_v2': SIDES,
    'ToonMap': ('fill_color', 'outline_color', 'crease_color'),
    'TwoSidedMap': ('front_color', 'back_color'),
    'UsdPreviewSurface': ('diffuseColor',),
    'UsdUVTexture': ('file', 'st'),
}
# The names MoonRay's shaders give it.
MAIN = ('texture', 'input', 'input_color', 'in', 'color', 'choice', 'input_normal', 'input_vector', 'vector', 'height',
        'input_A', 'input_B', 'color_A', 'color_B', 'color_a', 'color_b')


def counted(key):
    """A name to sort by, its numbers by their worth."""
    return [(0, int(part), '') if part.isdigit() else (1, 0, part) for part in re.split(r'(\d+)', key) if part]


def ordered(kind, keys, material=False):
    """A node's inputs in the order they are shown. A material's keep theirs, that of its form in Modo; only their numbers count."""
    keys = list(keys)
    if material:
        by_name = sorted(keys)
        return sorted(keys, key=counted) if keys == by_name else keys
    first = KINDS.get(kind, MAIN)
    main = {key: place for place, key in enumerate(first)}
    return sorted(keys, key=lambda key: (main.get(key, len(main)), counted(key)))
