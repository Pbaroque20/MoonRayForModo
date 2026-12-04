# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: materials and the Modo procedurals translated into native C++ (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'materials'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/materials --moonray <runtime> --xpu2 <runtime-xpu2>

One grid (tools/soak/grid.py), each cell a ball on a tile with its own material:
  - frames 1 and 2: each property case keyed from the plain grey base (frame 1) to its value (frame 2); each image layer
    and each translated procedural its own layer in its cell's material group, its Enable keyed off then on;
  - frame 3: series, a row each (roughness, specular, UV rotation, bump strength): each value must differ from the last;
  - frame 4: MoonShine graphs written on a cell's material (an image as the colour, an image through a Bump node), each
    against its twin without (check 'against'): a graph is not keyable.
Paths: 'form' (Modo's channels as the property form edits them), and 'converted' (each frame through Shader Tree ->
MoonShine, shader_tree_dialog.run, then reverted). Reports from testers: the Bump node not working in every engine; UV
rotation. MOONRAY_SOAK_GROUPS: materials,procedurals (both unless named)."""
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
import modo  # noqa: E402
from PySide2 import QtGui  # noqa: E402

BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
        'subsAmt': 0.0, 'coatAmt': 0.0, 'radiance': 0.0, 'dissAmt': 0.0, 'rough': 0.4, 'metallic': 0.0, 'sheen': 0.0, 'bumpAmp': 0.005}
TEXT_BASE = {'brdfType': 'gtr'}

# Toggles: name, channels on frame 2 (frame 1: BASE).
TOGGLES = [
    ('diffuse_amount', {'diffAmt': 0.2}),
    ('diffuse_colour', {'diffCol.R': 0.8, 'diffCol.G': 0.1, 'diffCol.B': 0.1}),
    ('specular', {'specAmt': 0.5, 'rough': 0.2}),
    # Reflection: with Match Specular on (Modo's default) the reflection is the specular amount's, so Reflection Amount
    # alone changed nothing in any engine (round 5, 0.2%); the kit warns where Match Specular is off.
    ('reflection', {'reflAmt': 0.6, 'specAmt': 0.6, 'rough': 0.1}),
    ('metallic', {'metallic': 1.0, 'specAmt': 1.0, 'rough': 0.3}),
    ('transmission', {'tranAmt': 0.9, 'diffAmt': 0.05, 'rough': 0.05}),
    # Subsurface at Modo's 5 mm distance changed 1% of the cell in every engine (round 5), and at 5 cm 1% still
    # (round 8): 30 cm, wholly subsurface, lets it show.
    ('subsurface', {'subsAmt': 1.0, 'subsDist': 0.3, 'subsCol.R': 0.9, 'subsCol.G': 0.3, 'subsCol.B': 0.2}),
    ('clearcoat', {'coatAmt': 0.8, 'coatRough': 0.05}),
    ('sheen', {'sheen': 1.0, 'diffCol.R': 0.1, 'diffCol.G': 0.1, 'diffCol.B': 0.1}),
    ('luminosity', {'radiance': 2.0, 'lumiCol.R': 0.2, 'lumiCol.G': 0.6, 'lumiCol.B': 1.0}),
    ('dissolve', {'dissAmt': 0.6}),
    ('refraction_index', {'tranAmt': 0.9, 'diffAmt': 0.05, 'rough': 0.05, 'refIndex': 2.2}),
    ('anisotropy', {'specAmt': 0.8, 'rough': 0.4, 'aniso': 0.9}),
]
# Layers toggled on frame 2: name, layer spec.
LAYERS = [
    ('texture', {'image': 'checker', 'effect': 'diffColor'}),
    ('texture_rot45', {'image': 'checker', 'effect': 'diffColor', 'uvRotation': 45}),
    ('texture_wrap2', {'image': 'checker', 'effect': 'diffColor', 'wrap': 2.0}),
    # Bumps at 0.02 changed 2% of the cell in every engine, at the edge of the threshold (round 5): 0.08 shows them.
    ('bump', {'image': 'height', 'effect': 'bump', 'amp': 0.08}),
    ('bump_rot45', {'image': 'height', 'effect': 'bump', 'amp': 0.08, 'uvRotation': 45}),
    ('specular_map', {'image': 'checker', 'effect': 'specAmount', 'channels': {'specAmt': 0.8, 'rough': 0.2}}),
    ('roughness_map', {'image': 'checker', 'effect': 'rough', 'channels': {'specAmt': 0.8}}),
]
# Series on frame 3: name, channel, values (with extra channels to make the value show).
SERIES = [
    ('roughness', 'rough', [0.05, 0.3, 0.6, 0.95], {'specAmt': 0.8}),
    ('specular_amount', 'specAmt', [0.1, 0.4, 0.7, 1.0], {'rough': 0.2}),
    ('diffuse_amount', 'diffAmt', [0.1, 0.4, 0.7, 1.0], {}),
    # 0.0 -> 0.3 changed 2% in every engine (round 8), 0.4 -> 0.8 1.8% (round 16): a whole coat, to wholly rough.
    ('coat_roughness', 'coatRough', [0.0, 0.4, 1.0], {'coatAmt': 1.0}),
]
LAYER_SERIES = [
    ('uv_rotation', 'uvRotation', [0, 30, 60, 90], {'image': 'checker', 'effect': 'diffColor'}),
    # 0.005 -> 0.02 changed 1.8% in every engine (round 8).
    ('bump_strength', 'amp', [0.01, 0.05, 0.15], {'image': 'height', 'effect': 'bump'}),
    ('uv_repeat', 'wrap', [1.0, 2.0, 4.0], {'image': 'checker', 'effect': 'diffColor'}),
]


def images(out):
    """A checker that shows which way is up (a red corner, a blue stripe along u), and a height of round bumps with a
    ridge along u."""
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
            v = max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy) / 26.0, 1.0 if 120 < y < 136 else 0.0)
            height.setPixelColor(x, y, QtGui.QColor(int(255 * v), int(255 * v), int(255 * v)))
    paths['checker'], paths['height'] = out / 'soak_checker.png', out / 'soak_height.png'
    checker.save(str(paths['checker']))
    height.save(str(paths['height']))
    return paths


def base(cell, extra=None):
    for k, v in dict(BASE, **(extra or {})).items():
        grid.set_channel(cell.material, k, v, cell.errors)
    for k, v in TEXT_BASE.items():
        grid.set_channel(cell.material, k, v, cell.errors)


def add_layer(g, cell, spec, clips):
    """A layer in the cell's own material group (above its material), set up as spec says; the layer item."""
    group = cell.material.parent
    lx.eval('item.create %s' % spec.get('item', 'imageMap'))
    layer = g.scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set(spec.get('projection', 'uv'))
    if spec.get('projection', 'uv') == 'uv':
        grid.set_channel(locator, 'uvMap', 'Texture', cell.errors)
    elif spec.get('projection') == 'solid':
        # A solid texture placed at the cell, not at the scene's origin: patterns drawn about their own middle (Space
        # Blast, Rings, Glint, Display Counter) were black over a cell 30 m away in every engine (soak materials,
        # 2026-12-01), as Modo shows them there too; Modo's own pictures of them (tools/probe_cl_rjj_reference.py) are of
        # a plane at the origin.
        try:
            cx, cz = cell.centre
            modo.LocatorSuperType(locator).position.set((float(cx), 0.0, float(cz)))
        except Exception:  # noqa: BLE001
            cell.errors.append('texture locator: ' + traceback.format_exc(limit=2))
    if spec.get('type'):
        grid.set_channel(layer, 'type', spec['type'], cell.errors)
    if spec.get('uvRotation'):
        grid.set_channel(locator, 'uvRotation', math.radians(spec['uvRotation']), cell.errors)
    if spec.get('wrap'):
        grid.set_channel(locator, 'wrapU', spec['wrap'], cell.errors)
        grid.set_channel(locator, 'wrapV', spec['wrap'], cell.errors)
    grid.set_channel(layer, 'effect', spec['effect'], cell.errors)
    if spec.get('image'):
        lx.eval('select.item {%s} set' % layer.id)
        lx.eval('texture.setIMap {%s}' % clips[spec['image']].id)
    if spec.get('amp') is not None:
        grid.set_channel(cell.material, 'bumpAmp', spec['amp'], cell.errors)
    return layer


