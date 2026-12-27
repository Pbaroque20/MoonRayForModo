# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: the MoonRay Source Overrides (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'source_overrides'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/source_overrides --moonray <runtime> --xpu2 <runtime-xpu2>

Each override is a MOONRAY_MODO_* variable the patched MoonRay (and XPU2, MoonLightIPR) reads as it starts, a kit
preference the plugin reads as it writes the scene (native.py, preferences.cfg's MoonRay Source Overrides), or both. One
grid (tools/soak/grid.py), each cell a subject that shows one override:
  - frame 1: every override off: the frame's meta env all 0 for the render, and the kit's preferences off while the frame
    is captured (the kit-side half: n-gon cuts, presence shadows, catchers, the Bump node, 8-bit textures...);
  - frame 2: every override on (env all 1, preferences on): each subject cell a 'toggle' between the two;
  - control cells (check 'same'): subjects no override touches, and the 8-bit texture, which must not change: they show
    whether the all-at-once switch moved the whole picture (which would make every toggle pass for nothing);
  - frame 3: dense glitter with the overrides on (Dense glitter in Vector and XPU, flake caches): it must render. Never
    rendered with flake caches off: MoonRay then ends with a stack overflow, which is what the override fixes.
MOONRAY_MODO_AUTO_XPU is held at 1 in both frames: off, the judge's MoonRay ('auto' mode) would render frame 1 in vector
and frame 2 in XPU, a change to every cell. Overrides a cell's beauty cannot show are listed in NOT_BY_PICTURE (written
to report.json) with how each is to be checked; alpha-only cells are captured with check 'alpha_toggle' for a judge that
crops the alpha (the judge reads R,G,B only so far).

Names checked against the kit (2026-11-29): Modo channels tranAmt, tranRough, refIndex, specAmt, specCol, rough,
diffAmt, diffCol, radiance (Luminous Intensity, host.py), lumiCol, displace (Displacement Distance), metallic; commands
moonray.material.applyGraph, moonray.render.max_depth / max_mirror_depth (scene_settings FIELDS), moonray.object.
shadow_catcher; preferences.Preferences().set and its KEYS. UNVERIFIED (marked where used): the TD SDK's normal map
values (vmap[index] = normal), the image layer's 'alpha' channel value 'use', an imageMap with effect 'displace'."""
import math
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
from PySide2 import QtGui  # noqa: E402

# Every MoonRay Source Override variable (native.environment and the switches native.py reads with _switch). MoonRay reads
# the first group; the rest the kit reads (outside Modo, from these variables: the judge's MoonLightIPR packing).
RENDER_VARIABLES = ['LINUX_XPU_COMPLETED_ONLY', 'TOON_TERMINATOR', 'TOON_ALBEDO', 'DENOISE_CLEAN_GUIDES', 'CRYPTO_VOLUMES', 'FOG_ALPHA', 'CRYPTO_ONCE',
                    'CAMERA_LIGHT_LPE', 'MIRRORED_MESHES', 'SCALAR_EMISSION', 'SHADOW_CATCHER', 'GLASS_ALPHA', 'FLAKE_CACHES',
                    'MIRROR_OUTSIDE_TOTAL', 'THIN_GLASS_SHADOWS', 'OPEN_MESH_REFRACTION', 'TILT_SHIFT', 'DISPLACED_HARD_EDGES', 'DSO_SEARCH',
                    'USD_SPECULAR', 'OPAQUE_ALPHA', 'TRANSMISSION_ROUGHNESS', 'SRGB_CURVE', 'SETTLED_FILTERS', 'LENS_LIGHTS']
KIT_VARIABLES = ['LOW_LATENCY', 'LIGHT_MOTION', 'EIGHT_BIT_TEXTURES', 'NGON_EARS', 'BUMP_NODE',
                 'ENVIRONMENT_PROJECTIONS', 'OCEAN', 'OCEAN_SPLIT', 'VDB_BLACKBODY', 'VDB_SEQUENCES', 'ALEMBIC_IMPORT',
                 'BINARY_GEOMETRY', 'DRAIN', 'SURFACE_PROJECTIONS']
