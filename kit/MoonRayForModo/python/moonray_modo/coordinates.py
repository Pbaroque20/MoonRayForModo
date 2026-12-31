# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Deterministic per-layer UV coordinates, including baked locator projections."""
import contextvars
import hashlib
import json
import math
from contextlib import contextmanager
from . import rows
from .serialization import ByLists

# The mesh's own UVs as a primitive attribute (rdla), beside its uv_list: what ModoTextureMap's named sets are measured
# from where a bump moves the surface's st.
PRIMARY_UV = 'modo_primary_uv'
_ALIASED = contextvars.ContextVar('coordinates_aliased', default=frozenset())
# The render camera a Front projection throws its texture from, as the scene's reading has it (host sets it): (camera, the
# picture's width over its height).
FRONT = {'camera': None, 'aspect': 16 / 9.0}


def front_projector():
    from .backplate import Projector
    if not FRONT['camera']:
        raise ValueError('Front projection needs the render camera')
    return Projector('front', FRONT['camera'], FRONT['aspect'])


def front_corners(points_by_face, world_matrix, object_space=False):
    """Each corner's place on the render camera's picture (Modo's Front projection), for faces given as lists of points in
    the mesh's space: 0 to 1 across the frame, beyond it outside, as a repeated texture. Behind the camera, 0."""
    from .backplate import transform
    projector = front_projector()
    values = []
    for corners in points_by_face:
        for p in corners:
            # Where it stands in the world always counts: the camera sees it there.
            held = projector.point(p if world_matrix is None else transform(world_matrix, p), clip=False)
            values.append(held if held else (0.0, 0.0))
    return values


# Whether a mesh's named set is its own UVs, by the two (runs of numbers, which are never written into): they were compared again for every
# mesh each time the scene was written, half of what a car's writing took, though a mesh that has not changed comes back as the same ones.
_OWN = ByLists()


def _own(values, uvs):
    if values is uvs:
        return True
    if len(values) != len(uvs):
        return False
    if not (isinstance(values, rows.Rows) and isinstance(uvs, rows.Rows)):
        return values == uvs
    key = id(values), id(uvs)
    held = _OWN.get(key, (values, uvs))
    if held is None:
        held = (values == uvs,)
        _OWN.put(key, (values, uvs), held[0])
    return held[0]


def aliased_keys(meshes):
    """The named sets (a mesh's uv_sets, by coordinate key) that hold the mesh's own UVs (its uvs, written as uv_list
    and as modo_primary_uv) on every mesh that has them: a layer laid on with its mesh's UV map as it is, untiled and
    unturned. They are read from modo_primary_uv instead (attribute), and not written a third time: the same numbers
    under another name, so the same picture. A tester's dragon carried each mesh's UVs three times, 6 MB a copy as
    text. Equal only as the very same numbers (rows.Rows compares its bytes): numbers held otherwise are written as
    they were."""
    found = {}
    for mesh in meshes:
        uvs = mesh.get('uvs')
        for key, values in (mesh.get('uv_sets') or {}).items():
            if found.get(key) is False:
                continue
            found[key] = bool(uvs) and _own(values, uvs)
    return frozenset(key for key, same in found.items() if same)


def alias(meshes):
    """The scene being written reads these meshes' sets that are their own UVs from modo_primary_uv (aliased_keys),
    until aliasing's end."""
    _ALIASED.set(aliased_keys(meshes))


def aliased():
    """The coordinate keys read from modo_primary_uv in the scene being written."""
    return _ALIASED.get()


@contextmanager
def aliasing():
    """A scene's writing: none read from modo_primary_uv until alias says which, and none after it."""
    token = _ALIASED.set(frozenset())
    try:
        yield
    finally:
        _ALIASED.reset(token)


def attribute(key):
    """The primitive attribute a layer's coordinates are read from (graph, nodes): its own named set, or modo_primary_uv
    where its set is the mesh's own UVs on every mesh (aliased_keys)."""
    return PRIMARY_UV if key in _ALIASED.get() else key


