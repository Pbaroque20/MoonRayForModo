# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: Modo's own pictures of Enhance: Modo (RJJ) textures, to tune native-port/maps/ModoProcedural/
modo_patterns.h against (tools/rjj_compare.py). One scene per texture: a 2 x 2 plane facing up at the origin, filling a
camera straight above it; its material lit by nothing but its own glow (Diffuse 0, Luminous Intensity 1, a white
Luminous Color) with the texture over the Luminous Color, so each pixel is the texture's colour as Modo works it out.

Writes test-results/rjj-reference/<label>.exr (Modo's render) and <label>.json (the kit's own reading of the layer,
procedurals.solid: pattern, type, settings, colours, rows), for each label in MOONRAY_RJJ_PRESETS (comma-separated:
proc_Skins_Leather...), or every Enhance: Modo texture where it is unset. MOONRAY_RJJ_SIZE: the picture's side (256)."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rjj-reference')
out.mkdir(parents=True, exist_ok=True)
SIZE = int(os.environ.get('MOONRAY_RJJ_SIZE', '256'))
# floor: the plane facing up, seen from above (image down is +Z); wall: facing +Z, seen from the front (image up is +Y).
FACING = os.environ.get('MOONRAY_RJJ_FACING', 'floor')
# Half the plane's side (1: 2 m across); the camera backs off to keep it filling the picture.
HALF = float(os.environ.get('MOONRAY_RJJ_HALF', '1'))
# Channels of the layer set after it is made: 'AxisType=YAxis;Seed=3'. SUFFIX names the case apart.
SET = [kv.split('=', 1) for kv in os.environ.get('MOONRAY_RJJ_SET', '').split(';') if '=' in kv]
SUFFIX = os.environ.get('MOONRAY_RJJ_SUFFIX', '' if FACING == 'floor' else '_wall')
# The texture's projection (MOONRAY_RJJ_PROJECTION: Modo's projType, solid unless given: uv, planar, cubic, spherical,
# cylindrical, front) and axis (MOONRAY_RJJ_AXIS: 0 X, 1 Y, 2 Z), for the procedurals' projections in native code.
PROJECTION = os.environ.get('MOONRAY_RJJ_PROJECTION', 'solid')
AXIS = os.environ.get('MOONRAY_RJJ_AXIS', '')
# A constant value laid beneath the texture, 0 to 1 (unset: nothing beneath).
BENEATH = float(os.environ['MOONRAY_RJJ_BENEATH']) if os.environ.get('MOONRAY_RJJ_BENEATH') else None
BENEATH_KIND = os.environ.get('MOONRAY_RJJ_BENEATH_KIND', '')
# A coloured constant beneath instead of a grey one: 'r,g,b' (MOONRAY_RJJ_BENEATH_RGB).
BENEATH_RGB = [float(v) for v in os.environ['MOONRAY_RJJ_BENEATH_RGB'].split(',')] if os.environ.get('MOONRAY_RJJ_BENEATH_RGB') else None
if BENEATH_RGB and BENEATH is None:
    BENEATH = max(BENEATH_RGB)
report = {'cases': {}}


def specs():
    from moonray_modo import procedurals
    found = {}
    for kind in procedurals.ENHANCE:
        if isinstance(kind, str):
            found['proc_' + kind.replace('val.', '').replace('.RJJ', '').replace('.', '_')] = kind
    # Modo's own patterns too (proc_noise, proc_checker...): their projections are measured with the Enhance ones.
    for kind in procedurals.PATTERNS:
        if kind not in procedurals.ENHANCE:
            found['proc_' + kind.replace('val.', '').replace('.', '_')] = kind
    # Modo's own Process texture (proc_process): its Bias and Gain over a constant beneath (MOONRAY_RJJ_BENEATH or
    # MOONRAY_RJJ_BENEATH_RGB), measured to follow them.
    found['proc_process'] = 'process'
    return found


