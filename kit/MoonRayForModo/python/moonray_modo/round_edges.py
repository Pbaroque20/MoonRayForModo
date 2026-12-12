# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rounded edges, as Modo's materials have them (Rounded Edge Width, Rounded Edge Angle, Round Same Surface Only): at
render time the shading near a sharp edge turns as across a circular fillet between its two faces, the mesh itself left
as it is. A MoonRay Source Override (native.round_edges, MOONRAY_MODO_ROUND_EDGES), in MoonRay, XPU2 and MoonLightIPR.

What Modo does, from its own renders (tools/probe_cl_round_edge_modo.py): the shading rounds within the width of an edge
whose faces' normals part by more than the angle (a cube's 90 degree edges round at 89, not at 100); Round Same Surface
Only keeps the edges between this material and another of the same mesh sharp.

The kit finds each rounding mesh's sharp edges here, in world space, and writes them as rounding/round_core.h's text;
each engine reads it and turns the normal at a hit by the edges within the width of it (round_core.h apply): exact at
any scale, a record an edge (the user's choice, 2026-12-09: the edges themselves, with small distance fields only where
rounding meshes cross; those crossings are not done yet)."""
import math
import subprocess

# Where MoonRay and XPU2 read the text: a UserData of this name (tools/port_round_edges.py, xpu2 cpu_scene.h).
NAME = '/modo/round_edges'


def on():
    from . import native
    return native.round_edges()


def settings(material):
    """(width, angle in degrees, same surface only) of a material that rounds its edges, or None. Where several of Modo's
    materials stack on one tag, the topmost decides, as for MoonLightIPR's material (moonlightipr_materials)."""
    if not isinstance(material, dict):
        return None
    stack = material.get('material_stack')
    if stack:
        material = stack[-1]
    try:
        width = float(material.get('round_edge_width') or 0.0)
        angle = float(material.get('round_edge_angle', 40.0) or 0.0)
    except (TypeError, ValueError):
        return None
    if not width > 0.0 or not math.isfinite(width):
        return None
    return width, max(0.0, min(180.0, angle)), bool(material.get('round_edge_same_surface'))


def _place(matrix, p):
    """A point by a row-vector 4x4 (the kit's matrices: the place is the last row)."""
    x, y, z = (float(v) for v in p)
    m = matrix
    return (x * m[0] + y * m[4] + z * m[8] + m[12], x * m[1] + y * m[5] + z * m[9] + m[13], x * m[2] + y * m[6] + z * m[10] + m[14])


def _normal(points):
    """A polygon's normal (Newell's), unit, or None for a degenerate one."""
    nx = ny = nz = 0.0
    for i, a in enumerate(points):
        b = points[(i + 1) % len(points)]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    return (nx / length, ny / length, nz / length) if length > 0 else None


def sharp_edges(mesh, materials):
    """A mesh's edges that round: [(a, b, n1, n2, width, axis point, radius, convex)] in world space, or [] where none of its materials rounds or it is
    subdivided (its limit surface has no sharp edges to round) or instanced (not yet)."""
    return rounded(mesh, materials)[0]


