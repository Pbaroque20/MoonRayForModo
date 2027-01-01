# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo 16.1 scene sampling. Call only from Modo's main/UI thread."""
import math
import lx
import lxu.utils
import lxifc
import modo
from . import properties, options, coordinates, face_tags
from . import shader_tree_masks


# The channels read during one reading of the scene (held_channels, snapshot): each item's channel asked once. Walking
# each material's Shader Tree stack asked the masks above it again for every material and every layer: on a tester's
# scene 15,044 reads were of 2,091 channels. Held for the one reading only, so nothing read is ever stale.
_CHANNELS = None
_MISSING = object()


class held_channels:
    """with held_channels(): channel() reads each item's channel once until the outermost one ends."""
    _depth = 0

    def __enter__(self):
        global _CHANNELS
        if held_channels._depth == 0:
            _CHANNELS = {}
        held_channels._depth += 1
        return self

    def __exit__(self, *exc):
        global _CHANNELS
        held_channels._depth = max(0, held_channels._depth - 1)
        if held_channels._depth == 0:
            _CHANNELS = None
        return False


def channel(item, name, default=None):
    held = _CHANNELS
    if held is not None:
        try:
            key = (item.id, name)
        except Exception:
            key = None
        if key is not None:
            value = held.get(key, held)
            if value is held:
                found = item.channel(name)
                value = held[key] = found.get() if found is not None else _MISSING
            return default if value is _MISSING else value
    value = item.channel(name)
    return value.get() if value is not None else default


def color(item, prefix, default=(1, 1, 1)):
    return [float(channel(item, prefix + '.' + axis, default[i])) for i, axis in enumerate('RGB')]


def _camera_motion(camera):
    """A camera's own Rotation Motion Blur and Rotation Motion Keys (camera_motion.snapshot_values); the defaults
    where they cannot be read."""
    from . import camera_motion
    try:
        return camera_motion.snapshot_values(camera)
    except Exception:
        return dict(camera_motion.DEFAULTS)


def world_matrix(item, time=None):
    """The item's world matrix now, or at time (seconds) where given."""
    held = getattr(item, '__dict__', {}).get('held_matrix')
    if held is not None:
        # A Texture Locator an environment graph's node stands in for (shader_tree_environment.Stand).
        return list(held)
    rows =lx.object.Matrix(item.channel('worldMatrix').get() if time is None else item.channel('worldMatrix').get(time)).Get4()
    return [float(value) for row in rows for value in row]


def places(document, time):
    """world_matrix for many items at one time (seconds), as a function of the item: what they hang on is worked out once for
    them all, where world_matrix has Modo work it out again for each (228 parts of a car at 16 moments: 0.56 s)."""
    read = lx.object.ChannelRead(lx.object.Scene(document).Channels(None, float(time)))

    def place(item):
        held = getattr(item, '__dict__', {}).get('held_matrix')
        if held is not None:
            return list(held)
        raw = lx.object.Item(item)
        return [float(value) for row in lx.object.Matrix(read.ValueObj(raw, raw.ChannelLookup('worldMatrix'))).Get4() for value in row]
    return place


def subdivision_creases(mesh, faces):
    """Modo's subdivision weights on a subdivided mesh's edges and points, as MoonRay's creases: (a, b, sharpness) for
    each weighted edge of faces, and (point, sharpness) for each weighted point, by point index. A weight of 1 (100%)
    is a sharpness of 10, as sharp as MoonRay's creases go; the importer reads them back the same way (rdl_import). None
    of either for a mesh without a Subdivision weight map."""
    map_id = first_map(mesh, lx.symbol.i_VMAP_SUBDIV)
    if map_id is None:
        return [], []
    held = creases_natively(mesh, map_id, faces)
    if held is not None:
        return held
    points = lx.object.Point(mesh.PointAccessor())
    edge = lx.object.Edge(mesh.EdgeAccessor())
    value = lx.object.storage('f', 1)
    ids = {}

    def point_id(index):
        if index not in ids:
            points.SelectByIndex(index)
            ids[index] = points.ID()
        return ids[index]

    creases, seen = [], set()
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            pair = (min(a, b), max(a, b))
            if pair in seen:
                continue
            seen.add(pair)
            try:
                edge.SelectEndpoints(point_id(pair[0]), point_id(pair[1]))
                found = edge.MapValue(map_id, value)
            except (LookupError, RuntimeError):
                continue
            weight = value.get()[0] if found else 0.0
            if weight > 0:
                creases.append((pair[0], pair[1], min(1.0, weight) * 10.0))
    corners = []
    for index in sorted({v for face in faces for v in face}):
        try:
            points.Select(point_id(index))
            found = points.MapValue(map_id, value)
        except (LookupError, RuntimeError):
            continue
        weight = value.get()[0] if found else 0.0
        if weight > 0:
            corners.append((index, min(1.0, weight) * 10.0))
    return creases, corners


def creases_natively(mesh, map_id, faces):
    """subdivision_creases() by the geometry adapter in one call (native-modo/subdivision_creases.cpp); None where it
    cannot."""
    import ctypes
    from array import array
    from . import mesh_reader, rows
    library = mesh_reader.bridge()
    reader = getattr(library, 'MR_subdivision_creases', None) if library is not None else None
    if reader is None:
        return None
    try:
        address = mesh.__peekobj__()
    except AttributeError:
        return None
    corners = rows.corners(faces)
    corners = corners if corners is not None and corners.typecode in ('I', 'i', 'L', 'l') and corners.itemsize == 4 else array('I', (v for face in faces for v in face))
    counts = rows.counts(faces)
    counts = counts if counts is not None and counts.itemsize == 4 else array('i', map(len, faces))
    room = len(corners)
    edges, edge_weights = array('i', bytes(8 * room)), array('f', bytes(4 * room))
    points, point_weights = array('i', bytes(4 * room)), array('f', bytes(4 * room))
    made = (ctypes.c_longlong * 2)()
    pointer = ctypes.c_void_p
    reader.argtypes = [pointer, pointer, pointer, pointer, ctypes.c_longlong, pointer, pointer, ctypes.c_longlong,
                       pointer, pointer, ctypes.c_longlong, pointer]
    reader.restype = ctypes.c_char_p
    address_of = rows._address
    if reader(pointer(address), pointer(int(map_id)), pointer(address_of(corners) if room else None), pointer(address_of(counts) if len(counts) else None),
              len(counts), address_of(edges) if room else None, address_of(edge_weights) if room else None, room,
              address_of(points) if room else None, address_of(point_weights) if room else None, room, ctypes.addressof(made)):
        return None
    # As the slow reading makes them: a weight of 1 (100%) a sharpness of 10.
    creases = [(edges[2 * k], edges[2 * k + 1], min(1.0, edge_weights[k]) * 10.0) for k in range(made[0])]
    return creases, [(points[k], min(1.0, point_weights[k]) * 10.0) for k in range(made[1])]


def maps_of(mesh, map_type, name=None):
    """A mesh's vertex maps of a kind (those of a name, where one is given), by name: [(name, id)]."""
    accessor = lx.object.MeshMap(mesh.MeshMapAccessor())
    if not accessor.test():
        return []
    found = []
    class Maps(lxifc.Visitor):
        def vis_Evaluate(self):
            if accessor.Type() == map_type and (not name or str(name).startswith('@index:') or accessor.Name() == name):
                found.append((accessor.Name(), int(accessor.ID())))
    visitor = Maps()
    accessor.Enumerate(lx.symbol.iMARK_ANY, visitor, 0)
    return sorted(found)


def first_map(mesh, map_type, name=None):
    found = maps_of(mesh, map_type, name)
    index=int(name.split(':',1)[1]) if str(name).startswith('@index:') else 0
    return found[index][1] if len(found)>index else None


def first_uv_maps(mesh):
    """For a mesh read a polygon at a time, the UV maps an image that names none tries, in order, for each material's
    polygons: {tag: [map ids]}. As mesh_reader.Mesh.first_uvs chooses for a mesh the adapter reads."""
    from . import mesh_reader
    maps = maps_of(mesh, lx.symbol.i_VMAP_TEXTUREUV)
    polygons = lx.object.Polygon(mesh.PolygonAccessor())
    tags = lx.object.StringTag(polygons)
    worn, valid = [], [[] for _ in maps]
    for index in range(mesh.PolygonCount()):
        polygons.SelectByIndex(index)
        try:
            worn.append(tags.Get(lx.symbol.i_POLYTAG_MATERIAL) or '')
        except LookupError:
            worn.append('')
        for held, (_, which) in zip(valid, maps):
            # (One map alone is tried whatever it covers.)
            held.append(1 if len(maps) == 1 or corner_values(polygons, which, polygons.VertexCount(), 2) else 0)
    orders = mesh_reader.first_maps(range(len(maps)), [name for name, _ in maps], valid, worn)
    return {tag: [maps[which][1] for which in order] for tag, order in orders.items()}


def corner_values(polygons, map_id, count, dimension):
    if map_id is None:
        return []
    storage = lx.object.storage()
    storage.setType('f')
    storage.setSize(dimension)
    values = []
    for corner in range(count):
        try:
            # Missing per-corner data returns false without raising. The storage
            # buffer is then untouched and must never be exported or hashed.
            if not polygons.MapEvaluate(map_id, polygons.VertexByIndex(corner), storage):
                return []
            values.append(list(storage.get()))
        except LookupError:
            return []
    return values


def dicing_view(scene, identity, width, height, pixel_aspect, warnings, time=None):
    """The camera chosen to work adaptive tessellation out for: {'entity': id} for a MoonRay camera item, a Modo
    camera's view framed as the render camera's is, or None for the render camera itself or one that is gone."""
    try:
        item = scene.item(identity)
    except LookupError:
        warnings.append('The dicing camera chosen is no longer in the scene; the render camera is used.')
        return None
    from .entities import class_of
    if item.type != 'camera' or class_of(item) is not None:
        return {'entity': item.id}
    if item.id == scene.renderCamera.id and time is None:
        return None
    projection = channel(item, 'projType', 'persp')
    if projection not in ('persp', 'ortho'):
        warnings.append('The dicing camera %s has a projection MoonRay does not dice for; the render camera is used.' % item.name)
        return None
    from .camera import framing, offsets, ortho_width as seen_across
    aperture_x, moonray_pixel_aspect = framing(width, height, float(channel(item, 'apertureX', .036)), float(channel(item, 'apertureY', .024)),
                                               pixel_aspect, channel(item, 'filmFit', 'fill'))
    ortho_width = float(properties.read(item).get('ortho_width', seen_across(aperture_x, channel(item, 'focusDist', 4), channel(item, 'focalLen', .05))))
    return {'matrix': world_matrix(item, time), 'identity': item.id, 'projection': projection, 'ortho_width': ortho_width,
            'film_offset': offsets(float(channel(item, 'offsetX', 0)), float(channel(item, 'offsetY', 0)), projection, aperture_x, ortho_width, pixel_aspect),
            'pixel_aspect': moonray_pixel_aspect, 'focal_mm': float(channel(item, 'focalLen', .05)) * 1000, 'film_mm': aperture_x * 1000}


def rendered_view(scene):
    """The camera the renderers render through (rendered_camera) as the reading frames it (snapshot's 'camera': its
    matrix, lens, film and its offset), and the picture's width over its height: (camera, aspect). None without a
    camera, or for one whose projection is neither perspective nor orthographic."""
    camera = rendered_camera(scene)
    if camera is None:
        return None
    projection = channel(camera, 'projType', 'persp')
    if projection not in ('persp', 'ortho'):
        return None
    width, height = picture_size(scene, camera)
    pixel_aspect = float(channel(scene.renderItem, 'pAspect', 1))
    if channel(camera, 'resOverride', 0):
        pixel_aspect = float(channel(camera, 'pAspect', pixel_aspect))
    from .camera import framing, offsets, ortho_width as seen_across
    aperture_x, moonray_pixel_aspect = framing(width, height, float(channel(camera, 'apertureX', .036)), float(channel(camera, 'apertureY', .024)),
                                               pixel_aspect, channel(camera, 'filmFit', 'fill'))
    ortho_width = float(properties.read(camera).get('ortho_width', seen_across(aperture_x, channel(camera, 'focusDist', 4), channel(camera, 'focalLen', .05))))
    return ({'matrix': world_matrix(camera), 'projection': projection, 'ortho_width': ortho_width, 'pixel_aspect': moonray_pixel_aspect,
             'film_offset': offsets(float(channel(camera, 'offsetX', 0)), float(channel(camera, 'offsetY', 0)), projection, aperture_x, ortho_width, pixel_aspect),
             'focal_mm': float(channel(camera, 'focalLen', .05)) * 1000, 'film_mm': aperture_x * 1000},
            float(width) / float(height or 1))


def painted_wanted(result):
    """The names of the weight and colour maps something in the scene reads (vertex_maps.named_in): a material's (a
    Weight Map Texture, a graph's attribute reader, a MoonRay material brought in from a scene file) or a primitive
    attribute output's. Only those maps are read from the meshes and sent to the engines."""
    from . import vertex_maps
    try:
        outputs = [entry.get('expression') for entry in properties.scene_settings().get('custom_aovs') or [] if isinstance(entry, dict)]
    except Exception:
        outputs = []
    return vertex_maps.named_in(result.get('materials') or {}, result.get('native_materials') or {}, outputs)


def maps_newly_wanted(wanted, meshes):
    """Whether the scene now reads a map (wanted, painted_wanted) that a mesh has but was read without: its meshes are
    to be read again."""
    for mesh in meshes or []:
        has = set(mesh.get('_vertex_maps') or ()) & wanted
        if has and has - set(mesh.get('point_attributes') or {}) - set(mesh.get('corner_attributes') or {}):
            return True
    return False


def tension_maps(materials):
    """The Tension layers' weight maps the materials read (tension.wanted), and whether a Variation by Mesh Part is read:
    what has a mesh read with more than its points (its base points, its polygons' Parts)."""
    from . import tension
    from .occlusion import reads
    from .procedurals import VARIATION_PART_MAP
    return sorted(tension.wanted(materials)[0]) + (['parts'] if reads(materials, VARIATION_PART_MAP) else [])


def command_running():
    """Whether Modo is in the middle of a command (lx.service.Command().CurrentExecDepth()). A command that opens a
    dialog or a menu (Modo's own, or the kit's) runs Qt's event loop inside itself, and the preview's timers fire there:
    the scene read or written while the command is halfway through (a light being replaced by its conversion, a Shader
    Tree layer's effect switched, the render camera changed). With realtime on, Modo crashed on such edits and not
    without it (a tester, 2026-11-29; he: "a timing discrepancy with modo and the scene update"). False where it cannot
    be told."""
    try:
        return lx.service.Command().CurrentExecDepth() > 0
    except Exception:
        return False


def without_cache_fur(found):
    """The render cache's strands of an item whose fur the kit grows itself, let go: the cache can give an item's fur too
    (Modo's own fibres cut into straight pieces, each as wide at its tip as at its root), and with both the fur was there
    twice (the geometry soak's 0.35 m fur, round 54: a solid block in MoonLightIPR, too dark in MoonRay and XPU2). The
    grown fur is the one that tapers as Modo's does."""
    grown = {str(entry.get('source_item') or '') for entry in found if '|fur|' in str(entry.get('identity', ''))}
    return [entry for entry in found if not (entry.get('kind') == 'curves' and '|extra|' in str(entry.get('identity', ''))
                                             and str(entry.get('source_item') or '') in grown)]


def evaluated_extras(found, scene, warnings, data=None, lines=None, again=None, told=None):
    """Read with Modo's evaluated geometry, the extra geometry its render cache gave (and fur), with the curves and loose
    points of line meshes it does not give: a mesh of LINE or curve polygons with its object overrides' Curves on, hair
    grown from guides, points to render. Without them they were left out of every evaluated reading (the geometry soak,
    2026-12-01: its curve and hair cells rendered empty). Entries of an item the render cache gave are kept as it gave them.
    data: the reading (_evaluated_data) they are kept in, by what was said of each item's (told is given that), and taken from again by an
    edit of materials (_snapshot), and by one of meshes (lines: those of the reading before) but for the items it names (again)."""
    from .extra_geometry import Kept, collect as collect_extra, owner
    from . import properties
    found = without_cache_fur(found)
    given = {owner(entry) for entry in found}
    lines = lines if lines and isinstance(lines[1], dict) else None
    if lines is not None and again is None:
        more, said = lines
        for those in said.values():
            warnings.extend(those)
    else:
        said = {}
        try:
            more = collect_extra(scene, warnings, properties.scene_settings().get('production', {}), kept=None if lines is None else Kept(lines[0], lines[1], again),
                                 told=said)
        except (LookupError, RuntimeError, TypeError, ValueError) as exc:
            warnings.append('Curves and points of line meshes were not read: %s' % exc)
            return list(found)
    if data is not None:
        data['_lines'] = ([dict(entry) for entry in more], said)
    for item, those in said.items() if told is not None else ():
        told.setdefault(item, []).extend(those)
    return list(found) + [dict(entry) for entry in more if str(entry.get('source_item') or '') not in given]


