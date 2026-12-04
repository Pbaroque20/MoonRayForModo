# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Automatic Presence Shadows, a choice in MoonRay's preferences (on unless turned off): a scene's see-through surfaces cast
shadows only as much as they are there wherever a material is cut out by a map, and solid ones where none is, MoonRay's
quicker default. While it is on, the Presence Shadows in Render Settings and each light's own are greyed and not read.
Without it a label's cut-out frame shades the surface under it, as MoonRay does in every mode."""
from . import options


def automatic():
    """Whether it is chosen. Not where the preferences cannot be read, outside Modo."""
    from .cache_folder import _setting
    return str(_setting('presence_shadows_auto', 'true', 'false')).lower() in ('true', '1')


def cuts_out(material):
    """A Shader Tree Stencil layer, a graph with something wired into a material's presence, or a material less than
    wholly there by its own value (Modo's Dissolve, no map: a tester's watch glass, 2026-11-29, cast a solid shadow)."""
    try:
        if float(material.get('presence', 1.0)) < 1.0:
            return True
    except (TypeError, ValueError):
        pass
    layers = material.get('layers')
    if layers is None:
        layers = [{'effect': key} for key in material.get('textures', {})]
    if any(layer.get('effect') == 'stencil' for layer in layers):
        return True
    graph = material.get('node_graph') or {}
    if graph.get('shader_tree_transfer'):
        # A graph Move Shader Tree Textures made: its presence is wired as the Modo material's always is (its Dissolve),
        # so it cuts out where the Shader Tree's did, a Stencil layer, or where a node of someone else's drives it.
        from .shader_tree_transfer import ours
        found = graph.get('nodes', {})
        if any(node.get('type') == 'modo_texture' and (node.get('parameters') or {}).get('effect') == 'stencil' for node in found.values()):
            return True
        return any(not ours(source, found.get(source)) for node in found.values()
                   for key, source in (node.get('inputs') or {}).items() if key == 'presence' and isinstance(source, str))
    rows = list(graph.get('nodes', {}).values()) + list(graph.get('overrides') or [])
    return any('presence' in (row.get('inputs') or {}) for row in rows)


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
    return native.thin_glass_shadows() and any(thin_glass(material) for material in materials)


def render_values(scene):
    """The scene's render settings as the renderers are given them."""
    values = options.render_values(scene.get('render_settings', {}))
    if automatic():
        values['enable_presence_shadows'] = 1 if in_use(scene) else 0
    return values