def rounded(mesh, materials, local=False):
    """A mesh's edges that round and its corners: ([(a, b, n1, n2, width)], [(v, centre, radius, (n1, n2, n3), width)]) in
    world space (local: the mesh's own space, which its instances and its motion place). A corner is where three faces meet and the three edges between them all round and are convex: its sphere,
    tangent to the three faces, rounds it as a ball does (round_core.h cornerFillet)."""
    # A mesh as it renders: subdivided (its limit surface has no sharp edges to round) only where it is (its object setting
    # counts only with object overrides on, which the capture has already applied to it). Instanced: in its own space
    # alone, where a renderer places each instance (local).
    if mesh.get('subdivision') or (mesh.get('instances') and not local):
        return [], []
    faces = mesh.get('faces') or []
    tags = mesh.get('face_materials') or [mesh.get('material', '')] * len(faces)
    # The object's own settings (its MoonRay tab) alone: Modo's materials' Rounded Edge Width is not read (his choice,
    # 2026-12-11: a car's materials set to 0.5 mm rounded and baked every meeting of 29 meshes nobody asked to round).
    held = mesh.get('geometry_settings') or {}
    try:
        own = float(held.get('round_width') or 0.0)
    except (TypeError, ValueError):
        own = 0.0
    if not (own > 0.0 and math.isfinite(own)):
        return [], []
    whole = (own, max(0.0, min(180.0, float(held.get('round_angle', 40.0) or 0.0))), bool(held.get('round_same_surface')))
    rounds = {tag: whole for tag in set(tags)}
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    matrix = identity if local else (mesh.get('matrix') or identity)
    points = [_place(matrix, p) for p in mesh.get('vertices') or []]
    normals = [_normal([points[i] for i in face]) if len(face) >= 3 else None for face in faces]
    # Each edge's faces, by its two points.
    by_edge = {}
    for f, face in enumerate(faces):
        for i, a in enumerate(face):
            b = face[(i + 1) % len(face)]
            by_edge.setdefault((min(a, b), max(a, b)), []).append(f)
    found = []
    kept = {}  # (a, b) -> the width of an edge that rounds
    for (a, b), held in by_edge.items():
        if len(held) != 2:
            continue  # a border, or more than two faces at an edge: nothing to round between
        f1, f2 = held
        n1, n2 = normals[f1], normals[f2]
        if n1 is None or n2 is None:
            continue
        r1, r2 = rounds.get(tags[f1]), rounds.get(tags[f2])
        if not r1 and not r2:
            continue
        if tags[f1] != tags[f2] and ((r1 and r1[2]) or (r2 and r2[2])):
            continue  # Round Same Surface Only: the edge between two materials stays sharp
        width = max(r[0] for r in (r1, r2) if r)
        angle = min(r[1] for r in (r1, r2) if r)
        parted = math.degrees(math.acos(max(-1.0, min(1.0, n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]))))
        if parted <= angle:
            continue  # faces meeting at no more than the angle: not an edge to round
        # The fillet: its axis beside the edge's first point, from the direction into the first face, its radius, and
        # whether it cuts the corner away (convex) or fills it in. Into the face is to the left of the edge as the face
        # runs (its normal by its winding): a concave n-gon's centroid can lie across the edge, which flipped fillets.
        pa, pb = points[a], points[b]
        along = [pb[k] - pa[k] for k in range(3)]
        length = math.sqrt(sum(v * v for v in along)) or 1.0
        along = [v / length for v in along]
        ring = faces[f1]
        at = ring.index(a)
        runs = 1.0 if ring[(at + 1) % len(ring)] == b else -1.0  # the face runs a -> b, or b -> a
        into = [runs * (n1[(k + 1) % 3] * along[(k + 2) % 3] - n1[(k + 2) % 3] * along[(k + 1) % 3]) for k in range(3)]
        size = math.sqrt(sum(v * v for v in into))
        if not size > 0:
            continue
        into = [v / size for v in into]
        convex = sum(n2[k] * into[k] for k in range(3)) < 0
        radius = width / math.tan(math.radians(parted) / 2)
        side = -1.0 if convex else 1.0
        centre = tuple(pa[k] + width * into[k] + side * radius * n1[k] for k in range(3))
        found.append((pa, pb, n1, n2, width, centre, radius, convex))
        kept[(a, b)] = (width, parted)
    return found, corners_of(faces, points, normals, kept)


def corners_of(faces, points, normals, kept):
    """The corners where three faces meet, the three edges between them rounding and convex: (v, centre, radius,
    (n1, n2, n3), width) each."""
    around = {}
    for f, face in enumerate(faces):
        for v in face:
            around.setdefault(v, []).append(f)
    found = []
    for v, held in around.items():
        if len(held) != 3 or any(normals[f] is None for f in held):
            continue
        # The edges at v between the three faces: each pair shares one, from v to a neighbour both faces hold.
        edges = []
        for i in range(3):
            for j in range(i + 1, 3):
                shared = set(faces[held[i]]) & set(faces[held[j]]) - {v}
                key = next((((min(v, w), max(v, w))) for w in shared if (min(v, w), max(v, w)) in kept), None)
                if key is not None:
                    edges.append(kept[key])
        if len(edges) != 3:
            continue
        p = points[v]
        centroids = [[sum(points[i][k] for i in faces[f]) / len(faces[f]) for k in range(3)] for f in held]
        ns = [normals[f] for f in held]
        # Convex: each face's neighbours lie behind it.
        if any(sum(ns[i][k] * (centroids[j][k] - p[k]) for k in range(3)) >= 0 for i in range(3) for j in range(3) if i != j):
            continue
        width = min(e[0] for e in edges)
        radius = sum(width / math.tan(math.radians(e[1]) / 2) for e in edges) / 3
        # The centre: a radius inside each face's plane, n_i . c = n_i . v - radius (Cramer's rule).
        rhs = [sum(ns[i][k] * p[k] for k in range(3)) - radius for i in range(3)]
        det = _det3(ns)
        if abs(det) < 1e-9:
            continue
        centre = []
        for col in range(3):
            m = [list(row) for row in ns]
            for i in range(3):
                m[i][col] = rhs[i]
            centre.append(_det3(m) / det)
        found.append((tuple(p), tuple(centre), radius, tuple(ns), width))
    return found


