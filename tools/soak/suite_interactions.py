# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: properties that act on each other (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'interactions'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/interactions --moonray <runtime> --xpu2 <runtime-xpu2>

His request (2026-11-29): "special interactions between properties, similar to the refractive material". A watch's dial
under its crystal was 2.5 to 3 times darker in MoonLightIPR than in MoonRay: solid glass with Casts Caustics on, a diffuse
surface beneath lit through it by area lights, and the sample clamp, which MoonLightIPR held over a whole path where
MoonRay holds each of its split samples. No cell of one property alone shows such a thing; these cells each hold a
combination, and the judge's agreement check (XPU2 and MoonLightIPR against MoonRay, cell by cell) is what finds it.

The scene: the grid's sun and sky, and a large area light above the whole grid (light reaching surfaces through glass by
paths that bounce, as a studio's softboxes do). Each cell is a tile, often a small ball on it, and the combination over or
around it:
  - frames 1 and 2: keyable combinations, keyed off then on (a coat over metal, glass's roughness over a checker, ...);
  - frame 3: settings that are not channels (a material's MoonRay settings: Casts Caustics, Thin Geometry, a native
    shader), each a pair of cells side by side, judged one against the other (check 'against');
  - frames 5 and 6: layered glass with Total bounces 2, then 8 (the Render item's mr_max_depth keyed): the whole picture
    must change, and each engine must agree with MoonRay in both.
MOONRAY_SOAK_CASES: name prefixes, comma-separated (only those cells)."""
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402

BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
        'subsAmt': 0.0, 'coatAmt': 0.0, 'radiance': 0.0, 'dissAmt': 0.0, 'rough': 0.4, 'metallic': 0.0, 'bumpAmp': 0.005}
GLASS = {'diffAmt': 0.0, 'specAmt': 0.04, 'tranAmt': 1.0, 'refIndex': 1.5, 'rough': 0.0}
METAL = {'diffAmt': 0.0, 'metallic': 1.0, 'specAmt': 1.0, 'rough': 0.25, 'diffCol.R': 0.9, 'diffCol.G': 0.75, 'diffCol.B': 0.5}


def wanted(name):
    picked = os.environ.get('MOONRAY_SOAK_CASES')
    return not picked or any(name.startswith(p) for p in picked.split(','))


def set_all(cell, item, channels):
    for k, v in channels.items():
        grid.set_channel(item, k, v, cell.errors)


def box_quads(x0, x1, y0, y1, z0, z1):
    p = lambda x, y, z, u, v: ((x, y, z), (u, v))
    return [[p(x0, y0, z0, 0, 0), p(x1, y0, z0, 1, 0), p(x1, y0, z1, 1, 1), p(x0, y0, z1, 0, 1)],      # bottom
            [p(x0, y1, z0, 0, 0), p(x0, y1, z1, 0, 1), p(x1, y1, z1, 1, 1), p(x1, y1, z0, 1, 0)],      # top
            [p(x0, y0, z0, 0, 0), p(x0, y1, z0, 0, 1), p(x1, y1, z0, 1, 1), p(x1, y0, z0, 1, 0)],
            [p(x0, y0, z1, 0, 0), p(x1, y0, z1, 1, 0), p(x1, y1, z1, 1, 1), p(x0, y1, z1, 0, 1)],
            [p(x0, y0, z0, 0, 0), p(x0, y0, z1, 1, 0), p(x0, y1, z1, 1, 1), p(x0, y1, z0, 0, 1)],
            [p(x1, y0, z0, 0, 0), p(x1, y1, z0, 0, 1), p(x1, y1, z1, 1, 1), p(x1, y0, z1, 1, 0)]]


def extra(g, cell, label, quads, channels=None):
    """A mesh of the cell's own beside its tile and ball, with a material of its own (returned), shown on the cell's frames."""
    try:
        item = g.mesh('soak_%s_%s' % (cell.name, label), quads)
        cell.items.append(item)
        material = g.material_for(item, 'soak_%s_%s' % (cell.name, label))
        if material is not None:
            set_all(cell, material, dict(BASE, **(channels or {})))
        return material
    except Exception:
        cell.errors.append('%s: %s' % (label, traceback.format_exc(limit=3)))
        return None


def slab(g, cell, label, y0, y1, channels, half=0.75):
    cx, cz = cell.centre
    return extra(g, cell, label, box_quads(cx - half, cx + half, y0, y1, cz - half, cz + half), channels)


def moonray_settings(cell, material, values):
    """A material's MoonRay settings (properties' tag: native shader, its parameters, Thin Geometry)."""
    from moonray_modo import properties
    try:
        held = properties.read(material)
        held.update(values)
        properties.write(material, held)
    except Exception:
        cell.errors.append('MoonRay settings: ' + traceback.format_exc(limit=3))


def checker_layer(g, cell, material):
    """A checker on a material's diffuse colour (so what is seen through glass shows its bending)."""
    try:
        group = material.parent
        lx.eval('item.create checker')
        layer = g.scene.selected[0]
        lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
        locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
        grid.set_channel(locator, 'projType', 'planar', cell.errors)
        grid.set_channel(layer, 'effect', 'diffColor', cell.errors)
        return layer
    except Exception:
        cell.errors.append('checker: ' + traceback.format_exc(limit=3))
        return None


def keyed(g, cell, item, frame1, frame2):
    for k in set(frame1) | set(frame2):
        grid.key_channel(g, item, k, {1: frame1.get(k, BASE.get(k, 0.0)), 2: frame2.get(k, BASE.get(k, 0.0))}, cell.errors)


# -- frames 1 and 2: keyable combinations ---------------------------------------------------------------------------
def toggles(g):
    cases = []

    def case(name, build):
        if wanted(name):
            cases.append((name, build))

    def coat_over_metal(c):
        set_all(c, c.material, METAL)
        keyed(g, c, c.material, {'coatAmt': 0.0}, {'coatAmt': 0.9, 'coatRough': 0.02})

    def coat_over_glass(c):
        set_all(c, c.material, GLASS)
        keyed(g, c, c.material, {'coatAmt': 0.0}, {'coatAmt': 0.9, 'coatRough': 0.3})

    def coat_over_subsurface(c):
        set_all(c, c.material, {'subsAmt': 0.8, 'subsCol.R': 0.9, 'subsCol.G': 0.3, 'subsCol.B': 0.2, 'subsDist': 0.2})
        keyed(g, c, c.material, {'coatAmt': 0.0}, {'coatAmt': 0.8, 'coatRough': 0.05})

    def rough_glass_over_checker(c):
        checker_layer(g, c, c.material)
        glass = slab(g, c, 'glass', 0.15, 0.35, GLASS)
        if glass is not None:
            # Its Refraction Roughness too: Roughness alone blurs the reflections, which over a checker the grid
            # cannot tell from noise (MoonRay's 2% change was its noise; MoonLightIPR's denoised 1.1%, 2026-12-01).
            keyed(g, c, glass, {'rough': 0.0, 'tranRough': 0.0}, {'rough': 0.35, 'tranRough': 0.35})

    def thick_glass_tint(c):
        glass = slab(g, c, 'glass', 0.05, 0.85, dict(GLASS, **{'tranCol.R': 1.0, 'tranCol.G': 1.0, 'tranCol.B': 1.0}))
        if glass is not None:
            keyed(g, c, glass, {'tranCol.G': 1.0, 'tranCol.B': 1.0}, {'tranCol.G': 0.5, 'tranCol.B': 0.3})

    def dissolved_ball_shadow(c):
        keyed(g, c, c.material, {'dissAmt': 0.0}, {'dissAmt': 0.6})

    def glass_ball_over_checker(c):
        checker_layer(g, c, c.material)
        set_all(c, c.material, {})
        ball = extra(g, c, 'ball', g.ball(c.centre[0], c.centre[1], r=0.5), GLASS)
        if ball is not None:
            keyed(g, c, ball, {'refIndex': 1.0}, {'refIndex': 1.6})

    def emissive_inside_glass(c):
        lamp = extra(g, c, 'lamp', g.ball(c.centre[0], c.centre[1], r=0.18), {'radiance': 8.0, 'lumiCol.R': 1.0, 'lumiCol.G': 0.6, 'lumiCol.B': 0.2})
        shell = extra(g, c, 'shell', g.ball(c.centre[0], c.centre[1], r=0.6), GLASS)
        if shell is not None:
            keyed(g, c, shell, {'tranAmt': 0.0, 'diffAmt': 0.8}, {'tranAmt': 1.0, 'diffAmt': 0.0})

    def metal_reflector_on_floor(c):
        cx, cz = c.centre
        # Leant back, its face turned up to the camera and to the tile: standing upright it was edge-on to the camera
        # straight above, so nothing of it showed (the interactions soak, 2026-11-30).
        wall = extra(g, c, 'reflector', [[((cx - 0.9, 0.0, cz - 0.3), (0, 0)), ((cx + 0.9, 0.0, cz - 0.3), (1, 0)),
                                           ((cx + 0.9, 1.0, cz - 0.9), (1, 1)), ((cx - 0.9, 1.0, cz - 0.9), (0, 1))]], METAL)
        if wall is not None:
            keyed(g, c, wall, {'rough': 0.6}, {'rough': 0.02})

    def bumped_coat(c):
        # Bump strong enough to show on the coat from the grid's distance (0.005 left it a 0.5% change).
        set_all(c, c.material, dict(METAL, coatAmt=0.8, coatRough=0.02, bumpAmp=0.05))
        try:
            group = c.material.parent
            lx.eval('item.create noise')
            layer = g.scene.selected[0]
            lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
            grid.set_channel(layer, 'effect', 'bump', c.errors)
            grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))

    def textured_rough_metal(c):
        set_all(c, c.material, METAL)
        try:
            group = c.material.parent
            lx.eval('item.create checker')
            layer = g.scene.selected[0]
            lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
            grid.set_channel(layer, 'effect', 'rough', c.errors)
            grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))

    case('coat_over_metal', coat_over_metal)
    case('coat_over_glass', coat_over_glass)
    case('coat_over_subsurface', coat_over_subsurface)
    case('rough_glass_over_checker', rough_glass_over_checker)
    case('thick_glass_tint', thick_glass_tint)
    case('dissolved_ball_shadow', dissolved_ball_shadow)
    case('glass_ball_over_checker', glass_ball_over_checker)
    case('emissive_inside_glass', emissive_inside_glass)
    case('metal_reflector_on_floor', metal_reflector_on_floor)
    case('bumped_coat', bumped_coat)
    case('textured_rough_metal', textured_rough_metal)
    for name, build in cases:
        ball = name not in ('rough_glass_over_checker', 'thick_glass_tint', 'glass_ball_over_checker', 'emissive_inside_glass')
        c = g.cell(name, frames=(1, 2), check='toggle', group='interaction', ball=ball)
        if c.material is None:
            continue
        set_all(c, c.material, BASE)
        try:
            build(c)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))