HELD = {'MOONRAY_MODO_AUTO_XPU': '1', 'MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS': '0'}


def env(value):
    out = {'MOONRAY_MODO_' + k: value for k in RENDER_VARIABLES + KIT_VARIABLES}
    out.update(HELD)
    return out


# The kit's preference keys of the MoonRay Source Overrides sheet (preferences.KEYS), off for frame 1's capture. auto_xpu
# is held on, as its variable is.
PREFERENCES = ['low_latency', 'binary_geometry', 'drain_tiles', 'toon_terminator', 'toon_albedo', 'denoise_clean_guides',
               'usd_specular', 'opaque_alpha', 'transmission_roughness', 'ngon_ears', 'bump_node', 'environment_projections',
               'ocean', 'surface_projections', 'backplate', 'glass_alpha', 'flake_caches', 'mirror_outside_total', 'thin_glass_shadows', 'open_sheet_refraction', 'ocean_split',
               'light_motion', 'crypto_volumes', 'fog_alpha', 'camera_light_lpe', 'mirrored_meshes',
               'vdb_blackbody', 'vdb_sequences', 'alembic_import', 'scalar_emission', 'tilt_shift', 'displaced_hard_edges',
               'eight_bit_textures', 'srgb_curve', 'filter_inputs', 'toon_close_gaps', 'toon_smooth_lines', 'toon_ink_color',
               'toon_lines_apart', 'crypto_once', 'settled_filters', 'dso_search', 'lens_lights']

# Overrides no cell's beauty can judge, and how each is to be checked instead.
NOT_BY_PICTURE = {
    'MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS': 'tools/check_xpu_progressive.py --linux-limited checks live previews',
    'MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY': 'tools/benchmark_xpu_previews.py compares Linux XPU image cadence and render time',
    'MOONRAY_MODO_LOW_LATENCY': 'speed/latency: render beside a stand-in for Modo work; MoonRay below normal priority, threads = cores - 1',
    'MOONRAY_MODO_BINARY_GEOMETRY': 'load time: a heavy scene as .rdla+.rdlb against text, picture "same", load time faster',
    'MOONRAY_MODO_DRAIN': 'stop a render by hand mid-frame: no dark or coarse tiles in the kept picture',
    'MOONRAY_MODO_FLAKE_CACHES': 'stability: frame 3 (dense glitter, Vector/XPU) must render; off it overflows the stack',
    'MOONRAY_MODO_DSO_SEARCH': 'start MoonRay with a file entry in PATH: on starts, off stops with "cannot open directory"',
    'MOONRAY_MODO_AUTO_XPU': "-info log: 'auto' starts in XPU on, vector off (held 1 here)",
    'MOONRAY_MODO_TOON_TERMINATOR': 'a coarse smooth ball in DwaToonMaterial lit from the side the camera sees its terminator '
        'on: the lit band smooth on, stepped per face off (the grid has one key light, which leaves every terminator out of view)',  # noqa: E501
    'MOONRAY_MODO_TOON_ALBEDO': 'albedo AOV of a toon material: no values far above 1 on',
    'MOONRAY_MODO_DENOISE_CLEAN_GUIDES': 'denoise.exe run on a textured noisy render: less residual noise on',
    'MOONRAY_MODO_CRYPTO_VOLUMES': 'Cryptomatte AOV: fog has its own matte on',
    'MOONRAY_MODO_CRYPTO_ONCE': 'Cryptomatte AOV in vector/XPU: coverage per pixel sums to 1 on',
    'MOONRAY_MODO_SETTLED_FILTERS': 'a preview of a display filter in vector/XPU while it renders: no dark tiles on, and with XPU '
        'each film is the one of the beauty shown with it (the finished picture is the same either way)',
    'MOONRAY_MODO_LENS_LIGHTS': 'camera-wide: tools/check_lens_lights.py, a visible area light through depth of field, an orthographic '
        'and a stereo camera and past half see-through cards: vector and XPU as scalar on, elsewhere or too dark off',
    'MOONRAY_MODO_CAMERA_LIGHT_LPE': 'Environment background LPE output not black in vector/XPU on',
    'MOONRAY_MODO_GLASS_ALPHA (MoonLightIPR)': 'the judge reads no MoonLightIPR alpha: its glass alpha by the alpha output of the session',
    'MOONRAY_MODO_FOG_ALPHA': 'alpha: fog in front of a presence 0.4 pane against the sky, 0.76 on, 0.40 off',
    'MOONRAY_MODO_SCALAR_EMISSION': 'needs a VDB with a float temperature grid (none in the repo): glows on, dark off',
    'MOONRAY_MODO_TILT_SHIFT': 'camera-wide: a frame of its own with a TiltShiftCamera (lens_tilt) over a slanted plane',
    'MOONRAY_MODO_LIGHT_MOTION': 'a moving light with motion blur: whole-picture frame of its own',
    'MOONRAY_MODO_ENVIRONMENT_PROJECTIONS': 'environment-wide: a planar environment image on its own frames (frame_case differs)',
    'MOONRAY_MODO_OCEAN/OCEAN_SPLIT': 'an Ocean node graph on a plane: flat off; small waves as normal map on (ocean suite)',
    'MOONRAY_MODO_VDB_BLACKBODY/VDB_SEQUENCES/ALEMBIC_IMPORT': 'need VDB / Alembic assets: colour, per-frame file, velocity blur',
    'toon display filter switches (lines apart, close gaps, ink colour, smooth lines, filter inputs)': 'a ToonDisplayFilter filters '
        'the whole picture: frames of their own, frame_case differs',
}