# Procedurals Modo itself draws black at their defaults (tools/probe_cl_rjj_reference.py, 2026-12-01): black agrees.
MODO_BLACK = {'proc_Tiles_RoundedTile', 'proc_Space_Windows', 'proc_Tiles_Stamped'}
# Sparse at their defaults (a few drops over the cell): a small change, judged against the control cells' noise.
FAINT = {'proc_Water_DripDrop'}


def procedural_specs():
    from moonray_modo import procedurals
    found = []
    for kind in procedurals.PATTERNS:
        for t in procedurals.TYPES.get(kind, (None,)):
            label = kind.replace('val.', '').replace('.', '_') + ('_' + t if t else '')
            found.append(('proc_' + label, {'item': kind, 'type': t, 'effect': 'diffColor', 'projection': 'solid'}))
    for kind in procedurals.ENHANCE:
        label = kind.replace('val.', '').replace('.RJJ', '').replace('.', '_')
        found.append(('proc_' + label, {'item': kind, 'effect': 'diffColor', 'projection': 'solid'}))
    return found


def build(g, groups):
    clips = {}
    for key, path in images(g.out).items():
        lx.eval('clip.addStill {%s}' % path)
        clips[key] = g.scene.items('videoStill')[-1]
    g.clips = clips
    if 'materials' in groups:
        for name, channels in TOGGLES:
            c = g.cell(name, frames=(1, 2), check='toggle', group='property', meta={'channels': channels})
            if c.material is None:
                continue
            base(c)
            for k, v in channels.items():
                grid.key_channel(g, c.material, k, {1: dict(BASE).get(k, 0.0 if k != 'refIndex' else 1.5), 2: v}, c.errors)
        for name, spec in LAYERS:
            c = g.cell('layer_' + name, frames=(1, 2), check='toggle', group='layer', meta=spec)
            if c.material is None:
                continue
            base(c, spec.get('channels'))
            try:
                layer = add_layer(g, c, spec, clips)
                grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
            except Exception:
                c.errors.append(traceback.format_exc(limit=3))
        for name, channel, values, extra in SERIES:
            for c, v in g.series(name, values, frame=3, group='series', meta={'channel': channel}):
                if c.material is not None:
                    base(c, extra)
                    grid.set_channel(c.material, channel, v, c.errors)
        for name, key, values, spec in LAYER_SERIES:
            for c, v in g.series(name, values, frame=3, group='layer series', meta={'key': key}):
                if c.material is None:
                    continue
                base(c)
                try:
                    add_layer(g, c, dict(spec, **{key: v}), clips)
                except Exception:
                    c.errors.append(traceback.format_exc(limit=3))
        moonshine_cells(g, clips)
    if 'procedurals' in groups:
        try:
            for name, spec in procedural_specs():
                meta = dict(spec, **({'may_go_black': True} if name in MODO_BLACK else {}), **({'faint': True} if name in FAINT else {}))
                c = g.cell(name, frames=(1, 2), check='toggle', group='procedural', meta=meta)
                if c.material is None:
                    continue
                base(c)
                try:
                    if name.startswith('proc_Waveforms_'):
                        # A Waveform is a curve of the value beneath it, as Modo draws it: over the cell's plain colour
                        # Ramp gives it back unchanged (round 32). A checker beneath gives it values to bend.
                        add_layer(g, c, {'image': 'checker', 'effect': 'diffColor'}, clips)
                    layer = add_layer(g, c, spec, clips)
                    grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
                except Exception:
                    c.errors.append(traceback.format_exc(limit=3))
        except Exception:
            g.report['errors'].append('procedurals: ' + traceback.format_exc(limit=3))


