# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Find how far from the camera the surface under a point of the preview is.

The material there as well (hit), to select it in Modo. Works on a captured scene, the same one the preview was rendered from, so it sees instances
and evaluated geometry as rendered. One ray against every triangle its way leads near: by the geometry adapter
(native-modo/pick.cpp, _by_adapter), on all of the machine's threads; without it here, a box test per mesh placement first.
"""
import ctypes
import math
from array import array
from itertools import chain

IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
# Faces are tested in runs of this many near one another, each run's box first (_chunks_of): a ray then meets few
# triangles of a heavy mesh, so the Focus tool can say the distance under the cursor as it moves (the user, 2026-12-18),
# not only where clicked. Sixteen and groups of 32 were quickest on the user's 405,000-face scene of CAD parts, whose
# long thin triangles make big boxes (a pick 5.6 ms on average, 15 at most; with 256 and 64, 35 and 117).
CHUNK = 16
# And the runs in groups of this many, each group's box tested before its runs': a ray meets a few dozen boxes.
GROUP = 32
# Each mesh's box and runs, worked out the first time a ray needs them, for its points and faces as read: kept while
# the scenes asked of keep that reading of the mesh, however often they are made again around it (realtime makes a new
# scene at each edit and each step of a camera's move, and a mesh moved keeps its points and faces), and let go when a
# scene no longer has it. Worked out again for every new scene, every mesh's runs first, a click after a camera move
# went through every face of the scene before its ray (2.9 s on the user's 405,000-face scene, 2026-12-18).
_HELD = {'scene': None, 'boxes': {}, 'chunks': {}, 'runs': {}, 'placed': {}, 'table': None}


class _Mesh(ctypes.Structure):
    """native-modo/pick.cpp's Mesh: change both together."""
    _fields_ = [(name, ctypes.c_void_p) for name in ('points', 'corners', 'counts', 'gone', 'placements')] + [
        (name, ctypes.c_longlong) for name in ('point_count', 'corner_count', 'face_count', 'placement_count')] + [
        ('low', ctypes.c_double * 3), ('high', ctypes.c_double * 3), ('after', ctypes.c_double)]


class _Hit(ctypes.Structure):
    """native-modo/pick.cpp's Hit: change both together."""
    _fields_ = [('depth', ctypes.c_double)] + [(name, ctypes.c_longlong) for name in ('mesh', 'placement', 'face')]


def _plain(sequence):
    """A mesh's points or faces as the plain list they stand for: rows.Rows keeps the run of numbers Modo gave and
    reads it item by item through Python; its list, made once and kept with it, is read at C speed."""
    rows = getattr(sequence, 'rows', None)
    return rows() if callable(rows) else sequence


def _box_of(vertices):
    """The box of a mesh's points in its own space, (low, high), worked out once: from the run of numbers itself where
    the points are a rows.Rows (no list made for a mesh no ray comes near)."""
    held = _HELD['boxes'].get(id(vertices))
    if held is not None and held[0] is vertices:
        return held[1]
    data = getattr(vertices, 'data', None)
    if data is not None and getattr(vertices, 'width', 0) == 3 and len(data) >= 3:
        axes = [data[k::3] for k in range(3)]
    else:
        axes = [[p[k] for p in vertices] for k in range(3)]
    box = ([min(a) for a in axes], [max(a) for a in axes]) if axes[0] else None
    _HELD['boxes'][id(vertices)] = (vertices, box)
    return box


def _keep_for(scene):
    """The boxes and runs kept for the meshes a new scene still has, the others let go."""
    _HELD['scene'] = scene
    meshes = scene.get('meshes') or []
    points = {id(m.get('vertices')) for m in meshes}
    both = {(id(m.get('vertices')), id(m.get('faces'))) for m in meshes}
    placed = {id(m.get('instances')) for m in meshes if 'instances' in m}
    _HELD['boxes'] = {k: v for k, v in _HELD['boxes'].items() if k in points}
    _HELD['chunks'] = {k: v for k, v in _HELD['chunks'].items() if k in both}
    _HELD['runs'] = {k: v for k, v in _HELD['runs'].items() if k in both}
    _HELD['placed'] = {k: v for k, v in _HELD['placed'].items() if k in placed}
    _HELD['table'] = None


