# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Display filters in MoonLightIPR (the user, 2026-12-22: "make moonlightIPR support the display filters").

MoonLightIPR never runs MoonRay, which runs a scene's display filters as it renders. Its pictures go through the same
filters by the same code all the same: modo_display_filters.exe, which runs MoonRay's own over pictures already made
(denoised_filters, the film over MoonRay's denoised picture). Here is which of MoonLightIPR's pictures stands for each
render output a filter reads; live_filters.py runs them as MoonLightIPR renders."""
from . import entities
from .denoised_filters import is_beauty, sources

# The render outputs MoonLightIPR makes as MoonRay does (options.AOVS keys, its own too, moonlightipr_aovs), with the
# channels of its picture they are: a colour or a place whole ("-"), a number ("@1"), a pair ("@2"). Its normals are the
# world's, MoonRay's the camera's: turned ("@turn", channels()).
SAME = {'albedo': '-', 'emission': '-', 'environment_background': '-', 'normal': '@turn', 'position': '-',
        'alpha': '@1', 'depth': '@1', 'motion_vectors': '@2'}
# And those it makes nearly so: its light passes hold direct and indirect light together.
NEAR = {'diffuse_direct': ('moonlightipr_diffuse', 'Diffuse'), 'glossy_direct': ('moonlightipr_glossy', 'Glossy')}


def picture(name):
    """The MoonLightIPR picture that stands for a render output a filter reads, and its channels, or None."""
    if is_beauty(name):
        return 'beauty', '-'
    from . import options
    key = next((key for key, (label, _, _) in options.AOVS.items() if name in (key, label)), None)
    if key in SAME:
        return key, SAME[key]
    if key in NEAR:
        return NEAR[key][0], '-'
    return None


def channels(held, snapshot):
    """The channels as the filter program takes them (modo_display_filters.cpp): a turn with the camera's three axes in
    the world, the rows of its matrix."""
    if held != '@turn':
        return held
    matrix = (snapshot.get('camera') or {}).get('matrix') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]
    axes = []
    for row in range(3):
        axis = [float(v) for v in matrix[row * 4:row * 4 + 3]]
        size = sum(v * v for v in axis) ** .5 or 1.0
        axes += ['%.9g' % (v / size) for v in axis]
    return '@turn:' + ' '.join(axes)


def reads(snapshot, key):
    """What the display filter whose buffer is key is made from, through the filters it reads: ({render output: (picture,
    channels)}, the render outputs MoonLightIPR does not make)."""
    made, missing = {}, []
    for name in sorted(sources(snapshot).get(key, ())):
        stands = picture(name)
        if stands is None:
            missing.append(name)
        else:
            made[name] = stands
    return made, missing


def cannot(name, missing):
    return 'MoonLightIPR shows the beauty for %s: the filter reads %s, which only MoonRay and XPU2 make.' % (name, ' and '.join(missing))


def notices(scene):
    """What MoonLightIPR says of a scene's display filters: those it cannot show, and those it shows from a picture that is
    not quite MoonRay's."""
    said = []
    for entity in entities.display_filters(scene):
        made, missing = reads(scene, entities.filter_key(entity))
        if missing:
            said.append(cannot(entity['name'], missing))
            continue
        near = [label for stands, label in NEAR.values() if any(held[0] == stands for held in made.values())]
        if near:
            said.append('MoonLightIPR makes %s from its %s, direct and indirect light together; MoonRay reads the direct light alone.'
                        % (entity['name'], ' and '.join(near)))
    return said