def dome_light(item, warnings):
    """A Modo Dome Light as an environment: its pictures (Light Color layers on it, Modo's textured dome; a list of the
    environments read from them, environments.read_environment), else one colour (environments' kind 'constant'): its
    light material's colour. Its radiance is the environment's intensity (as a Modo environment's radiance is); it is
    seen by the camera, in reflections and refractions and by indirect light as its Visible to switches say. None where its
    light material is off."""
    material = next((child for child in item.children() if child.type == 'lightMaterial'), None)
    if material is not None and not channel(material, 'enable', 1):
        warnings.append('Light %s gives no light: its light material is switched off in the Shader Tree.' % item.name)
        return None
    # No strength, no light: left out, as an environment of none is (environments.read_environment).
    if float(channel(item, 'radiance', 1)) <= 0:
        return None
    # Its pictures: the layers beside its light material (Light Color, as Modo's Shader Tree puts an Image Map on a light),
    # read as an environment's are (environments.read_environment: spherical images, gradients, procedurals, stacks).
    from .layers import ordered_items
    pictures = [layer for layer in ordered_items(item) if layer.type not in ('lightMaterial', 'mask')
                and channel(layer, 'effect', '') in ('lightColor', 'envColor') and channel(layer, 'enable', 1)
                and channel(layer, 'render', 1) and channel(layer, 'opacity', 1) > 0]
    rgb = color(material, 'lightCol') if material is not None else [1.0, 1.0, 1.0]
    if pictures:
        from .environments import read_environment
        made = read_environment(modo.Scene(), item, warnings, children=pictures)
        if made:
            if [round(float(v), 4) for v in rgb] != [1.0, 1.0, 1.0]:
                warnings.append('Dome Light %s: its picture is rendered without its light colour tint.' % item.name)
            return [dict(entry, dome_light=True) for entry in made]
    return {'identity': item.id, 'name': item.name, 'kind': 'constant', 'zenith': list(rgb), 'nadir': list(rgb),
            'intensity': float(channel(item, 'radiance', 1)), 'camera': bool(channel(item, 'visCam', 1)),
            'indirect': bool(channel(item, 'visInd', 1)), 'reflection': bool(channel(item, 'visRefl', 1)),
            'refraction': bool(channel(item, 'visRefr', 1)), 'indirect_seen': bool(channel(item, 'visInd', 1)), 'dome_light': True}


def render_visible(item):
    """Whether Modo renders the item, as its own renderer goes about it (tools/probe_cl_rendered.py holds this against its
    pictures). Render: Yes or No settles it, for the item alone; left at Default, what a Group it is in says does. Else it
    renders as it is shown: by its own Visible or, at Default too, unless something above it is hidden with its children.
    What a hide command took out of the view (H; Hide Unselected ...) is not rendered whatever any of these say."""
    if hidden_by_command(item):
        return False
    said = channel(item, 'render', 'default')
    if said not in ('on', 'yes', 'off', 'no', False):
        said = _said_by_groups(item)
    if said in ('off', 'no', False):
        return False
    if said in ('on', 'yes'):
        return True
    shown = channel(item, 'visible', 'default')
    if shown in ('on', 'yes'):
        return True
    if shown in ('off', 'allOff', 'no', False):
        return False
    above = item.parent
    while above is not None:
        if channel(above, 'visible', 'default') == 'allOff':
            return False
        above = above.parent
    return True


def hidden_by_command(item):
    """Whether one of Modo's hide commands has taken the item out of the view (changes.gone)."""
    try:
        from .changes import gone
    except (ImportError, AttributeError):       # outside Modo
        return False
    return gone(item)


def polygon_hidden(polygons, tags):
    """What to ask at each polygon an accessor is at: whether Modo leaves it out of a render, hidden or render hidden (as
    native-modo/hidden.h has it)."""
    import lx
    try:
        mark = lx.service.Mesh().ModeCompose('hide', '')
        return lambda: bool(polygons.TestMarks(mark)) or render_hidden(tags)
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return lambda: False


def render_hidden(tags):
    """Whether the polygon a mesh's tags are at was hidden for renders (Render Hide Selected: a tag of its own, HIDE)."""
    try:
        return bool(tags.Get(0x48494445))
    except LookupError:
        return False


def _said_by_groups(item):
    """What the Groups an item is in say of its Render, 'on' or 'off', or None. A Group left at Default says what the one it
    is in does. Where several say something, the first in the Groups list counts, each outermost one with all that is in it;
    of those under one, the first the item was put in."""
    from .mask_types import item_kind
    held = _CHANNELS
    if held is not None:
        # Asked of the scene once a reading: most have no Group that says anything, and an item's Groups take asking.
        if _SAYING not in held:
            held[_SAYING] = any(channel(group, 'render') in ('on', 'off') for group in modo.Scene().items('group', superType=False))
        if not held[_SAYING]:
            return None
    try:
        groups = [group for group in item.itemGraph('itemGroups').reverse() if item_kind(group) == 'group']
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return None
    found = []
    for group in groups:
        said = None
        while group is not None:
            if said is None and channel(group, 'render') in ('on', 'off'):
                said = channel(group, 'render')
            outermost, group = group, group.parent
        if said is not None:
            found.append((outermost.id, said))
    if len({said for _, said in found}) < 2:
        return found[0][1] if found else None
    listed = _groups_listed()
    return min(found, key=lambda each: listed.get(each[0], -1))[1]


_SAYING = ('', 'Render of a Group')


def _groups_listed():
    """The place in the Groups list of each outermost Group: Modo keeps their order as links from the scene's own item. (One
    without that link goes before the others.)"""
    scene = lx.object.Scene(modo.Scene())
    own = scene.ItemByIndex(lx.service.Scene().ItemTypeLookup('scene'), 0)
    order = lx.object.ItemGraph(scene.GraphLookup('groups'))
    return {lx.object.Item(order.FwdByIndex(own, i)).Ident(): i for i in range(order.FwdCount(own))}


def tags_of(scene, identities):
    """The material tags the polygons of these meshes carry."""
    from .ocean_meshes import mesh_tags
    found = set()
    for identity in identities:
        try:
            item = scene.item(identity)
            if item.type == 'mesh': found |= mesh_tags(item)
        except (LookupError, RuntimeError, AttributeError, TypeError):
            continue        # (one that is gone)
    return found


def worn_tags(found):
    """The material tags a reading's meshes, extra geometry (fur, curves, points, volumes) and native shapes wear, and
    '' (the base material, which every surface not otherwise tagged wears)."""
    worn = {''}
    for mesh in found.get('meshes') or []:
        worn.update(face_tags.worn(mesh))
    for extra in found.get('extra_geometry') or []:
        worn.add(extra.get('material', ''))
    for entity in found.get('entities') or []:
        worn.add((entity.get('parameters') or {}).get('modo_material') or '')
    worn.discard(None)
    return worn


def unworn(scene, result, warnings):
    """Say where a MoonRay material is on nothing: it sits in a group for a material tag that no polygon carries, as
    happens when a material is dragged into another group after being assigned. It then renders nowhere, whatever images it
    has, and nothing else says so. (One on what is hidden, or not set to render, is on something.)"""
    from . import properties
    from .ocean_meshes import mesh_tags
    everywhere = None
    data = result.get('_evaluated_data')
    if data:
        carried = {surface.get('source_material', surface.get('material')) for surface in data.get('surfaces', [])}
    else:
        carried = set()
        for mesh in result.get('meshes', []):
            carried.update(face_tags.worn(mesh))
    carried.discard(None)
    if not carried:
        return
    for mask in scene.items('mask', superType=False):
        try:
            tag = channel(mask, 'ptag', '') or ''
            if not tag or tag == '(all)' or tag in carried or channel(mask, 'ptyp', '') not in ('Material', '') or not channel(mask, 'enable', 1):
                continue
            for child in mask.children():
                if child.type == 'advancedMaterial' and properties.read(child).get('native_shader') and channel(child, 'enable', 1):
                    if everywhere is None:
                        everywhere = {tag for mesh in scene.items('mesh', superType=False) for tag in mesh_tags(mesh)}
                    if tag in everywhere:
                        break
                    # The kit's own (a Backplate's ground and backdrop, an Ocean Plane's sea) are no polygons' tags.
                    named = sorted(tag for tag in carried if tag and not tag.startswith('|'))
                    if not named:
                        # Modo's own account of the surfaces names no tag where no group took them.
                        named = sorted(tag for tag in everywhere if tag)
                    warnings.append('Material %s is on nothing: its group is for the material tag %s, which no polygon carries. The polygons are tagged %s. '
                                    "Set the group's Polygon Tag to that, or assign the material again."
                                    % (child.name, tag, ', '.join(named[:4]) + (' and others' if len(named) > 4 else '') if named else 'with no material'))
        except (LookupError, RuntimeError, AttributeError, TypeError):
            continue


def image_layers(scene, materials, warnings, baked_effects=(), only=None):
    from .layers import collect
    collect(scene, materials, warnings, baked_effects=baked_effects, only=only)


def arranged(graph):
    """A graph without where its nodes sit in the editor, which is no part of how it renders;
    moving a node must not look like an edit to the material."""
    if not graph or not isinstance(graph.get('nodes'),dict):return graph
    return dict(graph,nodes={key:{k:v for k,v in node.items() if k!='position'} for key,node in graph['nodes'].items()})


def relinked_graph(graph, warnings=None):
    """A material's graph with each image it names that is not where it says found as the scene's image clips are
    (textures.relink_graph): beside the scene by its last folders, or by its name in a folder the scene's own images are
    in. The scene is not changed (Relink Images does that); each image found elsewhere is said in warnings."""
    from . import textures
    if not isinstance(graph, dict) or not isinstance(graph.get('nodes'), dict):
        return graph
    values = [value for node in graph['nodes'].values() if isinstance(node, dict)
              for value in (node.get('parameters') or {}).values() if textures.graph_image_value(value)]
    if not values or all(not textures.missing(value) for value in values):
        return graph
    scene = modo.Scene()
    filename = getattr(scene, 'filename', None)
    graph, changes = textures.relink_graph(graph, filename, _image_folders(scene))
    if warnings is not None:
        for _, _, old, new, how in changes:
            note = 'Graph image %s found %s: %s' % (old, "by its name in the scene's images folder" if how == 'same name' else 'beside the scene', new)
            if note not in warnings:
                warnings.append(note)
    return graph


_FOLDERS = {}


def _image_folders(scene):
    """The folders of the scene's image clips (textures.image_folders), kept while its clips are the same."""
    from . import textures
    clips = tuple(channel(clip, 'filename', '') for clip in scene.items('videoStill', superType=False))
    key = (getattr(scene, 'filename', None), clips)
    if key not in _FOLDERS:
        _FOLDERS.clear()
        _FOLDERS[key] = textures.image_folders(scene)
    return _FOLDERS[key]


def _framed_graph(graph):
    from .shader_tree_clips import framed_graph
    return framed_graph(graph)


def material_values(material, warnings=None):
    from .material_settings import values as material_settings
    settings = properties.read(material)
    settings=dict(settings)
    if settings.get('materialx_override'):
        from .nodes import validate as validate_graph
        graph=settings.get('materialx_graph')
        resolved=validate_graph(graph);root=resolved['nodes'][resolved['root']]
        settings.update(node_graph=graph,native_shader=root['type'],native_parameters=root.get('parameters',{}))
    if material.type!='material.moonrayMaterialX':
        from .material_override import effective
        settings=effective(settings)
    controls = material_settings(settings)
    diffuse = color(material, 'diffCol', (.5, .5, .5))
    # Modo's Principled model shows the diffuse colour in full, whatever the diffuse amount is set to.
    diffuse_amount = 1.0 if channel(material, 'brdfType', '') == 'principled' else float(channel(material, 'diffAmt', 1))
    # Modo's Blinn and Ashikhmin highlights are another lobe of MoonRay's, at another roughness and strength.
    from .shading_models import translated
    model = str(channel(material, 'brdfType', 'gtr'))
    lobe_roughness, lobe_strength, beckmann = translated(model, float(channel(material, 'rough', .4)))
    value = {'name':material.name,'item':material.id,'crypto_name':str(settings.get('crypto_name') or '').strip(),
             'crypto_id':int(settings.get('crypto_id') or 0),'color': [c * diffuse_amount for c in diffuse],
                                **controls,
                                # An image sequence's Image node names the frame's file (shader_tree_clips).
                                'node_graph': arranged(relinked_graph(_framed_graph(settings.get('node_graph')), warnings)),
                                'node_override': settings.get('node_override',False) or material.type in ('material.moonrayMaterialX','material.moonrayMoonShine'),
                                'native_shader': settings.get('native_shader',''),
                                'native_parameters': settings.get('native_parameters',{}),
                                'shader': settings.get('shader',''),
                                'standard_material': settings.get('shader','')!='DwaBaseMaterial',
                                'specular_fresnel':float(channel(material,'specFres',1)),
                                'reflection_fresnel':float(channel(material,'reflFres',1)),
                                'thin_geometry': settings.get('thin_geometry',False),
                                # A MoonRay volume item that fills what wears this material, and whether the material is
                                # that volume alone, with no surface (as a MoonRay scene's mesh full of fog is).
                                'moonray_volume': settings.get('moonray_volume',''),
                                'volume_only': bool(settings.get('volume_only',False)),
                                # The objects whose surfaces join in this material's subsurface light: MoonRay's sss trace set.
                                'rdl_layer_links': settings.get('rdl_layer_links', {}),
                                'sss_trace_set': sorted(str(v) for v in (settings.get('sss_trace_set') or [])),
                                # Where a material says how its polygons are smoothed: 0 for flat, otherwise the angle within which
                                # neighbours are smoothed together. None leaves the mesh to be smoothed as it otherwise would be.
                                'smoothing_angle': (float(settings.get('smoothing_angle',40.0)) if settings['smoothing'] else 0.0) if settings.get('smoothing') is not None else None,
                                # Modo's own word on the same, which holds where the MoonRay settings say nothing: its material's
                                # Smoothing and Smoothing Angle.
                                'modo_smoothing_angle': math.degrees(float(channel(material, 'smAngle', math.radians(40.0)))) if float(channel(material, 'smooth', 1.0)) > 0 else 0.0,
                                # Modo's own Rounded Edge Width, Angle and Same Surface Only are not read: rounded edges
                                # come from each object's MoonRay tab alone (round_edges.py; his choice, 2026-12-11).
                                # Modo's Enable Surface Clipping (its Clipping section, on by default): whether Render
                                # Booleans cut what wears this material (render_booleans.py).
                                'surface_clipping': bool(int(channel(material, 'clipEnable', 1) or 0)),
                                # Modo's Double Sided (off by default): off, a face whose back is toward the camera is not
                                # seen by it, its shadow cast all the same (tools/probe_cl_double_sided.py; the user,
                                # 2026-12-16: follow Modo exactly). rdla.single_sided, the engines' camera rays.
                                'double_sided': bool(int(channel(material, 'dblSided', 0) or 0)),
                                'diffuse_amount': diffuse_amount,
                                'raw_color': diffuse,
                                'raw_specular': color(material, 'specCol'),
                                'raw_emission': color(material, 'lumiCol'),
                                'bump_strength': float(channel(material, 'bumpAmp', .005)),
                                'base_layer_id': material.id,
                                'specular_amount': float(channel(material, 'specAmt', .04)),
                                'shading_model': model, '_beckmann': beckmann, '_specular_strength': lobe_strength,
                                'emission_amount': float(channel(material, 'radiance', 0)),
                                'roughness': lobe_roughness,
                                'raw_roughness': float(channel(material, 'rough', .4)),
                                'diffuse_roughness': float(channel(material, 'diffRough', 0)),
                                'subsurface_amount': min(1,max(0,float(channel(material,'subsAmt',0)))),
                                'subsurface_distance': max(0,float(channel(material,'subsDist',0))),
                                'subsurface_color': color(material,'subsCol'),
                                'absorption_distance': max(0,float(channel(material,'tranDist',0))),
                                'layer_opacity': float(channel(material,'opacity',1)),
                                'layer_blend': channel(material,'blend','normal'),
                                'layer_invert': bool(channel(material,'invert',False)),
                                # Modo stretches a highlight only along a UV map (or vector map) named on the material: without
                                # one it draws a round highlight, whatever the Anisotropy (seen in its own renders).
                                'anisotropy': float(channel(material, 'aniso', 0)) if channel(material, 'uvMap', '') or channel(material, 'isVectorMap', 0) else 0.0,
                                # Modo's material is a metal only under its Principled shading model; the others ignore the setting.
                                'metallic': float(channel(material, 'metallic', 0)) if channel(material, 'brdfType', '') == 'principled' else 0.0,
                                'specular': [c * float(channel(material, 'specAmt', .04)) for c in color(material, 'specCol')],
                                'principled': channel(material, 'brdfType', '') == 'principled',
                                'emission': [c * float(channel(material, 'radiance', 0)) for c in color(material, 'lumiCol')],
                                'ior': max(1.0, float(channel(material, 'refIndex', 1.5))),
                                'dispersion_abbe': settings.get('dispersion_abbe',max(0,float(channel(material,'refIndex',1.5))-1)/float(channel(material,'disperse',0)) if float(channel(material,'disperse',0))>0 else 0),
                                'transmission': min(1.0, max(0.0, float(channel(material, 'tranAmt', 0)))),
                                'transmission_color': color(material, 'tranCol'),
                                'refraction_roughness': min(1.0, max(0.0, float(channel(material, 'tranRough', 0)))),
                                'presence': 1.0 - min(1.0, max(0.0, float(channel(material, 'dissAmt', 0)))),
                                'opacity': 1.0 - float(channel(material, 'dissAmt', 0)),
                                'clearcoat': float(channel(material, 'coatAmt', 0)),
                                'clearcoat_roughness': float(channel(material, 'coatRough', .01)),
                                # Clearcoat Bump Strength: how much of the bump and normal maps the coat takes.
                                'clearcoat_bump': min(1.0, max(0.0, float(channel(material, 'coatBump', 1.0)))),
                                # Displacement Distance, and the value the Shader Tree's displacement layers start from.
                                'displacement_distance': float(channel(material, 'displace', .02)),
                                'displacement_value': float(channel(material, 'dispVal', 0)),
                                # Sheen and its tint, which Modo's Principled model alone draws.
                                'sheen': max(0.0, float(channel(material, 'sheen', 0))) if channel(material, 'brdfType', '') == 'principled' else 0.0,
                                'sheen_tint': min(1.0, max(0.0, float(channel(material, 'sheenTint', 0))))}
    from .group_scale import material as scale_material
    return scale_material(material,value,channel)


