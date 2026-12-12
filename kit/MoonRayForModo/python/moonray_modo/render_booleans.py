# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Render Boolean items, as MoonRay's render booleans by signed distance fields (MoonRay Source Override "Render
booleans", MOONRAY_MODO_BOOLEANS; booleans/sdf_booleans.h, tools/port_booleans.py).

A Render Boolean cuts away the surfaces it overlaps as the scene renders: its shape a primitive (Sphere, Cube, Cylinder,
Cone; Cumulus read as a sphere) of its Radius and Height, placed by the item's own transform, or, with Use Surface, a
mesh (which Remove Surface takes out of the render). Where a mesh is cut open its inside shows: the cutter's surface
turned inward, kept only inside that mesh, written here as a mesh of its own for each mesh cut (a cut face) with that
mesh's material.

capture() reads the scene's Render Booleans as Modo has them (host.snapshot); emit() writes, for MoonRay, which meshes
each one cuts and the fields the renderer asks: a mesh cutter's own, and each cut mesh's over the cutter's reach (both
baked by sdf_bake.exe, kept in the cache folder by what they are made of)."""
import hashlib
import math
import struct
import subprocess
from pathlib import Path

PREFIX = 'modo_boolean:'
SHAPES = {'sphere': 0, 'cube': 1, 'cylinder': 2, 'cone': 3, 'cumulus': 0}
MESH_GRID = 4
# The graph a Render Boolean's Surface As Volume is linked through (Modo's volume.surf), measured in Modo
# (tools/probe_cl_render_boolean_surface.py, 2026-12-09): 'volumeSurf', from the boolean to the mesh. The four names
# tried before it found nothing in a real scene.
SURFACE_GRAPHS = ('volumeSurf',)
# The grid's cells along the longest side of what is baked.
CELLS = 160
# What sdf_bake --fillet makes: changed with it, so that fillets kept in the cache from an older one are made again.
FILLET_VERSION = 'fillet-5'


def on():
    from .native import booleans
    return booleans()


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


def world_mesh(mesh):
    """A captured mesh's vertices in world space, and its faces."""
    m = mesh.get('matrix') or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    return [transform(p, m) for p in mesh['vertices']], mesh['faces']


def bounds(points):
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    return lo, hi


def overlap(a, b):
    return all(a[0][i] <= b[1][i] and b[0][i] <= a[1][i] for i in range(3))


def surface_material(scene, cutter):
    """Use Surface with Local Shader: the cut shows the surface mesh's own material, as Modo shades it (its help: "the
    intersecting surface gets its surface shading from the Mesh Item itself"). None otherwise."""
    if not cutter.get('local_shader') or cutter.get('shape') != MESH_GRID or not cutter.get('surface'):
        return None
    mesh = next((m for m in scene.get('meshes') or [] if str(m.get('identity', '')).split('|')[0] == cutter['surface']), None)
    if mesh is None:
        return None
    return mesh.get('material') or next((m for m in mesh.get('face_materials') or [] if m), None)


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
                  'hollow': bool(properties.read(item).get('boolean_hollow'))}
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


def clipped(mesh, materials):
    """Whether Render Booleans cut a mesh: its materials' Enable Surface Clipping (Modo's Clipping section, on by
    default; the topmost of a tag's stacked materials decides, as for rounded edges). True where any material it wears
    allows it (a cutter cuts whole meshes: one wearing both is cut, and the warning says so)."""
    tags = set(mesh.get('face_materials') or []) or {mesh.get('material', '')}
    allowed = []
    for tag in tags:
        material = materials.get(tag) if tag in materials else materials.get('')
        if isinstance(material, dict) and material.get('material_stack'):
            material = material['material_stack'][-1]
        allowed.append(not isinstance(material, dict) or material.get('surface_clipping', True) is not False)
    return any(allowed), (any(allowed) and not all(allowed))