def key(layer):
    fields = {name: layer.get(name) for name in
              ('uv_map', 'projection', 'locator_matrix', 'axis', 'uv_matrix', 'rotation', 'scale')}
    if layer.get('object_space'):
        # Laid out in each mesh's own space rather than the world's.
        fields['object_space'] = True
    if layer.get('projection') == 'front':
        # Thrown from the render camera: another place of it is another set of UVs.
        camera = FRONT['camera'] or {}
        fields['front'] = [camera.get('matrix'), camera.get('focal_mm'), camera.get('film_mm'), camera.get('film_offset'),
                           round(float(FRONT['aspect']), 6)]
    return 'modo_uv_' + hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:24]


def descriptors(materials):
    result = {}
    for material in materials.values():
        for child in material.get('material_stack', [material]):
            for source in [child] + child.get('native_dependencies', []):
                graph_layers=[]
                if source.get('node_graph'):
                    from . import nodes   # nodes imports this module: imported here, once it is loaded
                    graph_layers=nodes.descriptors(source['node_graph'])
                for layer in source.get('layers', [])+graph_layers:
                    if layer.get('coordinate_key'):
                        result[layer['coordinate_key']] = layer
    return result


def asked(materials):
    """What each material asks of the meshes that wear it, of their UVs: {tag: (its own UV map, the coordinate keys of its
    layers)}. A layer's key names all that its coordinates are worked out from (key): anything else of it, an image's gamma or a
    noise's colours, is no reason to read a mesh again."""
    result = {}
    for tag, material in materials.items():
        maps = material.get('textures') or {}
        result[tag] = (material.get('uv_map') or (next(iter(maps.values())).get('uv_map') if maps else '') or '', sorted(descriptors({tag: material})))
    return result


def transform(point, matrix):
    return [sum(point[j] * matrix[j*4+i] for j in range(3)) + matrix[12+i] for i in range(3)]