# The sun's width in the sky, in degrees, at a solar disc size of 100%.
SUN_DEGREES = 0.53
# The most polygons a mesh may have for its material's Modo smoothing angle to be worked out for it in Python: about
# three seconds' work for 75,000 polygons and ten for 250,000, done once for a mesh and kept until the mesh changes.
# Where the geometry adapter smooths (rows.smooth_normals, about a second for 1.5 million polygons) there is no limit.
SMOOTHING_ANGLE_FACES = 300000
# Textures that lay their own UVs out worked out for a whole mesh the adapter read at once (whole_mesh_sets); off, a
# polygon at a time, as before 0.5.3.1 (for comparing the two: tools/probe_cl_whole_sets.py).
WHOLE_MESH_SETS = True
# Why each mesh the adapter read was then taken a polygon at a time, by its name: the latest reading's.
SLOW_READS = {}


def solar_discs(result):
    """Show the sun of a physically based sky as a disc. The camera sees a disc of Modo's width and of the colour
    Modo's own renderer gives it, which Disc In-Scatter changes; that disc lights nothing. The sun light itself is
    made as wide, and one given a spread wider than the disc keeps it, for its softer shadows."""
    import math
    from .daylight import disc as disc_radiance
    for environment in result.get('environments', []):
        for layer in environment.get('layers', []):
            if layer.get('kind') != 'physical' or layer.get('solar_disc', 0) <= 0 or not environment.get('camera', True):
                continue
            for light in result.get('lights', []):
                if light.get('identity') == layer.get('sun_identity'):
                    light['angle'] = max(light.get('angle', 0), SUN_DEGREES * layer['solar_disc'])
                    toward = layer['sun_direction']
                    length = math.sqrt(sum(v * v for v in toward)) or 1.0
                    seen = disc_radiance(math.degrees(math.asin(max(-1.0, min(1.0, toward[1] / length)))), float(layer.get('haze', 2.0)),
                                         float(layer.get('inscatter', 0.0)), bool(layer.get('normalize')))
                    light['disc'] = {'radiance': [v * float(environment.get('intensity', 1.0)) for v in seen], 'angle': SUN_DEGREES * layer['solar_disc']}


def picture_size(scene, camera=None):
    """The size the picture is rendered at: the Render item's resolution, or the camera's where it overrides it (the
    render camera's, unless another is given); as wide, and as tall as its film's shape makes it, for a dwVintageCamera with
    Lock film gate on (entities.gated)."""
    render, camera = scene.renderItem, camera or scene.renderCamera
    width, height = int(channel(render, 'resX', 1280)), int(channel(render, 'resY', 720))
    if camera is not None and channel(camera, 'resOverride', 0):
        width, height = int(channel(camera, 'resX', width)), int(channel(camera, 'resY', height))
    if camera is not None:
        # The camera's own channels say so already where Modo evaluated them (lxserv/moonray_entities.py, lens_modifiers).
        from .entities import CHANNEL_PREFIX, gated
        if channel(camera, CHANNEL_PREFIX + 'modo_lock_gate', 0):
            made = gated(lambda key: float(channel(camera, CHANNEL_PREFIX + key, 1) or 0), {'resOverride': 1, 'resX': width}, width)
            height = made['resY']
    return width, height


def rendered_camera(scene):
    """The camera the renderers render through now, as the reading takes it (snapshot): the one keyed for this frame in
    the Camera Sequence, else the MoonRay camera chosen to render through (camera_choice), else Modo's render camera."""
    keyed = preview_keyed(scene)
    if keyed is None:
        try:
            from . import camera_sequence
            keyed = camera_sequence.keyed(scene, round(lx.service.Selection().GetTime() * float(scene.fps)))
        except Exception:
            keyed = None
    if keyed is not None:
        return keyed[0]
    try:
        from . import camera_choice
        identity = camera_choice.current(scene)
        if identity:
            return scene.item(identity)
    except Exception:
        pass
    return scene.renderCamera


def camera_motion_blur(scene):
    """Whether Motion Blur is on on the camera the renderers render through (rendered_camera), Modo's own switch: what
    MoonRay, XPU2's realtime and MoonLightIPR blur by. The render camera's alone was asked, so a scene rendered through
    another camera (a Camera Sequence's, a MoonRay camera's) blurred by a camera it was not seen through."""
    try:
        return bool(int(channel(rendered_camera(scene), 'motionBlur', 0)))
    except Exception:
        return False


def mesh_light_prototypes(scene):
    """The ids of the meshes Modo's Mesh Lights take their shapes from. Modo never renders such a mesh as a surface: it
    is the light (tools/probe_cl_mesh_light_modo.py: seen with Visible to Camera off, it is not there at all)."""
    found = set()
    for light in scene.items('meshLight', superType=False):
        try:
            found.update(i.id for i in light.itemGraph('shadeLoc').forward() if i.type == 'mesh')
        except Exception:
            pass
    return found


def without_mesh_light_prototypes(meshes, prototypes):
    """The meshes, less those that are Mesh Lights' Prototypes (mesh_light_prototypes)."""
    if not prototypes:
        return meshes
    return [m for m in meshes if str(m.get('source_item') or m.get('identity', '')).split('|')[0] not in prototypes]


def mesh_light_shape(light, warnings):
    """A Modo Mesh Light's shape: its Prototype mesh as rendered (deformed), in local points and polygons, with the
    matrix it stands at (the prototype's where the light says Use Prototype Transform, else the light's own). None,
    with a notice, where it has no prototype, the prototype is hidden (Modo's own renderer then gives no light) or has
    no polygons."""
    import modo
    try:
        prototypes = [i for i in light.itemGraph('shadeLoc').forward() if i.type == 'mesh']
    except Exception:
        prototypes = []
    if len(prototypes) != 1:
        warnings.append('Mesh light %s gives no light: it needs one mesh as its Prototype.' % light.name)
        return None
    prototype = prototypes[0]
    if not render_visible(prototype):
        warnings.append('Mesh light %s gives no light: its Prototype %s is hidden, and Modo lights only from a shown one.' % (light.name, prototype.name))
        return None
    mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(prototype._item, 'deformed')
    count = mesh.PolygonCount()
    # However many polygons it has: past 200,000 it gave no light, said only in a notice (a tester, 2026-12-14; the
    # user: "remove the 200,000 cap"). A 500,000-polygon prototype reads in some 3.5 s here.
    if not count:
        warnings.append('Mesh light %s gives no light: its Prototype %s has no polygons.' % (light.name, prototype.name))
        return None
    # Read by the geometry adapter in one call, as any mesh is (mesh_reader: its points and surface polygons of three
    # corners or more, as rows.Rows and rows.Faces): a polygon at a time from Python, the Christmas Tree's light string
    # (306,176 polygons) took 4 s of every whole reading (2026-12-14: "wouldn't it be better to have all that native
    # c++?"). The slow way where the adapter cannot.
    # And kept while Modo tells of no edit of the prototype (geometry_cache's listener, _kept_shapes): a reading that finds
    # it as it was (the check after every camera drag, a light's colour changed) takes the shape read before, the same
    # lists, so that its triangles and binary lists are found again too (lighting.shape_triangles, serialization.array).
    # The adapter's digest of the mesh, tried first, took 0.9 s itself (2026-12-14).
    from . import changes
    kept = _kept_shapes()
    time = _now(), changes.HIDDEN[0]
    held = kept.get(prototype.id) if kept is not None else None
    if held is not None and held[0] == time:
        vertices, faces = held[1], held[2]
    else:
        from . import mesh_reader
        whole = mesh_reader.read(mesh)
        if whole is not None:
            # (Modo lights from no polygon that is hidden.)
            vertices, faces = whole.vertices, whole.shown()
        else:
            vertices, faces = _mesh_light_shape_slowly(mesh, count)
        if kept is not None and _shape_is_its_own(prototype):
            kept[prototype.id] = (time, vertices, faces)
    if not faces:
        warnings.append('Mesh light %s gives no light: its Prototype %s has no surface polygons.' % (light.name, prototype.name))
        return None
    own = bool(channel(light, 'useSrcXfrm', 1))
    # The prototype's name too, for the preview's status bar where it is heavy (lighting.heavy_lights).
    return {'vertices': vertices, 'faces': faces, 'matrix': world_matrix(prototype if own else light), 'prototype': prototype.id,
            'prototype_name': prototype.name}


def _kept_shapes():
    """The open scene's Mesh Light prototype shapes as last read, by prototype: (time, points, faces). Let go where Modo
    told of anything since but cameras, lights and their transforms (a camera dragged, a light's colour), or where
    anything may have changed or nothing was listening. None where none can be kept."""
    try:
        import modo
        from . import geometry_cache
        slot = geometry_cache._slot('mesh-lights')
        if slot is None:
            return None
        shapes = slot.setdefault('shapes', {})
        heard = geometry_cache._EDITS.heard(slot)
        if heard is None or not _harmless(modo.Scene(), heard):
            shapes.clear()
        return shapes
    except Exception:
        return None


def _harmless(scene, identities):
    """Whether items edited leave every mesh's shape as it was: cameras and lights (a Mesh Light among them), and the
    transforms of such items alone."""
    from .incremental import LIGHTS, MOVES
    kinds = LIGHTS | {'meshLight'}
    for identity in identities:
        item = scene.item(identity)
        if item.type in kinds:
            continue
        if item.type in MOVES and all(owner.type in kinds for owner in item.itemGraph('xfrmCore').forward()):
            continue
        return False
    return True


def _now():
    try:
        return float(lx.service.Selection().GetTime())
    except Exception:
        return None


def _shape_is_its_own(prototype):
    """Whether a prototype's shape may be kept: nothing deforms it (a deformer's falloff may follow a camera or a light)."""
    try:
        import modo
        from .incremental import deformed_meshes
        bent = deformed_meshes(modo.Scene())
        return bent is not None and prototype.id not in bent
    except Exception:
        return False


def _mesh_light_shape_slowly(mesh, count):
    """A Mesh Light's prototype read a polygon at a time through Modo's accessors: its points, and its surface polygons
    of three corners or more."""
    points = lx.object.Point(mesh.PointAccessor())
    vertices = []
    for index in range(mesh.PointCount()):
        points.SelectByIndex(index)
        vertices.append([float(v) for v in points.Pos()])
    polygons = lx.object.Polygon(mesh.PolygonAccessor())
    hidden = polygon_hidden(polygons, lx.object.StringTag(polygons))
    faces = []
    for index in range(count):
        polygons.SelectByIndex(index)
        if polygons.Type() not in (lx.symbol.iPTYP_FACE, lx.symbol.iPTYP_PSUB, lx.symbol.iPTYP_SUBD) or polygons.VertexCount() < 3 or hidden():
            continue
        corners = []
        for corner in range(polygons.VertexCount()):
            points.Select(polygons.VertexByIndex(corner))
            corners.append(points.Index())
        faces.append(corners)
    return vertices, faces


def world_area(shape):
    """The area of a shape's polygons where its matrix puts them (rows are the basis vectors, as in the snapshot): by the
    geometry adapter where the adapter read the shape (rows.world_area), else here."""
    from .rows import world_area as worked
    found = worked(shape['vertices'], shape['faces'], shape['matrix'])
    if found is not None:
        return found
    m = shape['matrix']
    world = [[v[0] * m[0 + a] + v[1] * m[4 + a] + v[2] * m[8 + a] + m[12 + a] for a in range(3)] for v in shape['vertices']]
    area = 0.0
    for face in shape['faces']:
        for i in range(1, len(face) - 1):
            a, b, c = world[face[0]], world[face[i]], world[face[i + 1]]
            e1, e2 = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
            n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
            area += .5 * math.sqrt(sum(v * v for v in n))
    return area


# Modo's Alembic loader's own items (alembicIO.lx): streamed meshes, curves and point clouds, read from the file at
# each time asked. Meshes loaded as Modo meshes with an Alembic streaming deformer are ordinary meshes, bent.
ALEMBIC_ITEMS = ('AlembicMesh', 'AlembicCurves', 'AlembicCloud')


def alembic_items(scene):
    """The scene's streamed Alembic items; none where Modo's Alembic loader is not there to name their types."""
    found = []
    for kind in ALEMBIC_ITEMS:
        try:found.extend(scene.items(kind, superType=False))
        except (LookupError, RuntimeError, TypeError, ValueError):pass
    return found


import contextlib as _contextlib
import contextvars as _contextvars
# Whether Modo's evaluated geometry is read with its displacement (Modo's render cache cut and moved for it), as MoonRay
# and XPU2 take it; MoonLightIPR displaces the meshes itself (its session splits and moves them at both ends of the
# shutter), so its readings take them undisplaced, their Displacement layers kept in their materials (by_engine).
_MODO_DISPLACES = _contextvars.ContextVar('modo_displaces', default=True)


def modo_displaces():
    """Whether readings now take Modo's displaced geometry (see _MODO_DISPLACES): for MoonRay and XPU2, only while the
    scene's Displacement Tessellation is Follow Modo, Modo's own dicing at its Displacement Rate. Uniform and Fixed
    dicing camera are MoonRay's: the meshes are read undisplaced, their Displacement layers kept, and MoonRay dices and
    displaces them as the setting says. Read displaced whatever the setting, it changed nothing for a mesh from Modo's
    render cache (the geometry soak, 2026-11-30: Follow Modo and Uniform rendered the same scene)."""
    if not _MODO_DISPLACES.get():
        return False
    try:
        stored = properties.scene_settings()
        rendering = stored.get('render', {}) if isinstance(stored.get('render'), dict) else {}
        return int(rendering.get('displacement_tessellation', 1)) == 1
    except Exception:
        return True


def displaced_by_modo():
    """Whether a reading made now has meshes Modo displaced: its engine takes them so (modo_displaces), and something in the
    scene displaces (geometry_cache.displaces). Where nothing does, a reading for MoonRay and XPU2 and one for MoonLightIPR
    are the same, and are one, in memory and in the Scene cache: a car of ten million polygons held Modo two and a half
    minutes for XPU2, and a minute and a half more for MoonLightIPR with nothing edited in between (the user, 2026-12-23:
    "there should only be one scene load")."""
    if not modo_displaces():
        return False
    try:
        from . import geometry_cache
        return bool(geometry_cache.displaces())
    except Exception:
        return True


def reading_rule():
    """What of a whole reading is its engine's own, for what the Scene cache keeps it under (scene_reading.key): whether
    Modo displaced its meshes, and, where the scene has a dwOcean, the engine its sea was made for (ocean_plane.apply)."""
    from . import entities, ocean_plane
    seas = entities.items_of(modo.Scene(), ocean_plane.CLASS)
    return displaced_by_modo(), modo_displaces() if seas else None


@_contextlib.contextmanager
def by_engine(engine):
    """Readings made inside for engine: undisplaced for MoonLightIPR, which displaces the meshes itself. Read displaced,
    a displaced mesh was displaced twice in MoonLightIPR (Modo's cut, then its own on top), and one that deforms changed
    its faces between the shutter's ends, so it rendered sharp (probe_cl_instanced_deforming_displaced)."""
    token = _MODO_DISPLACES.set(engine != 'moonlightipr')
    try:
        yield
    finally:
        _MODO_DISPLACES.reset(token)


# The preview window's own camera (its camera list; the user, 2026-12-17: separate from the render camera, and the one
# Camera Navigation in RT moves): readings inside through() render through it, as a Camera Sequence key does, the scene
# left as it is. '' or None: the scene's own.
_THROUGH = _contextvars.ContextVar('moonray_preview_camera', default=None)


