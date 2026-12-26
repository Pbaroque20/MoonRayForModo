# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Images on a native material's inputs, kept in its node graph.

The material's properties form and the graph editor both work on the one graph the material
stores: choosing an image in the form wires an image node to the input, and the graph editor
shows that node; wiring one in the editor shows in the form. Nothing here touches Modo.
"""
import copy
import os
import uuid
from . import nodes
from .file_inputs import file_parameter

# The inputs the form offers an image for, in the order they are usually reached for.
INPUTS = ('albedo', 'roughness', 'metallic', 'emission', 'transmission', 'transmission_color', 'clearcoat',
          'clearcoat_roughness', 'anisotropy', 'scattering_color', 'input_normal', 'presence')
# How far to the left of what they feed the nodes of an image are put, and how far below one another.
COLUMN, ROW = 260, 120


def reads_colour(kind, key):
    """Whether an input of a node holds a colour, whose image is read as sRGB (albedo, emission, a blend's layers). The rest
    are data: a number, a direction, and what a normal is made of."""
    return nodes.specs(kind).get(key, {}).get('type') in ('Rgb', 'Rgba') and nodes.category(kind) != 'normal'


def takes_normal(kind, key):
    """Whether an input of a node takes a normal: an image feeds it through a Normal Map node, which turns its colours into
    directions."""
    return nodes.specs(kind).get(key, {}).get('interface') == 'INTERFACE_NORMALMAP'


def takes_image(kind, key):
    """Whether an image can feed an input of a node (nodes.validate): any that takes a texture or a normal, not a
    material's or a displacement's."""
    spec = nodes.specs(kind)[key]
    return nodes.connectable(kind, key) and (spec['type'] != 'SceneObject*' or spec.get('interface') in ('INTERFACE_MAP', 'INTERFACE_NORMALMAP'))


def file_key(node):
    """The setting an image node keeps its image's file in: a node with one image file (image, ImageMap, ImageNormalMap,
    UsdUVTexture ...). None for any other: a triplanar map's six files, a material's flakes, an OpenVDB grid, a Modo Texture
    layer that is not an Image Map."""
    kind = node['type']
    if kind == 'OpenVdbMap' or (kind == 'modo_texture' and (node.get('parameters') or {}).get('kind', 'imageMap') != 'imageMap'):
        return None
    files = [key for key, spec in nodes.specs(kind).items() if file_parameter(spec)]
    return files[0] if len(files) == 1 else None


def offered(shader):
    """The inputs of a shader that an image can be chosen for in its form."""
    try:
        attributes = nodes.specs(shader)
    except ValueError:
        return []
    return [key for key in INPUTS if key in attributes and nodes.connectable(shader, key)]


def graph_of(settings):
    """The material's graph, or a new one holding just the material as it stands."""
    graph = settings.get('node_graph')
    if graph:
        return copy.deepcopy(graph)
    return nodes.new(settings.get('native_shader') or 'DwaBaseMaterial', copy.deepcopy(settings.get('native_parameters') or {}))


def source(graph, key):
    """The node an input reads its image from, looking through a normal map node; or None."""
    root = graph['nodes'][graph['root']]
    node = graph['nodes'].get(root.get('inputs', {}).get(key))
    if node is not None and node['type'] == 'normalmap':
        return graph['nodes'].get(node.get('inputs', {}).get('in'))
    return node


def image(settings, key):
    """What is wired to an input: ('image', path), ('node', type) for anything else, or None."""
    graph = settings.get('node_graph')
    if not graph or graph.get('root') not in graph.get('nodes', {}):
        return None
    node = source(graph, key)
    if node is None:
        return ('node', 'normalmap') if graph['nodes'][graph['root']].get('inputs', {}).get(key) else None
    values = node.get('parameters', {})
    if node['type'] == 'image':
        return ('image', values.get('file', ''))
    if node['type'] == 'ImageMap':
        return ('image', values.get('texture', ''))
    return ('node', node['type'])


def _invertible(node):
    """Whether a graph node has an Invert of its own (an image node's: one less the image)."""
    if not node:
        return False
    try:
        return 'invert' in nodes.specs(node['type'])
    except (ValueError, KeyError, TypeError):
        return False


def inverted(settings, key):
    """The Invert of the node an input reads its image from, as the graph editor shows it (True or False); None where
    nothing with an Invert is wired to it. The form shows it beside the input's image (the user, 2026-12-21: "show the
    invert option in the modo properties form reflecting what we have in moonshine")."""
    graph = settings.get('node_graph')
    if not graph or graph.get('root') not in graph.get('nodes', {}):
        return None
    node = source(graph, key)
    if not _invertible(node):
        return None
    held = (node.get('parameters') or {}).get('invert')
    if held is None:
        held = nodes.specs(node['type'])['invert'].get('default_value', False)
    return bool(held)