# -- frame 3: MoonRay settings (not channels), pairs side by side ----------------------------------------------------
def pairs(g):
    def crystal(c, caustics):
        # The watch: a diffuse dial (the tile and a small ball) under a solid crystal, lit through it.
        glass = slab(g, c, 'crystal', 0.9, 1.05, GLASS)
        if glass is not None:
            moonray_settings(c, glass, {'shader': 'DwaBaseMaterial', 'moonshine_override': True, 'native_shader': 'DwaRefractiveMaterial',
                                         'native_parameters': {'casts_caustics': caustics, 'roughness': 0.0}})

    def thin_pane(c, thin):
        glass = slab(g, c, 'pane', 0.9, 0.95, dict(GLASS, **{'tranCol.R': 0.7, 'tranCol.G': 0.85, 'tranCol.B': 1.0}))
        if glass is not None:
            moonray_settings(c, glass, {'thin_geometry': thin})

    def metal_caustics(c, caustics):
        cx, cz = c.centre
        wall = extra(g, c, 'reflector', [[((cx - 0.9, 0.0, cz - 0.9), (0, 0)), ((cx - 0.9, 1.2, cz - 0.9), (0, 1)),
                                           ((cx + 0.9, 1.2, cz - 0.9), (1, 1)), ((cx + 0.9, 0.0, cz - 0.9), (1, 0))]], dict(METAL, rough=0.02))
        if wall is not None:
            moonray_settings(c, wall, {'shader': 'DwaBaseMaterial', 'moonshine_override': True, 'native_shader': 'DwaMetalMaterial',
                                       'native_parameters': {'casts_caustics': caustics, 'roughness': 0.02}})

    for name, build, off, on in (('crystal_caustics', crystal, False, True), ('thin_pane_shadow', thin_pane, False, True),
                                 ('metal_caustics', metal_caustics, False, True)):
        if not wanted(name):
            continue
        plain = g.cell(name + '_off', frames=(3,), check='renders', group='pair')
        made = g.cell(name, frames=(3,), check='against', group='pair', meta={'against': name + '_off'})
        for c, value in ((plain, off), (made, on)):
            if c.material is None:
                continue
            set_all(c, c.material, BASE)
            try:
                build(c, value)
            except Exception:
                c.errors.append(traceback.format_exc(limit=3))