def _det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def mitres(edges):
    """Each edge's end planes (round_core.h Edge::ma, mb), or None for square ends: where exactly two rounded edges
    meet at a point, share a face and turn by less than 60 degrees there (a curved outline's run of short edges), each
    ends on the plane halfway between them, so that their fillets meet without a gap or an overlap (the user's nGon
    scene, 2026-12-12: tight rounded corners, the rounding wider than their edges, streaked and notched)."""
    def key(p):
        return tuple(round(float(v), 6) for v in p)

    def unit(v):
        length = math.sqrt(sum(x * x for x in v))
        return [x / length for x in v] if length > 0 else None
    ends = {}
    for i, e in enumerate(edges):
        ends.setdefault(key(e[0]), []).append((i, 0))
        ends.setdefault(key(e[1]), []).append((i, 1))
    planes = [None] * len(edges)
    for i, e in enumerate(edges):
        a, b = e[0], e[1]
        axis = unit([b[k] - a[k] for k in range(3)])
        if axis is None:
            continue
        found = [axis, [-v for v in axis]]
        mitred = False
        for end, point in ((0, a), (1, b)):
            here = [m for m in ends.get(key(point), []) if m[0] != i]
            if len(here) != 1:
                continue
            j, other_end = here[0]
            o = edges[j]
            # Into this edge from the point, and into the other one.
            mine = axis if end == 0 else [-v for v in axis]
            far = o[1] if other_end == 0 else o[0]
            theirs = unit([far[k] - point[k] for k in range(3)])
            if theirs is None:
                continue
            if sum(mine[k] * theirs[k] for k in range(3)) > -0.5:
                continue  # turning by 60 degrees or more: a corner, left square
            shared = any(sum(x * y for x, y in zip(f, g)) > 0.999 for f in (e[2], e[3]) for g in (o[2], o[3]))
            if not shared:
                continue
            plane = unit([mine[k] - theirs[k] for k in range(3)])
            if plane is None:
                continue
            found[end] = plane
            mitred = True
        if mitred:
            planes[i] = found
    return planes


def description(scene, names, local=False):
    """rounding/round_core.h's text for the scene's rounding meshes: names maps a mesh's identity to the names it renders
    under (a mesh may be split into several). local: each mesh's edges once, in its own space, its other names the same
    ('same <name> <first>'): for a renderer that takes each ray into the instance's space at its moment (MoonLightIPR), so
    the fillets follow instances and motion blur."""
    materials = scene.get('materials') or {}
    lines = []
    for mesh in scene.get('meshes') or []:
        edges, corners = rounded(mesh, materials, local)
        if not edges:
            continue
        identity = str(mesh.get('identity', ''))
        for at, name in enumerate(names.get(identity, [])):
            if local and at:
                lines.append('same %s %s' % (name, names[identity][0]))
                continue
            lines.append('mesh %s %d' % (name, len(edges) + len(corners)))
            ends = mitres(edges)
            for (a, b, n1, n2, width, c, radius, convex), planes in zip(edges, ends):
                lines.append('e %s' % ' '.join('%.7g' % v for v in (*a, *b, *n1, *n2, width, *c, radius, 1.0 if convex else 0.0)))
                if planes:
                    lines.append('m %s' % ' '.join('%.7g' % v for v in (*planes[0], *planes[1])))
            lines += ['k %s' % ' '.join('%.7g' % v for v in (*p, *c, radius, *ns[0], *ns[1], *ns[2], width))
                      for p, c, radius, ns, width in corners]
    # Where two rounding meshes meet, in world space: not for a renderer working in each mesh's own space (local).
    if not local:
        lines += blends(scene, names)
    return '\n'.join(lines)