def images(out):
    """A checker and a height of round bumps, both with an alpha channel (wholly opaque), so that the Opaque alpha override
    leaves them alone; and a red image with no alpha channel at all, the Opaque alpha subject."""
    paths = {}
    checker = QtGui.QImage(256, 256, QtGui.QImage.Format_ARGB32)
    height = QtGui.QImage(256, 256, QtGui.QImage.Format_ARGB32)
    red = QtGui.QImage(64, 64, QtGui.QImage.Format_RGB32)
    for y in range(256):
        for x in range(256):
            c = 200 if (x // 32 + y // 32) % 2 else 60
            checker.setPixelColor(x, y, QtGui.QColor(c, c, c, 255))
            dx, dy = (x % 64) - 32, (y % 64) - 32
            v = max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy) / 26.0)
            height.setPixelColor(x, y, QtGui.QColor(int(255 * v), int(255 * v), int(255 * v), 255))
    red.fill(QtGui.QColor(220, 30, 30))
    for key, image in (('checker', checker), ('height', height), ('red_no_alpha', red)):
        paths[key] = out / ('soak_override_%s.png' % key)
        image.save(str(paths[key]))
    return paths


# -- geometry ---------------------------------------------------------------------------------------------------------
def welded_mesh(g, name, polygons, normals=None):
    """A mesh of polygons (lists of (position, uv)), corners at the same place sharing one point (so that a smoothing
    angle smooths across faces; grid.mesh makes each quad's points its own), a UV map named Texture, and, with normals
    (a function of the position), a vertex normal map of its own."""
    item = g.scene.addMesh(name)
    with item.geometry as geo:
        uvmap = geo.vmaps.addMap(lx.symbol.i_VMAP_TEXTUREUV, 'Texture')
        points = {}
        for polygon in polygons:
            verts = []
            for p, _ in polygon:
                key = tuple(round(c, 6) for c in p)
                if key not in points:
                    points[key] = geo.vertices.new(p)
                verts.append(points[key])
            poly = geo.polygons.new(verts)
            for v, (_, uv) in zip(verts, polygon):
                poly.setUV(uv, v, uvmap)
        if normals:
            # UNVERIFIED: the TD SDK's normal map written point by point.
            nmap = geo.vmaps.addMap(lx.symbol.i_VMAP_NORMAL, 'Vertex Normal')
            for key, v in points.items():
                nmap[v.index] = normals(key)
    return item