# -- frames 5 and 6: layered glass and Total bounces -----------------------------------------------------------------
def bounces(g):
    if not wanted('layered_glass'):
        return
    for name in ('layered_glass_slabs', 'layered_glass_nested'):
        c = g.cell(name, frames=(5, 6), check='renders', group='bounces', meta={'engines_note': 'agreement with MoonRay judged in both'})
        if c.material is None:
            continue
        set_all(c, c.material, BASE)
        checker_layer(g, c, c.material)
        try:
            if name == 'layered_glass_slabs':
                for k, (y0, y1) in enumerate(((0.2, 0.3), (0.45, 0.55), (0.7, 0.8))):
                    slab(g, c, 'slab%d' % k, y0, y1, GLASS)
            else:
                for k, r in enumerate((0.7, 0.55, 0.4)):
                    extra(g, c, 'shell%d' % k, g.ball(c.centre[0], c.centre[1], r=r), GLASS)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
    try:
        render = g.scene.renderItem
        grid.key_channel(g, render, 'mr_max_depth', {5: 2, 6: 8}, g.report['errors'])
        grid.key_channel(g, render, 'mr_max_mirror_depth', {5: 8, 6: 8}, g.report['errors'])
    except Exception:
        g.report['errors'].append('bounce keys: ' + traceback.format_exc(limit=3))
    g.frame_case(5, 'layered glass, Total bounces 2')
    g.frame_case(6, 'layered glass, Total bounces 8', against=5, judge='differs')