def emit(scene, names, lines):
    """The UserData MoonRay and XPU2 read (tools/port_round_edges.py, xpu2 cpu_scene.h)."""
    if not on():
        return ''
    text = description(scene, names)
    if text:
        from .rdla import string
        lines += ['UserData(%s) {' % string(NAME), '  ["string_key"] = "modo_round_edges",',
                  '  ["string_values"] = {%s},' % string(text), '}']
    return text


# ---- Where two rounding meshes meet (rounding/round_blend.h) ---------------------------------------------------------
# Modo fillets the crease where separate meshes touch or cross, whatever their materials. Each pair of rounding meshes
# whose bounds come within the width of each other has both meshes' signed distance fields baked over where they meet
# (render_booleans.bake, booleans/sdf_bake.cpp): the baker keeps exact distances within three cells of a surface. At most
# this many cells
# along a side (a long meeting is baked coarser). A cell of 1/2.5 of the width: exact distances a little past the width,
# so the fill fades out to nothing within the grid's exact band.
BLEND_CELLS = 1024
# At most this many cells in a meeting's grid (4 bytes each: 64 MB), the cells coarser past it.
BLEND_VOXELS = 16 * 1024 * 1024
# Two meshes meet where their surfaces come within this many widths of each other: the crease's fill reaches a width out.
MEET_REACH = 2.0


ROUNDED = 'Rounded edges'
# The notice when MoonRay renders such a scene in vector mode in place of XPU (the user's words, 2026-12-11).
XPU_NOTICE = ("MoonRay XPU: rounded edges are unsupported. They only work in vector mode, so this scene renders in vector "
              "mode. Turn off Rounded edges (Preferences > MoonRay > Source Overrides), or set Rounded Edge Width to 0 in "
              "the mesh's MoonRay tab to render in XPU again.")


def moonray_cpu_only(snapshot):
    """ROUNDED where the scene has rounding meshes, else None: MoonRay draws rounded edges rightly on the processor
    alone (scalar or vector mode). They are drawn through a filter on its processor's ray tracing (Embree); MoonRay XPU
    traces rays on the graphics card, where no filter runs, so a ray leaving a rounded edge started inside the hard corner
    the rounding cuts away and was blocked by it: black bands along every rounded edge, wider with the width (the user,
    2026-12-11: "fix the black bands in moonray rounding"). render.submit renders such a scene in vector mode."""
    if not on():
        return None
    materials = snapshot.get('materials') or {}
    if any(width_of(mesh, materials) > 0.0 for mesh in snapshot.get('meshes') or []):
        return ROUNDED
    return None


def width_of(mesh, materials):
    """A mesh's rounding width as it renders: its object's own (MoonRay tab); 0 for none. Materials are not read."""
    if mesh.get('subdivision'):
        return 0.0
    held = mesh.get('geometry_settings') or {}
    try:
        own = float(held.get('round_width') or 0.0)
    except (TypeError, ValueError):
        own = 0.0
    return own if own > 0.0 and math.isfinite(own) else 0.0


def _bounds(points):
    return [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]


# Fillets (geometry) where rounding meshes cross; marked so that they are not rounded themselves, and so that blends()
# leaves their pairs to them.
FILLET = 'round_fillet:'


def _face_of_triangles(points, faces):
    """Each triangle's face, in the order render_booleans.mesh_body cuts them."""
    from . import render_booleans
    return render_booleans.triangles(points, faces)[1]


def _angle(mesh):
    """A mesh's rounding angle (its MoonRay tab), in degrees."""
    try:
        return max(0.0, min(180.0, float((mesh.get('geometry_settings') or {}).get('round_angle', 40.0) or 0.0)))
    except (TypeError, ValueError):
        return 40.0


