# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: how Modo draws a Checker laid on a floor by a Planar projection (the interactions sweep, 2026-12-03:
Modo's render of the rough glass cell showed its checker floor plain white where every engine drew stripes). A square
floor 2 m across, its normal +Y, at a height, seen straight down by a long lens; luminous only (no lights, a black
environment), the Checker on its Luminous Color. Cases: the projection's axis X, Y or Z, and the floor at 0 (on a
square's edge for the Z axis), 0.1 and 0.25. Each renders modo_<case>.exr; report.json has the locator's channels and
the layer's. PROBE_OUT: the folder (test-results/checker-floor)."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\checker-floor'))
out.mkdir(parents=True, exist_ok=True)
SIZE = (256, 256)
DISTANCE = 50.0
APERTURE = 0.036
WIDTH = 2.2
FOCAL = APERTURE * DISTANCE / WIDTH
CASES = [('z_0', 'z', 0.0), ('z_01', 'z', 0.1), ('z_025', 'z', 0.25), ('y_0', 'y', 0.0), ('x_0', 'x', 0.0), ('default_0', None, 0.0)]
# PROBE_TILTS=1: the floor turned about X by so many degrees, its checker projected along Y (0: facing the projection;
# 90: edge on to it), at height 0.1: how Modo's checker fades as the surface turns from its projection.
if os.environ.get('PROBE_TILTS') == '1':
    CASES = [('tilt_%02d' % t, 'y', 0.1, t) for t in (0, 30, 45, 60, 75, 85, 90)]
result = {'size': SIZE, 'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def set_channel(item, name, value):
    try:
        item.channel(name).set(value)
    except Exception:
        lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, item.id))


try:
    scene = modo.Scene()
    render = scene.renderItem
    for name, value in (('resX', SIZE[0]), ('resY', SIZE[1]), ('first', 1), ('last', 1)):
        render.channel(name).set(value)
    for kind in ('sunLight', 'pointLight', 'spotLight', 'areaLight'):
        for light in scene.items(kind):
            light.channel('render').set('off')
    environment = next(iter(scene.items('environment')))
    envmat = next((i for i in environment.children() if i.type == 'envMaterial'), None)
    if envmat is not None:
        envmat.channel('type').set('constant')
        for axis in 'RGB':
            envmat.channel('zenColor.' + axis).set(0.0)
    camera = scene.renderCamera
    camera.position.set((0, DISTANCE, 0))
    camera.rotation.set((-90, 0, 0), degrees=True)
    camera.channel('projType').set('persp')
    for name, value in (('focalLen', FOCAL), ('apertureX', APERTURE), ('apertureY', APERTURE)):
        set_channel(camera, name, value)
    lx.eval('item.create mesh')
    mesh = scene.items('mesh')[-1]
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    for attribute, value in (('cenX', 0.0), ('cenY', 0.0), ('cenZ', 0.0), ('sizeX', 2.0), ('sizeY', 0.0), ('sizeZ', 2.0)):
        try:
            lx.eval('tool.attr prim.cube %s %s' % (attribute, value))
        except RuntimeError:
            result.setdefault('cube_attributes_refused', []).append(attribute)
    lx.eval('tool.apply')
    lx.eval('tool.set prim.cube off')
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {chk_glow} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    material = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'chk_glow' in (m.parent.name or '')][-1]
    for name, value in (('diffAmt', 0.0), ('specAmt', 0.0), ('reflAmt', 0.0), ('radiance', 1.0)):
        set_channel(material, name, value)
    for axis in 'RGB':
        material.channel('lumiCol.' + axis).set(1.0)
    group = material.parent
    lx.eval('!item.create checker')
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    layer.channel('effect').set('lumiColor')
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    result['layer_channels'] = {c: str(layer.channel(c).get()) for c in layer.channelNames if not c.startswith(('enable', 'blend'))}
    result['locator_default'] = {c: str(locator.channel(c).get()) for c in ('projType', 'projAxis', 'tileU', 'tileV')}
    for case in CASES:
        name, axis, height = case[:3]
        tilt = case[3] if len(case) > 3 else 0.0
        entry = {}
        try:
            mesh.position.set((0, height, 0))
            mesh.rotation.set((tilt, 0, 0), degrees=True)
            set_channel(locator, 'projType', 'planar')
            if axis is not None:
                set_channel(locator, 'projAxis', axis)
            entry['locator'] = {c: str(locator.channel(c).get()) for c in ('projType', 'projAxis')}
            lx.eval('!render.animation {%s} openexr' % str(out / ('modo_%s' % name)))
        except Exception:
            entry['error'] = traceback.format_exc()[-2500:]
        result['cases'][name] = entry
        save()
except Exception:
    result['error'] = traceback.format_exc()
save()