def place(result, warnings):
    """Each cutter's reach, the meshes it overlaps, and a cut face for each (the cutter's surface turned inward, with
    the mesh's material). Remove Surface takes a cutter's own mesh out."""
    meshes = [m for m in result.get('meshes', []) if not m.get('volumetric') and not str(m.get('identity', '')).startswith(PREFIX)]
    by_id = {m.get('identity'): m for m in meshes}
    removed = set()
    for cutter in result.get('render_booleans', []):
        if cutter['shape'] == MESH_GRID:
            own = by_id.get(cutter['surface'])
            if own is None:
                warnings.append('The Render Boolean %s uses a surface that is not rendered: it cuts nothing.' % cutter['name'])
                cutter['cuts'], cutter['faces'] = [], []
                continue
            points, faces = world_mesh(own)
            cutter['surface_mesh'] = (points, faces)
            if cutter.get('remove_surface'):
                removed.add(cutter['surface'])
        else:
            local, faces = primitive(cutter['shape'], cutter['radius'], cutter['height'])
            if cutter['shape'] == 3:
                # Measured from its base (sdf_booleans.h); Modo's cone stands centred.
                local = [(x, y - 0.5 * cutter['height'], z) for x, y, z in local]
            points = [transform(p, cutter['matrix']) for p in local]
        reach = bounds(points)
        cutter['reach'] = reach
        cutter['cuts'], cutter['faces'] = [], []
        for mesh in meshes:
            if mesh.get('identity') == cutter.get('surface'):
                continue
            if mesh.get('instances') or mesh.get('instance_ids'):
                placed = [transform(p, m) for m in mesh.get('instances') or [] for p in mesh['vertices']]
                if placed and overlap(reach, bounds(placed)):
                    warnings.append('The Render Boolean %s does not cut the instances of %s in MoonRay.' % (cutter['name'], mesh.get('name')))
                continue
            world, _ = world_mesh(mesh)
            if not world or not overlap(reach, bounds(world)):
                continue
            # Its materials' Enable Surface Clipping off: left whole (Modo's own say on what a boolean cuts).
            cut, mixed = clipped(mesh, result.get('materials') or {})
            if not cut:
                continue
            if mixed:
                warnings.append('The Render Boolean %s cuts all of %s: some of its materials have Enable Surface Clipping off, '
                                'which MoonRay keeps per mesh, not per polygon.' % (cutter['name'], mesh.get('name')))
            cutter['cuts'].append(mesh['identity'])
            if cutter.get('hollow'):
                continue
            face = PREFIX + cutter['identity'] + ':' + str(mesh['identity'])
            # Its material: the Render Boolean's own (Local Shader), else the mesh's own, or, one given a material by
            # polygon, its first.
            material = cutter.get('face_material') or surface_material(result, cutter) or mesh.get('material') or next(
                (m for m in mesh.get('face_materials') or [] if m), '')
            result['meshes'].append({'name': cutter['name'] + ' cut of ' + str(mesh.get('name')), 'identity': face,
                                     'vertices': points, 'faces': [list(reversed(f)) for f in faces],
                                     'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 'material': material,
                                     'face_materials': [material] * len(faces), 'uvs': [], 'normals': [], 'uv_sets': {},
                                     'smooth': cutter['shape'] != 1, 'subdivision': False, 'subdivision_level': 1, 'object_override': False,
                                     'geometry_settings': {}, 'boolean_face': True})
            cutter['faces'].append((face, mesh['identity']))
    if removed:
        result['meshes'] = [m for m in result['meshes'] if m.get('identity') not in removed]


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


def bake(points, faces, region=None, cells=CELLS):
    """A mesh's signed distance grid (world space), over its bounds or the region given: its file, made once."""
    tris = [t for f in faces for t in ([(f[0], f[i], f[i + 1]) for i in range(1, len(f) - 1)])]
    body = b'MMSH1' + struct.pack('<II', len(points), len(tris)) + b''.join(struct.pack('<3f', *p) for p in points) + \
        b''.join(struct.pack('<3I', *t) for t in tris)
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


