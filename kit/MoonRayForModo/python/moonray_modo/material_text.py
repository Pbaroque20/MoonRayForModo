# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Shader Tree material's lines of the scene's text (moonshine.emit_stack), kept from one writing to the next while the
material is the same one: an edit of a material writes the scene again, and working out the lines of a car's 24 materials was
nearly half of that. Taken again only where all they were made from is the same: the material, its place among the others, the
scene's colours and coordinates, the settings asked, and each texture as it is on disk now."""
import hashlib
import marshal
from collections import OrderedDict

from . import constant_maps, coordinates, graph, graph_bake, moonshine, native, procedurals, serialization, textures, working_space

# What was written, by what it was made from: (its lines, the displacements it noted, the textures it asked for with what it was
# given, the settings it asked for with how they stood). The newest MOST, the oldest let go first.
_KEPT = OrderedDict()
MOST = 2000
# Every material taken again worked out anew besides and compared (tests).
CHECK = False


def circumstances():
    """What every material's lines are made from besides itself, as they stand for the scene being written; None where the
    scene is not one that is written again and again (serialization.revision), of which nothing is kept."""
    if not serialization.keeping():
        return None
    try:
        return marshal.dumps((graph.BUMP_STEP, constant_maps.on(), sorted(coordinates.aliased()), textures.policy(), working_space.enabled(),
                              bool(graph_bake._FINAL.get()), procedurals.map_available(), native.surface_projections()), 2)
    except (ValueError, TypeError):
        return None


def _made_from(stack, tag, index, around):
    """What the lines are made from besides textures and settings, as a digest; None for a material that is not kept: one with
    MoonRay materials of its own in it, whose lines take in others and number on from them."""
    if around is None or any(row.get('native_shader') or row.get('node_graph') for row in stack):
        return None
    try:
        return hashlib.blake2b(marshal.dumps((stack, tag, index, graph.DISPLACEMENT is None), 2) + around, digest_size=16).digest()
    except (ValueError, TypeError):
        return None


def _written(stack, tag, index, lines, library, native_index):
    """moonshine.emit_stack, its maps that come to one colour everywhere given way to it (constant_maps)."""
    began, noted = len(lines), len(graph.DISPLACEMENT or ())
    moonshine.emit_stack(stack, tag, index, lines, library, native_index)
    lines[began:] = constant_maps.folded(lines[began:], [height for height, _ in (graph.DISPLACEMENT or ())[noted:]])


def _stands(textures_asked, settings_asked):
    try:
        return all(native.setting_stored(key) == value for key, value in settings_asked.items()) and all(
            textures.prepare(*asked) == given for asked, given in textures_asked)
    except (ValueError, OSError):
        return False  # An image gone, or no longer converted: said as the material is written.


def emit_stack(stack, tag, index, lines, library, native_index, around):
    """moonshine.emit_stack, its lines taken again where they would be the same. around: circumstances()."""
    key = _made_from(stack, tag, index, around)
    held = _KEPT.get(key) if key is not None else None
    if held is not None and _stands(held[2], held[3]):
        _KEPT.move_to_end(key)
        if CHECK:
            _compare(held, stack, tag, index, library, native_index)
        lines.extend(held[0])
        if held[1]:
            graph.DISPLACEMENT.extend(held[1])
        return
    if key is None:
        _written(stack, tag, index, lines, library, native_index)
        return
    began, noted, numbered = len(lines), len(graph.DISPLACEMENT or ()), list(native_index)
    with native.settings_asked() as settings, textures.asked() as asked:
        lost = textures.lost()
        _written(stack, tag, index, lines, library, native_index)
        lost = textures.lost() != lost
    if lost or numbered != native_index:
        return  # An image that is not there is looked for each time; and none numbers MoonRay materials here.
    _KEPT[key] = lines[began:], list((graph.DISPLACEMENT or ())[noted:]), list(asked), dict(settings)
    while len(_KEPT) > MOST:
        _KEPT.popitem(last=False)


def _compare(held, stack, tag, index, library, native_index):
    noted = graph.DISPLACEMENT
    lines, graph.DISPLACEMENT = [], None if noted is None else []
    try:
        _written(stack, tag, index, lines, library, list(native_index))
        if lines != held[0] or (graph.DISPLACEMENT or []) != held[1]:
            raise AssertionError('The lines kept of the material %r are not what it is written as' % tag)
    finally:
        graph.DISPLACEMENT = noted
