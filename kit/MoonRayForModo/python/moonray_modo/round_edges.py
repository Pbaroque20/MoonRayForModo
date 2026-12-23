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
any scale, a record an edge. Nothing is baked or cached for them: the crease where two separate meshes meet is left as
modelled (the user, 2026-12-12: "rounded edges shouldn't bake")."""
import math
from collections import OrderedDict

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


# Each rounding mesh's lines, kept while the mesh holds the very lists they were worked out from (host.snapshot keeps
# the meshes it does not read again) and its place and rounding settings are the same. A tester, 2026-12-13: "Changes
# on the scene graph take around 30 seconds to trigger an update" with rounded edges; every edge of every rounding mesh
# was found and written again at every update (half a million ribbed polygons: 42 s, whatever changed). One entry for
# each mesh and space, the newest replacing the one before, the oldest let go past KEPT_LIMIT.
_KEPT = OrderedDict()
KEPT_LIMIT = 512
# The description last made in each space, and what it was made of: made of the same, the same text is given again (the
# one object), which the scene text's escaping (rdla.string) and comparison (scene_delta) then take at once.
_LAST = {}
# Each record's line, its numbers to seven figures, made by one formatting each.
_E_LINE = 'e ' + ' '.join(['%.7g'] * 18)
_M_LINE = 'm ' + ' '.join(['%.7g'] * 6)
_K_LINE = 'k ' + ' '.join(['%.7g'] * 17)


def _mesh_lines(mesh, local):
    """A rounding mesh's records (round_core.h's 'e', 'm' and 'k' lines) as one text, and how many edges and corners
    they are; None where it has none."""
    key = (str(mesh.get('identity', '')), bool(local))
    held = (mesh.get('vertices'), mesh.get('faces'), mesh.get('face_materials'))
    settings = mesh.get('geometry_settings') or {}
    extra = (None if local else tuple(mesh.get('matrix') or ()), settings.get('round_width'), settings.get('round_angle', 40.0),
             bool(settings.get('round_same_surface')), bool(mesh.get('subdivision')), bool(mesh.get('instances')))
    entry = _KEPT.get(key)
    if entry is not None and all(a is b for a, b in zip(entry[0], held)) and entry[1] == extra:
        _KEPT.move_to_end(key)
        return entry[2]
    edges, corners = rounded(mesh, None, local)
    value = None
    if edges:
        lines = []
        for (a, b, n1, n2, width, c, radius, convex), planes in zip(edges, mitres(edges)):
            lines.append(_E_LINE % (*a, *b, *n1, *n2, width, *c, radius, 1.0 if convex else 0.0))
            if planes:
                lines.append(_M_LINE % (*planes[0], *planes[1]))
        lines += [_K_LINE % (*p, *c, radius, *ns[0], *ns[1], *ns[2], width) for p, c, radius, ns, width in corners]
        value = (len(edges) + len(corners), '\n'.join(lines))
    _KEPT[key] = (held, extra, value)
    _KEPT.move_to_end(key)
    while len(_KEPT) > KEPT_LIMIT:
        _KEPT.popitem(last=False)
    return value


def description(scene, names, local=False):
    """rounding/round_core.h's text for the scene's rounding meshes: names maps a mesh's identity to the names it renders
    under (a mesh may be split into several). local: each mesh's edges once, in its own space, its other names the same
    ('same <name> <first>'): for a renderer that takes each ray into the instance's space at its moment (MoonLightIPR), so
    the fillets follow instances and motion blur."""
    materials = scene.get('materials') or {}
    parts = []
    for mesh in scene.get('meshes') or []:
        made = _mesh_lines(mesh, local)
        if made is None:
            continue
        count, body = made
        identity = str(mesh.get('identity', ''))
        through = lets_light_through(mesh, materials)
        highlights = highlights_only(mesh)
        for at, name in enumerate(names.get(identity, [])):
            if local and at:
                parts.append('same %s %s' % (name, names[identity][0]))
                continue
            parts.append('mesh %s %d' % (name, count))
            if through:
                parts.append('through')
            if highlights:
                parts.append('highlights')
            parts.append(body)
    last = _LAST.get(bool(local))
    if last is not None and len(last[0]) == len(parts) and all(a is b or a == b for a, b in zip(last[0], parts)):
        return last[1]
    text = '\n'.join(parts)
    _LAST[bool(local)] = (parts, text)
    return text


def emit(scene, names, lines):
    """The UserData MoonRay and XPU2 read (tools/port_round_edges.py, xpu2 cpu_scene.h). None for a scene that leaves them
    out (_no_round_edges: Bake Selected Mesh to Texture with Include rounded edges off)."""
    if not on() or scene.get('_no_round_edges'):
        return ''
    text = description(scene, names)
    if text:
        from .rdla import string
        lines += ['UserData(%s) {' % string(NAME), '  ["string_key"] = "modo_round_edges",',
                  '  ["string_values"] = {%s},' % string(text), '}']
    return text


# The units the width is shown and typed in on the MoonRay tab (options round_width_unit, its index): abbreviation, name,
# metres in one. The width is kept in metres; the unit only shows it. Microns and feet after the first four, so that a
# scene's chosen unit keeps its index.
WIDTH_UNITS = (('mm', 'Millimetres', 0.001), ('cm', 'Centimetres', 0.01), ('m', 'Metres', 1.0), ('in', 'Inches', 0.0254),
               ('um', 'Microns', 1e-6), ('ft', 'Feet', 0.3048))
# What may follow a typed number: each unit's spellings, and the unit (its index) it is.
_SPELLINGS = (('mm', 'millimetre', 'millimetres', 'millimeter', 'millimeters'),
              ('cm', 'centimetre', 'centimetres', 'centimeter', 'centimeters'),
              ('m', 'metre', 'metres', 'meter', 'meters'),
              ('in', 'inch', 'inches', '"'),
              ('um', 'micron', 'microns', 'micrometre', 'micrometres', 'micrometer', 'micrometers'),
              ('ft', 'foot', 'feet', "'"))
_TYPED_UNIT = {spelling: index for index, spellings in enumerate(_SPELLINGS) for spelling in spellings}
_TYPED = {spelling: WIDTH_UNITS[index][2] for spelling, index in _TYPED_UNIT.items()}
# Modo's distance units (Preferences > Accuracy and Units: Default Unit, pref units.default): metres in one, and the
# width unit each is, where it is one.
SCENE_UNITS = {'micrometers': (1e-6, 4), 'millimeters': (0.001, 0), 'centimeters': (0.01, 1), 'meters': (1.0, 2),
               'kilometers': (1000.0, None), 'megameters': (1e6, None), 'mils': (2.54e-5, None), 'inches': (0.0254, 3),
               'feet': (0.3048, 5)}


def scene_unit():
    """Modo's Default Unit (pref units.default), as SCENE_UNITS names it; metres where it cannot be read or is none of
    them (Game Units)."""
    try:
        import lx
        if str(lx.eval('pref.value units.system ?')).lower().startswith('game'):
            return 'meters'
        unit = str(lx.eval('pref.value units.default ?')).lower()
    except Exception:
        return 'meters'
    return unit if unit in SCENE_UNITS else 'meters'


def width_entered(text, scene='meters'):
    """A width typed on the tab: (metres, the unit to show it in from now: its index, or None to keep the one shown). A
    bare number is in Modo's Default Unit (scene, as SCENE_UNITS names it); one with a unit of its own is in that unit,
    and the tab shows that unit from then on ('5 mm': millimetres). The user, 2026-12-13: "typing any number would
    default to metres (or whatever the modo scene units is), but if you put mm it'll turn to millimeters". Raises
    ValueError for anything else, or below 0."""
    raw = str(text).strip().lower().replace(',', '.')
    if not raw:
        raise ValueError('Type a width, such as 0.003 or 3 mm')
    number = raw.rstrip('abcdefghijklmnopqrstuvwxyz"\' ')
    suffix = raw[len(number):].strip()
    try:
        value = float(number)
    except ValueError:
        raise ValueError('Not a width: %s (type a number, such as 0.003 or 3 mm)' % text)
    if suffix:
        if suffix not in _TYPED_UNIT:
            raise ValueError('Unknown unit: %s (mm, cm, m, in, um or ft)' % suffix)
        scale, unit = _TYPED[suffix], _TYPED_UNIT[suffix]
    else:
        scale, unit = SCENE_UNITS.get(scene, SCENE_UNITS['meters'])
    metres = value * scale
    if not math.isfinite(metres) or metres < 0:
        raise ValueError('A width is 0 or more')
    return metres, unit


def width_unit(index):
    """A unit by its index (round_width_unit), millimetres for one out of range."""
    try:
        return WIDTH_UNITS[int(index)]
    except (TypeError, ValueError, IndexError):
        return WIDTH_UNITS[0]


def width_text(metres, unit):
    """A width as the tab shows it, in the unit's own terms with its abbreviation: 0.003 m in mm is '3 mm'. Up to six
    significant figures, no trailing zeros."""
    abbreviation, _, scale = width_unit(unit)
    value = float(metres) / scale
    text = ('%.6g' % value) if value else '0'
    if 'e' in text:  # very small or large: plain decimals still
        text = ('%.9f' % value).rstrip('0').rstrip('.')
    return '%s %s' % (text, abbreviation)


def width_typed(text, unit):
    """A typed width in metres: a number in the chosen unit ('3'), or with a unit of its own ('3 mm', '0.2in', '1/8 in'
    is not taken). Raises ValueError for anything else, or below 0."""
    raw = str(text).strip().lower().replace(',', '.')
    if not raw:
        raise ValueError('Type a width, such as 3 or 3 mm')
    number = raw.rstrip('abcdefghijklmnopqrstuvwxyz"\' ')
    suffix = raw[len(number):].strip()
    try:
        value = float(number)
    except ValueError:
        raise ValueError('Not a width: %s (type a number, such as 3 or 3 mm)' % text)
    if suffix:
        if suffix not in _TYPED:
            raise ValueError('Unknown unit: %s (mm, cm, m, in, um or ft)' % suffix)
        scale = _TYPED[suffix]
    else:
        scale = width_unit(unit)[2]
    metres = value * scale
    if not math.isfinite(metres) or metres < 0:
        raise ValueError('A width is 0 or more')
    return metres


def highlights_only(mesh):
    """Whether a mesh's rounded edges show in its highlights only (its MoonRay tab's Highlights Only, round_core.h's
    'highlights' line): the reflections turn as across the fillet, the diffuse keeps the face's own normal."""
    return bool((mesh.get('geometry_settings') or {}).get('round_highlights'))


def lets_light_through(mesh, materials):
    """Whether any of a mesh's materials lets light through it (Transparency, Subsurface Amount): MoonRay starts every
    ray of a hit from one point, which for such a mesh stays on the surface, where the light that goes in starts
    (round_core.h's 'through' line). Moved off it to clear the hard corner, as an opaque mesh's is, a ray that refracts
    in met the surface again before it went in."""
    from .face_tags import worn
    for name in worn(mesh) | {mesh.get('material', '')}:
        material = materials.get(name) or {}
        for key in ('transmission', 'subsurface_amount'):
            try:
                if float(material.get(key) or 0.0) > 0.0:
                    return True
            except (TypeError, ValueError):
                continue
    return False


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