def case(label, kind):
    from moonray_modo import procedurals
    from moonray_modo.host import channel, color
    lx.eval('scene.new')
    scene = modo.Scene()
    mesh = scene.addMesh('plane')
    with mesh.geometry as geo:
        corners = ((-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1)) if FACING == 'floor' else ((-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0))
        pts = [geo.vertices.new(tuple(c * HALF for c in p)) for p in corners]
        poly = geo.polygons.new(pts)
        # A UV map over the plane, 0 to 1 across each way, for the UV projection.
        uvs = geo.vmaps.addMap(lx.symbol.i_VMAP_TEXTUREUV, 'Texture')
        for vertex, uv in zip(pts, ((0, 0), (1, 0), (1, 1), (0, 1))):
            poly.setUV(uv, vertex, uvs)
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {rjj_glow} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    material = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'rjj_glow' in (m.parent.name or '')][-1]
    for name, value in (('diffAmt', 0.0), ('specAmt', 0.0), ('reflAmt', 0.0), ('radiance', 1.0)):
        material.channel(name).set(value)
    for axis in 'RGB':
        material.channel('lumiCol.' + axis).set(1.0)
    group = material.parent
    if BENEATH_KIND:
        # A texture beneath it instead (MOONRAY_RJJ_BENEATH_KIND, e.g. val.Geometric_Linear.RJJ: a ramp up the wall),
        # so one picture shows the whole curve a Waveform makes of the values under it.
        lx.eval('!item.create %s' % BENEATH_KIND)
        under = scene.selected[0]
        lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), under.id))
        next(i for i in under.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator').channel('projType').set('solid')
        under.channel('effect').set('lumiColor')
    elif BENEATH is not None:
        # A constant value beneath the texture (MOONRAY_RJJ_BENEATH): what a texture that reshapes the value under it
        # (the Waveforms, flat over nothing on the floor and on a wall alike) is given to work on.
        lx.eval('!item.create constant')
        under = scene.selected[0]
        lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), under.id))
        under.channel('effect').set('lumiColor')
        for k, axis in enumerate('RGB'):
            under.channel('color.' + axis).set(BENEATH_RGB[k] if BENEATH_RGB else BENEATH)
        under.channel('value').set(BENEATH)
    lx.eval('!item.create %s' % kind)
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    # A Process has no Texture Locator: it works on what is beneath it, wherever that is.
    locator = next((i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator'), None)
    if locator is not None:
        locator.channel('projType').set(PROJECTION)
        if PROJECTION == 'uv':
            locator.channel('uvMap').set('Texture')
        if AXIS != '':
            locator.channel('projAxis').set(int(AXIS))
    layer.channel('effect').set('lumiColor')
    for name, value in SET:
        try:
            layer.channel(name).set(float(value))
        except (TypeError, ValueError):
            layer.channel(name).set(value)
    # The kit's own reading of the layer, as the render writes it.
    from moonray_modo.host import world_matrix
    try:
        data = procedurals.solid(layer, channel, color, True, world_matrix(locator), channel(locator, 'projAxis', 2))
    except Exception as exc:  # a Process is no solid pattern: its picture is still made
        data = {'error': str(exc)}
    (out / (label + '.json')).write_text(json.dumps({'kind': kind, 'data': data, 'facing': FACING, 'set': SET, 'half': HALF,
                                                     'projection': PROJECTION, 'axis': AXIS}, indent=1, default=str))
    # Straight down over the plane: 2 m across at the film's 36 mm and a 50 mm lens.
    camera = scene.items('camera')[0]
    if FACING == 'floor':
        camera.position.set((0.0, HALF * 0.05 / 0.018, 0.0))
        camera.rotation.set((-90.0, 0.0, 0.0), degrees=True)
    else:
        camera.position.set((0.0, 0.0, HALF * 0.05 / 0.018))
        camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    for light in list(scene.items('light')) + list(scene.items('sunLight')):
        try:
            light.channel('render').set('off')
        except Exception:
            pass
    render = scene.renderItem
    frame = int(os.environ.get('MOONRAY_RJJ_FRAME', '1'))
    for name, value in (('resX', SIZE), ('resY', SIZE), ('first', frame), ('last', frame)):
        render.channel(name).set(value)
    lx.eval('!render.animation {%s} openexr' % str(out / label))
    return sorted(p.name for p in out.glob(label + '*.exr'))


try:
    wanted = [s for s in os.environ.get('MOONRAY_RJJ_PRESETS', '').split(',') if s]
    every = specs()
    for label in wanted or sorted(every):
        try:
            report['cases'][label + SUFFIX] = {'files': case(label + SUFFIX, every[label])}
        except Exception:
            report['cases'][label + SUFFIX] = {'error': traceback.format_exc(limit=4)}
except Exception:
    report['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str))
lx.out('RJJ reference: ' + str(out / 'report.json'))