def sphere(cx, cy, cz, r, rings=20, around=40):
    """Polygons of a sphere, triangles at its poles, faces outward (as grid.ball orders them)."""
    def p(a, b):
        t, f = math.pi * a / rings, 2 * math.pi * (b % around) / around
        return ((cx + r * math.sin(t) * math.cos(f), cy + r * math.cos(t), cz + r * math.sin(t) * math.sin(f)), (b / around, 1 - a / rings))
    out = []
    for i in range(rings):
        for j in range(around):
            quad = [p(i, j), p(i, j + 1), p(i + 1, j + 1), p(i + 1, j)]   # outward, as grid.ball
            if i == 0:
                quad = [quad[0], quad[2], quad[3]]
            elif i == rings - 1:
                quad = [quad[0], quad[1], quad[2]]
            out.append(quad)
    return out


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def box(cx, cy, cz, s):
    """Six quads of a cube, each turned so its normal points out."""
    out = []
    for axis in range(3):
        for sign in (-1, 1):
            u, v = [k for k in range(3) if k != axis]
            corners = []
            for a, b in ((-1, -1), (-1, 1), (1, 1), (1, -1)):
                q = [0.0, 0.0, 0.0]
                q[axis], q[u], q[v] = sign * s, a * s, b * s
                corners.append(((cx + q[0], cy + q[1], cz + q[2]), ((a + 1) / 2, (b + 1) / 2)))
            e1 = [corners[1][0][k] - corners[0][0][k] for k in range(3)]
            e2 = [corners[2][0][k] - corners[0][0][k] for k in range(3)]
            if cross(e1, e2)[axis] * sign < 0:
                corners.reverse()
            out.append(corners)
    return out


def checker_floor(cx, cz, half, n=6):
    """The squares of a checker floor, as two lists of quads (light, dark)."""
    light, dark = [], []
    step = 2 * half / n
    for i in range(n):
        for k in range(n):
            x0, z0 = cx - half + i * step, cz - half + k * step
            quad = [((x0, 0.0, z0), (0, 0)), ((x0, 0.0, z0 + step), (0, 1)), ((x0 + step, 0.0, z0 + step), (1, 1)), ((x0 + step, 0.0, z0), (1, 0))]
            (light if (i + k) % 2 else dark).append(quad)
    return light, dark


def u_shape(cx, cz, size=0.8, y=0.01):
    """A flat U of eight corners facing up, its corners turned so that the first three turn against it (a reflex corner
    second): MoonRay's own cut fans it into triangles over its gap (N-gons triangulated cleanly)."""
    s = size / 1.5
    outline = [(0, 0), (3, 0), (3, 3), (2, 3), (2, 1), (1, 1), (1, 3), (0, 3)]
    pts = [(cx + (a - 1.5) * s, cz + (b - 1.5) * s) for a, b in outline]
    area = sum(pts[i][0] * pts[(i + 1) % 8][1] - pts[(i + 1) % 8][0] * pts[i][1] for i in range(8))
    if area > 0:            # grid.tile's order (shoelace in x, z negative) faces up
        pts.reverse()
    turn = lambda i: ((pts[i][0] - pts[i - 1][0]) * (pts[(i + 1) % 8][1] - pts[i][1])
                      - (pts[i][1] - pts[i - 1][1]) * (pts[(i + 1) % 8][0] - pts[i][0]))
    # A reflex corner turns against the outline's own way round; it is put second, so corners 0, 1, 2 turn against it.
    reflex = next(i for i in range(8) if (turn(i) > 0) != (sum(turn(k) for k in range(8)) > 0))
    pts = pts[reflex - 1:] + pts[:reflex - 1]
    return [[((x, y, z), ((x - cx) / size + 0.5, (z - cz) / size + 0.5)) for x, z in pts]]


# -- materials --------------------------------------------------------------------------------------------------------
PLAIN = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
         'rough': 0.6, 'metallic': 0.0, 'radiance': 0.0}
GLASS = {'diffAmt': 0.0, 'specAmt': 0.04, 'reflAmt': 0.0, 'tranAmt': 1.0, 'rough': 0.0, 'tranRough': 0.0, 'refIndex': 1.5}


def channels(material, values, errors):
    if material is None:
        errors.append('no material')
        return
    for k, v in dict(PLAIN, **values).items():
        grid.set_channel(material, k, v, errors)