def add_fillets(result):
    """Where two rounding meshes cross, a fillet of their wider width along the curve they cross on, as a mesh of its
    own in result['meshes']: each half wears the material of the mesh it meets, with that mesh's visibility. Every
    renderer draws it as geometry; nothing is baked into grids, and no ray pays for it beyond the triangles. Pairs that
    only touch, without crossing, are left to blends(). (The user, 2026-12-11: "we need to get geometric fillets".)"""
    from . import render_booleans
    result['meshes'] = [m for m in result.get('meshes') or [] if not str(m.get('identity', '')).startswith(FILLET)]
    result['fillet_pairs'] = []
    if not on():
        return
    materials = result.get('materials') or {}
    found = []
    for mesh in result['meshes']:
        if mesh.get('instances') or not mesh.get('faces') or mesh.get('boolean_face'):
            continue
        width = width_of(mesh, materials)
        if width > 0.0:
            points, faces = render_booleans.world_mesh(mesh)
            if points:
                found.append((mesh, width, points, faces, _bounds(points)))
    candidates = []
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            a, b = found[i], found[j]
            k = max(a[1], b[1])
            if all(max(a[4][0][c], b[4][0][c]) - 3 * k <= min(a[4][1][c], b[4][1][c]) + 3 * k for c in range(3)):
                candidates.append((i, j, k))
    if not candidates:
        return
    bodies = {}

    def body(n):
        if n not in bodies:
            bodies[n] = render_booleans.mesh_body(found[n][2], found[n][3])
        return bodies[n]
    try:
        with render_booleans.Meshes() as meshes:
            strips = render_booleans.fillet_many(meshes, [(body(i), body(j), k, found[i][1], found[j][1], _angle(found[i][0]), _angle(found[j][0]))
                                                          for i, j, k in candidates])
    except (OSError, ValueError, subprocess.SubprocessError):
        return  # no baker that makes fillets: blends() rounds the creases as before
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    face_of = {}
    for (i, j, k), strip in zip(candidates, strips):
        if strip is None:
            continue
        points, normals, quads, sides, tris = strip
        a, b = found[i][0], found[j][0]
        tags = []
        for side, tri in zip(sides, tris):
            n = j if side else i
            mesh = found[n][0]
            if n not in face_of:
                face_of[n] = _face_of_triangles(found[n][2], found[n][3])
            own = mesh.get('face_materials') or []
            face = face_of[n][tri] if tri < len(face_of[n]) else 0
            tags.append(own[face] if face < len(own) and own[face] else mesh.get('material', ''))
        fillet = {'name': 'Fillet of %s and %s' % (a.get('name'), b.get('name')),
                  'identity': FILLET + str(a.get('identity')) + '|' + str(b.get('identity')),
                  'vertices': points, 'faces': quads, 'matrix': list(identity), 'material': tags[0] if tags else '',
                  'face_materials': tags, 'uvs': [], 'normals': [normals[v] for q in quads for v in q], 'uv_sets': {},
                  'smooth': True, 'subdivision': False, 'subdivision_level': 1, 'object_override': False,
                  'geometry_settings': {}, 'round_fillet': True}
        if a.get('visibility') is not None:
            fillet['visibility'] = a['visibility']
        result['meshes'].append(fillet)
        result['fillet_pairs'].append((str(a.get('identity')), str(b.get('identity'))))


