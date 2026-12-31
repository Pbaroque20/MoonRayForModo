# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rest positions for meshes (MoonRay's ref_P), for what reads a surface in reference space.

Glitter set to reference space places its flakes by each point's rest position, so that they stay on a surface as
it deforms rather than swim through it, and so does a node of MoonRay's library its picture: a projection, a noise, a
gradient. Without one MoonRay fails the material and draws it pink or black. A mesh's rest position is where its point
is before Modo's deformers move it: its base mesh, point for point. They are sent only where a material asks for them,
as a value at each point named ref_P, in the mesh's own space as its points are: a projection then stands to the mesh as
to one whose item is at the scene's origin, wherever the item goes. The renderers work the reference normal out from them, a
flat one for each polygon: where a node goes by it, the mesh's smooth ones at rest are sent beside them (ref_N)."""
from functools import lru_cache

from .serialization import ByContent

# The materials with glitter, and its reference space (MoonRay's default; the plugin starts glitter in object space).
GLITTERING = ('DwaBaseMaterial', 'DwaFabricMaterial', 'DwaMetalMaterial', 'DwaSkinMaterial', 'DwaSolidDielectricMaterial',
              'DwaToonMaterial', 'DwaVelvetMaterial_v2')
REFERENCE_SPACE = 5
NAME = 'ref_P'
NORMAL = 'ref_N'
# The rest normals worked out, by what the meshes hold: a scene is written again at every edit of something else.
_NORMALS = ByContent(4096)
# How the nodes of MoonRay's library ask for them: a switch of this name, or a setting's choice of one of these. And the two
# that say it otherwise: one always takes them, one to come to a surface's own tangent space.
SWITCH = 'use_reference_space'
CHOICES = ('reference', 'reference position', 'ref_P/ref_N')
ALWAYS = ('DeformationMap',)
TO_TANGENT = {'TransformSpaceMap': {'to_space': (5, 2)}}


@lru_cache(maxsize=None)
def asking(kind):
    """The settings by which a node of MoonRay's library asks for rest positions: {setting: (the value that does, the one it
    has where nothing is set)}."""
    from .map_library import catalog
    found = dict(TO_TANGENT.get(kind, {}))
    for key, spec in catalog().get(kind, {}).get('attributes', {}).items():
        if key == SWITCH:
            found[key] = (1, 0)
        for choice, number in (spec.get('enum') or {}).items():
            if choice in CHOICES:
                found[key] = (int(number), int(spec['default']))
    return found


def in_reference_space(kind, parameters):
    """Whether a material of this shader shows glitter in reference space with these settings, or a node of a graph works
    there."""
    parameters = parameters or {}
    if kind in GLITTERING:
        settings = {'glitter_space': (REFERENCE_SPACE, REFERENCE_SPACE)} if parameters.get('show_glitter') else {}
    else:
        settings = asking(kind)
    try:
        return kind in ALWAYS or any(int(parameters.get(key, unset)) == asks for key, (asks, unset) in settings.items())
    except (TypeError, ValueError):
        return False


def _asks(material, seen, nodes_alone=False):
    """Whether a material asks for rest positions: itself, a node of its graph, a layer of its stack or a material it takes
    in. nodes_alone: whether one of their nodes does."""
    if not isinstance(material, dict) or id(material) in seen:
        return False
    seen.add(id(material))
    if not nodes_alone and in_reference_space(material.get('native_shader'), material.get('native_parameters')):
        return True
    graph = material.get('node_graph') or {}
    if any(in_reference_space(node.get('type'), node.get('parameters')) for node in (graph.get('nodes') or {}).values()
           if not (nodes_alone and node.get('type') in GLITTERING)):
        return True
    return any(_asks(layer, seen, nodes_alone) for layer in (material.get('material_stack') or []) + (material.get('native_dependencies') or []))


def wanted(materials):
    """Whether any of the scene's materials (as host.snapshot reads them) asks for rest positions."""
    seen = set()
    return any(_asks(material, seen) for material in (materials or {}).values())


def tags(materials):
    """The tags of the materials that ask for rest positions: the meshes they are on (on) are sent with them, and no others. Given to every
    mesh of the scene, one projection in reference space on one part of a car had each of its meshes sent again, and made again by XPU2."""
    return {tag for tag, material in (materials or {}).items() if _asks(material, set())}


def on(mesh, tags, materials):
    """Whether a mesh wears one of these materials. A tag without a material of its own wears the base material."""
    from . import face_tags
    return bool(tags) and any((tag if tag in materials else '') in tags for tag in face_tags.worn(mesh))


def facing(materials):
    """The tags of the materials with a node in reference space: the meshes they are on are sent with rest normals. (Not for
    glitter alone, whose flakes keep the turn they had.)"""
    return {tag for tag, material in (materials or {}).items() if _asks(material, set(), True)}


def with_rest_normals(mesh):
    """A mesh that has its rest positions with its normals at rest, smoothed as its own are. As it is where they say nothing
    more than the positions do: a subdivision surface, cut finely, and one that is not smoothed; and where its normals are
    its own (Modo's vertex normals), of which nobody knows how they stood at rest."""
    rest = ((mesh.get('point_attributes') or {}).get(NAME) or {}).get('values')
    if rest is None or mesh.get('subdivision') or not mesh.get('smooth', True) or NORMAL in (mesh.get('corner_attributes') or {}):
        return mesh
    from . import geometry, options, rows
    from .scene_digest import content
    settings = options.object_values(mesh.get('geometry_settings', {}))
    declared = mesh.get('material_smoothing') or {}
    if mesh.get('normals') and not declared and not (settings['override'] and settings['normal_override']):
        return mesh
    key = (content(rest), content(mesh['faces']), content(mesh['face_materials']) if mesh.get('face_materials') else mesh.get('material', ''),
           tuple(sorted(declared.items())), settings['override'], settings['normal_override'], settings['smoothing_angle'])
    held = _NORMALS.get(key, rest)
    if held is None:
        still = {name: value for name, value in mesh.items() if name != 'normals'}
        normals = geometry.prepare(dict(still, vertices=rest)).get('normals')
        if normals is None:
            made = rows.smooth_normals(rest, mesh['faces'])
            normals = made[0] if made is not None else None
        _NORMALS.put(key, rest, normals)
        held = (normals,)
    if held[0] is None:
        return mesh
    return dict(mesh, corner_attributes=dict(mesh.get('corner_attributes') or {}, **{NORMAL: {'kind': 'vec3', 'values': held[0]}}))


def with_rest(mesh):
    """A mesh that was read without rest positions, its points as rendered serving: without any the material is pink."""
    held = mesh.get('point_attributes') or {}
    if NAME in held:
        return mesh
    return dict(mesh, point_attributes=dict(held, **{NAME: {'kind': 'vec3', 'values': mesh['vertices']}}))


def read(item, count):
    """A mesh item's rest positions: its base mesh's points, before deformers, in its own space; None where the base
    mesh has not the same number of points as the mesh rendered (a deformer that adds or takes away points)."""
    import lx
    import modo
    from . import mesh_reader
    base = modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item, 'read')
    if base.PointCount() != count:
        return None
    whole = mesh_reader.read(base)
    if whole is not None and len(whole.vertices) == count:
        # The adapter's run of numbers as it is (rows.Rows): made into a list a point at a time, the binary scene file
        # and the scene's digest lost their quick ways with it.
        return whole.vertices
    points = lx.object.Point(base.PointAccessor())
    found = []
    for index in range(count):
        points.SelectByIndex(index)
        found.append(list(points.Pos()))
    return found