@_contextlib.contextmanager
def through(identity):
    """Readings made inside render through the camera identity names (the preview's), where it is one of the scene's."""
    token = _THROUGH.set(identity or None)
    try:
        yield
    finally:
        _THROUGH.reset(token)


def preview_keyed(scene):
    """The preview's own camera, as a Camera Sequence key is given: (item, whether it is one of MoonRay's camera items),
    or None where there is none or it is gone."""
    identity = _THROUGH.get()
    if not identity:
        return None
    try:
        item = scene.item(identity)
    except Exception:
        return None
    from . import entities
    return item, entities.class_of(item) is not None


def displacing_layers(scene):
    """The identities of the Shader Tree's enabled layers whose effect is Displacement."""
    from .layers import ordered_items
    found = set()
    for item in ordered_items(scene.renderItem):
        try:
            if channel(item, 'effect', '') == 'displace' and channel(item, 'enable', 1):
                found.add(item.id)
        except (LookupError, RuntimeError, AttributeError, TypeError):
            continue
    return found


def displaced_surfaces(data, scene):
    """The surfaces of a reading (after evaluated.proxies) that a Displacement layer applies to: by the layers that
    apply to each (evaluated.applying_stacks: its masks for items, groups, tags and parts heeded, where the render
    cache lists every layer a surface may wear), in its own Shader Tree (a Scene Proxy's, its own scene's)."""
    from . import evaluated
    stacks = evaluated.applying_stacks(data, scene)
    layers, found = {}, []
    for surface, stack in zip(data['surfaces'], stacks):
        key = evaluated._shading_key(surface)
        if key not in layers:
            layers[key] = displacing_layers(evaluated.shading_scene(surface, scene))
        if set(stack or ()) & layers[key]:
            found.append(surface)
    return found


# Kinds of item whose edits leave the estimate's sample as it was (estimate_sample): where its displaced surfaces stand
# is in its signature, and the picture, camera and Displacement settings are in the verdict's key; a material's
# channels or a texture's placement do not change which surfaces a Displacement layer applies to. Modo told of the
# edits that made a scene only at its first change of frame, and the sample was read again for the second frame.
_SAMPLE_KEEPS = ('camera', 'translation', 'rotation', 'scale', 'transform', 'polyRender', 'advancedMaterial', 'txtrLocator')
# Kinds of item that make surfaces, any of which added or taken away changes what may be displaced.
_SURFACE_KINDS = ('mesh', 'meshInst', 'replicator', 'proxy')


def _sample_signature(scene, owners, time):
    """What the estimate's sample stands for (estimate_sample): the Displacement layers that are on, the items that
    make surfaces, and each displaced surface's item's place and its mesh's fingerprint, at time; with the moment where
    a displaced surface is not a plain mesh's or a mesh instance's (a replicator's copy, a proxy's, one deformed), as
    that changes from one moment to the next. An edit of the Shader Tree is heard (estimate_sample); the whole Shader
    Tree's channels are not read again at each reading."""
    from . import geometry_cache
    made_by = [tuple(sorted(displacing_layers(scene)))]
    for kind in _SURFACE_KINDS:
        try:
            made_by.append((kind, tuple(sorted(item.id for item in scene.items(kind, superType=False)))))
        except (LookupError, RuntimeError, TypeError, ValueError):
            made_by.append((kind, None))
    plain, places, meshes = True, set(), set()
    for placed, made, foreign in owners:
        try:
            item = scene.item(placed)
        except (LookupError, RuntimeError, TypeError, ValueError):
            item = None
        if foreign or item is None or item.type not in ('mesh', 'meshInst') or not made:
            plain = False
            continue
        places.add((placed, tuple(round(v, 6) for v in world_matrix(item, time))))
        meshes.add(made)
    prints = geometry_cache.fingerprints(time, identities=meshes) if meshes else {}
    if prints is None or set(prints) != meshes:
        plain = False
    return (None if plain else float(time), tuple(made_by), tuple(sorted(places)), tuple(sorted((prints or {}).items())))


def estimate_sample(scene, time):
    """The estimate's sample of the open scene's displaced surfaces (displacement_budget.sample) at time, from Modo's
    undisplaced reading, kept for the scene (geometry_cache.estimate_session) and taken again while nothing it stands
    for changed (_sample_signature) and no edit of anything but a camera, a render item or an item's place was heard
    since: so that neither a camera move nor the next frame of an animation reads the scene again, where it is made of
    meshes and their instances; one deforming or a replicator's is read at each new moment, as before. {'sample',
    'token'}."""
    from . import displacement_budget, evaluated, geometry_cache
    try:
        held = geometry_cache.estimate_session()
    except Exception:
        held = None
    heard = geometry_cache._EDITS.heard(held) if held is not None else None
    kept = (held or {}).get('sample')
    if kept is not None and heard is not None:
        try:
            quiet = all(scene.item(identity).type in _SAMPLE_KEEPS or scene.item(identity).type.endswith('Light')
                        for identity in heard)
        except (LookupError, RuntimeError, TypeError, ValueError):
            quiet = False
        if quiet and _sample_signature(scene, kept['owners'], time) == kept['signature']:
            return kept
    token = _MODO_DISPLACES.set(False)
    try:
        data = evaluated.capture(time, displaced=False)
    finally:
        _MODO_DISPLACES.reset(token)
    # A copy: the reading may be the one held in memory, and proxies sets its surfaces once each.
    data = dict(data, surfaces=[dict(surface) for surface in data.get('surfaces') or ()])
    evaluated.proxies(data, scene, time, [], displaced=False)
    surfaces = displaced_surfaces(data, scene)
    prototypes = data.get('prototypes') or {}
    owners = sorted({(surface.get('source_item'), (prototypes.get(str(surface.get('source_id'))) or {}).get('item'),
                      surface.get('shading_scene') is not None) for surface in surfaces}, key=repr)
    made = {'sample': displacement_budget.sample(data, surfaces), 'owners': owners,
            'token': displacement_budget.next_token(), 'surfaces': len(surfaces)}
    made['signature'] = _sample_signature(scene, owners, time)
    if held is not None:
        # Edits heard while it was made are its own: heard from now on.
        geometry_cache._EDITS.heard(held)
        held['sample'] = made
    return made


def modo_cut_refused(scene, result):
    """Modo's displaced cut of the reading about to be made (evaluated.capture, displaced), in triangles, where it is
    past displacement_budget.MODO_DISPLACED_TRIANGLES; else None. Worked out from the surfaces read undisplaced
    (estimate_sample, kept while the scene does not change) and the camera, once for each Displacement setting, picture
    and camera place (to 5 cm)."""
    from . import displacement_budget, evaluated
    if not displacing_layers(scene) and not evaluated._proxied(scene):
        return None
    camera = result['camera']
    rate = max(1e-3, float(result.get('displacement_rate', displacement_budget.RATE)))
    ratio = max(1.0, float(result.get('displacement_ratio', displacement_budget.RATIO)))
    min_edge = max(0.0, float(result.get('displacement_min_edge', displacement_budget.MIN_EDGE)))
    matrix = camera.get('matrix') or ()
    time = lx.service.Selection().GetTime()
    try:
        kept = estimate_sample(scene, time)
        key = (kept['token'], rate, ratio, min_edge, result['width'], result['height'],
               tuple(round(v, 2) for v in matrix[:12]), tuple(round(v * 20) / 20 for v in matrix[12:15]),
               camera.get('projection'), camera.get('focal_mm'), camera.get('film_mm'), camera.get('ortho_width'))
        made = displacement_budget.verdict(key, lambda: displacement_budget.modo_cut(
            kept['sample'], displacement_budget.View(camera, result['width'], result['height']), rate, ratio, min_edge))
    except Exception:
        return None
    return made if made > displacement_budget.MODO_DISPLACED_TRIANGLES else None


def refused_cut(result, made):
    """A reading made undisplaced in place of Modo's cut of made triangles (its displaced meshes then cut by MoonRay by
    the screen, as any read as modeled: rdla, displacement_budget), with a notice of it."""
    from . import displacement_budget
    rate = float(result.get('displacement_rate', 1.0))
    notice = ("Modo's displacement at a Displacement Rate of %g pixels would cut the displaced surfaces into about %.1f "
              "million triangles, more than can be read for MoonRay: MoonRay displaces them itself, as finely as %.0f "
              "million triangles allow. A Displacement Rate of %g pixels or more keeps Modo's own." %
              (rate, made / 1e6, displacement_budget.FALLBACK_TRIANGLES / 1e6, displacement_budget.rate_for(made, rate)))
    result['warnings'] = sorted(set(list(result.get('warnings') or []) + [notice]))
    return result


def material_names(scene):
    """The names materials are called by in notices, by item."""
    return {item.id: item.UniqueName() for item in scene.items('advancedMaterial', superType=True)}


def read_materials(scene, result, warnings, evaluated_geometry=False, worn=None, edit=None):
    """The Shader Tree's materials read into result: 'materials' by material tag, 'native_materials' by item. worn: the
    tags to read (None for all). edit: an edit's tags, read alone, and the reading the others are taken from
    (material_edit.touched)."""
    from .layers import ordered, material_tag
    from . import left_out, material_edit
    from .material_edit import say_of
    material_candidates = {}
    library, only, before = {}, None, None
    if edit is not None:
        only, before = edit
        library = before.begin(result, warnings, only, worn)
    for material in reversed(ordered(scene.renderItem)):
        from .materials import active as material_active
        unread = left_out.unread_material(material,channel)
        if unread:
            warnings.append(unread)
        if not properties.is_material(material) or not material_active(material) or not channel(material, 'enable', 1):
            continue
        try:
            tag = material_tag(material)
        except ValueError as exc:
            if not evaluated_geometry:
                warnings.append('Material %s: %s' % (material.name, exc))
            continue
        if tag is None or (worn is not None and tag not in worn):
            continue
        material_candidates.setdefault(tag,[]).append(material)
        if only is not None and tag not in only:
            continue  # (the base material, which the others may lie over)
        say_of(warnings, tag)
        result['materials'][tag] = material_values(material, warnings)
        if material.type=='advancedMaterial' and not properties.read(material).get('native_shader'):
            # What of Modo's material MoonRay is not given as Modo renders it, as measured against Modo's renders.
            if float(channel(material,'reflAmt',0))>0 and not channel(material,'reflSpec',1):
                warnings.append("%s: a reflection amount apart from the specular amount (Match Specular off) is not followed." % material.name)
            # Principled settings MoonRay's material has nothing for.
            if channel(material,'brdfType','')=='principled':
                for name,label in (('specTint','Specular Tint'),('flatness','Flatness')):
                    if float(channel(material,name,0))>0:
                        warnings.append("%s: %s is not followed: MoonRay's material has nothing like it." % (material.name,label))
        if channel(material,'subsAmt',0) or result['materials'][tag].get('anisotropy',0) or result['materials'][tag].get('sheen',0):
            result['materials'][tag]['shader'] = 'DwaBaseMaterial'
        if result['materials'][tag].get('anisotropy',0) and result['materials'][tag]['shader'] != 'DwaBaseMaterial':
            warnings.append('Anisotropy requires MoonShine Material: ' + material.name)
        if channel(material, 'tranAmt', 0):
            if channel(material, 'disperse', 0):
                warnings.append('Dispersion uses an Abbe approximation of Modo’s violet-to-red index span: ' + material.name)
            if channel(material, 'metallic', 0) or channel(material, 'coatAmt', 0):
                result['materials'][tag]['shader']='DwaBaseMaterial'
    say_of(warnings, None)
    for tag in only or ():
        # (A tag whose one material is no longer the one: a MoonShine layer switched off.)
        if tag in result['materials'] and result['materials'][tag] is None:
            del result['materials'][tag]
    if not evaluated_geometry:
        # (Not the layers of a material nothing wears, which was not read: each was said to have no base material.)
        image_layers(scene, result['materials'], warnings, only=only if worn is None else worn if only is None else worn & only)
        from .layers import material_stack
        for tag,candidates in material_candidates.items():
            if only is not None and tag not in only:
                continue
            say_of(warnings, tag)
            inherited = [m for m in material_candidates.get('',[]) if m not in candidates] if tag else []
            result['materials'][tag]['material_stack'] = material_stack(scene,candidates+inherited,warnings,tag)
    for tag, material in result['materials'].items():
        if only is not None and tag not in only:
            continue
        say_of(warnings, tag)
        maps = material.get('textures', {})
        if material.get('shader') == 'DwaBaseMaterial':
            if 'specCol' in maps:
                warnings.append('MoonShine uses dielectric IOR or metallic base color; specular-color maps are not translated: ' + (tag or 'base material'))
            continue
    from . import shader_library
    from .layers import material_stack
    read = set(only or ())
    for item in scene.items('advancedMaterial', superType=True):
        try:
            tag = material_tag(item)
        except ValueError:
            tag = None
        if only is not None and tag not in only:
            before.say_again(warnings, material_edit.by_item(item.id))
            continue
        library.pop(item.id, None)
        held=properties.read(item)
        if held.get('native_shader') or held.get('materialx_override'):
            say_of(warnings, material_edit.by_item(item.id))
            library[item.id] = material_stack(scene,[item],warnings,tag)[0]
            read.add(item.id)
    say_of(warnings, None)
    # The tags an edit may have changed the materials of (None: any), for what the meshes are asked to carry (_snapshot).
    concerned = material_edit.concerned(before, only, read - set(only)) if edit is not None else None
    if not evaluated_geometry:
        material_edit.keep(result, library, warnings, lx.service.Selection().GetTime(), before, read)
    result['materials'], library = shader_library.mend(result['materials'], library, warnings, material_names(scene))
    result['native_materials'] = library
    shader_library.attach_dependencies(result['materials'],library)
    return concerned


def smoothing_said(material):
    """(whether by its own MoonRay settings, the angle in degrees) a material has the meshes that wear it smoothed by: the topmost
    of its stack that says, its settings before Modo's own Smoothing Angle. None where nothing says."""
    stack = (material or {}).get('material_stack') or [material or {}]
    for own, key in ((True, 'smoothing_angle'), (False, 'modo_smoothing_angle')):
        said = next((layer.get(key) for layer in reversed(stack) if layer.get(key) is not None), None)
        if said is not None:
            return own, said
    return None


def asked_anew(now, then, reading, meshes):
    """What edited materials (now, by tag) ask of the meshes that they were read without, as these materials (then) asked for;
    '' where nothing. reading: the scene the weight maps wanted are asked of (painted_wanted)."""
    from . import coordinates, reference_points, shader_tree_masks
    # Rest positions come with the meshes: a material that now asks for them (glitter, a node in reference space) reads them again.
    return ('UVs' if coordinates.asked(now) != coordinates.asked(then)
            else 'rest positions' if reference_points.wanted(now) != reference_points.wanted(then)
            else 'tension or parts' if tension_maps(now) != tension_maps(then)
            # A material that now reads a weight or colour map its mesh was read without (painted_wanted).
            else 'a weight map' if maps_newly_wanted(painted_wanted(reading), meshes)
            # A Modo Mask node that now goes by Parts or Selection Sets the meshes were read without.
            else 'mask tags' if shader_tree_masks.tags_newly_wanted(now, meshes)
            # A material that smooths its meshes otherwise: they carry how as they are read (material_smoothing).
            else 'smoothing' if any(smoothing_said(material) != smoothing_said(then[tag]) for tag, material in now.items() if tag in then) else '')


def asked_of(now, then, reading, meshes):
    """The meshes (their items' identities) to be read again for what edited materials ask of them (asked_anew): those that wear one that asks
    for something else, or that came or went, and those with a weight map read now that they were read without. None where it is asked of
    every mesh there is. now, then: the materials these meshes wear, by tag."""
    from . import face_tags, shader_tree_masks
    if tension_maps(now) != tension_maps(then) or shader_tree_masks.tags_newly_wanted(now, meshes):
        return None
    others = {tag for tag in set(now) | set(then) if tag not in now or tag not in then
              or asked_anew({tag: now[tag]}, {tag: then[tag]}, {'materials': {}}, ())}
    maps = painted_wanted(reading)

    def wears(mesh):
        # (A tag without a material of its own wears the base material.)
        tags = face_tags.worn(mesh)
        return not others.isdisjoint(tags) or ('' in others and any(tag not in reading['materials'] for tag in tags))
    return {mesh['identity'].split('|')[0] for mesh in meshes if wears(mesh) or maps_newly_wanted(maps, [mesh])}


def tags_in(groups):
    """The material tags of a mesh's polygons as they are gathered (snapshot): a group put together whole, or a list of polygons."""
    from . import face_tags
    return {tag for found in groups.values() for tag in (face_tags.run(found[1])[0] if isinstance(found, tuple) else {polygon[1] for polygon in found})}