def triangles(points, faces):
    """The mesh's triangles as MoonRay cuts its faces (polygons.corners: an n-gon ear-clipped, so a concave one is cut
    along its outline, not fanned across its notch), flat (three points each), and each triangle's face."""
    from .polygons import corners
    flat, face_of = [], []
    for f, face in enumerate(faces):
        if len(face) < 3:
            continue
        places = corners(face, points)
        flat.extend(face[c] for c in places)
        face_of.extend([f] * (len(places) // 3))
    return flat, face_of


def mesh_body(points, faces):
    """A mesh as sdf_bake reads it (.mmsh): its bytes, and their hash."""
    tris, _ = triangles(points, faces)
    flat = [c for p in points for c in p]
    body = b'MMSH1' + struct.pack('<II', len(points), len(tris) // 3) + struct.pack('<%df' % len(flat), *flat) + \
        struct.pack('<%dI' % len(tris), *tris)
    return body, hashlib.sha256(body).hexdigest()


def _run_baker(mode, lines):
    """sdf_bake --batch or --meet over the lines given (tab separated): its printed lines."""
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, dir=str(cache()), encoding='utf-8') as jobs:
        jobs.write(''.join('\t'.join(line) + '\n' for line in lines))
    try:
        done = subprocess.run([str(baker()), mode, jobs.name], check=False, capture_output=True, text=True, timeout=3600,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return done.stdout.splitlines() if done.returncode == 0 else None
    finally:
        try:
            Path(jobs.name).unlink()
        except OSError:
            pass


class Meshes:
    """Meshes written once each for sdf_bake (as .mmsh in the cache folder) and removed when done (with)."""
    def __init__(self):
        self.written = {}

    def path(self, body, key):
        if key not in self.written:
            path = cache() / (key + '.mmsh')
            if not path.is_file():
                path.write_bytes(body)
            self.written[key] = path
        return self.written[key]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for path in self.written.values():
            try:
                path.unlink()
            except OSError:
                pass


def meet_many(meshes, requests):
    """Where pairs of meshes come within a reach of each other: requests are ((body, key), (body, key), reach); for each,
    the box ((lo), (hi)) about the triangles of each within the reach of the other, or None where they never do. Kept in
    the cache folder by what the meshes are; those not known yet in one sdf_bake run (--meet). Raises ValueError if the
    baker cannot tell (a runtime from before 0.6.3.2)."""
    results, missing = [None] * len(requests), []
    for n, ((body_a, key_a), (body_b, key_b), reach) in enumerate(requests):
        known = cache() / ('meet-' + hashlib.sha256(('%s %s %r' % (key_a, key_b, float(reach))).encode()).hexdigest() + '.txt')
        if known.is_file():
            results[n] = known.read_text(encoding='utf-8').strip()
        else:
            missing.append((n, known, [str(meshes.path(body_a, key_a)), str(meshes.path(body_b, key_b)), '%r' % float(reach)]))
    if missing:
        printed = _run_baker('--meet', [line for _, _, line in missing])
        if printed is None or len(printed) != len(missing):
            raise ValueError('This runtime\'s sdf_bake.exe does not find where meshes meet')
        for (n, known, _), line in zip(missing, printed):
            results[n] = line.strip()
            if line.startswith(('meet', 'none')):
                known.write_text(line.strip(), encoding='utf-8')
    boxes = []
    for line in results:
        if line.startswith('meet '):
            v = [float(x) for x in line.split()[1:7]]
            boxes.append((v[:3], v[3:]))
        elif line == 'none':
            boxes.append(None)
        else:
            raise ValueError('sdf_bake could not read the meshes')
    return boxes


def fillet_many(meshes, requests):
    """Geometric fillets where pairs of meshes cross: requests are ((body, key), (body, key), radius[, width a, width b,
    angle a, angle b]: each mesh's own rounded edges, which the fillet follows round their corners); for each, the
    strip (vertices, normals, quads, sides, triangles: booleans/sdf_bake.cpp filletBatch) or None where they do not
    cross. Kept in the cache folder by what the meshes are; those not made yet in one sdf_bake run (--fillet). Raises
    ValueError if the baker cannot make them (a runtime from before 0.6.3.2)."""
    from array import array
    files, missing = [], []
    for (body_a, key_a), (body_b, key_b), radius, *own in requests:
        own = ['%r' % float(v) for v in own]
        target = cache() / ('fillet-' + hashlib.sha256(('%s %s %r %s %s' % (key_a, key_b, float(radius), ' '.join(own), FILLET_VERSION)).encode()).hexdigest() + '.mfil')
        files.append(target)
        if not target.is_file():
            missing.append([str(meshes.path(body_a, key_a)), str(meshes.path(body_b, key_b)), '%r' % float(radius), str(target)] + own)
    if missing:
        printed = _run_baker('--fillet', missing)
        if printed is None or len(printed) != len(missing) or not all(line.startswith('ok') for line in printed):
            raise ValueError('This runtime\'s sdf_bake.exe does not make fillets')
    strips = []
    for target in files:
        data = target.read_bytes()
        if data[:5] != b'MFIL1':
            raise ValueError('Not a fillet file: ' + target.name)
        nv, nq = struct.unpack_from('<II', data, 5)
        if not nq:
            strips.append(None)
            continue
        at = 13
        def take(kind, count, size):
            nonlocal at
            values = array(kind)
            values.frombytes(data[at:at + count * size])
            at += count * size
            return values
        points, normals, quads = take('f', 3 * nv, 4), take('f', 3 * nv, 4), take('I', 4 * nq, 4)
        sides = data[at:at + nq]
        at += nq
        tris = take('I', nq, 4)
        strips.append(([tuple(points[i:i + 3]) for i in range(0, 3 * nv, 3)], [tuple(normals[i:i + 3]) for i in range(0, 3 * nv, 3)],
                       [list(quads[i:i + 4]) for i in range(0, 4 * nq, 4)], list(sides), list(tris)))
    return strips


def bake_many(meshes, requests):
    """Several meshes' signed distance grids at once: requests are ((body, key), region, cells); their files, in the same
    order, each made once. Those not made yet go to one sdf_bake run (--batch), side by side on every processor thread
    within half the free memory, where each was a program of its own one after another (the user's Hyundai, 2026-12-11).
    A file the batch could not make raises ValueError, as bake() does."""
    targets, missing = [], []
    for (body, key), region, cells in requests:
        args = [str(int(cells))] + (['%r' % float(v) for v in list(region[0]) + list(region[1])] if region else [])
        target = cache() / (hashlib.sha256(body + ' '.join(args).encode()).hexdigest() + '.msdf')
        targets.append(target)
        if not (target.is_file() and target.stat().st_size) and target not in [t for t, _ in missing]:
            missing.append((target, [str(meshes.path(body, key)), str(target)] + args))
    if missing:
        _run_baker('--batch', [line for _, line in missing])
    for target in targets:
        if not (target.is_file() and target.stat().st_size):
            raise ValueError('sdf_bake made no ' + target.name)
    return targets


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
            fields.append(bake(points, faces).as_posix())
        lines.append('\t'.join(fields))
        for target in cutter['cuts']:
            for name in names.get(target, []):
                rest.append('\t'.join(['cut', cid, name]))
        lo, hi = cutter['reach']
        pad = [0.05 * (h - l) + 1e-4 for l, h in zip(lo, hi)]
        region = ([l - p for l, p in zip(lo, pad)], [h + p for h, p in zip(hi, pad)])
        for face, target in cutter['faces']:
            mesh = meshes.get(target)
            if mesh is None:
                continue
            points, faces = world_mesh(mesh)
            grid = bake(points, faces, region).as_posix()
            for name in names.get(face, []):
                rest.append('\t'.join(['face', cid, name, grid]))
                # A cut face is cut by its mesh's other cutters too.
                for other, o in enumerate(scene.get('render_booleans', [])):
                    if other != k and target in o.get('cuts', []):
                        rest.append('\t'.join(['cut', 'c%d' % other, name]))
    # Every cutter before what names one (sdf_booleans.h reads the lines in order).
    return '\n'.join(lines + rest) if lines else None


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
