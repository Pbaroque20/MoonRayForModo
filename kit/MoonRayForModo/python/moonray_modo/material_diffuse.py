# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonRay material's main colour and Modo's diffuse colour, the channel Traditional and Principled materials share and
Modo's viewport draws, kept the same. Once linked (LINKED in its settings: from when it is made, or from a colour written
to it) a material's colour is its diffuse, read from the channel (properties.read), so that undoing either undoes both in
one step: a colour edited in its form or graph goes to the diffuse in the command that writes it, and a diffuse edited in
Modo needs nothing written. A material of a scene saved before this keeps both colours until one is edited
(moonray_material_properties). A map wired into the colour leaves the colour's own value, and so the diffuse, as they are."""
import json

from . import material_override, node_defaults, properties, shader_library

COLOURS = ('albedo', 'color', 'metallic_color', 'diffuse_color')
AXES = 'RGB'
LINKED = 'diffuse_linked'
_KEYS = {}


def colour_key(shader):
    """Which attribute of a material is the one that follows the diffuse, or None."""
    if shader not in _KEYS:
        attributes = shader_library.catalog().get(shader, {}).get('attributes', {})
        _KEYS[shader] = next((key for key in COLOURS if attributes.get(key, {}).get('type') == 'Rgb'), None)
    return _KEYS[shader]


def same(a, b):
    return a is not None and b is not None and all(abs(float(x) - float(y)) < 1e-5 for x, y in zip(a, b))


def stored_colour(settings):
    """(attribute, its value or None) of settings as they render; (None, None) for a material without such a colour."""
    settings = material_override.effective(settings)
    key = colour_key(settings.get('native_shader') or '')
    if key is None:
        return None, None
    value = (settings.get('native_parameters') or {}).get(key)
    return key, list(value[:3]) if isinstance(value, (list, tuple)) and len(value) >= 3 else None


def with_colour(settings, key, value):
    """Settings with this colour, in the graph's output node too: it is the same material."""
    settings = dict(settings)
    settings['native_parameters'] = dict(settings.get('native_parameters') or {}, **{key: list(value)})
    graph = settings.get('node_graph')
    if graph and graph.get('root') in graph.get('nodes', {}):
        graph = dict(graph, nodes=dict(graph['nodes']))
        root = dict(graph['nodes'][graph['root']])
        root['parameters'] = dict(root.get('parameters') or {}, **{key: list(value)})
        graph['nodes'][graph['root']] = root
        settings['node_graph'] = graph
    return settings


def _output(settings):
    """(the graph's output node or None, the shader it is) of settings as they render."""
    graph = settings.get('node_graph')
    return (graph or {}).get('root'), material_override.effective(settings).get('native_shader') or ''


def on_new_output(item, settings):
    """Settings about to be written. A linked material reads its colour from the diffuse, so an output that sets no colour
    of its own would take the last output's: it starts on its own default, which then goes to the diffuse."""
    try:
        before = json.loads(item.readTag(properties.TAG))
    except (LookupError, RuntimeError, ValueError, TypeError):
        return settings
    if not isinstance(before, dict) or not before.get(LINKED):
        return settings
    node, shader = _output(settings)
    held_node, held_shader = _output(before)
    if shader == held_shader and not (node and held_node and node != held_node):
        return settings
    key, value = stored_colour(settings)
    if key is None or value is not None:
        return settings
    return with_colour(settings, key, node_defaults.start(shader, key, shader_library.catalog()[shader]['attributes'][key]))


def diffuse(item):
    return [float(item.channel('diffCol.' + axis).get()) for axis in AXES]


def converted(settings):
    """Whether settings hold a graph Shader Tree -> MoonShine made (shader_tree_transfer): its colour is the Shader Tree's
    as it renders, Modo's Diffuse Color times its Diffuse Amount, while Modo's own channels stay as they were for
    MoonShine -> Shader Tree to find. Linked, the conversion wrote that product into the Diffuse Color and kept the
    amount, so each Convert and Revert darkened the material by its Diffuse Amount again (the materials soak and
    tools/probe_cl_convert_revert_twice.py, 2026-11-30: 0.5, then 0.2, then 0.08 at Diffuse Amount 0.4)."""
    return bool(((settings or {}).get('node_graph') or {}).get('shader_tree_transfer'))


def to_diffuse(item, settings):
    """The material's colour, as just written, into its diffuse. Whether it has one, and so is linked from now on."""
    if not properties.is_material(item) or converted(settings):
        return False
    value = stored_colour(settings)[1]
    if value is None:
        return False
    if not same(value, diffuse(item)):
        for axis, part in zip(AXES, value):
            item.channel('diffCol.' + axis).set(float(part))
    return True


def read_linked(item, settings):
    """Settings as read, a linked material's colour being its diffuse as it stands."""
    if not settings.get(LINKED) or converted(settings):
        return settings
    key = colour_key(settings.get('native_shader') or '')
    return with_colour(settings, key, diffuse(item)) if key else settings


def differs(item):
    """Whether the diffuse and the material's colour are not the same."""
    key, value = stored_colour(properties.read(item))
    return key is not None and not same(value, diffuse(item))


def from_diffuse(item):
    """The diffuse into the material's colour. Whether that changed anything."""
    if item.id in properties.LIVE or not differs(item):
        return False
    settings = properties.read(item)
    properties.write(item, with_colour(settings, stored_colour(settings)[0], diffuse(item)))
    return True