def material_step(kept, cached, edited):
    """A step of a material's value being pulled (a colour, a slider): the scene sent last (kept) with the materials of these
    items read anew, and all else in it the same objects as they stand. None where more may hang on them, or where it cannot be
    told (material_edit.WHY): the step is read the usual way then (snapshot), as the end of every pull is.
    cached: the reading the pull began from; edited: every item it has touched since."""
    from . import material_edit
    from .incremental import LIGHTS
    from .layers import held_tree
    from .textures import known_files
    why = material_edit.WHY
    why[0] = ''
    if cached.get('_evaluated_data') is not None or kept.get('render_booleans'):
        why[0] = 'its surfaces are read with their materials'
        return None
    scene = modo.Scene()
    with held_tree(), held_channels(), known_files():
        try:
            items = [scene.item(identity) for identity in edited]
        except LookupError as exc:
            why[0] = str(exc)
            return None
        if any(item.type in LIGHTS or material_edit.of_environment(item) for item in items):
            why[0] = 'a light, a camera or an environment, read with the rest of the scene'
            return None
        worn = worn_tags(cached)
        found = material_edit.touched(scene, edited, cached, lx.service.Selection().GetTime(), worn)
        if found is None:
            return None
        if '_materials_stand' not in cached:
            cached['_materials_stand'] = materials_stand(found[1], cached, worn) and cached['materials'] == kept['materials']
        if not cached['_materials_stand']:
            why[0] = 'its materials are not the scene\'s as they were read'
            return None
        result = {'materials': {}}
        concerned = read_materials(scene, result, material_edit.Notices(), False, worn, found)
    if concerned is None:
        why[0] = 'a material that holds one that holds it'
        return None
    materials = {tag: material for tag, material in result['materials'].items() if tag in worn}
    now, then = ({tag: material for tag, material in held.items() if tag in concerned} for held in (materials, cached['materials']))
    # (What a reading works out for a layer once the materials are read: occlusion, tension, a mask by Parts.)
    words = material_edit.words(now)
    why[0] = ('a layer of weights of its own' if any(material_edit.holds(words, word) for word in (b'vmap', b'modo_mask'))
              else asked_anew(now, then, {'materials': now}, cached['meshes']))
    if why[0] or set(materials) != set(kept['materials']):
        return None
    step = dict(kept, materials=materials, native_materials=result['native_materials'])
    if '_materials_read' in result:
        step['_materials_read'] = result['_materials_read']
    return step


def materials_stand(read, cached, worn):
    """Whether a reading's materials (read: material_edit.Read) are in its scene as they were read, nothing made of them since: a
    sea, a shadow catcher, an object's copy for its Dielectric Priority, weights worked out for a layer."""
    from . import material_edit, shader_library
    plain = {'materials': {}}
    library = read.begin(plain, material_edit.Notices(), (), worn)
    materials, library = shader_library.mend(plain['materials'], library, [], {})
    shader_library.attach_dependencies(materials, library)
    return materials == cached['materials']


def instances_again(scene, meshes, sources):
    """The meshes of a kept reading with the instances of these (identities) as the scene has them now, none of the meshes read: one made
    or taken away (incremental.grown). A mesh that is hidden and has none left is not among them."""
    from . import primitive_attributes
    from .incremental import instance_source
    found = {}
    for instance in scene.items('meshInst', superType=False):
        try:
            source = instance_source(instance).id
        except (ValueError, LookupError):
            continue
        if source in sources and render_visible(instance):
            found.setdefault(source, []).append((instance.id, world_matrix(instance), primitive_attributes.read(instance)))
    kept = []
    for mesh in meshes:
        source = mesh['identity'].split('|')[0]
        if source in sources:
            item = scene.item(source)
            shown, records = render_visible(item), sorted(found.get(source, []), key=lambda record: record[0])
            if not shown and not records:
                continue
            mesh = {key: value for key, value in mesh.items() if key not in ('instances', 'instance_ids', 'instance_attributes')}
            if records:
                if shown:
                    records = [(source, world_matrix(item), primitive_attributes.read(item))] + records
                mesh['instances'] = [place for _, place, _ in records]
                mesh['instance_ids'] = [identity for identity, _, _ in records]
                if any(own for _, _, own in records):
                    mesh['instance_attributes'] = [own for _, _, own in records]
        kept.append(mesh)
    return kept


def snapshot(evaluated_geometry=False,reuse_geometry=None,refresh_materials=False,dirty_meshes=None,shading_kept=False,edited=None,instances_of=None):
    """The scene as MoonRay is to be given it. The Shader Tree's order and its layer masks are found once for the
    reading (layers.held_tree), not again for each material's stack. edited: with refresh_materials, the items edited since
    reuse_geometry was read, where only theirs are to be read (material_edit)."""
    from .layers import held_tree
    from .textures import known_files
    from . import environment_diagnosis as diagnosis, mesh_reader
    # What one reading holds, found still held from an earlier one, said and let go of (environment_diagnosis).
    try:diagnosis.stale_caches()
    except Exception:pass
    diagnosis.READINGS[0]+=1
    from . import material_edit, scene_steps
    material_edit.AGAIN[:]=[]
    try:
        # (An edit's reading, of a scene read before, takes the image files as they were found: textures.known_files.)
        # (The whole scene, for which Modo waits: what it is at is said in the Terminal.)
        with scene_steps.reading(reuse_geometry is None):
            with held_tree(), held_channels(), mesh_reader.threads(), known_files(reuse_geometry is not None):
                result=_snapshot(evaluated_geometry,reuse_geometry,refresh_materials,dirty_meshes,shading_kept,edited,instances_of)
    finally:
        diagnosis.READINGS[0]-=1
    # A scene with an environment that reaches no renderer: why, in the Render Log (environment_diagnosis.explain).
    try:diagnosis.explain(modo.Scene(),result)
    except Exception:pass
    return result