def part(g, c, label, polygons, values=None, normals=None):
    """Another mesh of the cell's (shown and hidden with it), with a material of its own; its (item, material)."""
    try:
        item = welded_mesh(g, 'soak_%s__%s' % (c.name, label), polygons, normals)
        c.items.append(item)
        material = g.material_for(item, 'soak_%s__%s' % (c.name, label))
        channels(material, values or {}, c.errors)
        return item, material
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
        return None, None


def write_settings(material, updates, errors):
    """The material's MoonRay settings with updates, written as the graph editor writes them."""
    from moonray_modo import properties
    try:
        settings = properties.read(material)
        settings.update(updates)
        lx.eval('moonray.material.applyGraph {%s} %s' % (material.id, properties.encode(settings)))
    except Exception:
        errors.append(traceback.format_exc(limit=3))


def native_material(material, shader, parameters, errors, **extra):
    """A MoonRay material on a Modo material (materials.assign's settings)."""
    from moonray_modo import shader_library
    try:
        held = {'shader': 'DwaBaseMaterial', 'thin_geometry': False, 'moonshine_override': True, 'native_shader': shader,
                'native_parameters': shader_library.validate(shader, parameters)}
        held.update(extra)
        write_settings(material, held, errors)
    except Exception:
        errors.append(traceback.format_exc(limit=3))


def add_layer(g, c, material, spec, clips):
    """An image layer in the material's own group (above it), as suite_materials.add_layer lays one."""
    group = material.parent
    lx.eval('item.create imageMap')
    layer = g.scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set('uv')
    grid.set_channel(locator, 'uvMap', 'Texture', c.errors)
    grid.set_channel(layer, 'effect', spec['effect'], c.errors)
    if spec.get('alpha'):
        grid.set_channel(layer, 'alpha', spec['alpha'], c.errors)     # UNVERIFIED value name 'use'
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('texture.setIMap {%s}' % clips[spec['image']].id)
    return layer


# -- the cells --------------------------------------------------------------------------------------------------------
def cell(g, name, override, check='toggle', engines=('moonray', 'xpu2', 'moonlightipr'), ball=True, floor=True, frames=(1, 2), **meta):
    return g.cell(name, frames=frames, check=check, group='override' if check == 'toggle' else check,
                  meta=dict(meta, override=override, engines=list(engines)), ball=ball, floor=floor)