def runs_of(vertices, faces):
    """A mesh's points and faces as the geometry adapter takes them: (three numbers a point, each face's points in turn, how
    many each has), arrays of 32-bit numbers. Those a mesh read by the adapter is made of, else made from its lists."""
    from . import rows
    points, corners, counts = rows.numbers(vertices, 3), rows.corners(faces), rows.counts(faces)
    if points is None:
        points = array('f', chain.from_iterable(vertices))
    if corners is None or counts is None or corners.itemsize != 4 or counts.itemsize != 4:
        corners, counts = array('i', chain.from_iterable(faces)), array('i', map(len, faces))
    return points, corners, counts


def _table(scene):
    """The scene's meshes as the adapter's search takes them: (the table, the mesh each row is of). Kept while the scene is
    asked of, and what a row is made of while the scenes asked of keep that reading of the mesh (_keep_for)."""
    if _HELD['table'] is not None:
        return _HELD['table']
    from . import face_tags, rows
    found, table = [], []
    for mesh in scene.get('meshes') or []:
        vertices, faces = mesh.get('vertices'), mesh.get('faces')
        if not vertices or not faces:
            continue
        key = (id(vertices), id(faces))
        held = _HELD['runs'].get(key)
        if held is None or held[0] is not vertices or held[1] is not faces:
            runs = runs_of(vertices, faces)
            box = rows.bounds(rows.Rows(runs[0], 3, None)) or _box_of(vertices)
            held = _HELD['runs'][key] = (vertices, faces, runs, box)
        points, corners, counts = held[2]
        if 'instances' in mesh:
            placed = _HELD['placed'].get(id(mesh['instances']))
            if placed is None or placed[0] is not mesh['instances']:
                placed = _HELD['placed'][id(mesh['instances'])] = (mesh['instances'], array('d', chain.from_iterable(mesh['instances'])))
            placements = placed[1]
        else:
            placements = array('d', mesh.get('matrix', IDENTITY))
        left_out = face_tags.gone(mesh)
        found.append((mesh, placements, left_out))
        table.append(_Mesh(rows._address(points), rows._address(corners), rows._address(counts), ctypes.cast(left_out, ctypes.c_void_p),
                           rows._address(placements) if len(placements) else None,
                           len(points) // 3, len(corners), len(counts), len(placements) // 16,
                           (ctypes.c_double * 3)(*held[3][0]), (ctypes.c_double * 3)(*held[3][1]), 0.0))
    _HELD['table'] = ((_Mesh * len(table))(*table), found)
    return _HELD['table']


def _by_adapter(scene, eye, direction, kept):
    """The nearest surface a ray meets, by the geometry adapter (MR_pick): (its depth, the mesh, the index of its face, the
    index of its placement), () for none, or None where the adapter cannot say. In Python the first click near a mesh put
    all of its faces in order: 15 s for a hull of 2.5 million, Modo held meanwhile (the user, 2026-12-29); 0.03 s so."""
    from . import rows
    native = rows._native()
    search = getattr(native, 'MR_pick', None) if native is not None else None
    if search is None:
        return None
    if search.argtypes is None:
        search.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        search.restype = ctypes.c_int
    try:
        table, meshes = _table(scene)
    except (TypeError, ValueError, OverflowError):
        return None    # a mesh that is not the lists it should be: here, as before
    start, along, found = (ctypes.c_double * 3)(*eye), (ctypes.c_double * 3)(*direction), _Hit()
    passed = set()
    try:
        while True:
            said = search(ctypes.addressof(table), len(table), ctypes.addressof(start), ctypes.addressof(along), 0, ctypes.addressof(found))
            if said <= 0:
                return () if said == 0 else None
            mesh = meshes[found.mesh][0]
            if kept is None or kept(mesh, found.depth):
                return found.depth, mesh, found.face, found.placement
            # Not there (a Render Boolean's cutter took it away): the mesh is looked at beyond it.
            table[found.mesh].after = found.depth
            passed.add(found.mesh)
    finally:
        for index in passed:
            table[index].after = 0.0