def _snapshot(evaluated_geometry=False,reuse_geometry=None,refresh_materials=False,dirty_meshes=None,shading_kept=False,edited=None,instances_of=None):
    SLOW_READS.clear()
    from . import scene_steps
    scene = modo.Scene()
    try:
        from . import modo_color
        modo_color.refresh()
    except Exception:pass
    if scene.items('replicator',superType=False):
        # Render Cache resolves generated replica transforms and source meshes.
        evaluated_geometry = True
    if any(properties.read(item).get('override') for item in scene.items('meshInst',superType=False)):
        evaluated_geometry = True
    if scene.items('proxy',superType=False):
        # Scene Proxies render what their scene files hold: their surfaces are Modo's render cache's, as Modo renders
        # them, with no mesh of this scene to read (evaluated.proxies).
        evaluated_geometry = True
    if alembic_items(scene):
        # Alembic streamed in as its own items (Alembic Mesh, Curves, Point Cloud): their surfaces are Modo's render
        # cache's, frame by frame from the file, with no mesh channel to read.
        evaluated_geometry = True
    from .mask_types import needs_cache, mask_items
    for mask in scene.items('mask',superType=False):
        # A mask for items (a Group of the Groups list among them) is told apart surface by surface in Modo's render cache.
        if needs_cache(channel(mask,'ptyp',''),channel(mask,'ptag',''),bool(mask_items(mask))) or channel(mask,'submask',False):
            evaluated_geometry = True
    camera = scene.renderCamera
    # The camera keyed for this frame in the Camera Sequence, where one is: one of Modo's renders in place of the
    # render camera, and one of MoonRay's camera items is the one rendered through (below, with the MoonRay items).
    from . import camera_sequence
    # The preview's own camera first (through), as a key is: then the Camera Sequence's key.
    keyed = preview_keyed(scene) or camera_sequence.keyed(scene, round(lx.service.Selection().GetTime() * float(scene.fps)))
    if keyed is not None:
        # The keyed camera, a Modo camera or one of MoonRay's (also a Modo camera), as rendered_camera names it.
        camera = keyed[0]
    else:
        # The MoonRay camera rendered through (camera_choice: its "render through this camera" on, or made Modo's render
        # camera), a Modo camera too: the scene's camera, as rendered_camera names it, for every engine and for Focus.
        # Modo's render camera stood here, and with another camera rendered through (a scene of two cameras, 2026-12-03)
        # MoonLightIPR showed the render camera's view and focus, and Focus measured and set the render camera's.
        try:
            from .camera_choice import current
            chosen = current(scene)
            if chosen:
                camera = scene.item(chosen)
        except Exception:
            pass
    if camera is None:
        raise ValueError('The scene needs a render camera.')
    projection = channel(camera,'projType','persp')
    # Modo's Spherical Map and Spherical VR: MoonRay's spherical camera, put in its place below (spherical_camera); the
    # rest of the camera is read as a perspective one's, for what a spherical camera shares with it.
    spherical = projection in ('spherical','sphericalvr')
    if spherical:
        projection = 'persp'
    if projection not in ('persp','ortho'):
        raise ValueError('Unsupported camera projection: '+projection)
    from .material_edit import Notices
    warnings = Notices()
    smoothed_whole = []
    render = scene.renderItem
    width, height = picture_size(scene, camera)
    aperture_x = float(channel(camera, 'apertureX', .036))
    aperture_y = float(channel(camera, 'apertureY', .024))
    pixel_aspect = float(channel(render,'pAspect',1))
    if channel(camera,'resOverride',0):
        pixel_aspect = float(channel(camera,'pAspect',pixel_aspect))
    fit = channel(camera, 'filmFit', 'fill')
    from .camera import framing, offsets, ortho_width as seen_across
    aperture_x, moonray_pixel_aspect = framing(width,height,aperture_x,aperture_y,pixel_aspect,fit)
    ortho_width=float(properties.read(camera).get('ortho_width',seen_across(aperture_x,channel(camera,'focusDist',4),channel(camera,'focalLen',.05))))
    film_offset=offsets(float(channel(camera,'offsetX',0)),float(channel(camera,'offsetY',0)),projection,aperture_x,ortho_width,pixel_aspect)
    for name, default in [('filmRoll', 0), ('distort', 0), ('squeeze', 1)]:
        if channel(camera, name, default) != default:
            warnings.append('Camera %s is not translated.' % name)
    # Modo's Edge Weighting (0.5 is even) has nothing to go to: MoonRay's bokeh is even across the lens.
    if channel(camera, 'dof', 0) and abs(float(channel(camera, 'irisBias', .5)) - .5) > 1e-4:
        warnings.append('Camera %s: Edge Weighting is not followed: the bokeh is even across the lens.' % camera.name)
    result = {'camera': {'matrix': world_matrix(camera),
                         'identity':camera.id,
                         'film_offset':film_offset,
                         'pixel_aspect':moonray_pixel_aspect,
                         'projection':projection,
                         'ortho_width':ortho_width,
                         'shutter_length':float(channel(camera,'blurLen',.5)),
                         'shutter_offset':float(channel(camera,'blurOff',0)),
                         # Its own Rotation Motion Blur and Rotation Motion Keys (camera_motion).
                         **_camera_motion(camera),
                         'focal_mm': float(channel(camera, 'focalLen', .05)) * 1000,
                         'film_mm': aperture_x * 1000,
                         'dof': bool(channel(camera, 'dof', 0)),
                         'f_stop': float(channel(camera, 'fStop', 4)),
                         'focus_distance': float(channel(camera, 'focusDist', 4)),
                         'iris_blades': int(channel(camera, 'irisBlades', 0)),
                         'iris_rotation': float(channel(camera, 'irisRot', 0))},
              'width': width, 'height': height, 'materials': {}, 'meshes': [], 'lights': []}
    # The camera a Front projection throws its textures from (coordinates.front_corners), read before the meshes are.
    from . import coordinates
    coordinates.FRONT.update(camera=result['camera'], aspect=float(width) / float(height or 1))
    # Modo's stereo: which eye or eyes, how far apart, where they converge, and the composite of the two.
    if channel(camera, 'stereo', 0):
        result['camera']['stereo'] = {'eye': str(channel(camera, 'stereoEye', 'both')),
                                      'interocular': float(channel(camera, 'ioDist', .065)),
                                      'convergence': float(channel(camera, 'convDist', 2.0)),
                                      'composite': str(channel(camera, 'stereoComp', 'stereoNone'))}
    # Modo's overscan: how much more than the frame is rendered, 1 for none.
    overscan = float(channel(camera, 'overscan', 1.0))
    if overscan > 1.0:
        result['camera']['overscan'] = overscan
    # Modo's Displacement Rate (pixels), which displaced meshes are tessellated to where the scene follows Modo.
    result['displacement_rate'] = float(channel(render, 'dispRate', 1.0))
    # Modo's Minimum Edge Length (metres), the shortest edge its displacement cuts to, and its Displacement Ratio, the
    # rate's multiple off the picture (displacement_budget).
    result['displacement_min_edge'] = float(channel(render, 'edgeMin', 0.0001))
    result['displacement_ratio'] = float(channel(render, 'dispRatio', 4.0))
    # Modo's Smooth Positions: a displaced polygon cage cut onto a smooth surface (smooth_positions).
    result['displacement_smooth'] = bool(channel(render, 'dispSmooth', 1))
    # Another camera for MoonRay's adaptive tessellation: the one chosen; with a fixed dicing camera, it (or the render
    # camera) held at the Dicing Frame, so that a moving camera does not move the triangles.
    stored = properties.scene_settings()
    chosen = stored.get('dicing_camera') or ''
    rendering = stored.get('render', {}) if isinstance(stored.get('render'), dict) else {}
    if int(rendering.get('displacement_tessellation', 1)) == 2:
        frame = float(rendering.get('dicing_frame', -1.0))
        if frame < 0:
            frame = float(channel(render, 'first', 0))
        fps = float(scene.fps) if getattr(scene, 'fps', 0) else 24.0
        view = dicing_view(scene, chosen or scene.renderCamera.id, width, height, pixel_aspect, warnings, time=frame / fps)
        if view:
            result['dicing_camera'] = view
    elif chosen:
        view = dicing_view(scene, chosen, width, height, pixel_aspect, warnings)
        if view:
            result['dicing_camera'] = view
    if channel(render,'region',False):
        bounds = [float(channel(render,k,v)) for k,v in [('regX0',0),('regY0',0),('regX1',1),('regY1',1)]]
        if not (0<=bounds[0]<bounds[2]<=1 and 0<=bounds[1]<bounds[3]<=1):
            raise ValueError('Modo render region is not a valid normalized rectangle')
        result['region'] = bounds
    result['_full_capture']=reuse_geometry is None
    lines_before=None       # (the curves and points of line meshes that an evaluated reading had: evaluated_extras)
    native_shape_materials = {}
    from .layers import ordered_items, material_tag
    # What is said of the parts every reading reads (cameras, lights, environments, MoonRay items), known apart: a reading that
    # keeps the materials and meshes of the one before keeps what was said of those, and of the others says what holds now. "16
    # is used" stood among the notices after the f-number had been put right.
    said_again=list(warnings)
    if reuse_geometry is not None and not refresh_materials:
        result['materials']=reuse_geometry['materials'];result['native_materials']=reuse_geometry.get('native_materials',{})
        if '_materials_read' in reuse_geometry:result['_materials_read']=reuse_geometry['_materials_read']
        result['meshes']=[dict(mesh) for mesh in reuse_geometry['meshes']]
        if reuse_geometry.get('_evaluated_data') is not None:result['_evaluated_data']=reuse_geometry['_evaluated_data']
        before=set(reuse_geometry.get('_notices_again') or ())
        warnings.extend(notice for notice in reuse_geometry.get('warnings',[]) if notice not in before)
    else:
        # An edit of materials, the meshes kept: only the materials something rendered wears are read. A material on
        # hidden meshes alone had its Shader Tree stack and its images read at every edit of any other (Modo's
        # Shader Tree is slow to ask). A mesh shown or hidden, or tagged anew, is a reading of the whole scene.
        worn = worn_tags(reuse_geometry) if reuse_geometry is not None and refresh_materials and not evaluated_geometry else None
        # And what the meshes read again wear, which nothing may have worn before.
        if worn is not None and dirty_meshes: worn |= tags_of(scene, dirty_meshes)
        from . import left_out
        warnings.extend(left_out.group_blends(scene.items('mask',superType=False),channel))
        from . import material_edit
        scene_steps.step('Materials')
        concerned = read_materials(scene, result, warnings, evaluated_geometry, worn, None if worn is None else material_edit.touched(
            scene, edited, reuse_geometry, lx.service.Selection().GetTime(), worn, new=dirty_meshes is not None) if edited else material_edit.newly_worn(
            reuse_geometry, lx.service.Selection().GetTime(), worn) if shading_kept else None)
        library = result['native_materials']
        if evaluated_geometry:
            from . import evaluated
            displaced = displaced_by_modo()
            refused = modo_cut_refused(scene, result) if displaced else None
            if refused:
                # Modo's displaced cut would be past what can be held (displacement_budget): read undisplaced, the
                # Displacement layers kept for MoonRay to displace by, cut by the screen within a budget (rdla).
                token = _MODO_DISPLACES.set(False)
                try:
                    redone = _snapshot(evaluated_geometry, reuse_geometry, refresh_materials, dirty_meshes, shading_kept)
                finally:
                    _MODO_DISPLACES.reset(token)
                return refused_cut(redone, refused)
            cached=reuse_geometry.get('_evaluated_data') if reuse_geometry else None
            # A reading kept with meshes displaced where these are not, or the reverse, is not taken again.
            if cached and cached.get('_modo_displaced',True)!=displaced:cached=None
            if cached and dirty_meshes:
                # Edited meshes: their surfaces read again, the others' as they were (incremental.classify).
                data=evaluated.capture(lx.service.Selection().GetTime(),displaced=displaced,only=dirty_meshes,before=cached,
                                       stands=bool(reuse_geometry.get('_item_transforms')) and not reuse_geometry.get('_loose_items'))
            else:
                data=dict(cached,surfaces=[dict(v) for v in cached['surfaces']]) if cached else evaluated.capture(lx.service.Selection().GetTime(),displaced=displaced)
            data['_modo_displaced']=displaced
            # (The curves and points of line meshes are read again where their items are: evaluated_extras.)
            lines_before=(cached or {}).get('_lines');data.pop('_lines',None)
            result['_evaluated_data']=data
            # Scene Proxies' surfaces once each, shaded by their own scenes.
            evaluated.proxies(data, scene, lx.service.Selection().GetTime(), warnings, displaced=displaced)
            native_shape_materials = result['materials']
            # An edit of meshes alone: each Shader Tree stack's material as the last reading made it (shading_kept); so too
            # where Modo told of nothing at all since the last reading (geometry_cache's quiet reading).
            from . import geometry_cache
            quiet = not cached and bool(geometry_cache.LAST.get('quiet'))
            # (cached: only the stacks of an edited layer or material are made anew, one of a new layer among them.)
            layers = material_edit.layers_edited(scene, edited, reuse_geometry.get('time'), lx.service.Selection().GetTime()) if cached and edited else None
            scene_steps.step('Materials on the meshes')
            result['materials'] = evaluated.assign_materials(data, scene, warnings, shading_kept=shading_kept or quiet, before=cached, edited=layers)
            from . import shader_library
            result['materials'], _ = shader_library.mend(result['materials'], library, warnings, material_names(scene))
            shader_library.attach_dependencies(result['materials'],library)
            result['meshes'] = evaluated.meshes(data, result['materials'], warnings, scene)
            from . import reference_points
            resting = reference_points.tags(result['materials'])
            if resting:
                # Modo's render cache gives each piece its points as rendered, not which of the mesh's points they are:
                # they serve as their own rest positions, so that glitter in reference space draws (as in object space,
                # its flakes moving with a deformer).
                for mesh in result['meshes']:
                    if reference_points.NAME not in (mesh.get('point_attributes') or {}) and reference_points.on(mesh, resting, result['materials']):
                        mesh['point_attributes'] = dict(mesh.get('point_attributes') or {}, **{reference_points.NAME: {'kind': 'vec3', 'values': mesh['vertices']}})
            result['extra_geometry']=evaluated.extra_geometry(data,warnings)
            warnings.extend(left_out.vertex_maps_lost(result['materials']))
        if reuse_geometry is not None and refresh_materials and not evaluated_geometry:
            # Of the materials the edit may have changed (material_edit.concerned): the others ask what they did. And of those
            # read now: a whole reading has the ones nothing wears besides, and compared with them every edit of any material
            # read the whole scene again.
            stay = [mesh for mesh in reuse_geometry['meshes'] if not dirty_meshes or mesh['identity'].split('|')[0] not in dirty_meshes]
            # (Of a material that only the meshes read now wear, nothing is asked of the others.)
            wearing = worn if dirty_meshes is None else worn_tags(dict(reuse_geometry, meshes=stay))
            now, then = ({tag: material for tag, material in held['materials'].items() if tag in result['materials'] and tag in wearing
                          and (concerned is None or tag in concerned)} for held in (result, reuse_geometry))
            # Where other items were made or taken away with it, a mesh that stays may wear a material that came or went.
            anew = ('a material made or taken away' if dirty_meshes is not None and any((tag in result['materials']) != (tag in reuse_geometry['materials']) for tag in wearing)
                    else asked_anew(now, then, result if concerned is None else {'materials': now}, stay))
            if anew:
                # The meshes that wear it read again with the others kept, as an edit of theirs has them: a picture put on a plain material, a
                # noise, a projection had a whole car read, 10 s of Modo's thread for the largest.
                from .incremental import read_alone
                made = {tag: result['materials'][tag] for tag in wearing if tag in result['materials'] and (tag in now or tag not in reuse_geometry['materials'])}
                gone = {tag: reuse_geometry['materials'][tag] for tag in wearing if tag in reuse_geometry['materials'] and (tag in then or tag not in result['materials'])}
                again = asked_of(made, gone, result, stay)
                if again is None or read_alone(scene, again, reuse_geometry):
                    material_edit.WHOLE[0] = anew
                    return snapshot(evaluated_geometry=False)
                material_edit.AGAIN[:] = [anew, sorted(again)]
                dirty_meshes = set(dirty_meshes or ()) | again
                stay = [mesh for mesh in stay if mesh['identity'].split('|')[0] not in again]
            result['meshes']=[dict(mesh) for mesh in stay]
            if instances_of: result['meshes']=instances_again(scene, result['meshes'], instances_of)
        # Resolve each visible instance to one mesh prototype, including hidden sources.
        instances = {}
        from . import primitive_attributes
        from .incremental import instance_source
        instance_attributes = {}
        # (Asked only where meshes are read: all of them, or those an edit changed, whose instances are read with them.)
        reads_meshes = not evaluated_geometry and (reuse_geometry is None or bool(dirty_meshes))
        for instance in (scene.items('meshInst', superType=False) if reads_meshes else []):
            if not render_visible(instance):
                continue
            try:
                source = instance_source(instance)
                # (Those of the meshes read again alone: the others' are as they were.)
                if dirty_meshes and source.id not in dirty_meshes:
                    continue
                instances.setdefault(source.id, []).append((instance.id,world_matrix(instance)))
                # What this instance alone carries for its material to read.
                instance_attributes[instance.id]=primitive_attributes.read(instance)
            except (ValueError, LookupError) as exc:
                warnings.append('Instance %s: %s.' % (instance.name, exc))
        asking = result['materials'] if reads_meshes else {}
        # Rest positions, where a material reads its surface in reference space (glitter, a graph's node): reference_points.
        from . import reference_points
        rest_wanted = reference_points.tags(asking)
        # Base-mesh points too where a Tension layer compares the mesh with them: tension.
        from . import tension as tension_layers
        tension_wanted = bool(tension_layers.wanted(asking)[0])
        # Each polygon's Part too where a Variation Texture by Mesh Part reads it: occlusion.part_numbers.
        from . import occlusion as point_numbers
        from .procedurals import VARIATION_PART_MAP
        parts_wanted = point_numbers.reads(asking, VARIATION_PART_MAP)
        # Each polygon's Part and Selection Sets too where a graph's Modo Mask goes by them (shader_tree_masks).
        mask_tags_wanted = shader_tree_masks.tags_wanted(asking)
        # The weight and colour maps the scene reads (painted_wanted): only those read from each mesh. A tester's rigged
        # model's dozens of weight maps, read by nothing, went to MoonRay as values at every point and slowed it, its
        # realtime and the machine to a crawl.
        wanted_maps = painted_wanted(result) if reads_meshes else set()
        # Fresh read-only evaluated meshes; never change selection, time or scene geometry.
        from . import ahead
        known_materials = frozenset(result['materials']) | {''}
        if reads_meshes:
            scene_steps.step('Reading the meshes')
        for item in (scene.items('mesh', superType=False) if reads_meshes else []):
            if dirty_meshes and item.id not in dirty_meshes:continue
            if not render_visible(item) and item.id not in instances:
                continue
            mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item, 'deformed')
            if not mesh.PolygonCount():
                continue
            groups = {}
            # For each group, which of the mesh's surface polygons its faces are, in order: for maps with a value for
            # each face corner.
            ordinals = {}
            # Worked out once for each material, not for each polygon: a node graph's is found by following its nodes.
            tag_descriptors = {}
            transform = world_matrix(item)
            # The mesh's weight and colour maps that the scene reads (vertex_maps, wanted_maps); and the names of all it
            # has, so that a material that comes to read one has the mesh read again (maps_newly_wanted).
            from . import vertex_maps
            painted = vertex_maps.read(mesh, wanted_maps)
            map_names = vertex_maps.names_of(mesh)
            parts = vertex_maps.part_tags(mesh) if parts_wanted else None
            mask_polygons = shader_tree_masks.polygon_tags(mesh) if mask_tags_wanted else None
            # Colour maps that hold vectors, as a MoonRay scene brought in had them: given back as vectors.
            kept = properties.read(item)
            vertex_maps.as_vectors(painted, kept.get('vertex_map_kinds') or {})
            if kept.get('string_attributes'):
                # Words kept by point, face or corner, while the mesh still has the points and polygons they were for.
                polygons_of = lx.object.Polygon(mesh.PolygonAccessor())
                sizes = []
                for index in range(mesh.PolygonCount()):
                    polygons_of.SelectByIndex(index)
                    if polygons_of.VertexCount() >= 3:
                        sizes.append(polygons_of.VertexCount())
                for name in vertex_maps.strings(painted, kept['string_attributes'], sizes, mesh.PointCount()):
                    warnings.append('%s: the words of %s no longer match its points or polygons, and are left out' % (item.name, name))

            told_missing = set()

            def missing_uvs(name, tag, count):
                """A polygon without the UV map its material's textures ask for: given UVs of 0, so that the render
                goes on, with a notice once for each map and material of each mesh. A material whose texture names a UV
                map of another mesh (a tyre's sidewall map, on a mesh that has none) stopped the render here, and one that
                names none (First UV map) after it, on a polygon the mesh's first map leaves out."""
                name = '' if mesh_reader.unnamed(name) else name
                if (name, tag) not in told_missing:
                    told_missing.add((name, tag))
                    warnings.append(('Mesh %s has no UV values in map %s on some polygons, which material %s reads: '
                                     'they are rendered with that map at 0. Give the mesh that UV map, or the '
                                     'texture a UV map the mesh has.' % (item.name, name, tag or '(base)')) if name else
                                    ('Mesh %s has no UVs on some polygons, which the First UV map of material %s needs: its '
                                     'images are one flat colour there. Give those polygons UVs.' % (item.name, tag or '(base)')))
                return [[0.0, 0.0]] * count

            def polygon(face, tag, subdivision, uv_of, normals, ordinal):
                """Put one polygon with its like. uv_of(name) is its corners' values in a UV map, or nothing."""
                # Polygons no material is set on carry Modo's own tag, which names no material: they wear the
                # scene's base material, and take the UVs its layers ask for.
                maps = (result['materials'].get(tag) or result['materials'].get('', {})).get('textures', {})
                uv_name = (result['materials'].get(tag) or result['materials'].get('', {})).get('uv_map', '') or (next(iter(maps.values()))['uv_map'] if maps else '')
                face_uv = uv_of(uv_name)
                if uv_name and not face_uv:
                    face_uv = missing_uvs(uv_name, tag, len(face))
                # A UV map several images read, each moved or scaled its own way, is read from the polygon once.
                read = {uv_name: face_uv} if face_uv else {}
                extra_uvs = {}
                if tag not in tag_descriptors:
                    tag_descriptors[tag] = coordinates.descriptors({tag:(result['materials'].get(tag) or result['materials'].get('', {}))})
                for key, descriptor in tag_descriptors[tag].items():
                    source_name = descriptor.get('uv_map','')
                    source_uv = []
                    if descriptor.get('projection','uv') == 'uv':
                        if source_name not in read:
                            read[source_name] = uv_of(source_name) or missing_uvs(source_name, tag, len(face))
                        source_uv = read[source_name]
                    # The points as a list, made once for the mesh (rows.Rows keeps it): read through the row of numbers a
                    # point at a time, a car's moved and projected UVs took twice as long.
                    listed = vertices.rows() if hasattr(vertices, 'rows') else vertices
                    extra_uvs[key] = coordinates.face(descriptor, [listed[v] for v in face], source_uv, transform)
                groups.setdefault((subdivision, uv_name), []).append((face, tag, face_uv, normals, extra_uvs))
                ordinals.setdefault((subdivision, uv_name), []).append(ordinal)

            def uv_source(whole, name, tags=None):
                """A UV map's value at every corner of a mesh the adapter read whole, 0 at the corners of polygons
                without it, which polygon() gives the same way (missing_uvs), with its notice for each material of
                those polygons (of tags, by their places among the mesh's tags, where given). None where it cannot."""
                count = len(whole.counts)
                if mesh_reader.unnamed(name):
                    values, valid = whole.first_uvs()
                else:
                    which = whole.uv_map(name)
                    values, valid = (whole.uv_values[which], whole.uv_valid[which]) if which is not None else (None, None)
                if valid is not None and valid.count(1) == count:
                    return values
                lacking = {whole.tag_indices[f] for f in range(count) if (valid is None or not valid[f])}
                for index in sorted(lacking if tags is None else lacking & set(tags)):
                    missing_uvs(name, whole.tags[index], 0)
                if valid is None:
                    corners = len(whole.indices)
                    return Rows(array('f', bytes(8 * corners)), 2, 'zeros:%d' % corners)
                # (The first map's come with 0 where there are none.)
                return values if mesh_reader.unnamed(name) else rows_mask(values, 2, whole.counts, bytes(valid))

            def whole_mesh_sets(whole, faces, tag_descriptors, transform):
                """Each texture's own UVs for a mesh the adapter read whole, {key: a UV for every corner}: those of the
                polygons whose material has the texture worked out as polygon() works them, 0 for the rest. None where
                a polygon lacks a UV map a texture reads, which the polygon-at-a-time reading says."""
                used = sorted(set(whole.tag_indices))
                keys = {}
                for index in used:
                    for key, descriptor in tag_descriptors.get(whole.tags[index], {}).items():
                        keys.setdefault(key, (descriptor, set()))[1].add(index)
                sets = {}
                for key, (descriptor, having) in sorted(keys.items()):
                    source = []
                    if descriptor.get('projection', 'uv') == 'uv':
                        source = uv_source(whole, descriptor.get('uv_map', ''), having)
                        if source is None:
                            return None
                    values = coordinates.mesh_corners(descriptor, whole.vertices, faces, source, transform)
                    if len(having) < len(used):
                        # Only some materials have the texture: the others' corners are 0, as polygon() leaves them.
                        table = bytes(1 if i in having else 0 for i in range(256))
                        if max(used) > 255:
                            return None
                        keep = bytes(array('B', whole.tag_indices)).translate(table)
                        masked = rows_mask(values if hasattr(values, 'data') else values, 2, whole.counts, keep)
                        if masked is None:
                            flat_keep = [k for k, n in zip(keep, whole.counts) for _ in range(n)]
                            masked = [v if k else [0.0, 0.0] for v, k in zip(values, flat_keep)]
                        values = masked
                    sets[key] = values
                return sets

            from . import mesh_reader
            from .rows import mask_corners as rows_mask, Rows
            from array import array
            whole = mesh_reader.read(mesh)
            # The polygons Modo leaves out of a render, hidden or render hidden (native-modo/hidden.h): the first of each row of
            # them among the surface ones, and how many.
            gone = whole.hidden if whole is not None else array('i')
            if whole is not None:
                # A heavy mesh, read in one go by the native adapter.
                vertices = whole.vertices
                if whole.small:
                    warnings.append('Skipped curve/line polygon in ' + item.name)
                mesh_reader.SURFACES_ONLY[item.id] = (mesh.PolygonCount(), mesh.PointCount()) if not whole.lines and not whole.small else None
                # The usual mesh, all of one kind of polygon with one UV map for all its materials and nothing worked out
                # for each polygon, is put together whole. Any other is taken a polygon at a time below.
                plain = len(whole.counts) and whole.subdivided.count(whole.subdivided[0]) == len(whole.subdivided)
                # The UV map each material's polygons are drawn with, by its place among the mesh's tags.
                named = {}
                for which in set(whole.tag_indices) if plain else ():
                    tag = whole.tags[which]
                    maps = (result['materials'].get(tag) or result['materials'].get('', {})).get('textures', {})
                    named[which] = (result['materials'].get(tag) or result['materials'].get('', {})).get('uv_map', '') or (next(iter(maps.values()))['uv_map'] if maps else '')
                    if tag not in tag_descriptors:
                        tag_descriptors[tag] = coordinates.descriptors({tag:(result['materials'].get(tag) or result['materials'].get('', {}))})
                names = set(named.values())

                def whole_group(source, uv_name, ordinal):
                    """A group of polygons all drawn with one UV map, put together whole: (its faces, tags, UVs, normals,
                    textures' own UVs), or None where a polygon lacks a UV map it is drawn with or a texture reads."""
                    # A polygon without the UV map it is drawn with: 0 there, and the notice (uv_source). Where no map is
                    # named, the mesh's first, and no notice: nothing may read it.
                    drawn = uv_source(source, uv_name) if uv_name else source.first_uvs()[0] or []
                    if drawn is None:
                        return None
                    faces_of = source.faces()
                    # Textures that lay their own UVs out (moved, or projected), worked out for the whole group at once
                    # (coordinates.mesh_corners), where they were worked out a polygon at a time below.
                    sets = whole_mesh_sets(source, faces_of, tag_descriptors, transform)
                    if sets is None or (sets and not WHOLE_MESH_SETS):
                        return None
                    normal = source.normal_values is not None and source.normal_valid.count(1) == len(source.counts)
                    ordinals[(bool(source.subdivided[0]), uv_name)] = ordinal
                    return (faces_of, face_tags.listed(source.tags, source.tag_indices), drawn,
                            source.normal_values if normal else [], sets)
                made = {}
                if plain and len(names) == 1:
                    uv_name = next(iter(names))
                    group = whole_group(whole, uv_name, list(range(len(whole.counts))))
                    if group is not None:
                        made[(bool(whole.subdivided[0]), uv_name)] = group
                elif plain and len(names) > 1:
                    # Materials drawn with different UV maps (a tyre's tread and sidewall): the polygons of each map
                    # gathered out as a part of their own (mesh_reader.Part), and each part put together whole.
                    by_name = {}
                    for face, which in enumerate(whole.tag_indices):
                        by_name.setdefault(named[which], []).append(face)
                    for uv_name, faces_of in sorted(by_name.items()):
                        part = mesh_reader.Part(whole, faces_of)
                        group = whole_group(part, uv_name, list(faces_of))
                        if group is None:
                            made = {}
                            break
                        made[(bool(whole.subdivided[0]), uv_name)] = group
                if made:
                    groups.update(made)
                    whole = None
                else:
                    for key in [k for k in ordinals if k[0] == bool(whole.subdivided[0])] if plain else ():
                        ordinals.pop(key, None)
                    SLOW_READS[item.name] = ('mixed subdivision' if not plain else 'a polygon lacks a UV map it is drawn with, or a '
                                             'texture reads one it lacks: %s' % sorted(names))
            if whole is not None:
                chosen = {}
                offset = 0
                indices, uv_values, uv_valid = whole.indices, whole.uv_values, whole.uv_valid
                normal_values, normal_valid = whole.normal_values, whole.normal_valid
                for index, count in enumerate(whole.counts):
                    limit = offset + count

                    def uv_of(name, index=index, offset=offset, limit=limit):
                        if name not in chosen:
                            which = None if mesh_reader.unnamed(name) else whole.uv_map(name)
                            chosen[name] = (whole.first_uvs() if mesh_reader.unnamed(name) else
                                            (uv_values[which], uv_valid[which]) if which is not None else (None, None))
                        values, valid = chosen[name]
                        return values[offset:limit] if values is not None and valid[index] else []
                    polygon(list(indices[offset:limit]), whole.tags[whole.tag_indices[index]], bool(whole.subdivided[index]), uv_of,
                            normal_values[offset:limit] if normal_values is not None and normal_valid[index] else [], index)
                    offset = limit
            elif not groups:
                points = lx.object.Point(mesh.PointAccessor())
                polygons = lx.object.Polygon(mesh.PolygonAccessor())
                vertices, point_indices = [], {}
                for index in range(mesh.PointCount()):
                    points.SelectByIndex(index)
                    point_indices[int(points.ID())] = index
                    vertices.append(list(points.Pos()))
                uv_maps, firsts = {}, first_uv_maps(mesh)
                normal_map = first_map(mesh, lx.symbol.i_VMAP_NORMAL)
                tags = lx.object.StringTag(polygons)
                left_out = polygon_hidden(polygons, tags)
                surfaces = 0
                for index in range(mesh.PolygonCount()):
                    polygons.SelectByIndex(index)
                    if lxu.utils.decodeID4(polygons.Type()) in ('CURV','BEZR','BSPL','LINE','OPNT'):continue
                    count = polygons.VertexCount()
                    if count < 3:
                        warnings.append('Skipped curve/line polygon in ' + item.name)
                        continue
                    try:
                        tag = tags.Get(lx.symbol.i_POLYTAG_MATERIAL) or ''
                    except LookupError:
                        tag = ''
                    if left_out():
                        if gone and gone[-2] + gone[-1] == surfaces:
                            gone[-1] += 1
                        else:
                            gone.extend((surfaces, 1))

                    def uv_of(name, count=count, tag=tag):
                        if mesh_reader.unnamed(name):
                            tried = (corner_values(polygons, which, count, 2) for which in firsts.get(tag, ()))
                            return next((values for values in tried if values), [])
                        if name not in uv_maps:
                            uv_maps[name] = first_map(mesh, lx.symbol.i_VMAP_TEXTUREUV, name)
                        return corner_values(polygons, uv_maps[name], count, 2)
                    polygon([point_indices[int(polygons.VertexByIndex(v))] for v in range(count)], tag,
                            lxu.utils.decodeID4(polygons.Type()) in ('SUBD', 'PSUB'), uv_of, corner_values(polygons, normal_map, count, 3), surfaces)
                    surfaces += 1
            transform = world_matrix(item)
            rest = None
            tension_rest = None
            if tension_wanted:
                try:
                    tension_rest = reference_points.read(item, len(vertices))
                except (LookupError, RuntimeError, AttributeError, TypeError) as exc:
                    warnings.append('Base mesh of %s could not be read for its Tension: %s.' % (item.name, exc))
            if rest_wanted and any((tag if tag in asking else '') in rest_wanted for tag in tags_in(groups)):
                try:
                    rest = reference_points.read(item, len(vertices))
                except (LookupError, RuntimeError, AttributeError, TypeError) as exc:
                    warnings.append('Rest positions of %s could not be read: %s.' % (item.name, exc))
                if rest is None:
                    # A deformer that adds or takes away points leaves no base point for each: the points as rendered
                    # serve, so that glitter in reference space draws (its flakes moving with the deformer, as in object
                    # space) rather than fail.
                    rest = vertices
            object_settings = options.object_values(properties.read(item))
            instance_records = sorted(instances.get(item.id, []),key=lambda pair:pair[0])
            if item.id in instances and render_visible(item):
                instance_records = [(item.id,transform)] + instance_records
            transforms = [value for identity,value in instance_records]
            from .rows import Faces, smoothing_available
            # Smoothed by the geometry adapter, a mesh of any size takes its material's Modo smoothing angle.
            native_smoothing = smoothing_available()
            for (subdivision, uv_name), tagged_faces in sorted(groups.items()):
                if isinstance(tagged_faces, tuple):
                    # Put together whole, above.
                    faces, face_materials, whole_uvs, whole_normals, whole_sets = tagged_faces
                    face_uvs = face_normals = extras = None
                else:
                    faces, face_materials, face_uvs, face_normals, extras = zip(*tagged_faces)
                    # (0 at a polygon without any, as whole_group has them; none at all where no polygon has.)
                    whole_uvs = [uv for face, values in zip(faces, face_uvs) for uv in values or [[0.0, 0.0]] * len(face)] if any(face_uvs) else []
                    whole_normals = [n for values in face_normals for n in values] if all(face_normals) else []
                    whole_sets = {key:[uv for face,values in zip(faces,extras) for uv in values.get(key,[[0,0]]*len(face))]
                                  for key in sorted({k for values in extras for k in values})}
                face_materials = face_tags.hide(face_materials if isinstance(face_materials, list) else list(face_materials), gone,
                                                ordinals.get((subdivision, uv_name)))
                if face_materials is None:
                    continue    # not one of them is rendered
                result['meshes'].append({'name': item.name, 'identity':item.id+'|'+str(subdivision)+'|'+uv_name, 'vertices': vertices,
                                         'uv_sets': whole_sets,
                                         # Faces as the adapter handed them over stay the run they came in (rows.Faces).
                                         'faces': faces if isinstance(faces, Faces) else list(faces), 'matrix': transform, 'material': '',
                                         'face_materials': face_materials,
                                         'uvs': whole_uvs,
                                         'normals': whole_normals,
                                         'geometry_settings': object_settings, 'object_override': object_settings['override'],
                                         'smooth': object_settings['smooth'] if object_settings['override'] else True,
                                         'subdivision_level': object_settings['level'],
                                         'subdivision': object_settings['subdivision'] if object_settings['override'] else subdivision})
                if result['meshes'][-1]['subdivision']:
                    # Its creases: Modo's subdivision weights, as MoonRay's crease sharpness.
                    creases, corners = subdivision_creases(mesh, result['meshes'][-1]['faces'])
                    if creases:
                        result['meshes'][-1]['creases'] = creases
                    if corners:
                        result['meshes'][-1]['corners'] = corners
                declared = {}
                every_tag = face_tags.run(face_materials)[0]
                for face_tag in every_tag:
                    # Polygons no material is set on wear the scene's base material; those left out smooth the ones beside
                    # them as they do shown.
                    worn = result['materials'].get(face_tags.own(face_tag)) or result['materials'].get('', {})
                    own, said = smoothing_said(worn) or (False, None)
                    if not own:
                        # Modo's own smoothing angle, as Modo draws the mesh. Working it out takes seconds on a heavy mesh,
                        # which is then smoothed all over, as MoonRay smooths, and named in a notice.
                        modo_said, said = said, None
                        if modo_said is not None and modo_said < 179.0:
                            if len(faces) <= SMOOTHING_ANGLE_FACES or native_smoothing:
                                said = modo_said
                            elif item.name not in smoothed_whole:
                                smoothed_whole.append(item.name)
                    if said is not None:
                        declared[face_tag] = said
                if not declared and native_smoothing and any(map(face_tags.hidden, every_tag)):
                    # Smooth all over, which a renderer would work out without them.
                    declared = dict.fromkeys(every_tag, 180.0)
                if declared:
                    result['meshes'][-1]['material_smoothing'] = declared
                if map_names:
                    result['meshes'][-1]['_vertex_maps'] = map_names
                if painted:
                    point_maps, corner_maps = vertex_maps.for_faces(painted, ordinals.get((subdivision, uv_name), []))
                    if point_maps:
                        result['meshes'][-1]['point_attributes'] = point_maps
                    if corner_maps:
                        result['meshes'][-1]['corner_attributes'] = corner_maps
                if rest is not None:
                    result['meshes'][-1].setdefault('point_attributes', {})[reference_points.NAME] = {'kind': 'vec3', 'values': rest}
                if tension_rest is not None:
                    result['meshes'][-1][tension_layers.REST] = tension_rest
                if parts is not None:
                    shaped = result['meshes'][-1]
                    shaped.setdefault('corner_attributes', {})[VARIATION_PART_MAP] = {
                        'kind': 'float', 'values': point_numbers.part_numbers(item.id, parts, list(ordinals.get((subdivision, uv_name), [])), shaped['faces'])}
                if mask_polygons is not None:
                    result['meshes'][-1]['_mask_tags'] = shader_tree_masks.face_tags(mask_polygons, list(ordinals.get((subdivision, uv_name), [])))
                own_attributes = primitive_attributes.read(item)
                if own_attributes:
                    result['meshes'][-1]['attributes'] = own_attributes
                if item.id in instances:
                    result['meshes'][-1]['instances'] = transforms
                    result['meshes'][-1]['instance_ids'] = [identity for identity,value in instance_records]
                    held = [own_attributes if identity == item.id else instance_attributes.get(identity, []) for identity,value in instance_records]
                    if any(held):
                        result['meshes'][-1]['instance_attributes'] = held
                # Its normals, size and faces by material worked out meanwhile, for the writing (ahead.py).
                ahead.take(result['meshes'][-1], known_materials)
        # World/locator projections cannot share baked UVs across transforms.
        # Keep ordinary UV instances shared; expand only affected prototypes.
        expanded = []
        descriptors = coordinates.descriptors(result['materials'])
        for mesh in result['meshes']:
            projected = {k:d for k,d in descriptors.items() if d.get('projection','uv')!='uv' and k in mesh.get('uv_sets',{})}
            if not projected or 'instances' not in mesh:
                expanded.append(mesh)
                continue
            for index, transform in enumerate(mesh['instances']):
                instance = dict(mesh,name=mesh['name']+' / instance %d'%index,
                                identity=mesh['identity']+'|'+mesh['instance_ids'][index],matrix=transform,uv_sets=dict(mesh['uv_sets']),
                                # (Which item it stands by: incremental.stands_by.)
                                instance_item=mesh['instance_ids'][index])
                instance.pop('instances')
                instance.pop('instance_ids',None)
                for key,descriptor in projected.items():
                    # (All at once, by the plug-in: face by face, a noise put on the four tyres of a car held Modo for 77 s.)
                    instance['uv_sets'][key] = coordinates.mesh_corners(descriptor,mesh['vertices'],mesh['faces'],[],transform)
                expanded.append(instance)
        result['meshes'] = expanded
    if dirty_meshes and reuse_geometry:
        ranks={m['identity']:i for i,m in enumerate(reuse_geometry['meshes'])}
        result['meshes'].sort(key=lambda m:(ranks.get(m['identity'],len(ranks)),m['identity']))
    from .entities import class_of as moonray_class, NATIVE_LIGHTS, prototype_light, prototype_light_values
    dome_lights = []
    # Whether a light that is not among result['lights'] shines (a MoonRay light, a Dome Light): for the notice below.
    shining = False
    # The lights of the scene that are not rendered, and why, for the Diagnostics (facts.lights): [name, why, item].
    left_out=result['_left_out']=[]
    told=len(warnings)
    for item in scene.items('light'):
        if not render_visible(item):
            left_out.append([item.name,'not set to render' if channel(item,'render','default') in ('off','no',False) else 'hidden',item.id])
            continue
        # A MoonRay light made a Modo light (its package, entities.NATIVE_LIGHTS) is a MoonRay item, read as one
        # (entities.collect): not again as a Modo light. But a MoonRay MeshLight made a Modo Mesh Light that names no mesh
        # as its geometry shines from its Prototype, read here as a Modo Mesh Light (entities.prototype_light).
        prototyped = prototype_light(item)
        if moonray_class(item) in NATIVE_LIGHTS and not prototyped:
            # (A portal gives no light of its own: it shows the environment's the way in.)
            shining = shining or (moonray_class(item) != 'PortalLight' and bool(channel(item, 'mr_on', True)))
            continue
        if item.type == 'domeLight':
            # A Modo Dome Light (not a MoonRay one, read with the MoonRay items): an environment light of its colour and
            # strength, beside the scene's environment as in Modo, in every engine. It was skipped ("Skipped unsupported
            # light"), so a scene lit by one rendered without it (the user, 2026-12-15: "see if the dome light could be
            # fixed"). A picture on its light material is not used yet: said.
            made = dome_light(item, warnings)
            dome_lights.extend(made if isinstance(made, list) else [made])
            shining = shining or any(dome_lights)
            continue
        types = {'sunLight': 'DistantLight', 'pointLight': 'SphereLight', 'areaLight': 'RectLight', 'spotLight': 'SpotLight',
                 # A Mesh Light shines from its Prototype mesh's shape (mesh_light_shape), as MoonRay's MeshLight.
                 'meshLight': 'MeshLight',
                 # A Photometric light: a point shining by its IES profile (ies_lights).
                 'photometryLight': 'SphereLight'}
        if item.type not in types:
            warnings.append('Skipped unsupported light: ' + item.name)
            left_out.append([item.name,'a kind MoonRay has none of',item.id])
            continue
        try:
            material = item.material
        except AttributeError:
            # A light the modo module does not know as one (a Mesh Light): its light material is a child of it.
            material = next((child for child in item.children() if child.type == 'lightMaterial'), None)
        if material and not channel(material, 'enable', 1):
            # Its material's eye is off in the Shader Tree: in Modo's own renders such a light gives no light.
            warnings.append('Light %s gives no light: its light material is switched off in the Shader Tree.' % item.name)
            left_out.append([item.name,'its material is off',item.id])
            continue
        light = {'kind': types[item.type], 'identity':item.id, 'name':item.name, 'matrix': world_matrix(item),
                 'color': color(material, 'lightCol') if material else [1, 1, 1],
                 'intensity': float(channel(item, 'radiance', 1)),
                 'angle': max(.01, math.degrees(float(channel(item, 'spread', 0)))),
                 'radius': max(.001, float(channel(item, 'radius', .05))),
                 'cone': min(179.0, max(.01, math.degrees(float(channel(item, 'cone', math.pi / 4))))),
                 'soft_edge': max(0.0, math.degrees(float(channel(item, 'edge', 0)))),
                 'width': float(channel(item, 'width', 1)), 'height': float(channel(item, 'height', 1)),
                 # Visible to Camera: the light seen shining where it stands (MoonRay's visible_in_camera).
                 'camera_visible': bool(channel(item, 'visCam', 0))}
        if item.type == 'meshLight':
            shape = mesh_light_shape(item, warnings)
            if shape is None:
                continue
            light.update(matrix=shape['matrix'], shape=shape, area=world_area(shape))
            if prototyped:
                # Its strength, colour and whether the camera sees it are its MoonRay settings, as a MeshLight keeps them.
                strength, colour, seen = prototype_light_values(item)
                light.update(intensity=strength, color=colour, camera_visible=seen)
            if not light['area'] > 0:
                warnings.append('Mesh light %s gives no light: its Prototype has no area.' % item.name)
                continue
        if item.type == 'sunLight' and channel(item,'sunPos',False):
            from .sun import matrix as sun_matrix, physical as physical_sun
            light['matrix']=sun_matrix(item)
            # Modo works out this sun's colour and strength from its height and the haze.
            light['color'],light['intensity']=physical_sun(item)
        if item.type == 'photometryLight':
            # A point (no radius of its own), its Radiance per steradian as a Point light's, times its IES profile. Its
            # Width and Height (0, a luminaire's size) are not a sphere's: left at a point's.
            light.update(radius=.001, width=1.0, height=1.0)
            profile = str(channel(item, 'filename', '') or '')
            import os.path
            if profile and os.path.isfile(profile):
                light['ies'] = profile
            else:
                warnings.append('Photometric light %s has no IES file%s: it shines alike all round.' % (item.name, ' (%s is missing)' % profile if profile else ''))
        # The light's Shader Tree images (light_images): its colour, or a picture across it.
        from . import light_images
        try:
            drawn, left_out = light_images.read(item, ((properties.scene_settings().get('production') or {}).get('lights') or {}).get(item.id, {}).get('shader_tree_images'))
            light_images.apply(light, drawn, warnings)
            warnings.extend('The image %s on light %s is not drawn: %s.' % (name, item.name, why) for name, why in left_out)
        except (LookupError, RuntimeError, ValueError, OSError, TypeError, AttributeError) as exc:
            warnings.append('The images on light %s are not drawn: %s.' % (item.name, exc))
        # Modo's radiance and MoonRay's intensity are different measures for every kind of light. A MoonRay MeshLight
        # read by its Prototype (prototyped) has MoonRay's intensity already.
        from .light_units import intensity as moonray_intensity
        if not prototyped:
            light['intensity']=moonray_intensity('pointLight' if item.type == 'photometryLight' else item.type,light['intensity'],light,str(channel(item,'shape','rectangle')))
        result['lights'].append(light)
    for kind in (('textureLayer',) if evaluated_geometry else ('replicator', 'textureLayer')):
        if scene.items(kind, superType=False):
            warnings.append('%s items are not translated in this version.' % kind)
    for volume in scene.items('volume',superType=False):
        if not properties.scene_settings().get('production',{}).get('objects',{}).get(volume.id,{}).get('geometry_file'):
            warnings.append('Volume '+volume.name+': attach a VDB file in MoonRay > Light Links, Emitters and Volumes (Objects / geometry).')
    from .environments import collect as collect_environments
    result['environments'] = collect_environments(scene, warnings) + [d for d in dome_lights if d]
    # With every light hidden the scene is still lit where an environment is: said, since Modo's own renderer
    # leaves such a scene dark unless Global Illumination is on.
    lit=[environment for environment in result['environments'] if environment.get('indirect',True)
         and not environment.get('dark') and not (environment.get('layers') and all(layer.get('dark') for layer in environment['layers']))]
    if not result['lights'] and not shining and lit and list(scene.items('light')):
        warnings.append('No lights are visible. The scene is lit by the environment (%s); turn its eye off, or set Environment lights the scene to Follow Modo in the MoonRay preferences, for no light at all.'
                        % ', '.join(environment['name'] for environment in lit))
    said_again+=warnings[told:]
    solar_discs(result)
    scene_steps.step('Fur, curves and particles')
    from .extra_geometry import Kept,collect as collect_extra,furs as furs_extra
    reusing=reuse_geometry is not None and not dirty_meshes and not (evaluated_geometry and refresh_materials)
    # An edit's reading has all of it anew that is of an item it reads again, or hangs on one (extra_geometry.Kept), the rest as it was.
    extras=Kept.beside(scene,dirty_meshes or (),reuse_geometry) if reuse_geometry is not None and not reusing else None
    told_of=result['_extras_told']=reuse_geometry.get('_extras_told') if reusing else {}
    # Render Curve as Polygons' tubes (extra_geometry.tube_meshes) are made again with the curves, read as written: those
    # a reading kept from the last let go first.
    if not evaluated_geometry and not reusing:
        result['meshes']=[m for m in result['meshes'] if '|tube|' not in str(m.get('identity','')) or extras is not None and m['identity'].split('|')[0] not in extras.again]
    if reusing:result['extra_geometry']=reuse_geometry.get('extra_geometry',[])
    elif evaluated_geometry:
        result['extra_geometry']=evaluated_extras(result.get('extra_geometry',[])+furs_extra(scene,warnings,result['meshes'],kept=extras,told=told_of),scene,warnings,
                                                  result.get('_evaluated_data'),lines_before,extras.again if extras is not None and dirty_meshes else None,told_of)
    else:result['extra_geometry']=collect_extra(scene,warnings,properties.scene_settings().get('production',{}),tubes=result['meshes'],kept=extras,told=told_of)
    from .extra_geometry import without_fur_bases
    # A Fur material that grows nothing is most often on a mesh that is hidden or set not to render: said, since
    # nothing else does.
    try:
        grown=any('|fur|' in str(entry.get('identity','')) for entry in result['extra_geometry'])
        if not grown and any(channel(layer,'enable',1) for layer in scene.items('furMaterial')):
            warnings.append('A Fur material is in the scene but no fur is grown: the mesh wearing it is hidden or set to Render: Off, or wears another material.')
    except (LookupError,RuntimeError,TypeError):pass
    result['meshes']=without_fur_bases(result['meshes'],result['extra_geometry'],warnings)
    # A Mesh Light's Prototype is the light, not a surface of the scene: it would hide the light and block its light.
    result['meshes']=without_mesh_light_prototypes(result['meshes'],mesh_light_prototypes(scene))
    from .scene_references import capture as capture_references
    result['scene_references']=capture_references(scene,result)
    result['time']=lx.service.Selection().GetTime();result['fps']=float(scene.fps);result['frame']=round(result['time']*result['fps'])
    result['asset_owners']={}
    for identity,settings in properties.scene_settings().get('production',{}).get('objects',{}).items():
        if settings.get('geometry_file'):
            try:result['asset_owners'][identity]={'matrix':world_matrix(scene.item(identity))}
            except LookupError:warnings.append('Geometry asset owner is missing: '+identity)
    result['motion_policies']={identity:v.get('motion_topology','auto') for identity,v in properties.scene_settings().get('production',{}).get('objects',{}).items()}
    result['source_assets']=[]
    for clip in scene.items('videoStill',superType=False):
        filename=channel(clip,'filename','')
        if filename:
            from .textures import asset_path,resolve_scene_source
            try:path,_=resolve_scene_source(filename,getattr(scene,'filename',None))
            except ValueError as exc:
                warnings.append(str(exc));path=filename
            result['source_assets'].append(str(asset_path(path)))
    from .entities import collect as collect_entities
    told=len(warnings)
    result['entities']=collect_entities(scene,warnings)
    from .camera_choice import modo_render_moonray
    picked = any(entity.get('parameters', {}).get('modo_render_camera') for entity in result['entities'])
    chosen_in_modo = modo_render_moonray(scene) if keyed is None and not picked else None
    if chosen_in_modo is not None:
        # A MoonRay camera made Modo's render camera (it is a Modo camera too) is the one rendered through, where no
        # MoonRay camera is chosen to render through already.
        from .entities import catalog as entity_catalog
        for entity in result['entities']:
            if entity_catalog().get(entity.get('class'), {}).get('category') == 'camera':
                entity.setdefault('parameters', {})['modo_render_camera'] = entity.get('identity') == chosen_in_modo.id
    if keyed is not None:
        # A key decides which camera renders: a MoonRay camera item keyed is the one rendered through, and a Modo
        # camera keyed renders in place of every MoonRay one.
        from .entities import catalog as entity_catalog
        for entity in result['entities']:
            if entity_catalog().get(entity.get('class'), {}).get('category') == 'camera':
                entity.setdefault('parameters', {})['modo_render_camera'] = bool(keyed[1]) and entity.get('identity') == keyed[0].id
        result['camera_keyed'] = keyed[0].id
    if spherical:
        spherical_camera(result, camera, channel(camera, 'projType', '') == 'sphericalvr', warnings)
    # A dwVintageCamera whose aperture and Physical exposure leave the picture dark.
    from .entities import vintage_darkness
    try:
        dark = vintage_darkness(result)
    except (KeyError, TypeError, ValueError):
        dark = None  # what is wrong with the camera is said as its scene is written
    if dark:
        warnings.append(dark)
    said_again += warnings[told:]
    # A MoonRay camera rendered through is a Modo camera too: its own Overscan holds, not the render camera's.
    through = next((entity for entity in result['entities'] if entity.get('parameters', {}).get('modo_render_camera')), None)
    if through is not None:
        try:
            through_item = scene.item(through['identity'])
            overscan = float(channel(through_item, 'overscan', 1.0))
            from .entities import uses_modo_lens
            if uses_modo_lens(through_item, through.get('class')):
                # Its own shutter too, as its Camera tab has it (Blur Length and Blur Offset), for the motion read.
                result['camera']['shutter_length'] = float(channel(through_item, 'blurLen', .5))
                result['camera']['shutter_offset'] = float(channel(through_item, 'blurOff', 0))
            # Its own Rotation Motion Blur and Rotation Motion Keys (camera_motion), a Modo camera's.
            if through_item.type == 'camera':
                result['camera'].update(_camera_motion(through_item))
        except (LookupError, KeyError, TypeError, ValueError):
            overscan = float(result['camera'].get('overscan', 1.0))
        if overscan > 1.0:
            result['camera']['overscan'] = overscan
        else:
            result['camera'].pop('overscan', None)
    # Native shapes are absent from Modo's evaluated surface list but still use named materials.
    for entity in result['entities']:
        tag = entity.get('parameters', {}).get('modo_material')
        if tag in native_shape_materials:
            result['materials'].setdefault(tag, native_shape_materials[tag])
    # The kit's Ocean Plane items made meshes, each wearing its sea (ocean_plane).
    from . import ocean_plane
    ocean_plane.apply(result, warnings)
    # The kit's Backplate item made its environments, the camera's card and its ground (backplate).
    from . import backplate
    if any(entity.get('class') == backplate.CLASS for entity in result.get('entities') or []):
        backplate.apply(result, warnings, backplate_cameras(scene))
    # Objects made shadow catchers on their MoonRay Object tab, where no Backplate gave them its photo.
    backplate.catchers(result, warnings)
    from .native_light_links import capture as capture_light_links
    told=len(warnings)
    result['native_light_links']=capture_light_links(scene,result,warnings)
    # Modo's light volumetrics and environment fog, as meshes of MoonRay fog: made anew at every reading, meshes kept
    # from an earlier one included, where the lights and the camera now stand.
    from .volumetrics import capture as capture_volumetrics
    capture_volumetrics(scene,result,warnings)
    said_again += warnings[told:]
    # Render Boolean items: what they cut, and their cut faces as meshes (MoonRay Source Override "Render booleans").
    from .render_booleans import capture as capture_booleans
    scene_steps.step('Render Booleans and volumes')
    capture_booleans(scene,result,warnings)
    # Overlapping dielectrics: each object's Dielectric Priority on its own copy of its materials (dielectrics.py).
    from . import dielectrics
    dielectrics.apply(result,warnings)
    # A fog volume renders as the rain volume of its droplets (entities.fog_as_rain).
    from .entities import fog_as_rain
    for entity in result['entities']:
        fog_as_rain(entity)
    # A rain volume's sun, chosen when it was made: said where it has none, or none that is a directional light.
    from .entities import rain_sun
    for entity in result['entities']:
        if entity.get('class')=='RainVolume':
            said=rain_sun(entity,result['lights'])[1]
            if said:warnings.append(said);said_again.append(said)
    # Modo's Blob and Sprite items, made from their particles at this moment: a mesh and a VDB fog (particles).
    from . import particles
    particles.apply(scene,result,warnings)
    if smoothed_whole:
        warnings.append("Smoothed all over rather than within their material's smoothing angle, having more than %d polygons: %s. "
                        'Set a smoothing angle in the MoonRay material settings to hold it.'
                        % (SMOOTHING_ANGLE_FACES, ', '.join(smoothed_whole[:6]) + (' ...' if len(smoothed_whole) > 6 else '')))
    unworn(scene, result, warnings)
    # The materials nothing rendered wears are not handed on: their images were made ready for MoonRay (maketx) and
    # MoonLightIPR all the same, a hidden mesh's textures among them.
    if result.get('meshes'):
        worn = worn_tags(result)
        result['materials'] = {tag: material for tag, material in result['materials'].items() if tag in worn}
    result['cryptomatte_objects'] = cryptomatte_objects(scene)
    # Each of these reads a weight of the kit's own (a layer's vmap): looked for only where one is, or the meshes are new.
    from . import material_edit
    words = material_edit.words(result.get('materials'))
    if reuse_geometry is None or evaluated_geometry or dirty_meshes or material_edit.holds(words, b'vmap'):
        # Modo's Occlusion textures: how open each point of the meshes that wear them is, worked out over the whole scene.
        try:
            from . import occlusion
            occlusion.apply(result, warnings)
        except (ValueError, OSError) as exc:
            warnings.append('Occlusion textures are left out: %s' % exc)
        # Modo's Tension textures: how each mesh wearing one has stretched or folded from its base mesh.
        from . import tension
        tension.apply(result, warnings)
        # Gradients on Texture U or V: the UV map at each corner, as a weight.
        from . import texture_uv
        texture_uv.apply(result, warnings)
    # Graphs' Modo Mask nodes: on each mesh, 1 where it is in the mask, 0 where not.
    if material_edit.holds(words, b'modo_mask') and shader_tree_masks.wanted(result.get('materials')):
        shader_tree_masks.apply(result, warnings, shader_tree_masks.coverage(scene, result['materials']))
    result['warnings'] = sorted(set(warnings))
    result['_notices_again'] = sorted(set(said_again))
    return result