def build(g, clips):
    cells = []

    # Controls: nothing an override touches. Any change between frames 1 and 2 is the whole picture moving.
    for k, extra in enumerate(({}, {'diffCol.R': 0.8, 'diffCol.G': 0.3, 'diffCol.B': 0.1})):
        c = cell(g, 'control_%d' % k, None, check='same', expect='unchanged')
        channels(c.material, extra, c.errors)
        cells.append(c)

    # Thin glass shadows: a thin pane over a plain floor; its shadow dark off, light on.
    c = cell(g, 'thin_glass_shadows', 'MOONRAY_MODO_THIN_GLASS_SHADOWS', ball=False, engines=('moonray', 'xpu2'))
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    pane = [[((cx - .5, .5, cz - .5), (0, 0)), ((cx - .5, .5, cz + .5), (0, 1)), ((cx + .5, .5, cz + .5), (1, 1)), ((cx + .5, .5, cz - .5), (1, 0))]]
    _, glass = part(g, c, 'pane', pane, GLASS)
    if glass is not None:
        write_settings(glass, {'thin_geometry': True}, c.errors)
    cells.append(c)

    # Glass and mirrors past Total bounces: four nested glass spheres over a checker, Total 4, Mirror / Refraction 16
    # (render settings below): black inside off, the floor seen through on. MoonLightIPR counts bounces its own way.
    c = cell(g, 'mirror_outside_total', 'MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL', ball=False, floor=False, engines=('moonray', 'xpu2'))
    cx, cz = c.centre
    light, dark = checker_floor(cx, cz, g.spacing * 0.45)
    part(g, c, 'light', light, {'diffCol.R': 0.9, 'diffCol.G': 0.9, 'diffCol.B': 0.9})
    part(g, c, 'dark', dark, {'diffCol.R': 0.05, 'diffCol.G': 0.05, 'diffCol.B': 0.05})
    for k, r in enumerate((0.62, 0.5, 0.38, 0.26)):
        part(g, c, 'shell%d' % k, sphere(cx, 0.65, cz, r, 24, 48), GLASS)
    cells.append(c)

    # Rough glass under a smooth surface: specular roughness 0, refraction roughness 0.6, over a checker: sharp off,
    # blurred on.
    c = cell(g, 'transmission_roughness', 'MOONRAY_MODO_TRANSMISSION_ROUGHNESS', ball=False, floor=False, also=['MIRROR_OUTSIDE_TOTAL'],
             always=['moonlightipr'])
    cx, cz = c.centre
    light, dark = checker_floor(cx, cz, g.spacing * 0.45, n=10)
    part(g, c, 'light', light, {'diffCol.R': 0.9, 'diffCol.G': 0.9, 'diffCol.B': 0.9})
    part(g, c, 'dark', dark, {'diffCol.R': 0.05, 'diffCol.G': 0.05, 'diffCol.B': 0.05})
    part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62), dict(GLASS, tranRough=0.6))
    cells.append(c)

    # UsdPreviewSurface specular colour: a MoonRay UsdPreviewSurface in the specular workflow on the ball (a plain Modo
    # material is written DwaBaseMaterial now, through MoonShine, so never shows it); no highlight off, a highlight on.
    c = cell(g, 'usd_specular', 'MOONRAY_MODO_USD_SPECULAR', ball=False, always=['moonlightipr'])
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    _, usd = part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62))
    if usd is not None:
        native_material(usd, 'UsdPreviewSurface', {'useSpecularWorkflow': 1, 'specularColor': [1.0, 1.0, 1.0],
                                                   'diffuseColor': [0.1, 0.1, 0.4], 'roughness': 0.15}, c.errors)
    cells.append(c)

    # Images without alpha are opaque: a red image with no alpha channel as the diffuse colour, its layer's Alpha Use;
    # grey off (alpha 0), red on.
    c = cell(g, 'opaque_alpha', 'MOONRAY_MODO_OPAQUE_ALPHA', always=['moonlightipr'])
    channels(c.material, {}, c.errors)
    try:
        add_layer(g, c, c.material, {'image': 'red_no_alpha', 'effect': 'diffColor', 'alpha': 'use'}, clips)
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    cells.append(c)

    # Mirrored meshes face outward: a ball with normals of its own, scaled -1 in X about its centre; black off.
    c = cell(g, 'mirrored_meshes', 'MOONRAY_MODO_MIRRORED_MESHES', ball=False, always=['moonlightipr'])
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    ball_item, _ = part(g, c, 'ball', sphere(0.0, 0.62, 0.0, 0.62), {'diffCol.R': 0.2, 'diffCol.G': 0.6, 'diffCol.B': 0.9},
                        normals=lambda p: tuple(v / max(1e-9, math.sqrt(p[0] ** 2 + (p[1] - .62) ** 2 + p[2] ** 2)) for v in (p[0], p[1] - .62, p[2])))
    if ball_item is not None:
        try:
            ball_item.position.set((cx, 0.0, cz))
            ball_item.scale.set((-1.0, 1.0, 1.0))
        except Exception:
            c.errors.append(traceback.format_exc(limit=2))
    cells.append(c)

    # Displaced hard edges stay sharp: a welded cube (90 degree edges, smoothing 40) displaced by bumps; round edges off.
    c = cell(g, 'displaced_hard_edges', 'MOONRAY_MODO_DISPLACED_HARD_EDGES', ball=False, unverified='displacement layer',
             edges_only=True)    # the shading along the cube's edges alone changes
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    # Turned onto a corner, so that the camera above sees three faces and the edges between them.
    cube_item, cube = part(g, c, 'cube', box(0.0, 0.0, 0.0, 0.4), {'diffCol.R': 0.8, 'diffCol.G': 0.8, 'diffCol.B': 0.8, 'displace': 0.12})
    if cube_item is not None:
        try:
            cube_item.position.set((cx, 0.7, cz))
            cube_item.rotation.set((35.26, 45.0, 0.0), degrees=True)
        except Exception:
            c.errors.append(traceback.format_exc(limit=2))
    if cube is not None:
        try:
            add_layer(g, c, cube, {'image': 'height', 'effect': 'displace'}, clips)     # UNVERIFIED effect name 'displace'
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
    cells.append(c)

    # N-gons triangulated cleanly: a glowing U whose first corners turn against it; its gap filled by a torn fan off.
    c = cell(g, 'ngon_ears', 'NGON_EARS (kit side)', ball=False)
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    part(g, c, 'u', u_shape(cx, cz), {'diffAmt': 0.0, 'radiance': 1.0, 'lumiCol.R': 1.0, 'lumiCol.G': 1.0, 'lumiCol.B': 1.0})
    cells.append(c)

    # Bump node in MoonShine graphs: an image of bumps through a Bump node; flat off.
    c = cell(g, 'bump_node', 'BUMP_NODE (kit side)', ball=False)
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    _, bumped = part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62))
    if bumped is not None:
        try:
            from moonray_modo import nodes, properties
            graph = nodes.new()
            graph['nodes']['img'] = {'type': 'image', 'parameters': {'file': str(g.out / 'soak_override_height.png'), 'srgb': False,
                                                                    'uv_map': 'Texture'}, 'inputs': {}}
            graph['nodes']['bump'] = {'type': 'bump', 'parameters': {'amplitude': 0.03, 'step': 0.0}, 'inputs': {'height': 'img'}}
            graph['nodes']['surface']['inputs']['input_normal'] = 'bump'
            settings = properties.read(bumped)
            settings['node_graph'] = nodes.validate(graph)
            lx.eval('moonray.material.applyGraph {%s} %s' % (bumped.id, properties.encode(settings)))
        except Exception:
            c.errors.append(traceback.format_exc(limit=4))
    cells.append(c)

    # Shadow catchers (Backplate environments and shadow catchers): the tile made a shadow catcher under a ball; a grey
    # tile off, the background darkened by the ball's shadow on.
    c = cell(g, 'shadow_catcher', 'MOONRAY_MODO_SHADOW_CATCHER (+ kit backplate)', ball=False)
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62), {'diffCol.R': 0.7, 'diffCol.G': 0.7, 'diffCol.B': 0.7})
    try:
        lx.eval('select.item {%s} set' % c.items[0].id)
        lx.eval('moonray.object.shadow_catcher 1')
    except Exception:
        c.errors.append(traceback.format_exc(limit=2))
    cells.append(c)

    # 8-bit textures kept 8-bit: the same picture either way (check 'same').
    c = cell(g, 'eight_bit_textures', 'EIGHT_BIT_TEXTURES (kit side)', check='same', expect='unchanged')
    # MoonRay turns an 8-bit image linear by a power of 2.2, not the exact sRGB curve: its darker squares come out a
    # little different (the preference's tooltip says so), 1.5% over the cell in MoonRay and XPU2 (2026-12-01).
    c.meta['same_within'] = 0.03
    channels(c.material, {}, c.errors)
    try:
        add_layer(g, c, c.material, {'image': 'checker', 'effect': 'diffColor'}, clips)
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    cells.append(c)

    # Texture Locator projections at each point: a coarse ball (6 rings, 8 around) wearing a checker laid on by a
    # Spherical projection. Off (frame 1) its coordinates are baked at the corners and spread flat across each face, the
    # checker's squares bent at every edge; on (frame 2) they are worked out where each point is (ModoProjectionMap).
    # MoonLightIPR bakes them always.
    c = cell(g, 'surface_projections', 'MOONRAY_MODO_SURFACE_PROJECTIONS', ball=False, engines=('moonray', 'xpu2'))
    channels(c.material, {}, c.errors)
    cx, cz = c.centre
    part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62, rings=6, around=8), {'diffCol.R': 0.7, 'diffCol.G': 0.7, 'diffCol.B': 0.7})
    try:
        layer = add_layer(g, c, c.material, {'image': 'checker', 'effect': 'diffColor'}, clips)
        locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
        locator.channel('projType').set('spherical')
        grid.set_channel(locator, 'projAxis', 1, c.errors)
        locator.position.set((cx, 0.62, cz))
        grid.set_channel(locator, 'wrapU', 4.0, c.errors)
        grid.set_channel(locator, 'wrapV', 2.0, c.errors)
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    cells.append(c)

    # Glass in alpha: a glass ball over nothing (the sky): the alpha see-through on, opaque off; RGB alike.
    c = cell(g, 'glass_alpha', 'MOONRAY_MODO_GLASS_ALPHA', check='alpha_toggle', ball=False, floor=False, channel='A',
             engines=('moonray', 'xpu2'))
    cx, cz = c.centre
    part(g, c, 'ball', sphere(cx, 0.62, cz, 0.62), GLASS)
    cells.append(c)

    # Frame 3: dense glitter (fine flakes seen from far), overrides on: it must render (flake caches off overflows).
    c = cell(g, 'flake_caches_glitter', 'MOONRAY_MODO_FLAKE_CACHES', check='renders', frames=(3,))
    if c.material is not None:
        native_material(c.material, 'DwaBaseMaterial', {'show_glitter': True, 'glitter': 1.0, 'glitter_density': 1.0,
                                                        'glitter_size_A': 0.002, 'glitter_size_B': 0.002}, c.errors)
    cells.append(c)
    return cells


