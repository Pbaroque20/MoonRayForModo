# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: every kind of geometry the plugin hands the engines (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'geometry'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/geometry --moonray <runtime> --xpu2 <runtime-xpu2>

One grid (tools/soak/grid.py), each cell a tile (grid.cell(..., ball=False)) with its own item at the cell's centre,
built in the item's own space and placed by its position (a mirrored mesh is scaled about its own centre):
  - frames 1 and 2: toggles, each keyed off on frame 1 and on on frame 2 (displacement distance, smoothing angle, a
    mirror's scale, a fur layer, a blob's radius, a sprite's density, the weight / colour / UDIM / second-UV layers); a
    property that is not a channel by two items in the cell, one rendered on each frame (subdivision: the cage, then
    its subdivision surface; a mesh instance and a replicator appear on frame 2). Kinds that are just present (n-gons,
    curves, hair, VDB, Alembic, a Scene Proxy) are 'renders' cells on frame 1;
  - frame 3: series (displacement distance, smoothing angle, curve width, fur length, blob level, hair count), and
    pairs judged 'against' each other (hard edges against smoothed, a layer on the second UV set against the first);
  - frames 4-6: the kit's Displacement Tessellation (Follow Modo, Uniform, Fixed dicing camera) on a displaced plane
    and a subdivision ball, each frame captured with the mode set: Uniform must differ from Follow Modo, a fixed dicing
    camera that stands where the render camera does must match it;
  - frame 7: subdivision level series, captured with Uniform tessellation (Follow Modo dices a subdivision surface by
    the screen and passes over its level: rdla.py);
  - frames 8 and 9: the Ocean Plane, alone (it reaches the horizon, under every cell): calm, then keyed waves.
Files: a VDB (MOONRAY_SOAK_VDB, else build/converge/ball.vdb, else made by the runtime's modo_vdb_grid --ball), an
Alembic file (MOONRAY_SOAK_ABC, else test-results/alembic/bent.abc from tools/probe_alembic.py), a Scene Proxy's .lxo
(MOONRAY_SOAK_LXO and MOONRAY_SOAK_LXO_ITEM, else a cube linked by the Links panel's own way, links._convert). A file
that is missing is its cell's error, saying what is needed. MOONRAY_SOAK_GROUPS: surfaces,displacement,strands,
particles,maps,files,ocean (all unless named)."""
import math
import os
import pathlib
import random
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
from PySide2 import QtGui  # noqa: E402

ROOT = grid.ROOT
ORANGE = (0.8, 0.35, 0.12)
GROUPS = ('surfaces', 'displacement', 'strands', 'particles', 'maps', 'files', 'ocean')
FOLLOW_MODO, UNIFORM, FIXED = 1, 0, 2       # options.ENUMS['displacement_tessellation']


# -- pictures ------------------------------------------------------------------------------------------------------
def images(out):
    """A checker with a red corner and a blue stripe along u, a height of round bumps, and four UDIM tiles."""
    paths = {}
    checker = QtGui.QImage(256, 256, QtGui.QImage.Format_RGB32)
    height = QtGui.QImage(256, 256, QtGui.QImage.Format_RGB32)
    for y in range(256):
        for x in range(256):
            c = 200 if (x // 32 + y // 32) % 2 else 60
            r, g, b = c, c, c
            if x < 64 and y < 64:
                r, g, b = 220, 40, 40
            if 120 < y < 136:
                r, g, b = 40, 60, 220
            checker.setPixelColor(x, y, QtGui.QColor(r, g, b))
            dx, dy = (x % 64) - 32, (y % 64) - 32
            v = max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy) / 26.0)
            height.setPixelColor(x, y, QtGui.QColor(int(255 * v), int(255 * v), int(255 * v)))
    paths['checker'], paths['height'] = out / 'soak_geo_checker.png', out / 'soak_geo_height.png'
    checker.save(str(paths['checker']))
    height.save(str(paths['height']))
    for number, colour in ((1001, (220, 40, 40)), (1002, (40, 200, 60)), (1011, (40, 60, 220)), (1012, (230, 210, 40))):
        tile = QtGui.QImage(64, 64, QtGui.QImage.Format_RGB32)
        tile.fill(QtGui.QColor(*colour))
        paths[number] = out / ('soak_udim.%d.png' % number)
        tile.save(str(paths[number]))
    return paths


# -- meshes in their own space -------------------------------------------------------------------------------------
def plane(size, n, y=0.0):
    pts = [(-size / 2 + size * i / n, y, -size / 2 + size * j / n) for j in range(n + 1) for i in range(n + 1)]
    faces, uvs = [], []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            faces.append([a, a + n + 1, a + n + 2, a + 1])
            uvs.append([(i / n, j / n), (i / n, (j + 1) / n), ((i + 1) / n, (j + 1) / n), ((i + 1) / n, j / n)])
    return pts, faces, uvs


def box(sx, sy, sz, y0=0.0):
    pts = [(x * sx / 2, y0 + y * sy, z * sz / 2) for y in (0, 1) for z in (-1, 1) for x in (-1, 1)]
    faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return pts, faces, [[(0, 0), (1, 0), (1, 1), (0, 1)] for _ in faces]


def sphere(r, rings, around, cy):
    """Poles and rings, shared points (so smoothing and subdivision see one surface): triangles at the poles."""
    pts = [(0.0, cy + r, 0.0)]
    for a in range(1, rings):
        t = math.pi * a / rings
        for b in range(around):
            f = 2 * math.pi * b / around
            pts.append((r * math.sin(t) * math.cos(f), cy + r * math.cos(t), r * math.sin(t) * math.sin(f)))
    pts.append((0.0, cy - r, 0.0))
    ring = lambda a, b: 1 + (a - 1) * around + b % around
    faces, uvs = [], []
    for b in range(around):
        faces.append([0, ring(1, b), ring(1, b + 1)])
        uvs.append([((b + .5) / around, 1.0), (b / around, 1 - 1 / rings), ((b + 1) / around, 1 - 1 / rings)])
    for a in range(1, rings - 1):
        for b in range(around):
            faces.append([ring(a, b), ring(a + 1, b), ring(a + 1, b + 1), ring(a, b + 1)])
            uvs.append([(b / around, 1 - a / rings), (b / around, 1 - (a + 1) / rings), ((b + 1) / around, 1 - (a + 1) / rings),
                        ((b + 1) / around, 1 - a / rings)])
    last = len(pts) - 1
    for b in range(around):
        faces.append([last, ring(rings - 1, b + 1), ring(rings - 1, b)])
        uvs.append([((b + .5) / around, 0.0), ((b + 1) / around, 1 / rings), (b / around, 1 / rings)])
    return pts, faces, uvs


def prism(outline, height, y0=0.0):
    """An outline (x, z) raised: an n-gon on top and below, quads around."""
    n = len(outline)
    pts = [(x, y0, z) for x, z in outline] + [(x, y0 + height, z) for x, z in outline]
    faces = [list(range(n, 2 * n)), list(range(n))] + [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
    span = max(max(abs(x), abs(z)) for x, z in outline) * 2 or 1.0
    uv = lambda k: (pts[k][0] / span + .5, pts[k][2] / span + .5)
    return pts, faces, [[uv(k) for k in f] for f in faces]


def newell(pts, face):
    n = [0.0, 0.0, 0.0]
    for a, b in zip(face, face[1:] + face[:1]):
        p, q = pts[a], pts[b]
        n[0] += (p[1] - q[1]) * (p[2] + q[2])
        n[1] += (p[2] - q[2]) * (p[0] + q[0])
        n[2] += (p[0] - q[0]) * (p[1] + q[1])
    return n


def make_mesh(g, name, pts, faces, uv_sets=None, inside=None):
    """A mesh of pts and faces, each face turned to face away from inside (a point), its corners' UVs per map
    (uv_sets: {map name: [[uv per corner] per face]})."""
    inside = inside or (0.0, -10.0, 0.0)
    uv_sets = uv_sets or {}
    item = g.scene.addMesh(name)
    with item.geometry as geo:
        maps = {key: geo.vmaps.addMap(lx.symbol.i_VMAP_TEXTUREUV, key) for key in uv_sets}
        verts = [geo.vertices.new(p) for p in pts]
        for k, face in enumerate(faces):
            centre = [sum(pts[i][a] for i in face) / len(face) for a in range(3)]
            n = newell(pts, face)
            flip = sum(n[a] * (centre[a] - inside[a]) for a in range(3)) < 0
            order = list(reversed(range(len(face)))) if flip else list(range(len(face)))
            poly = geo.polygons.new([verts[face[i]] for i in order])
            for key, uvmap in maps.items():
                corners = uv_sets[key][k]
                for i in order:
                    poly.setUV(corners[i], verts[face[i]], uvmap)
    return item


def lines_mesh(g, name, strands):
    """A mesh of LINE polygons, one each strand (a list of points), as tools/probe_cl_hair_native.py makes guides."""
    item = g.scene.addMesh(name)
    with item.geometry as geo:
        polygons = geo.internalMesh.PolygonAccessor()
        for places in strands:
            storage = lx.object.storage('p', len(places))
            storage.set(tuple(geo.vertices.new(p).id for p in places))
            polygons.New(lx.symbol.iPTYP_LINE, storage, len(places), 0)
    return item


def points_mesh(g, name, places):
    item = g.scene.addMesh(name)
    with item.geometry as geo:
        for p in places:
            geo.vertices.new(p)
    return item


def to_subdivision(item):
    lx.eval('select.item {%s} set' % item.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.convert face psubdiv true')
    lx.eval('select.typeFrom item')


# -- cells and their items -----------------------------------------------------------------------------------------
def move(item, position, scale=None):
    """An item moved (and scaled) by Modo's own transform commands, which take any locator-type item: a MoonRay item
    (a VDB) or a mesh instance, which modo.item.Locator refuses ('Locator item is required')."""
    lx.eval('select.item {%s} set' % item.id)
    for axis, v in zip('XYZ', position):
        lx.eval('transform.channel pos.%s %r' % (axis, float(v)))
    for axis, v in zip('XYZ', scale or ()):
        lx.eval('transform.channel scl.%s %r' % (axis, float(v)))


def place(c, item, y=0.0):
    item.position.set((c.centre[0], y, c.centre[1]))


def own_material(g, c, item, tag, colour=ORANGE):
    """The item's polygons given a material group of their own (grid.material_for), coloured."""
    material = g.material_for(item, tag)
    if material is None:
        c.errors.append('no material made for ' + tag)
        return None
    for axis, v in zip('RGB', colour):
        grid.set_channel(material, 'diffCol.' + axis, v, c.errors)
    grid.set_channel(material, 'diffAmt', 0.8, c.errors)
    return material


def thing(g, c, shape, colour=ORANGE, y=0.0, inside=None, maps=('Texture',), material=True):
    """The cell's own mesh at its centre: shape (points, faces, uvs) in the item's own space; (mesh, material)."""
    pts, faces, uvs = shape
    mesh = make_mesh(g, 'soak_%s_obj' % c.name, pts, faces, {m: uvs for m in maps}, inside)
    place(c, mesh, y)
    c.items.append(mesh)
    return mesh, (own_material(g, c, mesh, 'soak_%s_obj' % c.name, colour) if material else None)


def series(g, name, values, frame=3, group='', meta=None):
    """grid.Grid.series with tiles alone (ball=False), each cell's item added by the caller."""
    out = []
    for k, v in enumerate(values):
        c = g.cell('%s_%s' % (name, str(v).replace('.', 'p').replace('-', 'm')), frames=(frame,), check='series', group=group,
                   meta=dict(meta or {}, series=name, value=v, order=k), ball=False)
        out.append((c, v))
    return out


def shown_on(g, item, frames):
    """An item rendered on the frames given alone, over the cell's own (applied after hide_outside_frames)."""
    g.own_frames.append((item, set(frames)))


def apply_own_frames(g):
    for item, frames in g.own_frames:
        for f in sorted(g.frames):
            try:
                # By number (1 on, 2 off): Render takes no keys by name (grid.hide_outside_frames), so the cage, the
                # subdivision surface, the instance and the replicator all showed on both frames.
                item.channel('render').set(1 if f in frames else 2, time=g.seconds(f), key=True)
            except Exception:  # noqa: BLE001
                g.report['errors'].append('render key on %s: %s' % (item.name, traceback.format_exc(limit=1)))


def object_settings(item, **values):
    """The item's MoonRay object overrides (its tag, as the object form writes them)."""
    from moonray_modo import options, properties
    held = options.object_values(properties.read(item))
    held.update(values)
    properties.write(item, options.object_values(held))


def production_object(g, item, values):
    """The item's production settings (geometry file, material), as asset_import.execute writes a VDB's."""
    from moonray_modo import properties
    settings = properties.scene_settings()
    settings.setdefault('production', {}).setdefault('objects', {})[item.id] = dict(values)
    properties.write(g.scene.renderItem, settings)


def add_layer(g, group, kind, effect, clip=None, folder=None, uv='Texture', locator_channels=None, channels=None, errors=None):
    """A layer at the top of a material group: an image (clip), an Image Folder's UDIM set (folder), or a vertex map
    layer (kind vmapTexture, channels {'vmap': name})."""
    errors = errors if errors is not None else []
    lx.eval('item.create %s' % kind)
    layer = g.scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    grid.set_channel(layer, 'effect', effect, errors)
    if clip is not None:
        lx.eval('select.item {%s} set' % layer.id)
        lx.eval('texture.setIMap {%s}' % clip.id)
    if folder is not None:
        # As tools/probe_cl_udim_folder_demo.py links them (an FBX import's way): the layer to the folder by shadeLoc.
        graph = lx.object.ItemGraph(lx.object.Scene(layer._item.Context()).GraphLookup('shadeLoc'))
        graph.AddLink(layer._item, folder._item)
    locator = next((i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator'), None)
    if locator is not None and kind != 'vmapTexture':
        grid.set_channel(locator, 'projType', 'uv', errors)
        grid.set_channel(locator, 'uvMap', uv, errors)
        for k, v in (locator_channels or {}).items():
            grid.set_channel(locator, k, v, errors)
    for k, v in (channels or {}).items():
        grid.set_channel(layer, k, v, errors)
    return layer


def guarded(c, fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        c.errors.append(traceback.format_exc(limit=4))


# -- surfaces: subdivision, n-gons, mirrored, smoothing, instances, replicators ------------------------------------
def surfaces(g):
    c = g.cell('subdivision', frames=(1, 2), check='toggle', group='surfaces', ball=False,
               meta={'how': 'the cage on frame 1, its subdivision surface on frame 2'})

    def subdivision():
        cage, _ = thing(g, c, box(1.2, 1.0, 1.2))
        smooth, _ = thing(g, c, box(1.2, 1.0, 1.2))
        smooth.name = 'soak_subdivision_psub'
        to_subdivision(smooth)
        shown_on(g, cage, (1,))
        shown_on(g, smooth, (2,))
    guarded(c, subdivision)

    for c, v in series(g, 'subdivision_level', [1, 2, 3], frame=7, group='surfaces',
                       meta={'object': 'level', 'tessellation': 'Uniform', 'subtle': True}):
        def level(c=c, v=v):
            mesh, _ = thing(g, c, box(1.2, 1.0, 1.2))
            to_subdivision(mesh)
            object_settings(mesh, override=True, subdivision=True, level=v)
        guarded(c, level)
    g.frame_case(7, 'Subdivision levels (Uniform tessellation)', meta={'displacement_tessellation': UNIFORM})

    c = g.cell('ngons', frames=(1,), check='renders', group='surfaces', ball=False)
    star = [((0.75 if k % 2 == 0 else 0.32) * math.cos(math.pi * k / 5), (0.75 if k % 2 == 0 else 0.32) * math.sin(math.pi * k / 5))
            for k in range(10)]
    guarded(c, lambda: thing(g, c, prism(star, 0.35), inside=(0.0, 0.17, 0.0)))

    c = g.cell('mirrored', frames=(1, 2), check='toggle', group='surfaces', ball=False,
               meta={'channel': 'scl.X', 'values': {1: 1.0, 2: -1.0}})

    def mirrored():
        outline = [(-0.6, -0.6), (0.6, -0.6), (0.6, -0.2), (-0.2, -0.2), (-0.2, 0.6), (-0.6, 0.6)]
        mesh, _ = thing(g, c, prism(outline, 0.4), inside=(-0.3, 0.2, -0.3))
        # The scale transform item's channel (modo's Locator.scale: unverified that it is made where there is none).
        grid.key_channel(g, mesh.scale, 'scl.X', {1: 1.0, 2: -1.0}, c.errors)
    guarded(c, mirrored)

    c = g.cell('smoothing_angle', frames=(1, 2), check='toggle', group='surfaces', ball=False,
               meta={'channel': 'smAngle', 'degrees': {1: 10, 2: 90}})

    def smoothing():
        _, material = thing(g, c, sphere(0.65, 9, 6, 0.65), inside=(0.0, 0.65, 0.0))
        grid.set_channel(material, 'smooth', 1.0, c.errors)
        grid.key_channel(g, material, 'smAngle', {1: math.radians(10), 2: math.radians(90)}, c.errors)
    guarded(c, smoothing)
    # Latitude faces 36 degrees apart, longitude 60: 10 smooths nothing, 45 the latitude edges, 90 all of them. (Bands 20
    # degrees apart, as before, left 30 only 1.2% from 10: too soft a step for the sweep to tell.)
    for c, v in series(g, 'smoothing_angle', [10, 45, 90], group='surfaces', meta={'channel': 'smAngle'}):
        def angle(c=c, v=v):
            _, material = thing(g, c, sphere(0.65, 5, 6, 0.65), inside=(0.0, 0.65, 0.0))
            grid.set_channel(material, 'smooth', 1.0, c.errors)
            grid.set_channel(material, 'smAngle', math.radians(v), c.errors)
        guarded(c, angle)

    c = g.cell('mesh_instance', frames=(1, 2), check='toggle', group='surfaces', ball=False,
               meta={'how': 'the source alone on frame 1, its instance beside it on frame 2'})

    def instance():
        source, _ = thing(g, c, box(0.5, 0.6, 0.5))
        source.position.set((c.centre[0] - 0.45, 0.0, c.centre[1]))
        lx.eval('select.item {%s} set' % source.id)
        lx.eval('item.duplicate instance:true')
        copy = g.scene.selected[-1]
        move(copy, (c.centre[0] + 0.45, 0.0, c.centre[1] + 0.3))
        c.items.append(copy)
        shown_on(g, copy, (2,))
    guarded(c, instance)

    c = g.cell('replicator', frames=(1, 2), check='toggle', group='surfaces', ball=False,
               meta={'how': 'a replicator over a point cloud, rendered on frame 2'})

    def replicator():
        cloud = points_mesh(g, 'soak_replicator_points', [(x * 0.6, 0.0, z * 0.6) for x in (-1, 0, 1) for z in (-1, 0, 1)])
        place(c, cloud)
        prototype, _ = thing(g, c, box(0.3, 0.3, 0.3))
        # Under the tile, out of the camera's sight: only its copies show.
        prototype.position.set((c.centre[0], -3.0, c.centre[1]))
        copies = g.scene.addItem('replicator', name='soak_replicator')
        lx.eval('select.item {%s} set' % copies.id)
        lx.eval('replicator.source {%s}' % prototype.id)
        cloud.itemGraph('particle') >> copies.itemGraph('particle')
        c.items += [cloud, copies]
        shown_on(g, copies, (2,))
    guarded(c, replicator)


# -- displacement --------------------------------------------------------------------------------------------------
def displaced(g, c, shape, distance, clips, keys=None, inside=None, y=0.05):
    mesh, material = thing(g, c, shape, inside=inside, y=y)
    add_layer(g, material.parent, 'imageMap', 'displace', clip=clips['height'], errors=c.errors)
    if keys:
        grid.key_channel(g, material, 'displace', keys, c.errors)
    else:
        grid.set_channel(material, 'displace', distance, c.errors)
    return mesh, material


def displacement(g, clips):
    c = g.cell('displacement', frames=(1, 2), check='toggle', group='displacement', ball=False,
               meta={'channel': 'displace', 'values': {1: 0.0, 2: 0.15}})
    guarded(c, lambda: displaced(g, c, plane(1.9, 8), 0, clips, keys={1: 0.0, 2: 0.15}))
    for c, v in series(g, 'displacement_distance', [0.05, 0.15, 0.3], group='displacement', meta={'channel': 'displace'}):
        guarded(c, lambda c=c, v=v: displaced(g, c, plane(1.9, 8), v, clips))

    c = g.cell('hard_edges_displaced', frames=(1, 2), check='toggle', group='displacement', ball=False,
               meta={'channel': 'displace', 'values': {1: 0.0, 2: 0.04}, 'smoothing': 'Modo default (hard box edges)'})
    guarded(c, lambda: displaced(g, c, box(1.2, 0.8, 1.2), 0, clips, keys={1: 0.0, 2: 0.04}, inside=(0, 0.4, 0), y=0.0))
    hard = g.cell('hard_edges_box', frames=(3,), check='renders', group='displacement', ball=False)
    soft = g.cell('hard_edges_smoothed', frames=(3,), check='against', group='displacement', ball=False,
                  meta={'against': 'hard_edges_box', 'smoothing': 180})
    guarded(hard, lambda: displaced(g, hard, box(1.2, 0.8, 1.2), 0.04, clips, inside=(0, 0.4, 0), y=0.0))

    def smoothed():
        _, material = displaced(g, soft, box(1.2, 0.8, 1.2), 0.04, clips, inside=(0, 0.4, 0), y=0.0)
        grid.set_channel(material, 'smooth', 1.0, soft.errors)
        grid.set_channel(material, 'smAngle', math.radians(180), soft.errors)
    guarded(soft, smoothed)

    # The kit's Displacement Tessellation: frames 4 (Follow Modo), 5 (Uniform), 6 (Fixed dicing camera).
    for name, build in (('tessellation_displaced', lambda c: displaced(g, c, plane(1.9, 4), 0.2, clips)),
                        ('tessellation_subdivision', lambda c: to_subdivision(thing(g, c, box(1.2, 1.0, 1.2))[0]))):
        c = g.cell(name, frames=(4, 5, 6), check='renders', group='tessellation', ball=False)
        guarded(c, lambda c=c, build=build: build(c))
    g.frame_case(4, 'Displacement Tessellation: Follow Modo', meta={'displacement_tessellation': FOLLOW_MODO})
    g.frame_case(5, 'Displacement Tessellation: Uniform', against=4, judge='differs', meta={'displacement_tessellation': UNIFORM})
    g.frame_case(6, 'Displacement Tessellation: Fixed dicing camera (the render camera, still)', against=4, judge='same',
                 meta={'displacement_tessellation': FIXED})


# -- strands: curves, hair, fur ------------------------------------------------------------------------------------
def wavy_lines(count=5, points=10):
    return [[(-0.8 + 1.6 * k / (points - 1), 0.15 + 0.1 * math.sin(k * 1.3 + s), -0.7 + 1.4 * s / (count - 1) + 0.12 * math.sin(k + s))
             for k in range(points)] for s in range(count)]


def curves(g, c, width):
    mesh = lines_mesh(g, 'soak_%s_obj' % c.name, wavy_lines())
    place(c, mesh)
    c.items.append(mesh)
    # Rendered as Modo's own Curves settings have them (Render Curves, Curve Radius: half the width, in metres).
    grid.set_channel(mesh, 'curves', True, c.errors)
    grid.set_channel(mesh, 'radius', width / 2000.0, c.errors)
    return mesh


def hair(g, c, count):
    scalp, _ = thing(g, c, sphere(0.5, 12, 24, 0.5), inside=(0.0, 0.5, 0.0))
    rng = random.Random(5)
    guides = []
    for _ in range(40):
        a, b = rng.uniform(.05, 1.4), rng.uniform(0, 2 * math.pi)
        n = (math.sin(a) * math.cos(b), math.cos(a), math.sin(a) * math.sin(b))
        guides.append([(n[0] * (0.5 + .3 * j / 6), 0.5 + n[1] * (0.5 + .3 * j / 6) - .08 * (j / 6) ** 2, n[2] * (0.5 + .3 * j / 6))
                       for j in range(7)])
    lines = lines_mesh(g, 'soak_%s_guides' % c.name, guides)
    place(c, lines)
    c.items.append(lines)
    object_settings(lines, override=True, curve_root_width=1.0, curve_tip_width=0.3, hair=True, hair_scalp=scalp.id,
                    hair_count=count)


def fur(g, c, length, keyed=False):
    patch, material = thing(g, c, plane(1.6, 10), y=0.02)
    mask = material.parent
    before = {i.id for i in g.scene.iterItems()}
    lx.eval('select.item {%s} set' % mask.id)
    lx.eval('shader.create furMaterial')
    layer = next(i for i in g.scene.iterItems() if i.id not in before and i.type == 'furMaterial')
    for key, value in (('dist', .012), ('length', length), ('width', .5), ('flex', 0.0), ('growthJitter', 0.0), ('sclJitter', 0.0),
                       ('nrmJitter', 0.0), ('strays', 0.0)):
        grid.set_channel(layer, key, value, c.errors)
    if keyed:
        grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
    return layer


def strands(g):
    c = g.cell('curves', frames=(1,), check='renders', group='strands', ball=False, meta={'width_mm': 20})
    guarded(c, lambda: curves(g, c, 20.0))
    # A pixel is about 15 mm across at the grid's 160 pixels a cell.
    for c, v in series(g, 'curve_width', [10.0, 30.0, 60.0], group='strands', meta={'channel': 'radius'}):
        guarded(c, lambda c=c, v=v: curves(g, c, v))
    c = g.cell('hair', frames=(1,), check='renders', group='strands', ball=False)
    guarded(c, lambda: hair(g, c, 60))
    for c, v in series(g, 'hair_count', [10, 60, 240], group='strands', meta={'object': 'hair_count'}):
        guarded(c, lambda c=c, v=v: hair(g, c, v))
    c = g.cell('fur', frames=(1, 2), check='toggle', group='strands', ball=False, meta={'channel': 'enable'})
    guarded(c, lambda: fur(g, c, 0.15, keyed=True))
    for c, v in series(g, 'fur_length', [0.05, 0.15, 0.35], group='strands', meta={'channel': 'length'}):
        guarded(c, lambda c=c, v=v: fur(g, c, v))


# -- particles: Blob and Sprite ------------------------------------------------------------------------------------
def particle_item(g, c, kind, channels, keys=None):
    rng = random.Random(3)
    cloud = points_mesh(g, 'soak_%s_points' % c.name, [(rng.uniform(-.55, .55), rng.uniform(.25, .6), rng.uniform(-.55, .55))
                                                       for _ in range(12)])
    place(c, cloud)
    item = g.scene.addItem(kind, name='soak_%s_%s' % (c.name, kind))
    lx.eval('select.item {%s} set' % item.id)
    lx.eval('volume.particle {%s}' % cloud.id)
    for key, value in channels.items():
        grid.set_channel(item, key, value, c.errors)
    for key, by_frame in (keys or {}).items():
        grid.key_channel(g, item, key, by_frame, c.errors)
    c.items += [cloud, item]
    return item


def particles(g):
    c = g.cell('blob', frames=(1, 2), check='toggle', group='particles', ball=False, meta={'channel': 'radius', 'values': {1: 0.12, 2: 0.25}})
    guarded(c, lambda: particle_item(g, c, 'blob', {'material': g.paint, 'level': 0.5, 'texAmplitude': 0.0},
                                     {'radius': {1: 0.12, 2: 0.25}}))
    for c, v in series(g, 'blob_level', [0.2, 0.5, 0.8], group='particles', meta={'channel': 'level'}):
        guarded(c, lambda c=c, v=v: particle_item(g, c, 'blob', {'material': g.paint, 'radius': 0.2, 'level': v, 'texAmplitude': 0.0}))
    c = g.cell('sprite', frames=(1, 2), check='toggle', group='particles', ball=False, meta={'channel': 'density', 'values': {1: 0.0, 2: 1.0}})
    guarded(c, lambda: particle_item(g, c, 'sprite', {'radius': 0.3, 'falloff': 0.5, 'texAmplitude': 0.0}, {'density': {1: 0.0, 2: 1.0}}))


# -- maps: weight maps, vertex colours, UDIMs, UV sets ------------------------------------------------------------
def maps(g, clips, folder):
    c = g.cell('weight_map', frames=(1, 2), check='toggle', group='maps', ball=False, meta={'layer': 'vmapTexture', 'channel': 'enable'})

    def weight():
        mesh, material = thing(g, c, plane(1.9, 8), y=0.02)
        with mesh.geometry as geo:
            weights = geo.vmaps.addWeightMap('soak_weight')
            for vertex in geo.vertices:
                weights[vertex.index] = 1.0 if vertex.position[0] > 0 else 0.0
        layer = add_layer(g, material.parent, 'vmapTexture', 'diffColor', channels={'vmap': 'soak_weight'}, errors=c.errors)
        grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
    guarded(c, weight)

    c = g.cell('vertex_colours', frames=(1, 2), check='toggle', group='maps', ball=False, meta={'layer': 'vmapTexture', 'channel': 'enable'})

    def colours():
        mesh, material = thing(g, c, plane(1.9, 8), y=0.02)
        with mesh.geometry as geo:
            # An RGB map's values set as three numbers a point (unverified: modo.meshgeometry's map for i_VMAP_RGB).
            rgb = geo.vmaps.addMap(lx.symbol.i_VMAP_RGB, 'soak_rgb')
            for vertex in geo.vertices:
                x, _, z = vertex.position
                rgb[vertex.index] = (x / 1.9 + .5, 0.2, z / 1.9 + .5)
        layer = add_layer(g, material.parent, 'vmapTexture', 'diffColor', channels={'vmap': 'soak_rgb'}, errors=c.errors)
        grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
    guarded(c, colours)

    c = g.cell('udim', frames=(1, 2), check='toggle', group='maps', ball=False, meta={'tiles': [1001, 1002, 1011, 1012]})

    def udim():
        pts, faces, _ = plane(1.9, 2, 0.0)
        uvs = [[(i + a, j + b) for a, b in ((0, 0), (0, 1), (1, 1), (1, 0))] for j in range(2) for i in range(2)]
        mesh, material = thing(g, c, (pts, faces, uvs), y=0.02)
        if folder is None:
            raise RuntimeError('no Image Folder of UDIM tiles was made')
        layer = add_layer(g, material.parent, 'imageMap', 'diffColor', folder=folder,
                          locator_channels={'useUDIM': 1, 'tileU': 'reset', 'tileV': 'reset'}, errors=c.errors)
        grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
    guarded(c, udim)

    def two_sets(c, uv, keyed):
        pts, faces, uvs = plane(1.9, 4, 0.0)
        second = [[(v * 3, u * 3) for u, v in corners] for corners in uvs]
        mesh = make_mesh(g, 'soak_%s_obj' % c.name, pts, faces, {'Texture': uvs, 'Second': second})
        place(c, mesh, 0.02)
        c.items.append(mesh)
        material = own_material(g, c, mesh, 'soak_%s_obj' % c.name)
        layer = add_layer(g, material.parent, 'imageMap', 'diffColor', clip=clips['checker'], uv=uv, errors=c.errors)
        if keyed:
            grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)

    c = g.cell('uv_second_set', frames=(1, 2), check='toggle', group='maps', ball=False, meta={'uv_map': 'Second'})
    guarded(c, lambda: two_sets(c, 'Second', True))
    first = g.cell('uv_first_set', frames=(3,), check='renders', group='maps', ball=False, meta={'uv_map': 'Texture'})
    guarded(first, lambda: two_sets(first, 'Texture', False))
    second = g.cell('uv_second_vs_first', frames=(3,), check='against', group='maps', ball=False,
                    meta={'uv_map': 'Second', 'against': 'uv_first_set'})
    guarded(second, lambda: two_sets(second, 'Second', False))


# -- files: VDB, Alembic, Scene Proxy ------------------------------------------------------------------------------
def vdb_file(g):
    named = os.environ.get('MOONRAY_SOAK_VDB')
    if named:
        if not pathlib.Path(named).is_file():
            raise FileNotFoundError('MOONRAY_SOAK_VDB names %s, which is not there' % named)
        return pathlib.Path(named)
    for path in (ROOT / 'build/converge/ball.vdb', g.out / 'ball.vdb'):
        if path.is_file():
            return path
    # The runtime's own grid tool makes the test ball (tools/compare_moonlightipr.py vdb_ball).
    import subprocess
    from moonray_modo import native
    runtime = pathlib.Path(native.default_runtime())
    tool = runtime / 'modo_vdb_grid.exe'
    if not tool.is_file():
        raise FileNotFoundError('needs a .vdb: set MOONRAY_SOAK_VDB, or a runtime with modo_vdb_grid.exe (it makes ball.vdb)')
    subprocess.run([str(tool), '--ball', str(g.out / 'ball.vdb')], env=native.environment(runtime), check=True,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=120)
    return g.out / 'ball.vdb'


def files(g):
    from moonray_modo import entities
    c = g.cell('vdb_volume', frames=(1,), check='renders', group='files', ball=False, meta={'file': 'ball.vdb (1.2 m fog ball)'})

    def vdb():
        path = vdb_file(g)
        c.meta['file'] = str(path)
        item = g.scene.addItem(entities.item_type('VdbGeometry'), name='soak_vdb')
        g.scene.select(item)
        lx.eval('moonray.entity.loadVdb {%s}' % path)
        move(item, (c.centre[0], 0.85, c.centre[1]), (0.7, 0.7, 0.7))
        c.items.append(item)
    guarded(c, vdb)

    # A file of one's own (MOONRAY_SOAK_ABC: a fluid such as Mesher.abc, whose samples begin seconds in) is shown on a
    # frame of its own inside its samples (MOONRAY_SOAK_ABC_SECONDS, 5 s unless set), fitted to the cell from its size
    # there; the small bent.abc probe_alembic.py makes stands in XY at frame 1.
    abc_named = os.environ.get('MOONRAY_SOAK_ABC')
    abc_path = pathlib.Path(abc_named or ROOT / 'test-results/alembic/bent.abc')
    abc_seconds = float(os.environ.get('MOONRAY_SOAK_ABC_SECONDS') or (5.0 if abc_named else 0.0))
    abc_frame = max(1, int(round(abc_seconds * float(g.scene.fps)))) if abc_named else 1
    c = g.cell('alembic_mesh', frames=(abc_frame,), check='renders', group='files', ball=False)

    def alembic():
        c.meta['file'] = str(abc_path)
        if not abc_path.is_file():
            raise FileNotFoundError('needs an Alembic file: set MOONRAY_SOAK_ABC, or run tools/probe_alembic.py, which makes %s' % abc_path)
        owner = g.scene.addItem('locator', name='soak_alembic')
        if not abc_named:
            place(c, owner, 0.1)
            owner.rotation.set((-90.0, 0.0, 0.0), degrees=True)   # bent.abc stands in XY: laid flat to be seen from above
            owner.scale.set((1.6, 1.6, 1.6))
        else:
            import modo
            from moonray_modo import extra_geometry
            lows, highs = [math.inf] * 3, [-math.inf] * 3
            for held in extra_geometry.alembic_meshes_cached(abc_path, abc_seconds, os.environ.get('MOONRAY_MODO_RUNTIME') or None):
                m = held['matrix']
                for v in held['vertices']:
                    p = [v[0] * m[0 + k] + v[1] * m[4 + k] + v[2] * m[8 + k] + m[12 + k] for k in range(3)]
                    lows = [min(a, b) for a, b in zip(lows, p)]
                    highs = [max(a, b) for a, b in zip(highs, p)]
            if not all(math.isfinite(v) for v in lows + highs):
                raise ValueError('no mesh in %s at %.2f s' % (abc_path, abc_seconds))
            across = max(highs[0] - lows[0], highs[2] - lows[2], 1e-6)
            scale = 1.8 / across                  # the cell's tile is 2.4 across: a margin around it
            c.meta.update(seconds=abc_seconds, size=[h - l for h, l in zip(highs, lows)], scale=scale)
            owner = modo.item.Locator(owner)
            owner.scale.set((scale, scale, scale))
            owner.position.set((c.centre[0] - scale * (lows[0] + highs[0]) / 2, -scale * lows[1] + 0.01,
                                c.centre[1] - scale * (lows[2] + highs[2]) / 2))
        production_object(g, owner, {'geometry_file': str(abc_path), 'material': g.paint})
        c.items.append(owner)
    guarded(c, alembic)

    c = g.cell('scene_proxy', frames=(1,), check='renders', group='files', ball=False)

    def proxy():
        named, name = os.environ.get('MOONRAY_SOAK_LXO'), os.environ.get('MOONRAY_SOAK_LXO_ITEM')
        if named:
            if not pathlib.Path(named).is_file() or not name:
                raise FileNotFoundError('MOONRAY_SOAK_LXO must name an .lxo and MOONRAY_SOAK_LXO_ITEM the mesh in it')
            lx.eval('item.create proxy')
            made = [i for i in g.scene.iterItems() if i.type == 'proxy'][-1]
            lx.eval('!proxy.sceneFile item:{%s} filename:{%s}' % (made.id, named))
            lx.eval('!proxy.renderItem item:{%s} name:{%s}' % (made.id, name))
            place(c, made)
        else:
            # A cube linked as the Links panel links one: written to an .lxo, a proxy put in its place.
            from moonray_modo import links
            mesh, _ = thing(g, c, box(1.0, 0.8, 1.0))
            c.items.remove(mesh)
            path = g.out / 'soak_proxy_cube.lxo'
            if path.is_file():
                path.unlink()
            made = links._convert(mesh, path)
            if made is None:
                raise RuntimeError('proxy.convert made no Scene Proxy of the cube')
        c.items.append(made)
    guarded(c, proxy)


# -- the Ocean Plane -----------------------------------------------------------------------------------------------
def ocean(g):
    from moonray_modo import entities
    c = g.cell('ocean_plane', frames=(8, 9), check='renders', group='ocean', ball=False, floor=False,
               meta={'channel': entities.CHANNEL_PREFIX + 'wave_height', 'values': {8: 0.0, 9: 1.5}})

    def sea():
        kind = entities.item_type('OceanPlaneGeometry')
        before = {i.id for i in g.scene.iterItems()}
        lx.eval('moonray.entity.add OceanPlaneGeometry')
        item = next(i for i in g.scene.iterItems() if i.id not in before and i.type == kind)
        c.items.append(item)
        grid.key_channel(g, item, entities.CHANNEL_PREFIX + 'wave_height', {8: 0.0, 9: 1.5}, c.errors)
    guarded(c, sea)
    g.frame_case(8, 'Ocean Plane, calm')
    g.frame_case(9, 'Ocean Plane, waves', against=8, judge='differs')


# -- the run -------------------------------------------------------------------------------------------------------
def paint(g):
    """A material tag for what names one (a Blob's Material, an Alembic file's), on a mesh never rendered."""
    holder = make_mesh(g, 'soak_paint_holder', [(0, -50, 0), (0.1, -50, 0), (0, -50, 0.1)], [[0, 2, 1]])
    material = g.material_for(holder, 'soak_paint')
    if material is not None:
        for axis, v in zip('RGB', ORANGE):
            grid.set_channel(material, 'diffCol.' + axis, v, g.report['errors'])
    holder.channel('render').set('off')
    return 'soak_paint'


def build(g, groups):
    pictures = images(g.out)
    clips = {}
    for key in ('checker', 'height'):
        lx.eval('clip.addStill {%s}' % pictures[key])
        clips[key] = g.scene.items('videoStill')[-1]
    folder = None
    if 'maps' in groups:
        try:
            folder = g.scene.addItem('imageFolder', name='soak_udim')
            for number in (1001, 1002, 1011, 1012):
                lx.eval('clip.addStill {%s}' % pictures[number])
                clip = g.scene.items('videoStill')[-1]
                clip.channel('udim').set(number)
                clip.setParent(folder)
        except Exception:  # noqa: BLE001
            g.report['errors'].append('UDIM folder: ' + traceback.format_exc(limit=3))
            folder = None
    g.paint = paint(g)
    for name, fn in (('surfaces', lambda: surfaces(g)), ('displacement', lambda: displacement(g, clips)),
                     ('strands', lambda: strands(g)), ('particles', lambda: particles(g)),
                     ('maps', lambda: maps(g, clips, folder)), ('files', lambda: files(g)), ('ocean', lambda: ocean(g))):
        if name in groups:
            try:
                fn()
            except Exception:  # noqa: BLE001
                g.report['errors'].append('%s: %s' % (name, traceback.format_exc(limit=4)))


def tessellation(mode):
    lx.eval('moonray.render.displacement_tessellation %d' % mode)


def capture(g):
    """Every frame, each under its Displacement Tessellation (frames 5-7 their own), the setting put back after."""
    g.hide_outside_frames()
    g.frame_camera()
    apply_own_frames(g)
    try:
        held = int(lx.eval('moonray.render.displacement_tessellation ?'))
    except Exception:  # noqa: BLE001
        held = FOLLOW_MODO
    by_mode = {}
    for f in sorted(g.frames):
        mode = (g.frames[f].get('meta') or {}).get('displacement_tessellation', FOLLOW_MODO)
        by_mode.setdefault(mode, []).append(f)
    try:
        for mode, frames in sorted(by_mode.items(), key=lambda kv: kv[0] != FOLLOW_MODO):
            try:
                tessellation(mode)
            except Exception:  # noqa: BLE001
                g.report['errors'].append('Displacement Tessellation %d: %s' % (mode, traceback.format_exc(limit=2)))
                continue
            g.capture('form', frames=frames)
    finally:
        try:
            tessellation(held)
        except Exception:  # noqa: BLE001
            g.report['errors'].append('Displacement Tessellation put back: ' + traceback.format_exc(limit=2))


g = grid.Grid('geometry', columns=10)
g.own_frames = []
g.paint = ''
try:
    groups = (os.environ.get('MOONRAY_SOAK_GROUPS') or ','.join(GROUPS)).split(',')
    build(g, groups)
    capture(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