def ray(camera, width, height, u, v):
    """Where the ray through (u, v), 0..1 from the image's top left, starts and its direction, as MoonRay's camera makes
    it (rdla: film_width_aperture, the film offsets, the pixel aspect): a perspective camera's from its eye; an
    orthographic one's (projection 'ortho', ortho_width across) all parallel, each from its own point of the camera's
    plane. Taken from the eye through a perspective lens, an orthographic camera's rays went elsewhere but at the
    middle of the picture, and Select Mesh Here took what they met: the ground under a part (a tester's scene,
    2026-12-13). The direction advances one unit along the view axis, so a distance along it is a depth from the camera."""
    matrix = [float(value) for value in camera.get('matrix', IDENTITY)]
    orthographic = camera.get('projection', 'persp') == 'ortho'
    across = float(camera.get('ortho_width') or 1.0) if orthographic else float(camera['film_mm'])
    offset = camera.get('film_offset') or [0.0, 0.0]
    aspect = float(camera.get('pixel_aspect') or 1.0)
    half = across / 2.0
    # The film's window, its offsets in the film's own units; MoonRay divides the whole height by the pixel aspect.
    x = (2.0 * u - 1.0) * half + float(offset[0])
    y = ((1.0 - 2.0 * v) * half * height / max(1, width) + float(offset[1])) / aspect
    # Rows of the matrix are the basis vectors; the camera looks down its local -Z axis.
    if orthographic:
        return [matrix[12 + a] + x * matrix[a] + y * matrix[4 + a] for a in range(3)], [-matrix[8 + a] for a in range(3)]
    focal = float(camera['focal_mm'])
    return matrix[12:15], [(x * matrix[a] + y * matrix[4 + a]) / focal - matrix[8 + a] for a in range(3)]