def blends(scene, names):
    """['blend <a> <b> <width> <field a> <field b>'] for each pair of rounding meshes that meet (paths with spaces as
    %20). Instanced meshes are left out (their fields would be in their own space)."""
    from . import render_booleans
    materials = scene.get('materials') or {}
    found = []
    for mesh in scene.get('meshes') or []:
        if mesh.get('instances') or not mesh.get('faces') or mesh.get('round_fillet'):
            continue
        width = width_of(mesh, materials)
        if not width > 0.0:
            continue
        identity = str(mesh.get('identity', ''))
        if not names.get(identity):
            continue
        points, faces = render_booleans.world_mesh(mesh)
        if points:
            found.append((identity, width, points, faces, _bounds(points)))
    filleted = {tuple(p) for p in scene.get('fillet_pairs') or []}
    # Pairs whose bounds come within reach; then where their surfaces truly do (render_booleans.meet_many: in a car every
    # panel's bounds overlap the body's, and a hundred grids of hundreds of megabytes were baked over whole overlaps for
    # pairs that mostly never touch, the user's Hyundai 2026-12-11); then both fields over that meeting alone, at most
    # BLEND_VOXELS cells each, all in one run of the baker.
    candidates = []
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            a, b = found[i], found[j]
            k = max(a[1], b[1])
            pad = 3.0 * k
            lo = [max(a[4][0][c], b[4][0][c]) - pad for c in range(3)]
            hi = [min(a[4][1][c], b[4][1][c]) + pad for c in range(3)]
            if any(h <= l for l, h in zip(lo, hi)):
                continue  # too far apart to meet
            if (a[0], b[0]) in filleted or (b[0], a[0]) in filleted:
                continue  # a geometric fillet where they cross (add_fillets)
            candidates.append((i, j, k, lo, hi))
    lines = []
    if not candidates:
        return lines
    bodies = {}

    def body(n):
        if n not in bodies:
            bodies[n] = render_booleans.mesh_body(found[n][2], found[n][3])
        return bodies[n]
    with render_booleans.Meshes() as meshes:
        try:
            meets = render_booleans.meet_many(meshes, [(body(i), body(j), MEET_REACH * k) for i, j, k, lo, hi in candidates])
        except (OSError, ValueError, subprocess.SubprocessError):
            meets = [(lo, hi) for i, j, k, lo, hi in candidates]  # a baker that cannot tell: the whole overlap, as before
        pairs = []
        for (i, j, k, lo, hi), meet in zip(candidates, meets):
            if meet is None:
                continue  # their surfaces never come within reach
            pad = 3.0 * k
            lo = [max(lo[c], meet[0][c] - pad) for c in range(3)]
            hi = [min(hi[c], meet[1][c] + pad) for c in range(3)]
            if any(h <= l for l, h in zip(lo, hi)):
                continue
            sides = [h - l for l, h in zip(lo, hi)]
            longest = max(sides)
            cell = max(k / 2.5, (sides[0] * sides[1] * sides[2] / BLEND_VOXELS) ** (1.0 / 3.0))
            cells = max(8, min(BLEND_CELLS, int(math.ceil(longest / cell))))
            pairs.append((found[i], found[j], k, lo, hi, cells, i, j))
        if not pairs:
            return lines
        try:
            fields = render_booleans.bake_many(meshes, [(body(m), (lo, hi), cells) for a, b, k, lo, hi, cells, i, j in pairs
                                                        for m in (i, j)])
        except (OSError, ValueError, subprocess.SubprocessError):
            # No baker, or it failed: each pair alone, so that one failure leaves the others (and that pair keeps its own
            # edges' rounding).
            fields = []
            for a, b, k, lo, hi, cells, i, j in pairs:
                for m in (a, b):
                    try:
                        fields.append(render_booleans.bake(m[2], m[3], (lo, hi), cells))
                    except (OSError, ValueError, subprocess.SubprocessError):
                        fields.append(None)
    for n, (a, b, k, lo, hi, cells, i, j) in enumerate(pairs):
        field_a, field_b = fields[2 * n], fields[2 * n + 1]
        if field_a is None or field_b is None:
            continue
        field_a, field_b = field_a.as_posix().replace(' ', '%20'), field_b.as_posix().replace(' ', '%20')
        for name_a in names[a[0]]:
            for name_b in names[b[0]]:
                lines.append('blend %s %s %.7g %s %s' % (name_a, name_b, k, field_a, field_b))
    return lines
    try:
        fields = render_booleans.bake_many([(m[2], m[3], (lo, hi), cells) for a, b, k, lo, hi, cells in pairs for m in (a, b)])
    except (OSError, ValueError, subprocess.SubprocessError):
        # No baker, or it failed: each pair alone, so that one failure leaves the others (and that pair keeps its own
        # edges' rounding).
        fields = []
        for a, b, k, lo, hi, cells in pairs:
            for m in (a, b):
                try:
                    fields.append(render_booleans.bake(m[2], m[3], (lo, hi), cells))
                except (OSError, ValueError, subprocess.SubprocessError):
                    fields.append(None)
    for n, (a, b, k, lo, hi, cells) in enumerate(pairs):
        field_a, field_b = fields[2 * n], fields[2 * n + 1]
        if field_a is None or field_b is None:
            continue
        field_a, field_b = field_a.as_posix().replace(' ', '%20'), field_b.as_posix().replace(' ', '%20')
        for name_a in names[a[0]]:
            for name_b in names[b[0]]:
                lines.append('blend %s %s %.7g %s %s' % (name_a, name_b, k, field_a, field_b))
    return lines