def moonshine_cells(g, clips):
    """Frame 4: MoonShine graphs written on a cell's material, each against its twin without the node."""
    from moonray_modo import nodes, properties
    pairs = [('ms_image', 'image', 'checker'), ('ms_bump', 'bump', 'height')]
    for name, kind, picture in pairs:
        plain = g.cell(name + '_plain', frames=(4,), check='renders', group='moonshine')
        made = g.cell(name, frames=(4,), check='against', group='moonshine', meta={'against': name + '_plain', 'graph': kind})
        for c, with_node in ((plain, False), (made, True)):
            if c.material is None:
                continue
            base(c)
            try:
                graph = nodes.new()
                if with_node:
                    graph['nodes']['img'] = {'type': 'image', 'parameters': {'file': str(g.out / ('soak_%s.png' % picture)), 'srgb': kind != 'bump',
                                                                            'uv_map': 'Texture'}, 'inputs': {}}
                    if kind == 'bump':
                        graph['nodes']['bump'] = {'type': 'bump', 'parameters': {'amplitude': 0.02, 'step': 0.0}, 'inputs': {'height': 'img'}}
                        graph['nodes']['surface']['inputs']['input_normal'] = 'bump'
                    else:
                        graph['nodes']['surface']['inputs']['albedo'] = 'img'
                settings = properties.read(c.material)
                settings['node_graph'] = nodes.validate(graph)
                lx.eval('moonray.material.applyGraph {%s} %s' % (c.material.id, properties.encode(settings)))
                # Linked to Modo's diffuse now, as a MoonShine material the kit makes is (materials.assign): left to the
                # kit's settle after the diffuse edits above (DiffuseToColour), the 'form' capture had MoonRay's default
                # colour and the 'converted' one Modo's diffuse, 0.49 as bright (the materials soak, 2026-11-30).
                from moonray_modo.material_diffuse import from_diffuse
                from_diffuse(c.material)
            except Exception:
                c.errors.append(traceback.format_exc(limit=4))


def converted(g):
    """Each frame through Shader Tree -> MoonShine, captured as 'converted', then reverted."""
    from moonray_modo import shader_tree_dialog
    for f in sorted(g.frames):
        try:
            lx.eval('select.time %f' % g.seconds(f))
            shader_tree_dialog.run('current', show=False)
            g.capture(path='converted', frames=[f])
        except Exception:
            g.report['errors'].append('converted frame %d: %s' % (f, traceback.format_exc(limit=3)))
        finally:
            try:
                shader_tree_dialog.revert(show=False, ask=False)
            except Exception:
                g.report['errors'].append('revert frame %d: %s' % (f, traceback.format_exc(limit=3)))


g = grid.Grid('materials', columns=14)
try:
    groups = (os.environ.get('MOONRAY_SOAK_GROUPS') or 'materials,procedurals').split(',')
    build(g, groups)
    g.capture('form')
    # Modo's own render of these frames, for a look at what Modo makes of a cell (not judged against: lit materials
    # differ between renderers): the scene saved as it is before the conversion, for tools/probe_cl_render_frames.py.
    modo_frames = [int(f) for f in (os.environ.get('MOONRAY_SOAK_MODO_FRAMES') or '').split(',') if f.strip()]
    if modo_frames:
        g.modo_render(frames=modo_frames)
    converted(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
