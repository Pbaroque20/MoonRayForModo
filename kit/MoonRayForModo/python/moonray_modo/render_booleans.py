# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Render Boolean items, as MoonRay's render booleans by signed distance fields (MoonRay Source Override "Render
booleans", MOONRAY_MODO_BOOLEANS; booleans/sdf_booleans.h, tools/port_booleans.py).

A Render Boolean cuts away the surfaces it overlaps as the scene renders: its shape a primitive (Sphere, Cube, Cylinder,
Cone; Cumulus read as a sphere) of its Radius and Height, placed by the item's own transform, or, with Use Surface, a
mesh (which Remove Surface takes out of the render). Where a mesh is cut open its inside shows: the cutter's surface
turned inward, kept only inside that mesh, written here as a mesh of its own for each mesh cut (a cut face) with that
mesh's material. A primitive's cut face is the exact part of its surface inside the mesh (exact_cap, sdf_bake.exe
cap); a mesh cutter's is its whole surface, kept where the cut mesh's baked field says inside.

capture() reads the scene's Render Booleans as Modo has them (host.snapshot); emit() writes, for MoonRay, which meshes
each one cuts and the fields the renderer asks: a mesh cutter's own, and each cut mesh's over the cutter's reach (both
baked by sdf_bake.exe, kept in the cache folder by what they are made of)."""
import atexit
import contextlib
import contextvars
import hashlib
import math
import struct
import subprocess
import threading
from array import array
from collections import OrderedDict
from pathlib import Path
from .rows import Faces, Rows, corners, numbers

PREFIX = 'modo_boolean:'
SHAPES = {'sphere': 0, 'cube': 1, 'cylinder': 2, 'cone': 3, 'cumulus': 0}
MESH_GRID = 4
# The graph a Render Boolean's Surface As Volume is linked through (Modo's volume.surf), measured in Modo
# (tools/probe_cl_render_boolean_surface.py, 2026-12-09): 'volumeSurf', from the boolean to the mesh. The four names
# tried before it found nothing in a real scene.
SURFACE_GRAPHS = ('volumeSurf',)
# The grid's cells along the longest side of what is baked.
CELLS = 160


def on():
    from .native import booleans
    return booleans()


# What was worked out for a mesh (where it is, its cut faces, its field), kept while the mesh holds the very lists it
# was worked out from: a preview update keeps the meshes it does not read again (host.snapshot), so showing or hiding
# one part works out nothing again for the others. A tester, 2026-12-13: hiding a part took 40 s with Render Booleans,
# more or less instant without; every mesh was moved into world space at every update, and each cut mesh packed and
# hashed to find its cached field (3.2 M triangles: 8 s an update, the same scene with no booleans 0). One entry for
# each mesh and what it is for, the newest replacing the one before (no stale mesh's lists held), the oldest let go past
# KEPT_LIMIT.
_KEPT = OrderedDict()
KEPT_LIMIT = 2048


def _kept(key, held, extra, make, keep=lambda value: True, valid=lambda value: True):
    entry = _KEPT.get(key)
    if _holds(entry, held, extra) and valid(entry[2]):
        try:
            _KEPT.move_to_end(key)
        except KeyError:
            pass                    # (the oldest, let go of beside this one: make_ready)
        return entry[2]
    value = make()
    if keep(value):
        _keep(key, held, extra, value)
    else:
        _KEPT.pop(key, None)
    return value


def _holds(entry, held, extra):
    return entry is not None and len(entry[0]) == len(held) and all(a is b for a, b in zip(entry[0], held)) and entry[1] == extra


def _keep(key, held, extra, value):
    _KEPT.pop(key, None)
    _KEPT[key] = (tuple(held), extra, value)
    while len(_KEPT) > KEPT_LIMIT:
        _KEPT.popitem(last=False)


def _matrix_of(mesh):
    return tuple(mesh.get('matrix') or (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))


# Each mesh's bounds, its own and where it stands, by its identity: (its vertices, those bounds, its place, the bounds there). Apart from
# _KEPT, whose oldest go past its limit: a scene of more meshes than that had all of them walked again, point by point, at every step.
_BOUNDS = {}


def mesh_bounds(mesh, points=None):
    """A captured mesh's bounds in world space: its own bounds (kept while its points are) through its matrix, around
    their eight corners. Moved, a mesh's points are not taken into world space again (3.2 M of them took seconds at
    each step of a drag). points: unused (kept for callers)."""
    vertices, matrix = mesh['vertices'], _matrix_of(mesh)
    held = _BOUNDS.get(mesh.get('identity'))
    if held is not None and held[0] is vertices and held[2] == matrix:
        return held[3]
    if held is not None and held[0] is vertices:
        local = held[1]
    else:
        from .rows import bounds as run_bounds
        local = (run_bounds(vertices) or bounds(vertices)) if vertices else None
    if local is None:
        world = None
    else:
        lo, hi = local
        world = bounds([transform((x, y, z), matrix) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    _BOUNDS[mesh.get('identity')] = (vertices, local, matrix, world)
    return world


def _cutter_key(cutter):
    return (cutter['shape'], float(cutter['radius']), float(cutter['height']), tuple(cutter['matrix']))


# ---- Geometry ---------------------------------------------------------------------------------------------------
def transform(point, matrix):
    """A point (row vector) through a 4x4 matrix of 16 numbers, rows, translation last (as the kit's matrices)."""
    x, y, z = point
    m = matrix
    return (x * m[0] + y * m[4] + z * m[8] + m[12], x * m[1] + y * m[5] + z * m[9] + m[13], x * m[2] + y * m[6] + z * m[10] + m[14])


def inverse(m):
    """The inverse of a 4x4 matrix of 16 numbers (rows)."""
    a = [list(m[i * 4:i * 4 + 4]) for i in range(4)]
    inv = [[float(i == j) for j in range(4)] for i in range(4)]
    for c in range(4):
        pivot = max(range(c, 4), key=lambda r: abs(a[r][c]))
        if abs(a[pivot][c]) < 1e-15:
            raise ValueError('A Render Boolean with no size')
        a[c], a[pivot] = a[pivot], a[c]
        inv[c], inv[pivot] = inv[pivot], inv[c]
        d = a[c][c]
        a[c] = [v / d for v in a[c]]
        inv[c] = [v / d for v in inv[c]]
        for r in range(4):
            if r != c and a[r][c]:
                f = a[r][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
                inv[r] = [x - f * y for x, y in zip(inv[r], inv[c])]
    return [v for row in inv for v in row]


def primitive(shape, radius, height, segments=96):
    """A primitive's surface in its own space, as (vertices, quads and triangles facing out): as sdf_booleans.h measures
    it (a cube's half side radius; a cylinder centred, along Y; a cone's base at y = 0, its tip at height)."""
    v, f = [], []
    if shape == 1:
        r = radius
        v = [(x, y, z) for x in (-r, r) for y in (-r, r) for z in (-r, r)]
        f = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
        return v, f
    if shape in (2, 3):
        bottom, top = (-0.5 * height, 0.5 * height) if shape == 2 else (0.0, height)
        for y in (bottom, top):
            for j in range(segments):
                a = 2 * math.pi * j / segments
                r = radius if (shape == 2 or y == bottom) else 0.0
                v.append((r * math.cos(a), y, r * math.sin(a)))
        n = segments
        for j in range(n):
            f.append([j, (j + 1) % n, n + (j + 1) % n, n + j])
        v.append((0.0, bottom, 0.0))
        v.append((0.0, top, 0.0))
        for j in range(n):
            f.append([2 * n, (j + 1) % n, j])
            f.append([2 * n + 1, n + j, n + (j + 1) % n])
        return v, f
    rings = segments // 2
    for i in range(rings + 1):
        th = math.pi * i / rings
        for j in range(segments):
            ph = 2 * math.pi * j / segments
            v.append((radius * math.sin(th) * math.cos(ph), radius * math.cos(th), radius * math.sin(th) * math.sin(ph)))
    for i in range(rings):
        for j in range(segments):
            a, b = i * segments + j, i * segments + (j + 1) % segments
            f.append([a, b, b + segments, a + segments])
    return v, f


def reach_of(cutter):
    """The box a primitive cutter fills in the world (low corner, high corner), by its numbers: through the points of its surface, each
    cutter of a scene had thousands of them carried into the world at every step of a drag of one."""
    m, r, h = cutter['matrix'], abs(float(cutter['radius'])), float(cutter['height'])
    middle = [float(m[12 + i]) for i in range(3)]
    if cutter['shape'] == 1:
        out = [r * (abs(m[i]) + abs(m[4 + i]) + abs(m[8 + i])) for i in range(3)]
    elif cutter['shape'] in (2, 3):
        # Its ends' circles; of a cone (which stands centred here, as Modo has it) the one at its foot, and its tip.
        ring = [r * math.hypot(m[i], m[8 + i]) for i in range(3)]
        foot, top = ([middle[i] + way * 0.5 * h * m[4 + i] for i in range(3)] for way in (-1.0, 1.0))
        over = ring if cutter['shape'] == 2 else [0.0] * 3
        return ([min(foot[i] - ring[i], top[i] - over[i]) for i in range(3)], [max(foot[i] + ring[i], top[i] + over[i]) for i in range(3)])
    else:
        out = [r * math.sqrt(m[i] ** 2 + m[4 + i] ** 2 + m[8 + i] ** 2) for i in range(3)]
    return [middle[i] - out[i] for i in range(3)], [middle[i] + out[i] for i in range(3)]


def world_mesh(mesh):
    """A captured mesh's vertices in world space, and its faces."""
    m = mesh.get('matrix') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    return [transform(p, m) for p in mesh['vertices']], mesh['faces']


def bounds(points):
    xs, ys, zs = zip(*((p[0], p[1], p[2]) for p in points))
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


def overlap(a, b):
    return all(a[0][i] <= b[1][i] and b[0][i] <= a[1][i] for i in range(3))


def item_of(mesh):
    """The Modo item a captured mesh is a part of: its source_item, else its identity's first part (item|...)."""
    return str(mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0])


def inside_cutter(cutter, point):
    """Whether a point (world space) is inside a cutter, as sdf_booleans.h's Cutter::distance is below 0: a primitive's
    own shape (a cube's half side its radius; a cylinder centred, along Y; a cone's base at its foot); a mesh cutter's
    surface by its crossings (inside_points). For picking in the preview (focus.hit)."""
    if cutter['shape'] == MESH_GRID:
        held = cutter.get('surface_mesh')
        return bool(held) and inside_points(held[0], held[1], point)
    try:
        x, y, z = transform(point, inverse(cutter['matrix']))
    except ValueError:
        return False
    r, h = float(cutter['radius']), float(cutter['height'])
    if cutter['shape'] == 1:
        return max(abs(x), abs(y), abs(z)) < r
    if cutter['shape'] == 2:
        return math.hypot(x, z) < r and abs(y) < 0.5 * h
    if cutter['shape'] == 3:
        y += 0.5 * h  # Modo's cone stands centred; measured from its base
        return 0.0 < y < h and math.hypot(x, z) < r * (1.0 - y / max(h, 1e-12))
    return x * x + y * y + z * z < r * r


def inside_mesh(mesh, point):
    """Whether a point (world space) is inside a captured mesh: an odd count of its surface crossed going one way, in the
    mesh's own space (the point taken there), where its faces are laid out for it once whatever its placement."""
    m = mesh.get('matrix') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    try:
        local = transform(point, inverse(m))
    except (ValueError, ZeroDivisionError):
        return False
    return inside_points(mesh['vertices'], mesh['faces'], local)


# The way a crossing count goes: off the axes, so that it runs along no edge of a mesh made square to them.
CROSS_WAY = (1.0, 0.000123, 0.000457)
# Each surface's faces laid out by where they stand across that way (y and z, in a grid), worked out once for its points
# and faces: a point's count then tries the few faces on its way, not every face of the surface. A pick on a Render
# Boolean's cut face asked it of the whole mesh at each face its ray met, every point of the mesh carried into the world
# first: 0.1 to 0.7 s a click on the user's 405,000-face scene (2026-12-18). Kept for the last few surfaces asked.
_CROSSINGS = {}
_CROSSINGS_KEPT = 32


def _plain(sequence):
    """Points or faces as the plain list they stand for (rows.Rows, read item by item through Python, makes it once)."""
    rows = getattr(sequence, 'rows', None)
    return rows() if callable(rows) else sequence


def _crossing_grid(points, faces):
    """(points, faces as lists, the low y and z, a cell's size across y and z, the cells a side, the greatest x, and the
    faces each cell holds: {cell: [face index]})."""
    key = (id(points), id(faces))
    held = _CROSSINGS.get(key)
    if held is not None and held[0] is points and held[1] is faces:
        return held[2]
    if len(_CROSSINGS) >= _CROSSINGS_KEPT:
        _CROSSINGS.clear()
    plain_points, plain_faces = _plain(points), _plain(faces)
    ys = [p[1] for p in plain_points]
    zs = [p[2] for p in plain_points]
    y0, z0 = min(ys), min(zs)
    side = max(1, min(256, int(math.sqrt(len(plain_faces) / 4.0))))
    sy, sz = (max(ys) - y0) / side or 1.0, (max(zs) - z0) / side or 1.0
    top = side - 1
    cells = {}
    for index, face in enumerate(plain_faces):
        fy = [ys[i] for i in face]
        fz = [zs[i] for i in face]
        a0, a1 = min(top, int((min(fy) - y0) / sy)), min(top, int((max(fy) - y0) / sy))
        b0, b1 = min(top, int((min(fz) - z0) / sz)), min(top, int((max(fz) - z0) / sz))
        for a in range(a0, a1 + 1):
            for b in range(b0, b1 + 1):
                cells.setdefault(a * side + b, []).append(index)
    grid = (plain_points, plain_faces, y0, z0, sy, sz, side, max(p[0] for p in plain_points), cells)
    _CROSSINGS[key] = (points, faces, grid)
    return grid


def inside_points(points, faces, point):
    """Whether a point is inside a closed surface (points, faces in the point's own space): an odd count of the surface
    crossed going one way (CROSS_WAY). Only the faces in the cells its way passes over are tried (_crossing_grid)."""
    if not points or not faces:
        return False
    plain_points, plain_faces, y0, z0, sy, sz, side, x1, cells = _crossing_grid(points, faces)
    dx, dy, dz = CROSS_WAY
    ox, oy, oz = point
    if ox > x1:
        return False
    reach = x1 - ox
    ya, yb = sorted((oy, oy + dy * reach))
    za, zb = sorted((oz, oz + dz * reach))
    top = side - 1
    if yb < y0 or za > z0 + sz * side + 1e-9 * abs(sz * side) or zb < z0 or ya > y0 + sy * side + 1e-9 * abs(sy * side):
        return False
    a0, a1 = max(0, min(top, int((ya - y0) / sy))), max(0, min(top, int((yb - y0) / sy)))
    b0, b1 = max(0, min(top, int((za - z0) / sz))), max(0, min(top, int((zb - z0) / sz)))
    if a0 == a1 and b0 == b1:
        tried = cells.get(a0 * side + b0, ())
    else:
        tried = set()
        for a in range(a0, a1 + 1):
            for b in range(b0, b1 + 1):
                tried.update(cells.get(a * side + b, ()))
    return _crossed(plain_points, (plain_faces[i] for i in tried), point) % 2 == 1


def _crossed(points, faces, point):
    """How many of the faces the way from the point crosses (CROSS_WAY, ahead of the point only)."""
    dx, dy, dz = CROSS_WAY
    ox, oy, oz = point
    crossed = 0
    for face in faces:
        a = points[face[0]]
        for n in range(1, len(face) - 1):
            b, c = points[face[n]], points[face[n + 1]]
            e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            px, py, pz = dy * e2[2] - dz * e2[1], dz * e2[0] - dx * e2[2], dx * e2[1] - dy * e2[0]
            det = e1[0] * px + e1[1] * py + e1[2] * pz
            if abs(det) < 1e-18:
                continue
            tx, ty, tz = ox - a[0], oy - a[1], oz - a[2]
            s = (tx * px + ty * py + tz * pz) / det
            if s < 0.0 or s > 1.0:
                continue
            qx, qy, qz = ty * e1[2] - tz * e1[1], tz * e1[0] - tx * e1[2], tx * e1[1] - ty * e1[0]
            w = (dx * qx + dy * qy + dz * qz) / det
            if w < 0.0 or s + w > 1.0:
                continue
            if (e2[0] * qx + e2[1] * qy + e2[2] * qz) / det > 0.0:
                crossed += 1
    return crossed


def surface_material(scene, cutter):
    """Use Surface with Local Shader: the cut shows the surface mesh's own material, as Modo shades it (its help: "the
    intersecting surface gets its surface shading from the Mesh Item itself"). None otherwise."""
    if not cutter.get('local_shader') or cutter.get('shape') != MESH_GRID or not cutter.get('surface'):
        return None
    mesh = next((m for m in scene.get('meshes') or [] if item_of(m) == cutter['surface']), None)
    if mesh is None:
        return None
    from .face_tags import first
    return mesh.get('material') or first(mesh)


# ---- Capture (in Modo) --------------------------------------------------------------------------------------------
def local_material(scene, item, result, warnings):
    """The material of the Shader Tree group masked to a Render Boolean item (Local Shader), read into result's
    materials under a tag of its own; None where no group is masked to it. Its material's own values: layers above it in
    that group (images, procedurals) are not read, and said so."""
    from .host import channel, material_values
    from . import properties
    for mask in scene.items('mask', superType=False):
        try:
            targets = [linked.id for linked in mask.itemGraph('shadeLoc').forward()]
        except (LookupError, RuntimeError, AttributeError):
            continue
        if item.id not in targets or not channel(mask, 'enable', 1):
            continue
        children = list(mask.children())
        material = next((child for child in reversed(children) if properties.is_material(child)), None)
        if material is None:
            continue
        tag = 'renderbool|' + item.id
        result.setdefault('materials', {})[tag] = material_values(material, warnings)
        if len(children) > 1:
            warnings.append("The Render Boolean %s: its own group's layers above %s are not read; the cut shows the material alone."
                            % (item.name, material.name))
        return tag
    return None



def capture(scene, result, warnings):
    """The scene's Render Booleans into result['render_booleans'], and their cut faces into its meshes."""
    result['meshes'] = [m for m in result.get('meshes', []) if not str(m.get('identity', '')).startswith(PREFIX)]
    result['render_booleans'] = []
    if not on():
        return
    from .host import channel, render_visible, world_matrix
    from . import properties
    items = [item for item in scene.items('renderBool', superType=False) if render_visible(item)]
    for item in items:
        cutter = {'identity': item.id, 'name': item.name, 'matrix': list(world_matrix(item)),
                  'shape': SHAPES.get(str(channel(item, 'geoType', 'sphere')), 0), 'radius': float(channel(item, 'radius', 0.5)),
                  'height': float(channel(item, 'height', 1.0)), 'local_shader': bool(channel(item, 'localShader', False)),
                  # Hollow (the item's MoonRay setting): what it cuts is left an empty shell, with no cut face.
                  'hollow': bool(properties.read(item).get('boolean_hollow')),
                  # Reverse Mesh Priority: where meshes it cuts overlap, the larger cut face wins (overlapping).
                  'larger_wins': bool(properties.read(item).get('boolean_larger_wins'))}
        if str(channel(item, 'geoType', 'sphere')) == 'cumulus':
            warnings.append('The Render Boolean %s is a Cumulus: MoonRay cuts with a sphere of its radius.' % item.name)
        if bool(channel(item, 'useSrf', False)):
            surface = None
            for graph in SURFACE_GRAPHS:
                try:
                    linked = [i for i in list(item.itemGraph(graph).forward()) + list(item.itemGraph(graph).reverse()) if i.type == 'mesh']
                except Exception:
                    linked = []
                if linked:
                    surface = linked[0]
                    break
            if surface is None:
                warnings.append('The Render Boolean %s uses a surface, but none is chosen: it cuts nothing.' % item.name)
                continue
            cutter.update(shape=MESH_GRID, surface=surface.id, remove_surface=bool(channel(item, 'removeSrf', True)))
        if cutter['local_shader'] and not cutter['hollow'] and cutter['shape'] != MESH_GRID:
            # Local Shader: the cut faces wear the material of the Shader Tree group masked to the Render Boolean item
            # itself, as Modo shades them; without such a group, the cut mesh's own.
            own = local_material(scene, item, result, warnings)
            if own is not None:
                cutter['face_material'] = own
        result['render_booleans'].append(cutter)
    place(result, warnings)


def again(result, warnings):
    """The cut faces placed anew where the meshes now stand: a move followed (incremental.refresh_transforms) gives the
    meshes their new places after the reading placed the cut faces where they had been. The cutters as read; what is
    kept for the meshes is taken again (_kept)."""
    if not result.get('render_booleans'):
        return
    _follow_slots([m for m in result.get('meshes', []) if m.get('boolean_face')])
    result['meshes'] = [m for m in result.get('meshes', []) if not str(m.get('identity', '')).startswith(PREFIX)]
    place(result, warnings)


# What of a cut face is another once its cutter or its mesh has moved (place).
CUT_ANEW = ('vertices', 'faces', 'normals', 'smooth', 'face_materials', 'visibility', 'boolean_exact', 'boolean_empty', 'boolean_measured')


def followed(result, places, come_and_go=False):
    """A scene sent (a copy of its record, incremental.move_only) with some of its Render Booleans where a drag now has them (places:
    their matrices by identity), their cut faces made again there. False where a step cannot be told as their places and cut faces
    alone (cut_steps): a cutter that uses a surface, a cut face that is not exact, or one that has no place in the scene yet (_slots),
    after which every mesh would be numbered anew. come_and_go: a step may have cut faces the scene has not (moonlightipr_steps._cuts)."""
    meshes, cutters = result.get('meshes') or [], result.get('render_booleans') or []
    if any(cutter['shape'] == MESH_GRID for cutter in cutters):
        return False
    before = [mesh for mesh in meshes if mesh.get('boolean_face')]
    _follow_slots(before)
    made = dict(result, meshes=[mesh for mesh in meshes if not mesh.get('boolean_face')],
                render_booleans=[dict(cutter, matrix=list(places.get(cutter['identity'], cutter['matrix']))) for cutter in cutters])
    with places_ahead(not come_and_go):
        place(made, [])
    now = [mesh for mesh in made['meshes'] if mesh.get('boolean_face')]
    if any(not mesh.get('boolean_exact') and not mesh.get('boolean_empty') for mesh in now):
        return False
    if not come_and_go and ([_slot(mesh) for mesh in now] != [_slot(mesh) for mesh in before] or [m['identity'] for m in now] != [m['identity'] for m in before]):
        return False
    # What a reading gives every mesh besides (its object's settings) stays as the scene has it: so the reading that checks the drag's
    # release finds this very scene (panel), and it is not sent a second time.
    stood = {mesh['identity']: mesh for mesh in before}
    for mesh in now:
        mesh.update((key, value) for key, value in stood.get(mesh['identity'], {}).items() if key not in CUT_ANEW)
    result['meshes'], result['render_booleans'] = made['meshes'], made['render_booleans']
    return True


def clipped(mesh, materials):
    """Whether Render Booleans cut a mesh: its materials' Enable Surface Clipping (Modo's Clipping section, on by
    default; the topmost of a tag's stacked materials decides, as for rounded edges). True where any material it wears
    allows it (a cutter cuts whole meshes: one wearing both is cut, and the warning says so)."""
    from .face_tags import worn
    tags = worn(mesh)
    allowed = []
    for tag in tags:
        material = materials.get(tag) if tag in materials else materials.get('')
        if isinstance(material, dict) and material.get('material_stack'):
            material = material['material_stack'][-1]
        allowed.append(not isinstance(material, dict) or material.get('surface_clipping', True) is not False)
    return any(allowed), (any(allowed) and not all(allowed))


def unready(scene):
    """Whether the running sdf_bake.exe lacks a part that a Render Boolean of this scene cuts, or a cut of one is not kept: a scene taken back from
    the Scene cache comes so, its cut faces with it."""
    held = {mesh.get('identity'): mesh for mesh in scene.get('meshes') or ()}
    for cutter in scene.get('render_booleans') or ():
        if cutter['shape'] == MESH_GRID or cutter.get('hollow'):
            continue
        for name in cutter.get('cuts') or ():
            mesh = held.get(name)
            if mesh is None:
                continue
            entry = _SERVED.get(name)
            if entry is None or entry[0] is not mesh['vertices'] or entry[1] is not mesh['faces'] or ('cap', name, cutter['identity']) not in _KEPT:
                return True
    return False


def make_ready(scene):
    """What the first step of a drag of a Render Boolean needs, or of what it cuts, worked out on a thread of its own while the preview is at rest:
    that step held Modo for 1.1 s on an engine of 14 cut parts, where the ones after it take 20 ms (2026-12-31). The thread; None where nothing is
    to be done."""
    if not unready(scene):
        return None
    made = dict(scene, meshes=[mesh for mesh in scene['meshes'] if not mesh.get('boolean_face')],
                render_booleans=[dict(cutter) for cutter in scene['render_booleans'] if cutter['shape'] != MESH_GRID])

    def work():
        try:
            place(made, [], slots=False)
        except Exception:
            pass                    # (the drag's own step works it out, and says what is wrong)
    thread = threading.Thread(target=work, name='Render Booleans made ready', daemon=True)
    thread.start()
    return thread


def place(result, warnings, slots=True):
    """Each cutter's reach, the meshes it overlaps, and a cut face for each (the cutter's surface turned inward, with
    the mesh's material). Remove Surface takes a cutter's own mesh out. slots: the cut faces' places in the scene are taken note of (_SLOTS); not
    where nothing is placed (make_ready)."""
    meshes = [m for m in result.get('meshes', []) if not m.get('volumetric') and not str(m.get('identity', '')).startswith(PREFIX)]
    by_id = {m.get('identity'): m for m in meshes}
    in_world = {}
    removed = set()
    for cutter in result.get('render_booleans', []):
        if cutter['shape'] == MESH_GRID:
            # The surface's meshes: every part read of its item (a part a material; mesh039|False|, mesh039|evaluated_...),
            # found by the item. Looked up by the whole identity, a Use Surface cutter found none in a scene read from
            # Modo: it cut nothing, its surface stayed in the render, and a pick in its hole selected it
            # (tools/probe_cl_boolean_pick.py; the user, 2026-12-18).
            parts = [m for m in meshes if item_of(m) == cutter['surface']]
            if not parts:
                warnings.append('The Render Boolean %s uses a surface that is not rendered: it cuts nothing.' % cutter['name'])
                cutter['cuts'], cutter['faces'] = [], []
                continue
            if len(parts) == 1:
                own = parts[0]
                points, faces = _kept(('world', own.get('identity')), (own['vertices'], own['faces']), _matrix_of(own), lambda: world_mesh(own))
            else:
                points, faces = [], []
                for own in parts:
                    held_points, held_faces = _kept(('world', own.get('identity')), (own['vertices'], own['faces']), _matrix_of(own),
                                                    lambda own=own: world_mesh(own))
                    base = len(points)
                    points.extend(held_points)
                    faces.extend([base + corner for corner in face] for face in held_faces)
            cutter['surface_mesh'] = (points, faces)
            if cutter.get('remove_surface'):
                removed.update(m.get('identity') for m in parts)
            reach = bounds(points)
        else:
            points = faces = None       # (its surface whole: where a part cannot be cut from exactly, below)
            reach = reach_of(cutter)
        cutter['reach'] = reach
        cutter['cuts'], cutter['faces'] = [], []
        cut_open = []
        for mesh in meshes:
            if item_of(mesh) == cutter.get('surface'):
                continue
            if mesh.get('instances') or mesh.get('instance_ids'):
                instances = tuple(tuple(m) for m in mesh.get('instances') or [])
                placed = _kept(('instance bounds', mesh.get('identity')), (mesh['vertices'],), instances, lambda: bounds(
                    [transform(p, m) for m in instances for p in mesh['vertices']]) if instances and mesh['vertices'] else None)
                if placed and overlap(reach, placed):
                    warnings.append('The Render Boolean %s does not cut the instances of %s in MoonRay.' % (cutter['name'], mesh.get('name')))
                continue
            # Its points in world space, worked out once in this reading and only where something not kept needs them.
            def points_of(mesh=mesh):
                if id(mesh['vertices']) not in in_world:
                    in_world[id(mesh['vertices'])] = world_mesh(mesh)[0]
                return in_world[id(mesh['vertices'])]
            own_bounds = mesh_bounds(mesh, points_of)
            if own_bounds is None or not overlap(reach, own_bounds):
                continue
            # Its materials' Enable Surface Clipping off: left whole (Modo's own say on what a boolean cuts).
            cut, mixed = clipped(mesh, result.get('materials') or {})
            if not cut:
                continue
            if mixed:
                warnings.append('The Render Boolean %s cuts all of %s: some of its materials have Enable Surface Clipping off, '
                                'which MoonRay keeps per mesh, not per polygon.' % (cutter['name'], mesh.get('name')))
            cutter['cuts'].append(mesh['identity'])
            if not cutter.get('hollow'):
                cut_open.append((mesh, points_of))
        def caps(mesh):
            # Worked out again only where the mesh (its lists, its place) or the cutter changed: a part dragged is cut
            # again alone, with the meshes it overlaps (overlapping).
            return ('cap', mesh.get('identity'), cutter['identity']), (mesh['vertices'], mesh['faces']), (_matrix_of(mesh), _cutter_key(cutter))
        if cutter['shape'] != MESH_GRID:
            _cut_together([(*caps(mesh), mesh, cutter, ()) for mesh, _ in cut_open])
        for mesh, points_of in cut_open:
            face = PREFIX + cutter['identity'] + ':' + str(mesh['identity'])
            material = face_material(result, cutter, mesh)
            held = {'name': face_name(cutter, mesh), 'identity': face,
                    'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 'material': material, 'uvs': [], 'uv_sets': {},
                    'subdivision': False, 'subdivision_level': 1, 'object_override': False, 'geometry_settings': {},
                    # The mesh it is the cut face of, and the cutter: a pick of it selects that mesh (focus.hit, panel).
                    'boolean_face': True, 'boolean_owner': mesh['identity'], 'boolean_cutter': cutter['identity'],
                    # Seen as its mesh is; always said, so that its place in the scene's text holds as it empties
                    # (_slots' placeholder, seen by nothing).
                    'visibility': list(mesh.get('visibility') or [True] * 6)}
            exact = None
            if cutter['shape'] != MESH_GRID:
                exact = _kept(*caps(mesh), lambda: cut_face(mesh, cutter, points_of), keep=lambda value: value is not None)
            if exact is not None:
                cap_points, cap_faces, cap_normals = exact[:3]
                if not cap_faces:
                    continue  # none of the cutter's surface is inside this mesh
                held.update(vertices=cap_points, faces=cap_faces, normals=cap_normals, smooth=bool(cap_normals),
                            face_materials=[material] * len(cap_faces), boolean_exact=True)
                if len(exact) > 3 and exact[3]:
                    held['boolean_measured'] = exact[3]  # its area and bounds, as sdf_bake.exe measured them (overlapping)
            else:
                if points is None:
                    local, faces = primitive(cutter['shape'], cutter['radius'], cutter['height'])
                    if cutter['shape'] == 3:
                        # Measured from its base (sdf_booleans.h); Modo's cone stands centred.
                        local = [(x, y - 0.5 * cutter['height'], z) for x, y, z in local]
                    points = [transform(p, cutter['matrix']) for p in local]
                held.update(vertices=points, faces=[list(reversed(f)) for f in faces], normals=[],
                            smooth=cutter['shape'] != 1, face_materials=[material] * len(faces))
            result['meshes'].append(held)
            cutter['faces'].append((face, mesh['identity']))
        overlapping(result, cutter, by_id)
    if removed:
        result['meshes'] = [m for m in result['meshes'] if m.get('identity') not in removed]
    if not slots:
        return
    _slots(result)
    if len(_BOUNDS) > 2 * len(meshes) + 64:
        # (Those of meshes gone since let go, and with them their points.)
        for identity in _BOUNDS.keys() - by_id.keys():
            del _BOUNDS[identity]


# The cut faces' places in the scene, kept from update to update (the user, 2026-12-13: "do the incremental update for
# render booleans"). A cut face once made keeps its place; one that empties (its cutter moved off its part, or the part
# moved away) is written there as a placeholder seen by nothing, so that a move changes the scene's values alone and a
# session takes it as a change (scene_delta's booleans), not as a new scene: each cut face that came or went renumbered
# the meshes after it, and the whole scene was loaded again. Let go with its cutter or its mesh, or a cutter made Hollow.
_SLOTS = OrderedDict()  # cut face identity -> its cutter's and its mesh's identities, its material, smooth, with normals
# How many places each cutter has ready where realtime follows its drags (places_ahead): its cut faces and, empty, those of the meshes
# nearest to it, so that it is dragged into a part it had not reached without the scene being loaded anew for one mesh more.
AHEAD = 64
_NOT_CUT = set()  # those of them never cut yet, in no scene but the ones read with places ahead
_AHEAD = contextvars.ContextVar('moonray_boolean_places_ahead', default=False)


@contextlib.contextmanager
def places_ahead(wanted=True):
    """Readings made inside keep places ready for the parts each cutter is near (AHEAD): for XPU2 RT, whose drags of a cutter are sent as
    changes (cut_steps). Not for what is rendered to a file, which would list them among its Cryptomatte's names."""
    token = _AHEAD.set(bool(wanted))
    try:
        yield
    finally:
        _AHEAD.reset(token)


def _slot(face):
    return face['boolean_cutter'], face['boolean_owner'], face.get('material', ''), bool(face.get('smooth')), bool(face.get('normals'))


def _follow_slots(faces):
    """The places as the scene in hand has its cut faces, in its order: one taken back from the Scene cache was not placed by this
    session of Modo's last reading."""
    if faces and [face['identity'] for face in faces] != list(_SLOTS):
        held = OrderedDict((face['identity'], _slot(face)) for face in faces)
        for identity, slot in _SLOTS.items():
            held.setdefault(identity, slot)
        _SLOTS.clear()
        _SLOTS.update(held)


def face_name(cutter, mesh):
    """What a cut face is called, empty too: its Cryptomatte ID goes by it, in a list named by what it holds. Called otherwise while it was
    empty, a cut that came or went had the whole scene loaded anew wherever the scene has a Cryptomatte."""
    return cutter['name'] + ' cut of ' + str(mesh.get('name'))


def face_material(result, cutter, mesh):
    """What a cut face wears: the Render Boolean's own material (Local Shader), else the mesh's own, or, one given a material by polygon,
    its first."""
    from .face_tags import first
    return cutter.get('face_material') or surface_material(result, cutter) or mesh.get('material') or first(mesh) or ''


def _near(result, cutters, others):
    """Places for the cut faces of the meshes nearest to each cutter that has none for them yet."""
    for cutter in cutters.values():
        if cutter.get('hollow') or cutter['shape'] == MESH_GRID:
            continue
        lo, hi = cutter['reach']
        found = []
        for mesh in others:
            identity = PREFIX + cutter['identity'] + ':' + str(mesh['identity'])
            own = None if mesh.get('volumetric') or mesh.get('instances') or mesh.get('instance_ids') else mesh_bounds(mesh)
            if own is not None:
                found.append((sum(max(l - b, a - h, 0.0) ** 2 for l, h, a, b in zip(lo, hi, own[0], own[1])), identity, mesh))
        found.sort(key=lambda entry: entry[:2])
        for _, identity, mesh in found[:AHEAD]:
            if identity not in _SLOTS and clipped(mesh, result.get('materials') or {})[0]:
                curved = cutter['shape'] != 1
                _SLOTS[identity] = (cutter['identity'], mesh['identity'], face_material(result, cutter, mesh), curved, curved)
                _NOT_CUT.add(identity)


def _slots(result):
    cutters = {c['identity']: c for c in result.get('render_booleans') or []}
    others = [m for m in result['meshes'] if not m.get('boolean_face')]
    present = {m.get('identity'): m for m in others}
    made = OrderedDict((m['identity'], m) for m in result['meshes'] if m.get('boolean_face'))
    # The cutters with a cut face the scene has no place for yet, or with no place at all: the scene is loaded anew for it, and the
    # places around where the cutter now is come with it. For no other: one place more would have it loaded anew by itself.
    fresh = cutters.keys() - {slot[0] for slot in _SLOTS.values()} | {face['boolean_cutter'] for identity, face in made.items() if identity not in _SLOTS}
    for identity, face in made.items():
        _SLOTS[identity] = _slot(face)
        _NOT_CUT.discard(identity)
    for identity, (cutter, owner, _, _, _) in list(_SLOTS.items()):
        if cutter not in cutters or owner not in present or cutters[cutter].get('hollow'):
            del _SLOTS[identity]
            _NOT_CUT.discard(identity)
    if _AHEAD.get() and fresh:
        _near(result, {identity: cutters[identity] for identity in cutters if identity in fresh}, others)
    result['meshes'] = others + [made.get(identity) or _placeholder(identity, cutters[slot[0]], present[slot[1]], *slot[1:])
                                 for identity, slot in _SLOTS.items() if _AHEAD.get() or identity not in _NOT_CUT]


def _placeholder(identity, cutter, mesh, owner, material, smooth, normals):
    """An empty cut face's place: a tiny triangle in the middle of the mesh it would be cut from, seen by nothing, written as the face
    was (its name, material, smoothness and normals), so that the scene's text keeps its lines; the same lists while that mesh stands
    where it does, so that a step of a drag has nothing to say of it."""
    size = 1e-4 * max(abs(float(cutter.get('radius') or 1.0)), 1e-6)
    own = mesh_bounds(mesh)
    middle = tuple(0.5 * (l + h) for l, h in zip(*own)) if own else transform((0.0, 0.0, 0.0), cutter['matrix'])

    def lists():
        x, y, z = middle
        return [(x, y, z), (x + size, y, z), (x, y + size, z)], [[0, 1, 2]], [(0.0, 0.0, 1.0)] * 3 if normals else []
    points, faces, upright = _kept(('empty', identity), (), (middle, size, normals), lists)
    return {'name': face_name(cutter, mesh), 'identity': identity, 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            'material': material, 'vertices': points, 'faces': faces,
            'normals': upright, 'smooth': smooth, 'face_materials': [material], 'uvs': [],
            'uv_sets': {}, 'subdivision': False, 'subdivision_level': 1, 'object_override': False, 'geometry_settings': {},
            'boolean_face': True, 'boolean_empty': True, 'boolean_owner': owner, 'boolean_cutter': cutter['identity'],
            'visibility': [False] * 6}


def _area(points, triangles):
    total = 0.0
    for a, b, c in ((points[i], points[j], points[k]) for i, j, k in triangles):
        e = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        f = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        total += math.sqrt((e[1] * f[2] - e[2] * f[1]) ** 2 + (e[2] * f[0] - e[0] * f[2]) ** 2 + (e[0] * f[1] - e[1] * f[0]) ** 2)
    return 0.5 * total


def _body_of(mesh):
    """A mesh's points in world space and triangles as sdf_bake.exe reads them (kept while the mesh is)."""
    return _kept(('body', mesh.get('identity')), (mesh['vertices'], mesh['faces']), _matrix_of(mesh),
                 lambda: _mesh_body(world_mesh(mesh)[0], mesh['faces']))


def overlapping(result, cutter, by_id):
    """Where two meshes a cutter cuts overlap (parts modelled through each other: a cable through its seal), their exact
    cut faces lay one over the other, and the renderers drew either, sample by sample (the user, 2026-12-13: "there
    shouldn't be a sampling race between the meshes"). The overlap goes to one: the mesh whose cut face is the smaller
    (an inserted part - a cable, a pin, a screw - shows whole, what it passes through is cut around it; his choice), or
    with the cutter's Reverse Mesh Priority (larger_wins) the larger, ties by identity; the others' cut faces are made
    again without it (sdf_bake.exe cap with the winners)."""
    faces = {m.get('identity'): m for m in result.get('meshes') or [] if m.get('boolean_exact') and m.get('boolean_cutter') == cutter['identity']}
    if len(faces) < 2:
        return
    ranked = []
    for face, owner in cutter['faces']:
        held = faces.get(face)
        mesh = by_id.get(owner)
        if held is None or mesh is None:
            continue
        measured = held.get('boolean_measured')
        if measured:
            area, own = measured[0], (measured[1], measured[2])
        else:
            area = _kept(('cap area', face), (held['vertices'], held['faces']), None, lambda: _area(held['vertices'], held['faces']))
            own = bounds(held['vertices'])
        ranked.append(((-area if cutter.get('larger_wins') else area, str(face)), held, mesh, own))
    ranked.sort(key=lambda entry: entry[0])
    gone, again_cut = set(), []
    for at, (_, held, mesh, own) in enumerate(ranked):
        winners = [m for _, _, m, b in ranked[:at] if overlap(own, b)]
        if winners:
            again_cut.append((held, (('cap won', mesh.get('identity'), cutter['identity']),
                                     (mesh['vertices'], mesh['faces']) + tuple(m['vertices'] for m in winners),
                                     (_matrix_of(mesh), _cutter_key(cutter), tuple((m.get('identity'), _matrix_of(m)) for m in winners)), mesh, cutter, winners)))
    _cut_together([wanted for _, wanted in again_cut])
    for held, (key, made_of, by, mesh, _, winners) in again_cut:
        made = _kept(key, made_of, by, lambda: cut_face(mesh, cutter, winners=winners), keep=lambda value: value is not None)
        if made is None:
            continue
        cap_points, cap_faces, cap_normals = made[:3]
        if not cap_faces:
            gone.add(held['identity'])
            continue
        held.update(vertices=cap_points, faces=cap_faces, normals=cap_normals, smooth=bool(cap_normals),
                    face_materials=[held['material']] * len(cap_faces))
        if len(made) > 3 and made[3]:
            held['boolean_measured'] = made[3]
    if gone:
        result['meshes'] = [m for m in result['meshes'] if m.get('identity') not in gone]
        cutter['faces'] = [entry for entry in cutter['faces'] if entry[0] not in gone]


# ---- Writing (MoonRay) --------------------------------------------------------------------------------------------
def cache():
    from .cache_folder import root
    folder = root() / 'Booleans'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def baker():
    # The runtime chosen in Preview Preferences, else the kit's own (native.tool). It was asked of find_runtime(None),
    # which cannot be: a mesh cutter never baked.
    from .native import tool
    try:
        return tool('sdf_bake.exe')
    except ValueError:
        raise ValueError('This runtime has no sdf_bake.exe for render booleans and rounded edges where meshes meet')


def _mesh_body(points, faces):
    """A mesh as sdf_bake.exe reads it ("MMSH1"): its points and its polygons as triangles (fans)."""
    tris = _fans(faces)
    flat = numbers(points, 3)
    if flat is None:
        flat = array('f', [c for p in points for c in p[:3]])
    return b'MMSH1' + struct.pack('<II', len(points), len(tris) // 3) + flat.tobytes() + tris.tobytes()


def _fans(faces):
    """The polygons' triangles, each polygon fanned from its first corner, as one run. Faces as Modo handed them over (rows.Faces), all
    triangles or all quads, without a step of Python for each: a part of 120,000 took a tenth of a second at a drag's first step."""
    run, size = corners(faces), getattr(faces, 'uniform', 0)
    if run is not None and run.itemsize == 4 and size == 3:
        return run
    if run is not None and run.itemsize == 4 and size == 4:
        tris = array(run.typecode, bytes(4 * 6 * (len(run) // 4)))
        for place, corner in enumerate((0, 1, 2, 0, 2, 3)):
            tris[place::6] = run[corner::4]
        return tris
    tris = array('I')
    for f in faces:
        for i in range(1, len(f) - 1):
            tris.extend((f[0], f[i], f[i + 1]))
    return tris


def cap_polygons(cutter, segments=96):
    """A primitive cutter's surface as flat polygons (world space), each with what its normals are worked out by
    ('flat', or the curved surface it lies on), and a point inside the cutter. The tessellation is primitive()'s, with
    each end of a cylinder or cone one polygon."""
    shape, radius, height = cutter['shape'], cutter['radius'], cutter['height']
    polygons = []
    if shape == 1:
        local, faces = primitive(1, radius, height)
        polygons = [([local[i] for i in f], 'flat') for f in faces]
    elif shape in (2, 3):
        bottom, top = (-0.5 * height, 0.5 * height) if shape == 2 else (0.0, height)
        angles = [2 * math.pi * j / segments for j in range(segments)]
        low = [(radius * math.cos(a), bottom, radius * math.sin(a)) for a in angles]
        if shape == 2:
            high = [(radius * math.cos(a), top, radius * math.sin(a)) for a in angles]
            polygons = [([low[j], low[(j + 1) % segments], high[(j + 1) % segments], high[j]], 'cylinder') for j in range(segments)]
            polygons.append((high, 'flat'))
        else:
            polygons = [([low[j], low[(j + 1) % segments], (0.0, top, 0.0)], 'cone') for j in range(segments)]
        polygons.append((low, 'flat'))
    else:
        rings = segments // 2

        def at(i, j):
            th, ph = math.pi * i / rings, 2 * math.pi * j / segments
            return (radius * math.sin(th) * math.cos(ph), radius * math.cos(th), radius * math.sin(th) * math.sin(ph))
        polygons = [([at(i, j), at(i, j + 1), at(i + 1, j + 1), at(i + 1, j)], 'sphere') for i in range(rings) for j in range(segments)]
    inside = (0.0, 0.0, 0.0)
    if shape == 3:
        # Measured from its base (sdf_booleans.h); Modo's cone stands centred. A quarter up is inside it.
        polygons = [([(x, y - 0.5 * height, z) for x, y, z in p], kind) for p, kind in polygons]
        inside = (0.0, -0.25 * height, 0.0)
    m = cutter['matrix']
    return [([transform(p, m) for p in poly], kind) for poly, kind in polygons], transform(inside, m)


def _cap_normal(kind, q, cutter, polygon, segments=96):
    """The outward normal, in the cutter's own (Modo-centred) space, of the curved surface a point q of it lies on."""
    if kind == 'sphere':
        return q
    if kind == 'cylinder':
        return (q[0], 0.0, q[2])
    rho = math.hypot(q[0], q[2])
    if rho <= 1e-9 * max(cutter['radius'], 1e-12):
        # The tip: the middle of the polygon's side.
        a = 2 * math.pi * (polygon + 0.5) / segments
        return (math.cos(a), cutter['radius'] / max(cutter['height'], 1e-12), math.sin(a))
    return (q[0] / rho, cutter['radius'] / max(cutter['height'], 1e-12), q[2] / rho)


def _shaped(cutter):
    """A primitive cutter's polygons and the point inside it (cap_polygons), and its surface as sdf_bake.exe reads it
    ("MPOL1", world space): kept from update to update while the cutter stays as it is. Never written into the cutter's
    own record, which the preview turns into text: bytes there stopped every engine ("Object of type bytes is not JSON
    serializable", the user, 2026-12-14)."""
    def make():
        polygons, inside = cap_polygons(cutter)
        return polygons, inside, b'MPOL1' + struct.pack('<3fI', *inside, len(polygons)) + b''.join(
            struct.pack('<I', len(p)) + array('f', [c for q in p for c in q]).tobytes() for p, _ in polygons)
    return _kept(('cutter shape', cutter.get('identity')), (), _cutter_key(cutter), make)


def _shape(cutter):
    return _shaped(cutter)[2]


# ---- The cutter kept running (sdf_bake.exe serve) -----------------------------------------------------------------
# The user, 2026-12-13: Render Booleans should update faster on complex meshes, "cut in the mesh's own space" and "keep
# the cutter process running". A cut face was made by a run of sdf_bake.exe of its own, the mesh written in world space,
# read back and made ready again (welded, in bricks) at every move: 4 to 8 s a part moved, 15 to 18 s a cutter moved,
# on 3.2 M triangles. Now each mesh is sent once in its own space and kept made ready in one process for the kit's life,
# while its lists are the same; a cut sends the cutter and the meshes' matrices alone.
SERVED_LIMIT = 48000000  # triangles kept made ready (about 1.6 GB), the least recently cut let go first
_SERVER = {'process': None, 'path': None, 'refused': None, 'drawn': None, 'next': 1}
_SERVED = OrderedDict()  # mesh identity -> (its vertices, its faces, handle, triangles)
_LOCK = threading.RLock()


def stop_server():
    """The running sdf_bake.exe let go (it ends with its pipe), and what it held forgotten."""
    with _LOCK:
        process, _SERVER['process'] = _SERVER['process'], None
        _SERVED.clear()
    if process is not None:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
        except Exception:
            process.kill()
        try:
            process.stdout.close()
        except OSError:
            pass


atexit.register(stop_server)


def _ask(code, payload):
    """One request to the running sdf_bake.exe (started where needed): its answer's code and bytes, or None where this
    runtime's cannot serve (one from before it could: not asked again) or it ended (started anew next time)."""
    path = str(baker())
    if _SERVER['refused'] == path:
        return None
    process = _SERVER['process']
    if process is not None and (_SERVER['path'] != path or process.poll() is not None):
        stop_server()
        process = None
    if process is None:
        process = subprocess.Popen([path, 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        _SERVER.update(process=process, path=path)
    try:
        process.stdin.write(code + struct.pack('<Q', len(payload)) + payload)
        process.stdin.flush()
        head = process.stdout.read(12)
        size = struct.unpack_from('<Q', head, 4)[0] if len(head) == 12 else -1
        data = process.stdout.read(size) if size > 0 else b''
        if size < 0 or len(data) < size:
            raise OSError('sdf_bake.exe stopped serving')
        return head[:4], data
    except (OSError, ValueError, struct.error):
        try:
            ended = process.wait(timeout=2)
        except Exception:
            ended = None
        if ended == 2:  # its usage: no "serve" in it
            _SERVER['refused'] = path
        stop_server()
        return None


def _rows(matrix):
    """A kit matrix (rows, a point a row vector, translation last) as sdf_bake.exe's: 3x4 by rows, the point a column."""
    m = matrix
    return (m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14])


def _load(mesh):
    """The running sdf_bake.exe's handle of a captured mesh, sent in its own space where it does not hold these very
    lists; None where it cannot be."""
    key = mesh.get('identity') or id(mesh['vertices'])
    entry = _SERVED.get(key)
    if entry is not None and entry[0] is mesh['vertices'] and entry[1] is mesh['faces']:
        _SERVED.move_to_end(key)
        return entry[2]
    if entry is not None:
        handle = entry[2]
    else:
        handle = _SERVER['next']
        _SERVER['next'] += 1
    body = _mesh_body(mesh['vertices'], mesh['faces'])
    answer = _ask(b'LOAD', struct.pack('<I', handle) + body)
    if answer is None or answer[0] != b'OK  ':
        _SERVED.pop(key, None)
        return None
    _SERVED[key] = (mesh['vertices'], mesh['faces'], handle, struct.unpack_from('<I', body, 9)[0])
    _SERVED.move_to_end(key)
    return handle


def _let_go(keep):
    """Past SERVED_LIMIT, the least recently cut meshes let go (those of the cut under way kept)."""
    total = sum(entry[3] for entry in _SERVED.values())
    for key in list(_SERVED):
        if total <= SERVED_LIMIT:
            break
        if key in keep:
            continue
        entry = _SERVED.pop(key)
        total -= entry[3]
        _ask(b'DROP', struct.pack('<I', entry[2]))


KINDS = {'flat': 0, 'sphere': 1, 'cylinder': 2, 'cone': 3}
SEGMENTS = 96           # round a ball, a cylinder or a cone (primitive's and cap_polygons' own)


def _shading(cutter):
    """How sdf_bake.exe shades a curved cutter's cut face (its normals, as _cap_normal): each polygon's kind, the
    cutter's radius, height and segments, its world-to-own matrix. None for a cube's (its faces flat, no normals)."""
    def make():
        polygons = _shaped(cutter)[0]
        return None if all(kind == 'flat' for _, kind in polygons) else (
            b'NRM1' + struct.pack('<I', len(polygons)) + bytes(KINDS[kind] for _, kind in polygons)
            + struct.pack('<ddI', float(cutter['radius']), float(cutter['height']), 96) + struct.pack('<16d', *inverse(cutter['matrix'])))
    return _kept(('cutter shading', cutter.get('identity')), (), _cutter_key(cutter), make)


def _numbers_of(cutter):
    """A primitive cutter as the running sdf_bake.exe makes its surface itself, and shades it ("MPRM1"): by its numbers, 285 bytes. A ball
    made here had its 9,000 points carried into the world, written and sent for each part it cuts, at every step of a drag."""
    m = [float(v) for v in cutter['matrix']]
    return b'MPRM1' + struct.pack('<2I2d32d', cutter['shape'], SEGMENTS, float(cutter['radius']), float(cutter['height']), *m, *inverse(m))


def _cutter_sent(cutter, path=None):
    """A cutter as a request has it: before the meshes, and after them. By its numbers, but for a runtime's sdf_bake.exe from before it took
    those (_SERVER's drawn). path: that program, where the caller has looked for it."""
    if _SERVER.get('drawn') == (path or str(baker())):
        return _shape(cutter), _shading(cutter) or b''
    return _numbers_of(cutter), b''


def _not_by_numbers():
    """Whether what the running sdf_bake.exe refused was a cutter by its numbers: it is sent as polygons from then on, and asked again."""
    path = str(baker())
    if _SERVER.get('drawn') == path:
        return False
    _SERVER['drawn'] = path
    return True


def _cap_request(mesh, cutter, winners=(), path=None):
    """What the running sdf_bake.exe is asked for a cut face, the meshes sent to it where it does not hold them: the mesh and
    those that win over it each in its own space with its matrix, the cutter in world space. None where one cannot be sent. path: that program
    (_cutter_sent): looked for on the disk for each of the 24 cut faces of a drag's step, it took 8 ms of it."""
    meshes = [mesh] + list(winners)
    handles = [_load(m) for m in meshes]
    if None in handles:
        return None
    before, after = _cutter_sent(cutter, path)
    return before + struct.pack('<I', len(meshes)) + b''.join(
        struct.pack('<I12d', handle, *_rows(_matrix_of(m))) for handle, m in zip(handles, meshes)) + after


def _served_cap(mesh, cutter, winners=()):
    """A cut face from the running sdf_bake.exe ("MCAP1", and its normals for a curved cutter: "MCPN"). Its answer's code and
    bytes, or None where it cannot."""
    with _LOCK:
        payload = _cap_request(mesh, cutter, winners)
        if payload is None:
            return None
        _let_go({m.get('identity') or id(m['vertices']) for m in [mesh] + list(winners)})
        answer = _ask(b'CAP ', payload)
        if answer is not None and answer[0] == b'ERR ' and _not_by_numbers():
            return _served_cap(mesh, cutter, winners)
    return answer if answer is not None and answer[0] in (b'MCAP', b'MCPN') else None


def _cut_together(wanted):
    """Several cut faces worked out side by side by the running sdf_bake.exe, and kept as each by itself is (_kept), which finds
    them there. wanted: for each the key it is kept under, what it is made of and what else it goes by, then the mesh, the cutter and
    the meshes that win over it. One after another, the 24 of a step of a cutter dragged over a tester's engine left most of the
    processor idle: 175 ms, 21 together (2026-12-30). What this runtime's cannot do so (one from before it could) is asked for
    singly, as before (cut_face)."""
    wanted = [entry for entry in wanted if not _holds(_KEPT.get(entry[0]), entry[1], entry[2])]
    if len(wanted) < 2:
        return
    try:
        with _LOCK:
            path = str(baker())
            if _SERVER['refused'] == path or _SERVER.get('singly') == path:
                return
            asked = [_cap_request(mesh, cutter, winners, path) for _, _, _, mesh, cutter, winners in wanted]
            if None in asked:
                return
            _let_go({m.get('identity') or id(m['vertices']) for _, _, _, mesh, _, winners in wanted for m in [mesh] + list(winners)})
            answer = _ask(b'CAPS', struct.pack('<I', len(asked)) + b''.join(struct.pack('<Q', len(one)) + one for one in asked))
            if answer is None or answer[0] != b'MCPS':
                _SERVER['singly'] = path
                return
        data, at = answer[1], 4
        if struct.unpack_from('<I', data)[0] != len(wanted):
            return
        if data[at:at + 4] == b'ERR ' and _not_by_numbers():
            _cut_together(wanted)
            return
        for key, held, extra, _, cutter, _ in wanted:
            code, size = struct.unpack_from('<4sQ', data, at)
            at += 12 + size
            made = _cap_result(data[at - size:at], cutter, shaded=code == b'MCPN', stats=True) if code in (b'MCAP', b'MCPN') else None
            if made is not None:
                _keep(key, held, extra, made)
    except (ValueError, OSError, ImportError, struct.error):
        return


def cut_face(mesh, cutter, points_of=None, winners=()):
    """A primitive cutter's exact cut face on a captured mesh (exact_cap's, below): from the running sdf_bake.exe, the
    mesh kept made ready in its own space; else from a run of its own, the mesh in world space (the face then kept in
    the cache folder); None where neither can. points_of: the mesh's points in world space, where the run needs them;
    winners: the captured meshes that overlap it and win there (overlapping)."""
    try:
        answer = _served_cap(mesh, cutter, winners)
    except (ValueError, OSError, ImportError, struct.error):
        answer = None
    made = _cap_result(answer[1], cutter, shaded=answer[0] == b'MCPN', stats=True) if answer is not None else None
    if made is not None:
        return made
    if winners:
        return exact_cap(None, mesh['faces'], cutter, body=_body_of(mesh), winners=[_body_of(m) for m in winners])
    return exact_cap((points_of or (lambda: world_mesh(mesh)[0]))(), mesh['faces'], cutter)


def exact_cap(points, faces, cutter, body=None, winners=()):
    """A primitive cutter's cut face on a mesh (points in world space), exactly: the part of the cutter's surface
    inside the mesh (sdf_bake.exe cap), facing into the cutter. Its points, triangles, and a normal at each corner
    for a curved cutter (none for a cube's). None where the runtime's sdf_bake.exe cannot (one from before 0.6.3.3): the
    whole surface is then kept where the mesh's baked field says inside, as before. Made once, kept in the cache folder
    by what it is made of. A run of its own: the kit asks the running one first (cut_face).

    The baked field rounded a cut face's corners and thin walls by its cells (a cutter larger than the part made them
    millimetres wide), which looked like a subdivided surface (a user, 2026-12-13).

    body: the mesh as _mesh_body writes it, where it is at hand (points then unused); winners: the bodies of meshes that
    overlap it and win there (overlapping), whose insides its cut face leaves out."""
    try:
        shape = _shape(cutter)
        body = body if body is not None else _mesh_body(points, faces)
        digest = hashlib.sha256(b'cap1' + body + shape)
        for won in winners:
            digest.update(b'won' + hashlib.sha256(won).digest())
        key = digest.hexdigest()
        target = cache() / (key + '.mcap')
        if not (target.is_file() and target.stat().st_size):
            mesh, held = cache() / (key + '.mmsh'), cache() / (key + '.mpol')
            others = [cache() / ('%s.w%d.mmsh' % (key, i)) for i in range(len(winners))]
            mesh.write_bytes(body)
            held.write_bytes(shape)
            for path, won in zip(others, winners):
                path.write_bytes(won)
            try:
                subprocess.run([str(baker()), 'cap', str(mesh), str(held), str(target)] + [str(p) for p in others], check=True,
                               capture_output=True, timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            finally:
                for path in [mesh, held] + others:
                    try:
                        path.unlink()
                    except OSError:
                        pass
        data = target.read_bytes()
    except (ValueError, OSError, ImportError, subprocess.SubprocessError, struct.error):
        return None
    return _cap_result(data, cutter)


def _cap_result(data, cutter, shaded=False, stats=False):
    """A cut face from sdf_bake.exe's bytes ("MCAP1", with shaded its normals after them, with stats then its area and
    bounds): its points, triangles, normals (exact_cap's), and [area, low corner, high corner] or None; None where the
    bytes are not one."""
    try:
        if data[:5] != b'MCAP1':
            return None
        nv, nt = struct.unpack_from('<II', data, 5)
        at = 13
        end = at + 12 * nv + 16 * nt
        measured = None
        if stats:
            if len(data) < 56:
                return None
            numbers = struct.unpack_from('<7d', data, len(data) - 56)
            measured = [numbers[0], list(numbers[1:4]), list(numbers[4:7])]
            data = data[:-56]
        if len(data) != end + (36 * nt if shaded else 0):
            return None
        # Kept as the runs of numbers they come as (rows): nothing walks them one by one on their way to the renderer.
        points, corners, of = array('f'), array('I'), array('I')
        points.frombytes(data[at:at + 12 * nv])
        at += 12 * nv
        corners.frombytes(data[at:at + 12 * nt])
        at += 12 * nt
        of.frombytes(data[at:at + 4 * nt])
    except (ValueError, struct.error):
        return None
    mark = hashlib.blake2b(data, digest_size=16).hexdigest()
    vertices = Rows(points, 3, 'cut-v:' + mark)
    triangles = Faces(corners, array('I', (3,)) * nt, 'cut-f:' + mark)
    if cutter['shape'] == 1:
        return vertices, triangles, [], measured        # (a cube's faces are flat)
    if shaded:
        normals = array('f')
        normals.frombytes(data[end:])
        return vertices, triangles, Rows(normals, 3, 'cut-n:' + mark), measured
    # A curved cutter's normals: its surface's own at each corner (its polygons are flat), so that it shades round;
    # its flat ends their own.
    to_local, polygons = inverse(cutter['matrix']), _shaped(cutter)[0]
    normals = []
    for t, polygon in zip(triangles, of):
        kind = polygons[polygon][1]
        if kind == 'flat':
            a, b, c = (vertices[i] for i in t)
            e, f = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
            n = (e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0])
            length = math.sqrt(sum(x * x for x in n)) or 1.0
            normals += [tuple(x / length for x in n)] * 3
            continue
        for i in t:
            q = transform(vertices[i], to_local)
            local = _cap_normal(kind, q, cutter, polygon)
            # Into world space by the inverse transpose, turned to face into the cutter.
            n = [-sum(local[k] * to_local[j * 4 + k] for k in range(3)) for j in range(3)]
            length = math.sqrt(sum(x * x for x in n)) or 1.0
            normals.append(tuple(x / length for x in n))
    return vertices, triangles, normals, measured


def bake(points, faces, region=None, cells=CELLS):
    """A mesh's signed distance grid (world space), over its bounds or the region given: its file, made once."""
    body = _mesh_body(points, faces)
    args = [str(int(cells))] + (['%r' % float(v) for v in list(region[0]) + list(region[1])] if region else [])
    key = hashlib.sha256(body + ' '.join(args).encode()).hexdigest()
    target = cache() / (key + '.msdf')
    if target.is_file() and target.stat().st_size:
        return target
    mesh = cache() / (key + '.mmsh')
    mesh.write_bytes(body)
    try:
        subprocess.run([str(baker()), str(mesh), str(target)] + args, check=True, capture_output=True, timeout=600,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    finally:
        try:
            mesh.unlink()
        except OSError:
            pass
    return target


def description(scene, names):
    """The description sdf_booleans.h's Scene reads: names is {mesh identity: its MoonRay names}. None with nothing to cut."""
    lines, rest = [], []
    meshes = {m.get('identity'): m for m in scene.get('meshes', [])}
    for k, cutter in enumerate(scene.get('render_booleans', [])):
        if not cutter.get('cuts'):
            continue
        cid = 'c%d' % k
        to_local = inverse(cutter['matrix'])
        if cutter['shape'] == 3:
            # The cone's base at y = 0 in its own space: Modo's stands centred.
            to_local[13] += 0.5 * cutter['height']
        rows = [to_local[c * 4 + r] if c < 3 else to_local[12 + r] for r in range(3) for c in range(4)]
        fields = ['cutter', cid, str(cutter['shape']), repr(cutter['radius']), repr(cutter['height'])] + [repr(float(v)) for v in rows]
        if cutter['shape'] == MESH_GRID:
            points, faces = cutter['surface_mesh']
            fields.append(_kept(('grid', cutter.get('surface')), (points, faces), CELLS, lambda: bake(points, faces),
                                valid=Path.is_file).as_posix())
        lines.append('\t'.join(fields))
        for target in cutter['cuts']:
            for name in names.get(target, []):
                rest.append('\t'.join(['cut', cid, name]))
        lo, hi = cutter['reach']
        pad = [0.05 * (h - l) + 1e-4 for l, h in zip(lo, hi)]
        for face, target in cutter['faces']:
            mesh = meshes.get(target)
            if mesh is None:
                continue
            grid = None
            if not (meshes.get(face) or {}).get('boolean_exact'):
                # Its mesh's field where the cutter and the mesh both are (the grid's cells the finer for it): beyond
                # it, outside.
                own_lo, own_hi = mesh_bounds(mesh)
                own_pad = [0.02 * max(h - l for l, h in zip(own_lo, own_hi)) + 1e-4] * 3
                region = ([max(l - p, m - q) for l, p, m, q in zip(lo, pad, own_lo, own_pad)],
                          [min(h + p, m + q) for h, p, m, q in zip(hi, pad, own_hi, own_pad)])
                grid = _kept(('field', target, cutter['identity']), (mesh['vertices'], mesh['faces']),
                             (_matrix_of(mesh), tuple(map(tuple, region)), CELLS),
                             lambda: bake(*world_mesh(mesh), region), valid=Path.is_file).as_posix()
            for name in names.get(face, []):
                # An exact cut face (exact_cap) is its shape already: only its mesh's other cutters cut it.
                if grid:
                    rest.append('\t'.join(['face', cid, name, grid]))
                # A cut face is cut by its mesh's other cutters too.
                for other, o in enumerate(scene.get('render_booleans', [])):
                    if other != k and target in o.get('cuts', []):
                        rest.append('\t'.join(['cut', 'c%d' % other, name]))
    # The cut faces by name, empty ones too: what an edit of Render Booleans alone may change, by which XPU2 knows one
    # (xpu2_session.cc, onlyCutsDirty). A reader passes over a line it does not know (sdf_booleans.h).
    made = ['made\t' + name for mesh in scene.get('meshes', []) if mesh.get('boolean_face') for name in names.get(mesh.get('identity'), [])]
    # Every cutter before what names one (sdf_booleans.h reads the lines in order).
    return '\n'.join(lines + rest + made) if lines or made else None


# What each scene text calls its meshes, by their identities, for the last few written: a drag's step (cut_steps) names them as the text
# the renderer holds does.
_NAMES = OrderedDict()


def noted(text, names):
    key = (len(text), hash(text))
    _NAMES[key] = names
    _NAMES.move_to_end(key)
    while len(_NAMES) > 4:
        _NAMES.popitem(last=False)


def names_in(text):
    return _NAMES.get((len(text), hash(text)))


def emit(scene, names, lines):
    """The UserData MoonRay's ray tracing reads (tools/port_booleans.py)."""
    if not on() or not scene.get('render_booleans'):
        return
    from .rdla import string
    text = description(scene, names)
    if text:
        lines.append('UserData("/modo/render_booleans") {')
        lines.append('  ["string_key"] = "modo_render_booleans",')
        lines.append('  ["string_values"] = {%s},' % string(text))
        lines.append('}')