def area_light(g):
    """A large area light above the whole grid, facing down: light that reaches surfaces through glass by bouncing paths."""
    try:
        lx.eval('item.create areaLight')
        light = g.scene.selected[0]
        light.position.set((g.position(0)[0] + g.spacing * (g.columns - 1) / 2, 6.0, g.spacing * 2))
        light.rotation.set((-90.0, 0.0, 0.0), degrees=True)
        grid.set_channel(light, 'width', g.spacing * g.columns, g.report['errors'])
        grid.set_channel(light, 'height', g.spacing * 6, g.report['errors'])
        grid.set_channel(light, 'radiance', 3.0, g.report['errors'])
    except Exception:
        g.report['errors'].append('area light: ' + traceback.format_exc(limit=3))


g = grid.Grid('interactions', columns=8)
try:
    toggles(g)
    pairs(g)
    bounces(g)
    area_light(g)
    g.capture('form')
    # Modo's own render of these frames (MOONRAY_SOAK_MODO_FRAMES, as the materials suite): rough glass over a
    # checker is drawn differently by MoonRay and MoonLightIPR, and Modo's picture says which is Modo's look.
    modo_frames = [int(f) for f in (os.environ.get('MOONRAY_SOAK_MODO_FRAMES') or '').split(',') if f.strip()]
    if modo_frames:
        g.modo_render(frames=modo_frames)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