def inverse(matrix):
    rows = [[float(matrix[r*4+c]) for c in range(4)] + [float(r == c) for c in range(4)] for r in range(4)]
    for col in range(4):
        pivot = max(range(col, 4), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError('Texture locator has a singular transform')
        rows[col], rows[pivot] = rows[pivot], rows[col]
        divisor = rows[col][col]
        rows[col] = [x/divisor for x in rows[col]]
        for r in range(4):
            if r != col:
                factor = rows[r][col]
                rows[r] = [a-factor*b for a,b in zip(rows[r], rows[col])]
    return [v for row in rows for v in row[4:]]


def facing(corners):
    """(the axis a polygon faces along most, 1 or -1 which way), by Newell's normal: which side of a cube it is laid out by (cubic). However small it
    is; one without an area faces nowhere, what is left of its normal being the rounding of its points, and is laid out from in front: it shows
    nothing of it, where it stopped the whole scene. (native-modo/projections.cpp the same.)"""
    normal, terms = [0., 0., 0.], 0.
    for p, q in zip(corners, corners[1:] + corners[:1]):
        parts = (p[1]-q[1])*(p[2]+q[2]), (p[2]-q[2])*(p[0]+q[0]), (p[0]-q[0])*(p[1]+q[1])
        for i in range(3):
            normal[i] += parts[i]
            terms += abs(parts[i])
    dominant = max(range(3), key=lambda i: abs(normal[i]))
    return (2, 1) if abs(normal[dominant]) <= 1e-12 * terms else (dominant, 1 if normal[dominant] >= 0 else -1)


def corner_layer(layer):
    """The layer as its coordinates are baked at the corners: Triplanar, three planes blended at each point, as its Z
    plane (x, y), the one an engine that reads the corners alone shows."""
    if layer.get('projection') == 'triplanar':
        return dict(layer, projection='planar', axis='z')
    return layer


def face(layer, positions, uv, world_matrix):
    layer = corner_layer(layer)
    projection = layer.get('projection', 'uv')
    if projection == 'uv':
        if len(uv) != len(positions):
            raise ValueError('Missing UV values for ' + (layer.get('uv_map') or 'the first UV map'))
        values = uv
    elif projection == 'front':
        values = front_corners([positions], world_matrix, layer.get('object_space'))
    else:
        inv = inverse(layer['locator_matrix'])
        if layer.get('object_space'):
            # The mesh's own space: where it stands in the world does not come into it.
            points = [transform(p, inv) for p in positions]
        else:
            points = [transform(transform(p, world_matrix), inv) for p in positions]
        axis = layer.get('axis', 'z')
        points = [(p[1],p[2],p[0]) if axis in ('x',0) else
                  (p[0],p[2],p[1]) if axis in ('y',1) else p for p in points]
        dominant = None
        if projection == 'cubic':
            if len(points)<3:
                raise ValueError('Cubic projection requires a polygon')
            dominant,sign=facing(points)
        values = []
        for x,y,z in points:
            if projection == 'planar':
                value = (x+.5, y+.5)
            elif projection == 'cubic':
                if dominant==0: value=(-sign*z+.5,y+.5)
                elif dominant==1: value=(x+.5,-sign*z+.5)
                else: value=(sign*x+.5,y+.5)
            elif projection == 'cylindrical':
                value = (.5+math.atan2(x,z)/(2*math.pi), y+.5)
            elif projection == 'spherical':
                length = max(1e-12, math.sqrt(x*x+y*y+z*z))
                value = (.5+math.atan2(x,z)/(2*math.pi), .5+math.asin(max(-1,min(1,y/length)))/math.pi)
            else:
                raise ValueError('Unsupported texture projection: ' + projection)
            values.append(value)
        if projection in ('spherical','cylindrical') and max(v[0] for v in values)-min(v[0] for v in values) > .5:
            values = [(u+1 if u < .5 else u,v) for u,v in values]
    return transform_uv(layer,values)


def transform_uv(layer, values):
    a,b,c,d,e,f = layer.get('uv_matrix', [1,0,0,0,1,0])
    rotation = layer.get('rotation', 0)
    cosine, sine = math.cos(rotation), math.sin(rotation)
    sx,sy = layer.get('scale', [1,1])
    # UVs as Modo handed them over, all at once by the geometry adapter: the same arithmetic.
    moved = rows.uv_transform(values, (a, b, c, d, e, f, cosine, sine, sx, sy))
    if moved is not None:
        return moved
    return [[((x := a*u+b*v+c)*cosine-(y := d*u+e*v+f)*sine)*sx, (x*sine+y*cosine)*sy] for u,v in values]


def mesh_corners(layer, vertices, faces, uv, world_matrix):
    """Bake independently per polygon, keeping seam correction local to a face."""
    count = rows.corner_count(faces)
    if layer.get('projection','uv') == 'uv' and len(uv) != count:
        raise ValueError('Named UV count does not match mesh corners')
    if layer.get('projection','uv') == 'uv':
        # Each corner's own UV, moved as face() moves it: the same numbers, without a step for each polygon. Where
        # the layer moves them not at all, the very list, by which what was worked out from it (and written of it) is
        # kept.
        if list(layer.get('uv_matrix', [1,0,0,0,1,0])) == [1,0,0,0,1,0] and not layer.get('rotation', 0) and list(layer.get('scale', [1,1])) == [1,1]:
            return uv
        return transform_uv(layer, uv)
    # As face() for each polygon, with the locator's inverse found once and each point put into the locator's space
    # once, not at every corner: the same numbers, in a small part of the time (a 324,706-face mesh took 53 s).
    layer = corner_layer(layer)
    projection = layer['projection']
    if projection == 'front':
        # From the render camera, as Modo's Front projection: each corner where it falls in the frame.
        return transform_uv(layer, front_corners([[vertices[i] for i in polygon] for polygon in faces if polygon],
                                                 world_matrix, layer.get('object_space')))
    if projection not in ('planar','cubic','cylindrical','spherical'):
        raise ValueError('Unsupported texture projection: ' + projection)
    inv = inverse(layer['locator_matrix'])
    axis = layer.get('axis', 'z')
    moved = _project_natively(layer, projection, inv, axis, vertices, faces, world_matrix)
    if moved is not None:
        return moved
    def placed(p):
        p = transform(p, inv) if layer.get('object_space') else transform(transform(p, world_matrix), inv)
        return (p[1],p[2],p[0]) if axis in ('x',0) else (p[0],p[2],p[1]) if axis in ('y',1) else p
    points = [placed(p) for p in vertices]
    atan2, asin, sqrt, tau, pi = math.atan2, math.asin, math.sqrt, 2*math.pi, math.pi
    values = []
    for polygon in faces:
        if not polygon:
            continue
        corners = [points[i] for i in polygon]
        if projection == 'planar':
            values.extend((x+.5, y+.5) for x,y,z in corners)
            continue
        if projection == 'cubic':
            if len(corners)<3:
                raise ValueError('Cubic projection requires a polygon')
            dominant,sign=facing(corners)
            if dominant==0: values.extend((-sign*z+.5,y+.5) for x,y,z in corners)
            elif dominant==1: values.extend((x+.5,-sign*z+.5) for x,y,z in corners)
            else: values.extend((sign*x+.5,y+.5) for x,y,z in corners)
            continue
        if projection == 'cylindrical':
            own = [(.5+atan2(x,z)/tau, y+.5) for x,y,z in corners]
        else:
            own = [(.5+atan2(x,z)/tau, .5+asin(max(-1,min(1,y/max(1e-12, sqrt(x*x+y*y+z*z)))))/pi) for x,y,z in corners]
        if max(v[0] for v in own)-min(v[0] for v in own) > .5:
            own = [(u+1 if u < .5 else u,v) for u,v in own]
        values.extend(own)
    return transform_uv(layer, values)


PROJECTIONS = ('planar', 'cubic', 'cylindrical', 'spherical')


def _project_natively(layer, projection, inv, axis, vertices, faces, world_matrix):
    """mesh_corners()'s projection by the geometry adapter (native-modo/projections.cpp), moved by the layer's UV
    transform: the same numbers as 32-bit floats, as rows.Rows, as rows.uv_transform gives a UV map's. None where it
    cannot (no adapter, a face it leaves to Python to say what is wrong with)."""
    import ctypes
    from array import array
    from hashlib import blake2b
    native = rows._native()
    if native is None or not hasattr(native, 'MR_project') or not len(faces):
        return None
    try:
        held = rows.numbers(vertices, 3)
        points = array('d', held) if held is not None else array('d', (float(v) for p in vertices for v in p[:3]))
        if len(points) != 3 * len(vertices):
            return None
        corners = rows.corners(faces)
        corners = corners if corners is not None and corners.itemsize == 4 else array('I', (v for face in faces for v in face))
        counts = rows.counts(faces)
        counts = counts if counts is not None and counts.itemsize == 4 else array('i', map(len, faces))
        a, b, c, d, e, f = layer.get('uv_matrix', [1, 0, 0, 0, 1, 0])
        rotation = layer.get('rotation', 0)
        sx, sy = layer.get('scale', [1, 1])
        uv = (ctypes.c_double * 10)(a, b, c, d, e, f, math.cos(rotation), math.sin(rotation), sx, sy)
        inverse_of = (ctypes.c_double * 16)(*inv)
        world = (ctypes.c_double * 16)(*(world_matrix if world_matrix is not None and not layer.get('object_space') else [0.0] * 16))
    except (TypeError, ValueError):
        return None
    total = len(corners)
    out = array('f', bytes(8 * total))
    address = rows._address
    pointer = ctypes.c_void_p
    native.MR_project.restype = ctypes.c_int
    native.MR_project.argtypes = [pointer, ctypes.c_longlong, pointer, pointer, ctypes.c_longlong, pointer, pointer,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, pointer, pointer]
    if native.MR_project(address(points) if len(points) else None, len(vertices), address(corners) if total else None,
                         address(counts), len(counts), ctypes.addressof(inverse_of), ctypes.addressof(world),
                         1 if layer.get('object_space') else 0, 0 if axis in ('x', 0) else 1 if axis in ('y', 1) else 2,
                         PROJECTIONS.index(projection), ctypes.addressof(uv), address(out) if total else None):
        return None
    return rows.Rows(out, 2, 'projected:' + blake2b(memoryview(out), digest_size=16).hexdigest())


def affine(layer):
    a,b,c,d,e,f=layer.get('uv_matrix',[1,0,0,0,1,0])
    angle=layer.get('rotation',0);co,si=math.cos(angle),math.sin(angle)
    sx,sy=layer.get('scale',[1,1])
    matrix=[sx*(co*a-si*d),sx*(co*b-si*e),sy*(si*a+co*d),sy*(si*b+co*e)]
    offset=[sx*(co*c-si*f),sy*(si*c+co*f)]
    if any(not math.isfinite(v) for v in matrix+offset):raise ValueError('UV transform must be finite')
    if abs(matrix[0]*matrix[3]-matrix[1]*matrix[2])<1e-12:raise ValueError('Normal/bump UV transform is singular')
    return matrix,offset


# ModoProjectionMap's numbers for each projection it works out at each point (native-port/maps/ModoProjection).
PER_POINT = {'planar': 1, 'cylindrical': 2, 'spherical': 3, 'cubic': 4, 'front': 5, 'triplanar': 6}


def per_point(layer):
    """The settings of a ModoProjectionMap that works the layer's coordinates out at each point MoonRay shades, as
    face() and mesh_corners() bake them at the corners: {attribute: value}, numbers and lists. None for a layer laid on
    by a UV map, or by a projection the map does not work out."""
    projection = layer.get('projection', 'uv')
    if projection not in PER_POINT:
        return None
    matrix, offset = affine(layer)
    values = {'projection': PER_POINT[projection], 'axis': {'x': 0, 'y': 1, 'z': 2}.get(str(layer.get('axis', 'z')).lower(), layer.get('axis', 2)),
              'object_space': bool(layer.get('object_space')),
              'uv_u': [matrix[0], matrix[1], offset[0]], 'uv_v': [matrix[2], matrix[3], offset[1]],
              'baked_name': attribute(layer['coordinate_key']) if layer.get('coordinate_key') else ''}
    values['axis'] = int(values['axis'])
    if projection == 'triplanar':
        # One of its planes (triplanar_plane 0 X, 1 Y, 2 Z; the Z plane where none is named), its coordinates or its
        # weight (triplanar_output 1).
        values['plane'] = int(layer.get('triplanar_plane', 2))
        values['output'] = int(layer.get('triplanar_output', 0))
        values['hardness'] = float(layer.get('triplanar_hardness', 0.0))
    if projection == 'front':
        projector = front_projector()
        view = projector.view
        for i in range(3):
            values['camera%d' % i] = [view[i], view[4 + i], view[8 + i], view[12 + i]]
        values['lens'] = [projector.focal, projector.film, projector.film_height, 1.0 if projector.ortho else 0.0]
        values['shift'] = [projector.offset[0], projector.offset[1], projector.ortho_width]
        return values
    inv = inverse(layer['locator_matrix'])
    # transform(p, inv) as rows: each of the locator's coordinates from (x, y, z, 1).
    rows = [[inv[0 * 4 + i], inv[1 * 4 + i], inv[2 * 4 + i], inv[12 + i]] for i in range(3)]
    for i, row in enumerate(rows):
        values['row%d' % i] = row
    # A normal into the locator's space as the bake's polygon normal turns (its points moved, then crossed): the
    # linear part's cofactors.
    a, b, c = [row[:3] for row in rows]
    cross = lambda x, y: [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]  # noqa: E731
    for i, normal in enumerate((cross(b, c), cross(c, a), cross(a, b))):
        values['normal%d' % i] = normal
    return values


def per_point_attributes(layer):
    """per_point(layer) as the scene's text writes a ModoProjectionMap's attributes, or None where the coordinates stay
    baked at the corners: a UV map, a projection the map does not work out, the MoonRay Source Override "Texture Locator
    projections at each point" off, or a runtime without the map (native.surface_projections)."""
    from . import native
    if layer.get('projection', 'uv') not in PER_POINT or not native.surface_projections():
        return None
    values = per_point(layer)
    if values is None:
        return None
    from .rdla import number, string, vector
    written = {}
    for key, value in values.items():
        if isinstance(value, bool):
            written[key] = 'true' if value else 'false'
        elif isinstance(value, int):
            written[key] = str(value)
        elif isinstance(value, str):
            written[key] = string(value)
        elif isinstance(value, (list, tuple)):
            written[key] = vector(value, 'Vec4' if len(value) == 4 else 'Vec3')
        else:
            written[key] = number(value)
    return written


def fallback_uvs(faces):
    """A nondegenerate local surface basis for locator-projected meshes without UVs."""
    result=[]
    for face in faces:
        n=len(face)
        if n==3:result.extend([[0,0],[1,0],[0,1]])
        elif n==4:result.extend([[0,0],[1,0],[1,1],[0,1]])
        else:result.extend([[.5+.5*math.cos(2*math.pi*i/n),.5+.5*math.sin(2*math.pi*i/n)] for i in range(n)])
    return result
