# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Automatic Presence Shadows, a choice in MoonRay's preferences (on unless turned off): a scene's see-through surfaces cast
shadows only as much as they are there wherever a material is cut out by a map, and solid ones where none is, MoonRay's
quicker default. While it is on, the Presence Shadows in Render Settings and each light's own are greyed and not read.
Without it a label's cut-out frame shades the surface under it, as MoonRay does in every mode."""
from . import options

# The Shader Tree's effects that take a surface away where their picture says so, both into the material's presence
# (graph.bindings).
CUTTING = ('stencil', 'dissolve')
# What of a MoonRay material says how much of it is there: its presence, but for these.
THERE = {'UsdPreviewSurface': 'opacity'}


def automatic():
    """Whether it is chosen. Not where the preferences cannot be read, outside Modo."""
    from .cache_folder import _setting
    return str(_setting('presence_shadows_auto', 'true', 'false')).lower() in ('true', '1')


def made_of(material):
    """What a material is drawn from: the rows of its Shader Tree stack, or itself, and the materials their graphs take in."""
    found = []
    for row in material.get('material_stack') or [material]:
        found.append(row)
        found += row.get('native_dependencies') or []
    return found


def cuts_out(material):
    """Whether a material, or one it is made of, is not wholly there: a Shader Tree Stencil or Dissolve layer (a tester's
    planets, 2026-12-28: clouds and air with a texture on Dissolve kept the light from the Earth in them, which was black
    where they let it be seen), a graph with something wired into a material's presence, or a material less than wholly
    there by its own value (Modo's Dissolve, no map: a tester's watch glass, 2026-11-29, cast a solid shadow; or a MoonRay
    material's Presence)."""
    return any(_cut(one) for one in made_of(material))


def _less(value):
    try:
        return float(value) < 1.0
    except (TypeError, ValueError):
        return False


def _cut(material):
    if _less(material.get('presence')) or _less((material.get('native_parameters') or {}).get(THERE.get(material.get('native_shader'), 'presence'))):
        return True
    layers = material.get('layers')
    if layers is None:
        layers = [{'effect': key} for key in material.get('textures', {})]
    if any(layer.get('effect') in CUTTING for layer in layers):
        return True
    graph = material.get('node_graph') or {}
    wired = False
    for row in list(graph.get('nodes', {}).values()) + list(graph.get('overrides') or []):
        key = THERE.get(row.get('type'), 'presence')
        parameters, inputs = row.get('parameters'), row.get('inputs')
        if parameters and key in parameters and _less(parameters[key]):
            return True
        if inputs and key in inputs:
            wired = True
    if wired and graph.get('shader_tree_transfer'):
        # A graph Move Shader Tree Textures made: its presence is wired as the Modo material's always is (its Dissolve), so it
        # cuts out where the Shader Tree's did, a Stencil or Dissolve layer, or where a node of someone else's drives it.
        from .shader_tree_transfer import ours
        found = graph.get('nodes', {})
        if any(node.get('type') == 'modo_texture' and (node.get('parameters') or {}).get('effect') in CUTTING for node in found.values()):
            return True
        return any(not ours(source, found.get(source)) for node in found.values()
                   for key, source in (node.get('inputs') or {}).items() if key == 'presence' and isinstance(source, str))
    return wired


def thin_glass(material):
    """Glass with Thin Geometry on that lets light through, whose shadow is lighter with the Source Override
    native.thin_glass_shadows (MoonRay's presence shadows carry it)."""
    try:
        return bool(material.get('thin_geometry')) and float(material.get('transmission', 0.0)) > 0.0
    except (TypeError, ValueError):
        return False


def in_use(scene):
    materials = list(scene.get('materials', {}).values())
    if any(cuts_out(material) for material in materials):
        return True
    from . import native
    return native.thin_glass_shadows() and any(thin_glass(one) for material in materials for one in made_of(material))


def render_values(scene):
    """The scene's render settings as the renderers are given them."""
    values = options.render_values(scene.get('render_settings', {}))
    if automatic():
        values['enable_presence_shadows'] = 1 if in_use(scene) else 0
    return values