def inverse(m):
    """The inverse of the 3 x 3 part of a placement, or None if it is flat."""
    a, b, c, d, e, f, g, h, i = m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18 or not math.isfinite(det):
        return None
    return [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det,
            (f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det,
            (d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]


def box_entry(origin, direction, low, high, nearest):
    """Where a ray enters a box (0 where it starts inside), if it does before nearest; else None."""
    start, end = 0.0, nearest
    for k in range(3):
        if abs(direction[k]) < 1e-12:
            if origin[k] < low[k] or origin[k] > high[k]:
                return None
            continue
        one, two = (low[k] - origin[k]) / direction[k], (high[k] - origin[k]) / direction[k]
        if one > two:
            one, two = two, one
        start, end = max(start, one), min(end, two)
        if start > end:
            return None
    return start


def box_hit(origin, direction, low, high, nearest):
    return box_entry(origin, direction, low, high, nearest) is not None


def _first(entry):
    return entry[0]


def _entered(o, d, boxes, nearest):
    """The boxes ((low, high, ...) each) a ray enters before nearest, nearest first, each with where it enters."""
    found = []
    for box in boxes:
        enter = box_entry(o, d, box[0], box[1], nearest)
        if enter is not None:
            found.append((enter, box))
    found.sort(key=_first)
    return found


# A number's ten low bits spread three apart, for interleaving three of them (a Morton code).
_SPREAD = [sum(1 << (3 * b) for b in range(10) if i >> b & 1) for i in range(1024)]


def _near_order(vertices, faces):
    """The mesh's face indices in the order of where they stand: along a Morton curve through each face's first corner.
    Runs cut from it hold faces near one another. In the order a mesh has its faces, a modelled part's are scattered
    over it: each run's box was as big as the part, and a ray tried most of its faces (97,000 a ray on the user's
    405,000-face scene, 2026-12-18; 0.46 s a pick)."""
    firsts = [vertices[face[0]] if len(face) else None for face in faces]
    shown = [p for p in firsts if p is not None]
    if not shown:
        return []
    axes = [[p[k] for p in shown] for k in range(3)]
    low = [min(a) for a in axes]
    scale = [1023.0 / ((max(a) - lo) or 1.0) for a, lo in zip(axes, low)]
    lx, ly, lz = low
    kx, ky, kz = scale
    spread = _SPREAD
    codes = [spread[int((p[0] - lx) * kx)] | spread[int((p[1] - ly) * ky)] << 1 | spread[int((p[2] - lz) * kz)] << 2
             if p is not None else -1 for p in firsts]
    return sorted((i for i in range(len(faces)) if codes[i] >= 0), key=codes.__getitem__)


def _chunks_of(mesh, vertices, faces):
    """A mesh's faces in runs of CHUNK faces near one another (_near_order), (low, high, face indices) each, its box in
    the mesh's own space; the runs in groups of GROUP, (low, high, runs) each. Kept for the points and faces (vertices,
    faces: as the mesh has them)."""
    key = (id(vertices), id(faces))
    held = _HELD['chunks'].get(key)
    if held is not None and held[0] is vertices and held[1] is faces:
        return held[2]
    held_points, held_faces = vertices, faces
    vertices, faces = _plain(vertices), _plain(faces)
    order = _near_order(vertices, faces)
    runs = []
    for start in range(0, len(order), CHUNK):
        members = order[start:start + CHUNK]
        corners = [vertices[c] for index in members for c in faces[index]]
        if not corners:
            continue
        axes = [[p[k] for p in corners] for k in range(3)]
        runs.append(([min(a) for a in axes], [max(a) for a in axes], members))
    groups = []
    for start in range(0, len(runs), GROUP):
        members = runs[start:start + GROUP]
        groups.append(([min(r[0][k] for r in members) for k in range(3)], [max(r[1][k] for r in members) for k in range(3)], members))
    _HELD['chunks'][key] = (held_points, held_faces, groups)
    return groups


def through_glass(scene):
    """The scene as a dwVintageCamera's traced lens shows it, for picking in a picture that traced it, and for the lines of
    a draft of it (moonlightipr_scene): its camera moved to where the glass stands, in front of the film by as far as a
    thin lens focused there throws its image, and as long a lens. The scene itself where it is seen through another
    camera, or this one traces no glass (Trace vintage optics off).

    Picked through a pinhole at the film, as other cameras are, a thing half a metre to ten metres away was missed by
    4.5 % of the picture's width on average over the twenty lenses, and by 8 % at the Helios's worst: the Focus tool
    measured what stood beside it. Through this, by 0.7 % and 0.6 %."""
    from . import entities
    # Found by its mark, not by entities.render_camera, which checks every item of the scene: asked at each move of the
    # pointer while Focus is armed.
    entity = next((e for e in (scene or {}).get('entities') or []
                   if e['class'] == 'VintageCamera' and e['parameters'].get('modo_render_camera')), None)
    if entity is None or not entities.value(entity, 'dof'):
        return scene
    focal = entities.value(entity, 'focal') / 1000.0
    far = max(float(entities.value(entity, 'dof_focus_distance')), entities.vintage_nearest(entity))
    # Film to thing is far = near + the rest, with 1/near + 1/rest = 1/focal: the nearer root.
    near = (far - math.sqrt(max(0.0, far * far - 4.0 * focal * far))) / 2.0
    camera = dict(scene['camera'], focal_mm=near * 1000.0, film_behind=near)
    for key in ('matrix', 'matrix_close'):
        if key == 'matrix' or camera.get(key):
            matrix = [float(value) for value in camera.get(key, IDENTITY)]
            matrix[12:15] = [matrix[12 + a] - near * matrix[8 + a] for a in range(3)]
            camera[key] = matrix
    return dict(scene, camera=camera)


def target(scene, distance):
    """What the Focus tool sets for a distance it measured: (the camera's identity, its channel, what to say). Modo's
    Focus Distance is what a Modo camera focuses by, and a MoonRay camera that uses Modo's lens. A MoonRay camera with a
    lens of its own focuses by its own distance, a dwVintageCamera always (its Focus from film): Modo's was set for it,
    and nothing changed in the picture (the user, 2026-12-24)."""
    from . import entities
    camera = scene['camera']
    identity, channel, on = camera['identity'], 'focusDist', camera.get('dof')
    said, off = 'Focus distance %.3f m.' % distance, ' Depth of field is off on this camera.'
    entity = entities.render_camera(scene)
    if entity is not None and 'dof_focus_distance' in entities.catalog()[entity['class']]['attributes']:
        identity, on = entity['identity'], entities.value(entity, 'dof')
        if not entity['parameters'].get('modo_lens'):
            channel = entities.CHANNEL_PREFIX + 'dof_focus_distance'
        if entity['class'] == 'VintageCamera':
            said, off = 'Focus from film %.3f m.' % distance, ' Trace vintage optics is off on this camera.'
            nearest = entities.vintage_nearest(entity)
            if distance < nearest:
                said += ' Its lens focuses no nearer than %g m.' % nearest
    return identity, channel, said if on else said + off


def depth(scene, u, v):
    """How far in front of the camera the nearest surface under (u, v) is, or None where there is none: from its film,
    where its glass stands in front of that (through_glass)."""
    found = hit(scene, u, v)
    return found[0] + scene['camera'].get('film_behind', 0.0) if found else None


def material_item(material):
    """The item of a material, as the scene read holds it, that Modo can select: its own, else its uppermost layer's; None for
    one that has none."""
    material = material or {}
    owner = material.get('item') or next((layer.get('item') for layer in reversed(material.get('material_stack') or []) if layer.get('item')), None)
    return str(owner).split('|')[0] if owner else None


def worn(scene, mesh, face=None):
    """The material a face of a mesh wears, (its tag, the item Modo can select or None); of the whole mesh where no face is named,
    the items of all it wears."""
    tags, held = mesh.get('face_materials') or [], scene.get('materials') or {}
    if face is None:
        from .face_tags import worn as tags_of
        items = {material_item(held.get(tag) or held.get('')) for tag in tags_of(mesh)}
        return items - {None}
    from .face_tags import own
    tag = own(tags[face]) if face < len(tags) else mesh.get('material', '')
    return tag, material_item(held.get(tag) or held.get(''))


def items_of(mesh, number=None):
    """The items a mesh as read may be, the likeliest first: its placement's (number: its instance's identifier comes first in
    the instance's own), else the last its identity names first (an instance read apart has its own identifier after its
    mesh's). Every one of them with no placement named."""
    instances = mesh.get('instance_ids') or []
    if number is not None and number < len(instances):
        return [str(instances[number]).split('|')[0]]
    names = list(reversed(str(mesh.get('identity') or '').split('|')))
    return names + ([str(one).split('|')[0] for one in instances] if number is None else [])


def of_item(scene, item):
    """Where an item of Modo's is in a scene as read: (its mesh, the index of its placement), the one with the most faces where it was
    read as several; None where nothing with faces is its own."""
    found = None
    for mesh in scene.get('meshes') or []:
        if mesh.get('volumetric') or not mesh.get('faces'):
            continue
        copies = [str(one).split('|')[0] for one in mesh.get('instance_ids') or []]
        if item in copies:
            number = copies.index(item)
        elif item == mesh.get('source_item') or item in str(mesh.get('identity') or '').split('|'):
            number = 0
        else:
            continue
        if found is None or len(mesh['faces']) > len(found[0]['faces']):
            found = mesh, number
    return found


def hit(scene, u, v, placed=False):
    """The nearest surface under (u, v): (its depth, the mesh, the index of its face in the mesh's faces), or None
    where there is none. The face says what material is there (its tag in the mesh's face_materials). placed: the index
    of the mesh's placement (its instances, 0 for a mesh placed once) at the end as well."""
    return along(scene, *ray(scene['camera'], scene['width'], scene['height'], u, v), placed=placed)


def along(scene, eye, direction, placed=False, but=None):
    """The nearest surface a ray of the world meets, as hit says it. but: a mesh that it passes through."""
    from . import face_tags
    nearest = math.inf
    struck = None
    # What is kept is for the meshes of the scene asked of (_keep_for).
    if _HELD['scene'] is not scene:
        _keep_for(scene)
    cut = _boolean_filter(scene, eye, direction)
    kept = cut if but is None else lambda mesh, t: mesh is not but and (cut is None or cut(mesh, t))
    found = _by_adapter(scene, eye, direction, kept)
    if found is not None:
        return (found if placed else found[:3]) if found else None
    # Every placement of every mesh whose box the ray enters, nearest first, and in each its groups and runs nearest
    # first: a surface met ends the look at anything whose box starts beyond it. In the scene's order a part far behind
    # was searched before the one in front (41,000 faces tried a ray on the user's scene, 2026-12-18).
    ahead = []
    for mesh in scene.get('meshes', []):
        held_points, held_faces = mesh.get('vertices'), mesh.get('faces')
        if not held_points or not held_faces:
            continue
        # The mesh's box (_box_of), worked out once; read from every point at every ray, it was most of a ray's time on
        # a heavy mesh. Its runs (_chunks_of) only once a ray meets it.
        box = _box_of(held_points)
        if box is None:
            continue
        low, high = box
        for number, placement in enumerate(mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', IDENTITY)]):
            m = [float(value) for value in placement]
            back = inverse(m)
            if back is None:
                continue
            # A point is placed as p . R + T, so the ray goes into the mesh's own space by the inverse.
            moved = [eye[k] - m[12 + k] for k in range(3)]
            o = [moved[0] * back[k] + moved[1] * back[3 + k] + moved[2] * back[6 + k] for k in range(3)]
            d = [direction[0] * back[k] + direction[1] * back[3 + k] + direction[2] * back[6 + k] for k in range(3)]
            enter = box_entry(o, d, low, high, nearest)
            if enter is not None:
                ahead.append((enter, mesh, number, o, d))
    ahead.sort(key=_first)
    for enter, mesh, number, o, d in ahead:
        if enter >= nearest:
            break
        held_points, held_faces = mesh['vertices'], mesh['faces']
        groups = _chunks_of(mesh, held_points, held_faces)
        vertices, faces = _plain(held_points), _plain(held_faces)
        left_out = face_tags.gone(mesh)
        ox, oy, oz = o
        dx, dy, dz = d
        for group_enter, group in _entered(o, d, groups, nearest):
            if group_enter >= nearest:
                break
            for run_enter, run in _entered(o, d, group[2], nearest):
                if run_enter >= nearest:
                    break
                for index in run[2]:
                    if left_out is not None and left_out[index]:
                        continue
                    face = faces[index]
                    a = vertices[face[0]]
                    ax, ay, az = a[0], a[1], a[2]
                    for n in range(1, len(face) - 1):
                        b, c = vertices[face[n]], vertices[face[n + 1]]
                        e1x, e1y, e1z = b[0] - ax, b[1] - ay, b[2] - az
                        e2x, e2y, e2z = c[0] - ax, c[1] - ay, c[2] - az
                        px, py, pz = dy * e2z - dz * e2y, dz * e2x - dx * e2z, dx * e2y - dy * e2x
                        det = e1x * px + e1y * py + e1z * pz
                        if -1e-14 < det < 1e-14:
                            continue
                        tx, ty, tz = ox - ax, oy - ay, oz - az
                        s = (tx * px + ty * py + tz * pz) / det
                        if s < 0.0 or s > 1.0:
                            continue
                        qx, qy, qz = ty * e1z - tz * e1y, tz * e1x - tx * e1z, tx * e1y - ty * e1x
                        w = (dx * qx + dy * qy + dz * qz) / det
                        if w < 0.0 or s + w > 1.0:
                            continue
                        t = (e2x * qx + e2y * qy + e2z * qz) / det
                        if 1e-6 < t < nearest and (kept is None or kept(mesh, t)):
                            nearest, struck = t, (mesh, index, number)
    if struck is None:
        return None
    return (nearest,) + (struck if placed else struck[:2])


def _boolean_filter(scene, eye, direction):
    """Render Booleans (render_booleans): whether a hit at depth t on a mesh is there as rendered, or None where the
    scene has none. A mesh a cutter cuts is not there inside the cutter; a cut face (boolean_owner, the mesh it is of) is
    there outside its mesh's other cutters and, where it is not exact (boolean_exact), inside its mesh. Not so, a pick
    went on to select the surface a cutter had taken away, or a cut face, which Modo has no item for."""
    cutters = [c for c in scene.get('render_booleans') or [] if c.get('cuts')]
    if not cutters:
        return None
    from .render_booleans import inside_cutter, inside_mesh
    cut_by = {}
    for cutter in cutters:
        for identity in cutter['cuts']:
            cut_by.setdefault(identity, []).append(cutter)
    meshes = {mesh.get('identity'): mesh for mesh in scene.get('meshes') or []}

    def kept(mesh, t):
        if mesh.get('boolean_empty'):
            return False  # an empty cut face's placeholder, seen by nothing (render_booleans._slots)
        point = [eye[k] + direction[k] * t for k in range(3)]
        owner = mesh.get('boolean_owner')
        if owner is None:
            return not any(inside_cutter(c, point) for c in cut_by.get(mesh.get('identity'), []))
        if any(inside_cutter(c, point) for c in cut_by.get(owner, []) if c.get('identity') != mesh.get('boolean_cutter')):
            return False
        whole = meshes.get(owner)
        return bool(mesh.get('boolean_exact')) or whole is None or inside_mesh(whole, point)
    return kept