def spherical_camera(result, camera, vr, warnings):
    """A Modo camera of Spherical Map or Spherical VR projection rendered through MoonRay's spherical camera, the whole
    sphere about its place (latitude-longitude, laid out as Modo lays it), in every engine,
    where no MoonRay camera item is chosen to render through already. Spherical VR renders one picture, from the camera's
    place, with a notice. The scene stopped with "Unsupported camera projection" before."""
    from .entities import catalog as entity_catalog, CAMERA_NEAR
    from .camera import SPHERICAL, spherical_place
    cameras = [entity for entity in result.get('entities') or [] if entity_catalog().get(entity.get('class'), {}).get('category') == 'camera']
    if any(entity.get('parameters', {}).get('modo_render_camera') for entity in cameras):
        return
    parameters = {'modo_render_camera': True, 'near': CAMERA_NEAR}
    if not vr:
        # Spherical Map is the sphere seen from outside: the camera's +Z (behind its view) in the middle of the picture,
        # its +X a quarter to the right, its -X a quarter to the left. The direction at longitude L (-180 degrees at the
        # left edge) and latitude f is (sin L cos f, sin f, cos L cos f) in the camera's own axes. MoonRay's longitude phi
        # looks along (sin phi, ., -cos phi): phi = 180 - L, its longitudes from 360 degrees at the left edge down to 0
        # at the right, about the camera as it stands (a turn cannot mirror the picture).
        parameters.update(min_longitude=360.0, max_longitude=0.0)
    result.setdefault('entities', []).append({
        'identity': camera.id + SPHERICAL, 'name': camera.name, 'class': 'SphericalCamera', 'matrix': spherical_place(world_matrix(camera), vr),
        'spherical_vr': bool(vr), 'parameters': parameters, 'attributes': {}})
    if vr:
        warnings.append('Camera %s: Spherical VR renders as one spherical picture from the camera, not a pair of eyes.' % camera.name)