def set_inverted(settings, key, value):
    """The graph with the Invert of the node an input reads its image from set to value; None where nothing with an
    Invert is wired to it."""
    graph = graph_of(settings)
    if graph.get('root') not in graph.get('nodes', {}):
        return None
    node = source(graph, key)
    if not _invertible(node):
        return None
    node.setdefault('parameters', {})['invert'] = bool(value)
    return graph


def udim_tiles(path):
    """The tile numbers of a UDIM set (a file named with <UDIM>), sorted, as the kit finds them at render time
    (textures.source_tiles); [] where none are found; None for a file that is not a set."""
    path = str(path or '')
    if '<UDIM>' not in path:
        return None
    from .textures import source_tiles
    try:
        return sorted(source_tiles(os.path.expandvars(os.path.expanduser(path))))
    except (OSError, ValueError):
        return []


def udim_words(path):
    """A few words on a UDIM set: 'UDIM, 12 tiles (1001-1034)', 'UDIM, no tiles found'; None for a file that is not
    a set. A set of images reads as one file name, which said nothing of whether its tiles were there."""
    tiles = udim_tiles(path)
    if tiles is None:
        return None
    if not tiles:
        return 'UDIM, no tiles found'
    if len(tiles) == 1:
        return 'UDIM, 1 tile (%d)' % tiles[0]
    return 'UDIM, %d tiles (%d-%d)' % (len(tiles), tiles[0], tiles[-1])


def label(found):
    """A few words for the form about what an input reads; a UDIM set says so, with its tiles."""
    if found is None:
        return '(none)'
    kind, value = found
    if kind == 'image':
        name = os.path.basename(str(value).replace('\\', '/')) or '(image with no file)'
        words = udim_words(value)
        # Plain ASCII between them: the words go to a Modo form's choice list.
        return name + ' - ' + words if words else name
    return 'Graph: ' + value


def place(graph, column, row):
    """A spot to the left of the material for a new node."""
    x, y = graph['nodes'][graph['root']].get('position', [300, 50])
    return [x - COLUMN * column, y + ROW * row]


def set_image(settings, key, path):
    """The graph with an image on an input: the file of the image node already there, or a new
    image node wired to it."""
    graph = graph_of(settings)
    root = graph['nodes'][graph['root']]
    node = source(graph, key)
    path = str(path).replace('\\', '/')
    if node is not None and node['type'] == 'image':
        node.setdefault('parameters', {})['file'] = path
        return graph
    if node is not None and node['type'] == 'ImageMap':
        node.setdefault('parameters', {})['texture'] = path
        return graph
    row = INPUTS.index(key) if key in INPUTS else len(root.get('inputs', {}))
    identity = 'node_' + uuid.uuid4().hex[:12]
    normal = takes_normal(root['type'], key)
    graph['nodes'][identity] = {'type': 'image', 'parameters': {'file': path, 'srgb': reads_colour(root['type'], key)}, 'inputs': {},
                                'position': place(graph, 2 if normal else 1, row)}
    wired = identity
    if normal:
        # A normal map is read through a node that turns its colours into directions.
        wired = 'node_' + uuid.uuid4().hex[:12]
        graph['nodes'][wired] = {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': identity}, 'position': place(graph, 1, row)}
    root.setdefault('inputs', {})[key] = wired
    root.setdefault('parameters', {}).pop(key, None)
    return graph


def clear_image(settings, key):
    """The graph with nothing wired to an input. Nodes left feeding nothing are removed."""
    graph = graph_of(settings)
    root = graph['nodes'][graph['root']]
    if key not in root.get('inputs', {}):
        return graph
    # Only the nodes that fed this input are candidates; other unwired nodes are the user's.
    chain = [root['inputs'].pop(key)]
    inner = graph['nodes'].get(chain[0], {})
    if inner.get('type') == 'normalmap' and inner.get('inputs', {}).get('in'):
        chain.append(inner['inputs']['in'])
    for identity in chain:
        used = {value for node in graph['nodes'].values() for value in node.get('inputs', {}).values()}
        used |= {graph['root'], graph.get('displacement')}
        for layer in graph.get('overrides', []):
            used |= set(layer.get('inputs', {}).values()) | {layer.get('node')}
        node = graph['nodes'].get(identity)
        if node is not None and identity not in used and node['type'] in ('image', 'ImageMap', 'normalmap'):
            graph['nodes'].pop(identity)
    return graph