def render_settings(g):
    """Total 4 (MoonRay's own), Mirror / Refraction 16: what the nested glass needs to show its override."""
    for key, value in (('max_depth', 4), ('max_mirror_depth', 16)):
        try:
            lx.eval('moonray.render.%s %d' % (key, value))
        except Exception:
            g.report['errors'].append('render setting %s: %s' % (key, traceback.format_exc(limit=2)))


class Preferences:
    """The kit's Source Override preferences set for a capture, and put back as they were."""

    def __init__(self):
        from moonray_modo import preferences
        self.prefs = preferences.Preferences()
        self.saved = {k: self.prefs.store.value(k) for k in PREFERENCES + ['auto_xpu']}

    def all(self, on):
        for k in PREFERENCES:
            self.prefs.set(k, on)
        self.prefs.set('auto_xpu', True)
        self.prefs.store.sync()

    def restore(self):
        for k, v in self.saved.items():
            if v is None:
                self.prefs.store.remove(k)
            else:
                self.prefs.store.setValue(k, v)
        self.prefs.store.sync()


def kit_side(g):
    """What the kit wrote differently in frame 1 and frame 2 (its half of the overrides), so that a toggle that does not
    respond can be told from one the kit never wrote: markers counted in each frame's scene."""
    markers = ('modo_shadow_catcher', 'enable_presence_shadows', 'thin_geometry', 'DwaToonMaterial', 'input_normal', 'gamma')
    found = {}
    for f in (1, 2):
        try:
            text = (g.out / ('frame_%d__form.rdla' % f)).read_text(encoding='utf-8', errors='replace')
            found[f] = {m: text.count(m) for m in markers}
            found[f]['presence_shadows_on'] = '["enable_presence_shadows"] = true' in text or '["enable_presence_shadows"] = 1' in text
            found[f]['lines'] = text.count('\n')
        except Exception:
            found[f] = {'error': traceback.format_exc(limit=1)}
    g.report['kit_side'] = found


g = grid.Grid('source_overrides', columns=6)
prefs = None
try:
    clips = {}
    for key, path in images(g.out).items():
        lx.eval('clip.addStill {%s}' % path)
        clips[key] = g.scene.items('videoStill')[-1]
    render_settings(g)
    build(g, clips)
    g.frame_case(1, 'all overrides off', meta={'env': env('0')})
    g.frame_case(2, 'all overrides on', meta={'env': env('1')})
    g.frame_case(3, 'dense glitter, overrides on', meta={'env': env('1')})
    g.report['not_by_picture'] = NOT_BY_PICTURE
    prefs = Preferences()
    for frame, on in ((1, False), (2, True), (3, True)):
        prefs.all(on)
        g.capture('form', frames=[frame])
    kit_side(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
finally:
    if prefs is not None:
        try:
            prefs.restore()
        except Exception:
            g.report['errors'].append('preferences restore: ' + traceback.format_exc(limit=2))
g.finish()