def backplate_cameras(scene):
    """The scene's cameras by name, as a Backplate's Projection Camera throws the photo from one: where it stands, its
    lens and film (the film's width as its Film Width says; its height from the render's picture)."""
    found = {}
    try:
        cameras = list(scene.items('camera', superType=True))
    except (LookupError, RuntimeError, TypeError):
        return found
    for camera in cameras:
        try:
            found[camera.name] = {'matrix': world_matrix(camera), 'focal_mm': float(channel(camera, 'focalLen', .05)) * 1000,
                                  'film_mm': float(channel(camera, 'apertureX', .036)) * 1000, 'film_offset': [0.0, 0.0],
                                  'pixel_aspect': 1.0, 'projection': 'ortho' if channel(camera, 'projType', 'persp') == 'ortho' else 'persp',
                                  'ortho_width': float(channel(camera, 'apertureX', .036))}
        except (LookupError, RuntimeError, TypeError, ValueError):
            continue
    return found


def cryptomatte_objects(scene):
    """The Cryptomatte name and ID each object is given in its Cryptomatte tab, {item: {'name', 'id'}}, for those given one."""
    import json
    found = {}
    for item in scene.items('locator', superType=True):
        try:
            held = json.loads(item.readTag(properties.TAG))
        except (LookupError, RuntimeError, ValueError, TypeError):
            continue
        if isinstance(held, dict) and (held.get('crypto_name') or held.get('crypto_id')):
            found[item.id] = {'name': str(held.get('crypto_name') or '').strip(), 'id': int(held.get('crypto_id') or 0)}
    return found
